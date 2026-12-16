// Vision Voice page logic. UI v4: fully hands-free like a smart speaker: listening starts by itself and comes back
// after every reply (in-browser voice-activity detection, Silero VAD, static/vendor/). While music plays or the
// assistant speaks only the wake word acts (wake.js streams to the server's keyword spotter; audio is discarded there).
// Hold-to-talk is an accessibility option. Pure logic lives in core.js (unit-tested).
// Nothing but the settings is stored in the browser: the current photo / frame / utterance live only in memory.
"use strict";

const C = window.VVCore;
const I = window.VVI18n;   // interface strings: I.t(key) bilingual label, I.one(key) one language (see i18n.js)
const $ = (id) => document.getElementById(id);
const els = {
  status: $("status"), micDot: $("micDot"), who: $("who"), logout: $("logout"), settingsBtn: $("settingsBtn"),
  orb: $("orb"), stateLabel: $("stateLabel"), heard: $("heard"), holdBtn: $("orb"),  // hold mode: the orb is the button
  gate: $("gate"), gateBtn: $("gateBtn"),
  camToggle: $("camToggle"), upload: $("upload"), reset: $("reset"), viewer: $("viewer"), video: $("video"),
  photo: $("photo"), liveBadge: $("liveBadge"), viewerClose: $("viewerClose"), log: $("log"), chatDetails: $("chatDetails"),
  textForm: $("textForm"), textInput: $("textInput"), sendBtn: $("sendBtn"),
  dlg: $("settings"), form: $("settingsForm"), silenceOut: $("silenceOut"), cameraSelect: $("cameraSelect"),
  resetSettings: $("resetSettings"), langTaigi: $("langTaigi"),
};

const MAX_SIDE = 1024;          // frames/photos are downscaled before sending (server uses <= 768)
const MIN_RECORD_MS = 400;
const MAX_RECORD_MS = 60000;
const MIC_CONSTRAINTS = { audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } };
const COMMAND_WAIT_MS = 7000;   // after the wake word: how long to wait for the command before going back
const DUCK_LEVEL = 15;          // music volume while the command is heard
const IS_DESKTOP = /\bElectron\//.test(navigator.userAgent);
const PLATFORM = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || "";

// Inline SVG icons (our own constants); the text label next to each stays for accessibility.
const ICON = {
  mic: '<svg class="bi" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 15a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-2.08A7 7 0 0 0 19 12z"/></svg>',
  micOff: '<svg class="bi" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 15a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-2.08A7 7 0 0 0 19 12z"/><path d="M3 3l18 18" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg>',
  cam: '<svg class="bi" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M9 4 7.2 6H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-3.2L15 4zm3 4.5a4.5 4.5 0 1 1 0 9 4.5 4.5 0 0 1 0-9zm0 2a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z"/></svg>',
};
ICON.camOff = ICON.cam.replace("</svg>", '<path d="M3 3l18 18" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>');
function setIconBtn(btn, icon, label) {   // top-bar icon button: the label is the tooltip and accessible name
  btn.innerHTML = icon.replace('class="bi"', "");
  btn.setAttribute("aria-label", label); btn.title = label;
}

let settings = C.loadSettings(window.localStorage);
// Kids mode (kids.js): the server has put the child's profile on <body>. Hands-free, spoken replies and no camera, whatever the
// parent has set for themselves; these values are never saved.
const KID = window.VVKids ? VVKids.active() : null;
if (KID) settings = { ...settings, speak: true, camera: false, inputMode: "handsfree", transcript: true, autoPauseMin: 0,
  language: ["zh", "en"].includes(KID.lang) ? KID.lang : "auto", uiLang: ["zh", "en"].includes(KID.lang) ? KID.lang : settings.uiLang };
const st = {
  ready: false, browserImage: true, taigi: true,
  micStream: null, vad: null, vadFailed: false, vadLoading: null,
  camStream: null, photoBlob: null, photoUrl: null,
  audioCtx: null, gain: null, playing: [], nextTime: 0, abort: null, endTimer: null, idleTimer: null,
  recorder: null, chunks: [], recStart: 0, recTimer: null, recording: false, pendingFrame: null,
  heardLang: "", connKey: "conn.starting", stateKey: null,   // remembered so a language change can re-render them
  micStarting: null, micMsgShown: "", ducked: false, cmdTimer: null, wakeErrShown: false, started: false,
};

// ---------------------------------------------------------------- session
function toLogin(reason) { location.replace(reason ? `/login?${reason}=1` : "/login"); }
function checkAuth(r) { if (r.status === 401) { toLogin("expired"); throw new Error("session ended"); } return r; }

// ---------------------------------------------------------------- state machine and rendering
const machine = C.createMachine(onState);

function onState(state, prev, event) {
  els.orb.dataset.state = state;
  st.stateKey = null;   // a state change replaces a temporary label such as "Release to send"
  renderState(state);
  if (state !== "command") clearTimeout(st.cmdTimer);
  if (prev === "command" && state === "hearing") st.fromCommand = true;
  else if (state !== "hearing") st.fromCommand = false;
  // Listening while a song plays is never right (the VAD would hear the song and the wake word would be off):
  // the turn / mute / retry is over, so restore the volume and go back to "music".
  if (state === "listening") queueMicrotask(() => { if (machine.state === "listening") finishTurn(); });
  syncMic(state);
  updateMicIndicator();
  armIdleTimer(state);
  if (state !== "hearing" && state !== "speaking") els.orb.style.setProperty("--lvl", "0");
  if (state === "speaking") meterLoop();
}

// Text of the status line, mute button and orb for a state, in the interface language.
function renderState(state) {
  const words = settings.wakeEnabled ? C.parseWakeWords(settings.wakeWords) : [];
  if (!st.stateKey && words.length && (state === "music" || state === "speaking")) {
    // Each language names its own wake word: the first CJK one for 中文, the first other one for English.
    const cjk = words.find((w) => /[\u3400-\u9fff]/.test(w)), latin = words.find((w) => !/[\u3400-\u9fff]/.test(w));
    const key = state === "music" ? "state.musicWake" : "state.speakingWake", lang = I.getLang();
    const part = (l) => I.one(key, l, { wake: (l === "zh" ? cjk || latin : latin || cjk) });
    // es/hi: own language first, English second; en/zh pair with each other.
    els.stateLabel.textContent = `${part(lang)} ${part(lang === "en" ? "zh" : "en")}`;
  } else setStateLabel(st.stateKey || C.stateLabelKey(state, settings.inputMode));
  els.orb.setAttribute("aria-label", `${I.t("aria.assistant")}: ${I.t(C.STATE_KEYS[state])}`);
}
function setStateLabel(key) { els.stateLabel.textContent = I.t(key); }

// Reply audio level (RMS from the AnalyserNode) -> --lvl, while speaking.
function meterLoop() {
  if (!st.analyser) return;
  const buf = new Float32Array(st.analyser.fftSize);
  const tick = () => {
    if (machine.state !== "speaking") return;
    st.analyser.getFloatTimeDomainData(buf);
    let sum = 0; for (const v of buf) sum += v * v;
    const lvl = Math.min(1, Math.sqrt(sum / buf.length) * 6);
    els.orb.style.setProperty("--lvl", lvl.toFixed(2));
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

// Start, pause or stop the microphone to match the state. Hands-free: the VAD runs only while listening/hearing;
// while the assistant thinks or speaks it is paused (the stream stays open, so resuming is instant); muted/paused
// stops the microphone tracks (the browser's own indicator goes off too).
async function syncMic(state) {
  const handsfree = settings.inputMode === "handsfree";
  syncWake(state);
  if (["muted", "paused", "error", "idle", "blocked"].includes(state)) {
    if (st.vad) { try { await st.vad.pause(); } catch { /* not started */ } }
    if (!st.recording) stopMicTracks();
  } else if (handsfree && C.micShouldListen(state)) {
    if (!(await acquireMic())) return;            // blocked / no device: acquireMic has moved the machine on
    if (!C.micShouldListen(machine.state)) return;
    const vad = await ensureVad();
    if (vad && C.micShouldListen(machine.state)) await vad.start();
  } else if (st.vad) {
    try { await st.vad.pause(); } catch { /* not started */ }
  }
  updateMicIndicator();
}

// ---------------------------------------------------------------- robust microphone start (UI v4)
// Permission check first (a denied permission is reported at once instead of failing silently), then getUserMedia
// with retries and backoff for transient errors (device busy or still starting: seen on the first launch of the
// desktop app on Windows). Blocked -> "blocked" state with a clear message; it recovers by itself when the
// permission changes or a device appears, or with one tap on the orb.
async function acquireMic() {
  if (micLive()) return true;
  if (st.micStarting) return st.micStarting;
  st.micStarting = (async () => {
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { micBlocked("sys.micUnavailable"); return false; }
      if (await micPermission() === "denied") { micBlocked(C.micBlockedKey(IS_DESKTOP, PLATFORM)); return false; }
      for (let attempt = 1; ; attempt++) {
        try {
          await getMicStream();
          st.micMsgShown = ""; st.retryShown = false;
          return true;
        } catch (e) {
          const act = C.micErrorAction(e.name, attempt);
          if (act === "blocked") { micBlocked(C.micBlockedKey(IS_DESKTOP, PLATFORM)); return false; }
          if (act === "nodevice") { micBlocked("sys.micNoDevice"); return false; }
          if (act === "fail") { micBlocked("sys.micUnavailable", e); return false; }
          if (attempt === 1 && !st.retryShown) { st.retryShown = true; sys(I.t("sys.micRetrying")); }
          await new Promise((r) => setTimeout(r, C.micRetryDelay(attempt)));
          if (!C.micShouldListen(machine.state) && !C.isBusy(machine.state)) return false;
        }
      }
    } finally { st.micStarting = null; }
  })();
  return st.micStarting;
}
async function micPermission() {
  try {
    const p = await navigator.permissions.query({ name: "microphone" });
    if (!st.permWatch) {
      st.permWatch = true;
      p.onchange = () => { if (p.state !== "denied" && machine.state === "blocked") machine.send("retry"); };
    }
    return p.state;
  } catch { return "unknown"; }   // Firefox / older Safari: no microphone permission query
}
function micBlocked(key, err) {
  if (st.micMsgShown !== key) { sys(I.t(key) + (err ? ` (${err.name || err.message || err})` : ""), true); st.micMsgShown = key; }
  // Only where the VAD needs the microphone: a turn, a reply or a song is not interrupted (the wake word then just
  // stays off; the next listening state tries the microphone again).
  if (C.micShouldListen(machine.state) || machine.state === "idle") machine.send("blocked");
}
if (navigator.mediaDevices && navigator.mediaDevices.addEventListener) {
  navigator.mediaDevices.addEventListener("devicechange", () => {
    if (machine.state === "blocked" && st.micMsgShown === "sys.micNoDevice") machine.send("retry");
  });
}
function micLive() { return !!st.micStream && st.micStream.getAudioTracks().some((t) => t.readyState === "live"); }

// ---------------------------------------------------------------- wake word while busy (wake.js)
const wake = VVWake.create({
  getStream: async () => { if (!(await acquireMic())) throw new Error("microphone unavailable"); return st.micStream; },
  onWake: (phrase) => onWake(phrase),
  onError: (msg) => {
    if (msg === "microphone unavailable") return;   // acquireMic has already said why
    if (!st.wakeErrShown) { st.wakeErrShown = true; sys(`${I.t("sys.wakeUnavailable")} (${msg})`, true); }
  },
  onReady: () => { st.wakeErrShown = false; },
});
function syncWake(state) {
  const home = !window.VVSections || VVSections.current() === "home";   // Sections pages: the microphone is off
  const on = home && C.wakeShouldListen(state, settings.wakeEnabled && settings.inputMode === "handsfree");
  if (on) wake.start(C.parseWakeWords(settings.wakeWords));
  else if (wake.active) wake.stop();
}
// The wake word (or a tap on the orb) while busy: duck the music or stop our own speech, then listen for the command.
function onWake() {
  const act = C.wakeAction(machine.state);
  if (!act) return;
  if (act === "duck") { st.musicTry = null; if (music.duck(DUCK_LEVEL)) st.ducked = true; }
  else {   // barge-in: stop speaking and drop the rest of the reply
    stopPlayback(); st.pendingMusic = null; st.pendingControl = null; st.turnRest = null;
    const ab = st.abort; st.abort = null;
    machine.send("wake");
    if (ab) ab.abort();
    armCommandTimer();
    return;
  }
  machine.send("wake");
  armCommandTimer();
}
function armCommandTimer() {
  clearTimeout(st.cmdTimer);
  st.cmdTimer = setTimeout(() => {
    if (machine.state !== "command") return;
    if (music.isPlaying()) { unduck(); machine.send("musicBack"); } else { unduck(); machine.send("timeout"); }
  }, COMMAND_WAIT_MS);
}
function unduck() { if (st.ducked) { st.ducked = false; music.unduck(); } }
// After a turn (or a failed one): restore the music volume; if the song still plays, go back to "music".
function finishTurn() {
  unduck();
  if (machine.state === "listening" && music.isPlaying()) musicStarted();
}

// Microphone status dot in the header (C.micDot): listening / paused (only the wake word) / blocked / off.
function updateMicIndicator() {
  const dot = C.micDot(machine.state, micLive());
  els.micDot.dataset.mic = dot;
  const key = { listening: "mic.listening", paused: "mic.pausedDot", blocked: "mic.blocked", off: "mic.off" }[dot];
  els.micDot.title = I.t(key); $("micDotText").textContent = I.t(key);
}

function stopMicTracks() {
  if (st.micStream) st.micStream.getTracks().forEach((t) => t.stop());
  st.micStream = null;
  updateMicIndicator();
}

async function getMicStream() {
  const live = st.micStream && st.micStream.getAudioTracks().some((t) => t.readyState === "live");
  if (!live) st.micStream = await navigator.mediaDevices.getUserMedia(window.VVDevices ? VVDevices.micConstraints(MIC_CONSTRAINTS) : MIC_CONSTRAINTS);   // settings-v4: chosen mic
  updateMicIndicator();
  return st.micStream;
}

// Auto-pause: no speech for N minutes while listening -> paused (microphone off), one click resumes.
function armIdleTimer(state) {
  clearTimeout(st.idleTimer);
  if (state === "listening" && settings.inputMode === "handsfree" && settings.autoPauseMin > 0) {
    st.idleTimer = setTimeout(() => machine.send("timeout"), settings.autoPauseMin * 60000);
  }
}

// ---------------------------------------------------------------- VAD (Silero, in the browser)
async function ensureVad() {
  if (st.vad) return st.vad;
  if (st.vadFailed) return null;
  if (st.vadLoading) return st.vadLoading;
  st.vadLoading = (async () => {
    try {
      if (!window.vad || !window.ort) throw new Error("VAD library not loaded");
      window.ort.env.wasm.numThreads = 1;          // no SharedArrayBuffer / cross-origin isolation needed
      st.vad = await window.vad.MicVAD.new({
        model: "v5", baseAssetPath: "/static/vendor/", onnxWASMBasePath: "/static/vendor/", startOnLoad: false,
        positiveSpeechThreshold: 0.5, negativeSpeechThreshold: 0.35, redemptionMs: settings.silenceMs,
        preSpeechPadMs: 300, minSpeechMs: 250,
        getStream: getMicStream,
        pauseStream: async () => { /* keep the stream; muting stops it explicitly */ },
        resumeStream: async () => getMicStream(),
        onSpeechStart: () => { if (machine.state === "listening" || machine.state === "command") machine.send("speechStart"); },
        onVADMisfire: () => machine.send("misfire"),   // after a wake word: -> listening -> finishTurn (onState)
        onSpeechEnd: (audio) => onUtterance(audio),
        onFrameProcessed: (p) => { if (machine.state === "hearing") els.orb.style.setProperty("--lvl", p.isSpeech.toFixed(2)); },
      });
      return st.vad;
    } catch (e) {
      if (e && e.name === "NotAllowedError") { micBlocked(C.micBlockedKey(IS_DESKTOP, PLATFORM)); return null; }
      st.vadFailed = true;
      sys(`${I.t("sys.vadUnavailable")} (${e.message || e})`, true);
      machine.send("fail");
      return null;
    } finally { st.vadLoading = null; }
  })();
  return st.vadLoading;
}

async function rebuildVad() {   // the silence length is fixed when the VAD is created
  if (!st.vad) return;
  try { await st.vad.destroy(); } catch { /* ignore */ }
  st.vad = null;
  syncMic(machine.state);
}

async function onUtterance(samples) {
  if (machine.state !== "hearing") return;
  machine.send("speechEnd");
  const image = await currentImage();
  const wav = C.encodeWav(samples, 16000);
  send({ audio: new Blob([wav], { type: "audio/wav" }), audioName: "speech.wav", image });
}

function setHeard(lang) {
  st.heardLang = lang || "";
  const t = C.heardTag(lang, I.getLang());
  els.heard.textContent = t; els.heard.hidden = !t;
}

// ---------------------------------------------------------------- health
async function pollHealth() {
  try {
    const r = checkAuth(await fetch("/api/health", { cache: "no-store" }));
    const h = await r.json();
    if (h.user) els.who.textContent = h.user;
    st.browserImage = h.browser_image; st.taigi = h.taigi;
    els.langTaigi.hidden = !h.taigi;
    if (h.ready) { st.ready = true; setConn("conn.ready", "ready"); updateButtons(); autoStart(); return; }
    setConn(h.error ? "conn.error" : "conn.starting", h.error ? "error" : "loading");
  } catch { setConn("conn.offline", "error"); }
  setTimeout(pollHealth, 3000);
}
function setConn(key, s) { st.connKey = key; els.status.textContent = I.t(key); els.status.dataset.state = s; }
function updateButtons() { els.sendBtn.disabled = !st.ready; }

// ---------------------------------------------------------------- conversation view
function addMsg(kind, text = "", opts = {}) {
  const li = document.createElement("li");
  li.className = `msg ${kind}` + (opts.err ? " err" : "");
  if (opts.thumb) {
    const img = document.createElement("img");
    img.className = "thumb"; img.alt = I.t("chat.thumbAlt"); img.src = opts.thumb;
    li.appendChild(img);
  }
  const span = document.createElement("span");
  span.className = "body"; span.textContent = text;
  li.appendChild(span);
  els.log.appendChild(li);
  scrollLog();
  return li;
}
const sys = (t, err = false) => { caption(t, "sys"); return addMsg("sys", t, { err }); };
// The drawing pad covers the conversation: it shows the last line said in its own caption.
function caption(text, who) { if (window.VVPad && VVPad.isOpen()) VVPad.caption(text, who); }
function setBody(li, text) { li.querySelector(".body").textContent = text; scrollLog(); }
// The conversation follows the newest message, except while a spoken command works on a document card: the card stays
// in sight. Known only after the server's answer, so a turn that starts with the card in sight waits (see send()).
let holdLog = false;
function scrollLog() { if (!holdLog) els.log.scrollTop = els.log.scrollHeight; }

// ---------------------------------------------------------------- audio playback
function audioCtx() {
  if (!st.audioCtx) {
    st.audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    st.gain = st.audioCtx.createGain();
    st.analyser = st.audioCtx.createAnalyser(); st.analyser.fftSize = 512;   // drives the orb while speaking
    st.gain.connect(st.analyser); st.analyser.connect(window.VVDevices ? VVDevices.attachContext(st.audioCtx) : st.audioCtx.destination);   // settings-v4: speaker + volume
  }
  if (st.audioCtx.state === "suspended") st.audioCtx.resume();
  return st.audioCtx;
}
function stopPlayback() {
  for (const s of st.playing) { try { s.stop(); } catch { /* already stopped */ } }
  st.playing = []; st.nextTime = 0; clearTimeout(st.endTimer);
}
async function enqueueAudio(b64, signal) {
  const ctx = audioCtx();
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const buf = await ctx.decodeAudioData(bytes.buffer);
  if (!signal || !signal.aborted) playBuffer(buf);   // aborted during the decode (barge-in, Esc): don't play it
  return buf;
}
function playBuffer(buf) {
  const ctx = audioCtx();
  const src = ctx.createBufferSource();
  src.buffer = buf; src.connect(st.gain);
  const at = Math.max(ctx.currentTime + 0.02, st.nextTime);
  src.start(at); st.nextTime = at + buf.duration;
  st.playing.push(src);
  src.onended = () => { st.playing = st.playing.filter((x) => x !== src); };
}
// Called when the reply stream ends: go back to listening after the last queued audio (+300 ms of quiet, so the
// tail of the reply is not picked up by the microphone).
function afterPlayback() {
  const ctx = st.audioCtx;
  const left = ctx && st.playing.length ? Math.max(0, st.nextTime - ctx.currentTime) : 0;
  clearTimeout(st.endTimer);
  st.endTimer = setTimeout(() => {
    if (st.turnRest && st.turnRest !== "listening") restTo(st.turnRest);   // typed turn: the mic stays as it was
    else if (machine.state === "speaking") machine.send("playEnd");
    else if (machine.state === "thinking") machine.send("replyDone");
    st.turnRest = null;
    const pm = st.pendingMusic; st.pendingMusic = null;
    if (pm && pm.card.isConnected) { st.musicTry = pm; music.play(pm.result, pm.card); }   // after "Playing …" is said
    const pc = st.pendingControl; st.pendingControl = null;
    if (pc) musicControl(pc);
    const kid = st.kidsEnter; st.kidsEnter = null;
    if (kid && window.VVKids) VVKids.enter(kid);
    if (st.kidsSetup) { st.kidsSetup = false; openSettings("kids"); }
    finishTurn();
  }, left * 1000 + 300);
}

// ---------------------------------------------------------------- images
async function downscaleToJpeg(source, w, h) {
  const scale = Math.min(1, MAX_SIDE / Math.max(w, h));
  const c = document.createElement("canvas");
  c.width = Math.round(w * scale); c.height = Math.round(h * scale);
  c.getContext("2d").drawImage(source, 0, 0, c.width, c.height);
  return new Promise((res) => c.toBlob(res, "image/jpeg", 0.85));   // re-encoding strips EXIF (e.g. GPS)
}
async function currentImage() {
  if (!st.browserImage || KID) return null;
  if (st.photoBlob) return st.photoBlob;
  const v = els.video;
  if (st.camStream && v.videoWidth) return downscaleToJpeg(v, v.videoWidth, v.videoHeight);
  return null;
}
function showViewer() {
  const cam = !!st.camStream, photo = !!st.photoBlob;
  els.viewer.hidden = !cam && !photo;
  els.photo.hidden = !photo; els.video.hidden = photo || !cam;
  els.liveBadge.hidden = !cam || photo;
  els.camToggle.setAttribute("aria-pressed", String(cam));
  setIconBtn(els.camToggle, cam ? ICON.cam : ICON.camOff, I.t(cam ? "btn.cameraOff" : "btn.cameraOn"));
  els.viewerClose.setAttribute("aria-label", I.t(photo ? "btn.removePhoto" : "btn.cameraOff"));
}
function videoConstraints() {
  const id = settings.cameraId;
  const size = { width: { ideal: 1280 }, height: { ideal: 720 } };
  if (id === "user" || id === "environment") return { facingMode: id, ...size };
  if (id) return { deviceId: { exact: id }, ...size };
  return { facingMode: window.matchMedia("(pointer: coarse)").matches ? "environment" : "user", ...size };
}
async function startCamera() {
  stopCamera(false);
  try {
    const c = videoConstraints();
    st.camStream = await navigator.mediaDevices.getUserMedia({ video: c, audio: false });
    els.video.srcObject = st.camStream;
    const facing = st.camStream.getVideoTracks()[0]?.getSettings().facingMode || c.facingMode;
    els.video.style.transform = facing === "user" ? "scaleX(-1)" : "";   // mirror the selfie preview only
    fillCameraList();
  } catch (e) {
    sys(`${I.t("sys.cameraUnavailable")}: ${e.message || e.name}`, true);
    st.camStream = null; settings.camera = false; persist();
  }
  showViewer();
}
function stopCamera(update = true) {
  if (st.camStream) st.camStream.getTracks().forEach((t) => t.stop());
  st.camStream = null; els.video.srcObject = null;
  if (update) showViewer();
}
async function fillCameraList() {
  try {
    const devs = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "videoinput" && d.deviceId);
    for (const o of [...els.cameraSelect.options]) if (o.dataset.dev) o.remove();
    devs.forEach((d, i) => {
      const o = new Option(d.label || I.one("cam.numbered", undefined, { n: i + 1 }), d.deviceId); o.dataset.dev = "1";
      if (!d.label) o.dataset.n = String(i + 1);   // unnamed camera: label re-rendered on a language change
      els.cameraSelect.add(o);
    });
    els.cameraSelect.value = settings.cameraId;
    if (els.cameraSelect.value !== settings.cameraId) els.cameraSelect.value = "";
  } catch { /* not allowed yet */ }
}
els.camToggle.addEventListener("click", () => { settings.camera = !st.camStream; persist(); applyCamera(); });
function applyCamera() { if (settings.camera) startCamera(); else stopCamera(); }
$("photoBtn").addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); els.upload.click(); }
});
els.upload.addEventListener("change", async () => {
  const f = els.upload.files[0]; els.upload.value = "";
  if (!f) return;
  try {
    const bmp = await createImageBitmap(f, { imageOrientation: "from-image" });
    const blob = await downscaleToJpeg(bmp, bmp.width, bmp.height);
    bmp.close();
    setPhoto(blob);
  } catch { sys(I.t("sys.badImage"), true); }
});
function setPhoto(blob) {
  if (st.photoUrl) URL.revokeObjectURL(st.photoUrl);
  st.photoBlob = blob; st.photoUrl = blob ? URL.createObjectURL(blob) : null;
  els.photo.src = st.photoUrl || "";
  showViewer();
}
els.viewerClose.addEventListener("click", () => {
  if (st.photoBlob) { setPhoto(null); return; }
  settings.camera = false; persist(); applyCamera();
});

// ---------------------------------------------------------------- orb, mute, keyboard
async function startListening() {
  audioCtx();                       // unlock audio playback on this user gesture (iOS/Safari autoplay rules)
  if (!st.ready) return;
  const s = machine.state;
  if (s === "error") st.vadFailed = false;
  if (["idle", "muted", "paused", "error", "blocked"].includes(s)) { st.micMsgShown = ""; machine.send("start"); }
}
function toggleMute() {   // keyboard M (there is no mic button in UI v4)
  audioCtx();
  const s = machine.state;
  if (["muted", "paused", "idle", "blocked", "error"].includes(s)) startListening();
  else { stopPlayback(); if (st.abort) st.abort.abort(); unduck(); machine.send("mute"); }
}
els.orb.addEventListener("click", () => {
  const s = machine.state;
  audioCtx();
  if (s === "speaking" || s === "music") {           // a tap works like the wake word
    if (settings.inputMode === "hold" && s === "music") return;
    onWake("tap"); return;
  }
  if (settings.inputMode === "hold") return;   // hold mode: the orb records via pointerdown/up below
  if (["idle", "muted", "paused", "error", "blocked"].includes(s)) startListening();
});
const inFormControl = () => ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName) || els.dlg.open;
document.addEventListener("keydown", (e) => {
  if (inFormControl() || (window.VVSections && VVSections.current() !== "home")) return;
  if (e.key === "m" || e.key === "M") { e.preventDefault(); toggleMute(); }
  else if (e.key === "Escape" && machine.state === "speaking") { stopPlayback(); machine.send("stop"); }
  else if (e.code === "Space" && settings.inputMode === "hold" && !e.repeat) { e.preventDefault(); holding = true; pressStart(); }
});
document.addEventListener("keyup", (e) => {
  if (e.code === "Space" && settings.inputMode === "hold" && (st.recording || !inFormControl())) { e.preventDefault(); holding = false; pressEnd(); }
});

// ---------------------------------------------------------------- hold-to-talk (MediaRecorder)
function pickMime() {
  for (const m of ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"]) {
    if (window.MediaRecorder && MediaRecorder.isTypeSupported(m)) return m;
  }
  return "";
}
let holding = false, pressId = 0;
async function pressStart() {
  if (!st.ready || st.recording) return;
  const my = ++pressId;
  audioCtx(); stopPlayback();
  if (st.abort) st.abort.abort();
  if (music.isPlaying()) music.pause();
  const hadMic = !!st.micStream;
  if (!(await acquireMic())) return;
  if (!hadMic && (my !== pressId || !holding)) { sys(I.t("sys.micReady")); return; }
  st.pendingFrame = currentImage();
  st.chunks = [];
  const mime = pickMime();
  st.recorder = new MediaRecorder(st.micStream, mime ? { mimeType: mime } : undefined);
  st.recorder.ondataavailable = (e) => { if (e.data.size) st.chunks.push(e.data); };
  st.recorder.onstop = onRecordStop;
  st.recorder.start();
  st.recording = true; st.recStart = performance.now();
  if (machine.state === "speaking") machine.send("stop");
  if (["muted", "paused", "error", "blocked"].includes(machine.state)) machine.send("unmute");
  if (machine.state === "music" || machine.state === "command") { unduck(); music.pause(); }
  machine.send("holdStart");
  st.stateKey = "state.release"; setStateLabel(st.stateKey);
  st.recTimer = setInterval(() => { if (performance.now() - st.recStart > MAX_RECORD_MS) pressEnd(); }, 200);
}
function pressEnd() {
  if (!st.recording) return;
  st.recording = false; clearInterval(st.recTimer);

  st.recDuration = performance.now() - st.recStart;
  st.recorder.stop();
}
async function onRecordStop() {
  const type = st.recorder.mimeType || "audio/webm";
  const blob = new Blob(st.chunks, { type }); st.chunks = [];
  if (st.recDuration < MIN_RECORD_MS || blob.size < 200) {   // size only catches empty recordings (quiet Opus is tiny)
    machine.send("holdCancel"); sys(I.t("sys.tooShort")); return;
  }
  machine.send("speechEnd");
  const image = await st.pendingFrame;
  const ext = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
  send({ audio: blob, audioName: `speech.${ext}`, image });
}
els.holdBtn.addEventListener("pointerdown", (e) => {
  if (e.button !== 0 || settings.inputMode !== "hold" || machine.state === "speaking") return;
  e.preventDefault(); holding = true;
  try { els.holdBtn.setPointerCapture(e.pointerId); } catch { /* not supported */ }
  pressStart();
});
for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) els.holdBtn.addEventListener(ev, () => { holding = false; pressEnd(); });
els.holdBtn.addEventListener("contextmenu", (e) => { if (settings.inputMode === "hold") e.preventDefault(); });

// ---------------------------------------------------------------- typed text
els.textForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = els.textInput.value.trim();
  if (!text || !st.ready) return;
  audioCtx(); stopPlayback();
  if (music.isPlaying()) music.pause();
  els.textInput.value = "";
  const rest = C.restOf(machine.state);   // typing does not switch the microphone on
  machine.send("send");
  send({ text, image: await currentImage(), rest });
});

// ---------------------------------------------------------------- one turn
async function send({ audio, audioName, text, image, rest = null }) {
  if (st.abort) st.abort.abort();
  st.pendingMusic = null; st.pendingControl = null; st.turnRest = rest;
  const ctrl = new AbortController(); st.abort = ctrl;
  const fd = new FormData();
  if (audio) fd.append("audio", audio, audioName);
  if (text) fd.append("text", text);
  if (image) fd.append("image", image, "frame.jpg");
  fd.append("speak", settings.speak ? "1" : "0");
  fd.append("music", music.isActive() ? "1" : "0");   // lets "next song" / 「下一首」 control the active song
  if (audio) fd.append("lang", C.speechLangParam(settings.language));
  if (window.vvPrint && window.VVDocs) { const p = await VVDocs.printerName(); if (p) fd.append("printer", p); }   // docs-ui
  const openDoc = office.context();   // the document that "make it bold" means
  if (openDoc) fd.append("office", JSON.stringify(openDoc));
  const onPad = window.VVPad ? VVPad.context() : null;   // what is on the drawing pad: "another one", "red", "undo"
  if (onPad) fd.append("pad", JSON.stringify(onPad));
  if (text) caption(text, "user");
  holdLog = !!openDoc && office.inView(els.log);
  let docTurn = false;
  if (text && settings.language !== "auto") setHeard("");
  const thumb = image ? URL.createObjectURL(image) : null;
  const userLi = addMsg("user", text || "…", { thumb });
  if (thumb) photoCap.push({ url: thumb, li: userLi });   // ui-mobile: old previews are released
  let botLi = null, replyText = "", ok = false;
  const buffers = [];
  try {
    const r = checkAuth(await fetch("/api/turn", { method: "POST", body: fd, signal: ctrl.signal }));
    if (!r.ok) {
      let msg = I.t("sys.errorStatus", undefined, { status: r.status });
      try { msg = (await r.json()).error || msg; } catch { /* not JSON */ }
      if (!text) userLi.remove();
      holdLog = false; sys(msg, true); return;
    }
    const reader = r.body.getReader(); const dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let nl;
      while ((nl = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, nl); buf = buf.slice(nl + 1);
        if (!line.trim()) continue;
        const ev = JSON.parse(line);
        if (ev.type === "transcript") {
          setBody(userLi, ev.text || I.t("chat.nothingHeard")); caption(ev.text, "user");
          setHeard(ev.language);
        } else if (ev.type === "music") {
          if (!botLi) { botLi = addMsg("bot", ""); botLi.classList.add("pending"); }
          const card = music.card(ev);
          botLi.querySelector(".body").after(card);
          const first = ev.status === "ok" ? VVMusic.cleanResults(ev)[0] : null;
          if (first) st.pendingMusic = { result: first, card, list: VVMusic.cleanResults(ev), i: 0, mode: ev.mode };
          holdLog = false; scrollLog();
        } else if (ev.type === "office") {
          if (!botLi) { botLi = addMsg("bot", ""); botLi.classList.add("pending"); }
          office.open(ev, botLi.querySelector(".body"));
          holdLog = false; scrollLog();
        } else if (ev.type === "office_actions") {
          docTurn = holdLog = true; office.reveal(ev.file_id, els.log);
          office.run(ev);   // not awaited: the server goes on after the page has reported the result
        } else if (ev.type === "command") {
          if (ev.action && ev.action.type === "docs") { if (window.VVDocs) VVDocs.apply(ev.action); }   // docs-ui
          else if (cmdPage && ev.action) cmdPage.apply(ev.action);   // timers/stopwatch; the spoken line follows as usual
        } else if (ev.type === "draw") {
          if (window.VVPad) VVPad.apply(ev);   // not awaited: the spoken line plays while the picture is drawn
        } else if (ev.type === "kids") {
          if (ev.op === "pin") VVKids.askPin();
          else if (ev.op === "enter") st.kidsEnter = ev.profile;   // after the spoken line (afterPlayback)
          else if (ev.op === "setup") st.kidsSetup = true;
        } else if (ev.type === "music_control") {
          st.pendingControl = ev.action;   // carried out after the spoken "Next song." has finished
        } else if (ev.type === "delta") {
          if (!botLi) { botLi = addMsg("bot", ""); botLi.classList.add("pending"); }
          replyText += ev.text; holdLog = docTurn; setBody(botLi, replyText); caption(replyText, "bot");
        } else if (ev.type === "audio") {
          if (ctrl.signal.aborted) continue;
          buffers.push(await enqueueAudio(ev.wav, ctrl.signal));
          if (ctrl.signal.aborted) continue;
          if (machine.state === "thinking") machine.send("firstAudio");
        } else if (ev.type === "done") {
          if (!botLi) botLi = addMsg("bot", "");
          holdLog = docTurn; setBody(botLi, ev.text); addMeta(botLi, ev.timings, buffers); ok = true;
        } else if (ev.type === "error") {
          holdLog = docTurn; sys(ev.message, true);
        }
      }
    }
  } catch (e) {
    if (e.name !== "AbortError" && e.message !== "session ended") { holdLog = false; sys(I.t("sys.connection"), true); }
  } finally {
    if (botLi) botLi.classList.remove("pending");
    if (st.abort === ctrl) {
      holdLog = docTurn;   // later notices don't push the card away either; the next turn decides again
      st.abort = null;
      if (ok) afterPlayback();
      else if (st.turnRest && st.turnRest !== "listening" && ["thinking", "speaking"].includes(machine.state)) {
        restTo(st.turnRest); st.turnRest = null;
      } else if (machine.state === "thinking" || machine.state === "speaking") machine.send(machine.state === "thinking" ? "turnError" : "stop");
      if (!ok) finishTurn();
    }
  }
}
// ---------------------------------------------------------------- ui-mobile: bounded chat media
// Long phone sessions: decoded reply audio (replay buttons) and photo previews (object URLs) are capped; the
// oldest are released (audio dropped and its button removed, the preview revoked and its image removed).
const MOB = window.VVMobile;
function releaseReplay(x) { x.buffers.length = 0; x.btn.remove(); }
function releasePhoto(x) {
  URL.revokeObjectURL(x.url);
  const img = x.li.querySelector("img.thumb");
  if (img) img.remove();
}
const replayCap = MOB ? MOB.makeCap(MOB.REPLAY_KEEP, releaseReplay) : { push() {}, clear() {} };
const photoCap = MOB ? MOB.makeCap(MOB.PHOTO_KEEP, releasePhoto) : { push() {}, clear() {} };
function releaseChatMedia() { replayCap.clear(); photoCap.clear(); }

// ---------------------------------------------------------------- ui-mobile: on-screen keyboard (iOS)
// iOS Safari does not shrink the layout viewport for the keyboard: visualViewport tells how much is covered.
// --kb and body.kb-open keep the text field above the keyboard (style.css).
(function watchKeyboard() {
  const vv = window.visualViewport;
  if (!vv || !MOB) return;
  let raf = 0;
  const update = () => {
    raf = 0;
    const kb = MOB.keyboardInset(window.innerHeight, vv.height, vv.offsetTop);
    document.documentElement.style.setProperty("--kb", `${kb}px`);
    const open = kb > 0;
    if (document.body.classList.contains("kb-open") !== open) {
      document.body.classList.toggle("kb-open", open);
      const a = document.activeElement;
      if (open && a && a.matches && a.matches("input, textarea")) a.scrollIntoView({ block: "nearest" });
    }
  };
  const schedule = () => { if (!raf) raf = requestAnimationFrame(update); };
  vv.addEventListener("resize", schedule);
  vv.addEventListener("scroll", schedule);
})();

function addMeta(li, t, buffers) {
  const meta = document.createElement("span");
  meta.className = "meta";
  if (t.first_audio_s) meta.textContent = I.one("meta.voiceIn", undefined, { s: t.first_audio_s.toFixed(1) });
  else if (t.first_token_s) meta.textContent = I.one("meta.replyIn", undefined, { s: t.first_token_s.toFixed(1) });
  li.appendChild(meta);
  if (buffers.length) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "replay"; b.textContent = `▶ ${I.t("btn.replay")}`;
    b.addEventListener("click", () => { stopPlayback(); buffers.forEach(playBuffer); });
    li.appendChild(b);
    replayCap.push({ btn: b, buffers });   // ui-mobile: only the last few turns keep their audio
  }
}

els.reset.addEventListener("click", async () => {
  stopPlayback(); if (st.abort) st.abort.abort();
  st.pendingMusic = null; music.stop();
  try { checkAuth(await fetch("/api/reset", { method: "POST" })); } catch { return; }
  releaseChatMedia();
  els.log.replaceChildren(); office.cleanup(); holdLog = false; setHeard(""); sys(I.t("sys.newChat"));
});
els.logout.addEventListener("click", async () => {
  stopPlayback(); if (st.abort) st.abort.abort();
  st.pendingMusic = null; music.stop();
  stopCamera(); if (st.vad) { try { await st.vad.destroy(); } catch { /* ignore */ } }
  stopMicTracks();
  try { await fetch("/api/logout", { method: "POST" }); } catch { /* server unreachable: still leave */ }
  toLogin("logout");
});

// ---------------------------------------------------------------- settings
function persist() { settings = C.saveSettings(window.localStorage, settings); }
function fillForm() {
  const f = els.form.elements;
  f.uiLang.value = settings.uiLang;
  f.language.value = settings.language; f.inputMode.value = settings.inputMode;
  f.silenceMs.value = settings.silenceMs; f.autoPauseMin.value = String(settings.autoPauseMin);
  f.wakeEnabled.checked = settings.wakeEnabled; f.wakeWords.value = settings.wakeWords;
  f.speak.checked = settings.speak; f.transcript.checked = settings.transcript; f.autoNext.checked = settings.autoNext; f.camera.checked = settings.camera;
  els.cameraSelect.value = settings.cameraId;
  els.silenceOut.textContent = `${(settings.silenceMs / 1000).toFixed(1)} s`;
}
function readForm() {
  const f = els.form.elements;
  return C.validate({
    uiLang: f.uiLang.value, language: f.language.value, inputMode: f.inputMode.value, silenceMs: Number(f.silenceMs.value),
    autoPauseMin: Number(f.autoPauseMin.value), speak: f.speak.checked, transcript: f.transcript.checked, autoNext: f.autoNext.checked,
    camera: f.camera.checked, cameraId: els.cameraSelect.value,
    wakeEnabled: f.wakeEnabled.checked, wakeWords: f.wakeWords.value,
  });
}
function applySettings(prev) {
  document.body.classList.toggle("no-transcript", !settings.transcript);
  const hold = settings.inputMode === "hold";
  els.orb.dataset.hold = String(hold);
  if (!prev || prev.uiLang !== settings.uiLang) I.setLang(settings.uiLang);   // re-renders via onLangChange
  renderState(machine.state);
  if (!prev) return;
  if (prev.inputMode !== settings.inputMode) {
    if (st.vad) { try { st.vad.pause(); } catch { /* ignore */ } }
    syncMic(machine.state);
  }
  if (prev.silenceMs !== settings.silenceMs) rebuildVad();
  if (prev.wakeEnabled !== settings.wakeEnabled || prev.wakeWords !== settings.wakeWords) {
    st.wakeErrShown = false; wake.stop(); syncWake(machine.state);
  }
  if (prev.camera !== settings.camera || (settings.camera && prev.cameraId !== settings.cameraId)) applyCamera();
  armIdleTimer(machine.state);
}
els.form.addEventListener("input", (e) => {
  if (e.target && e.target.name === "wakeWords") return;   // applied on "change" (not on every keystroke)
  const prev = settings;
  settings = readForm(); persist(); fillForm(); applySettings(prev);
});
els.form.addEventListener("change", (e) => {
  if (!e.target || e.target.name !== "wakeWords") return;
  const prev = settings;
  settings = readForm(); persist(); fillForm(); applySettings(prev);
});
els.resetSettings.addEventListener("click", () => {
  const prev = settings;
  settings = C.resetSettings(window.localStorage); fillForm(); applySettings(prev);
});
els.settingsBtn.addEventListener("click", () => { fillForm(); els.dlg.showModal(); if (st.camStream) fillCameraList(); });
function openSettings(tab) {
  if (KID || els.dlg.open) return;
  els.settingsBtn.click();
  const b = $(`vvTab-${tab}`); if (b) b.click();
}

// Interface language changed (settings dialog): re-render every label that JavaScript writes. Static text with
// data-i18n attributes is already updated by I.setLang. Messages already in the conversation stay as they are.
function onLangChange() {
  if (st.stateKey) setStateLabel(st.stateKey);
  renderState(machine.state);
  updateMicIndicator();
  showViewer();
  setHeard(st.heardLang);
  setConn(st.connKey, els.status.dataset.state);
  for (const o of els.cameraSelect.options) if (o.dataset.n) o.text = I.one("cam.numbered", undefined, { n: o.dataset.n });
}
I.onChange(onLangChange);
I.onChange(() => { music.refreshTexts(); office.refreshTexts(); VVSections.refresh(); if (window.VVPad) VVPad.refreshTexts(); });

// Assistant commands (commands.js): timer/stopwatch badge and alert in the page; nothing fires without an open page.
const cmdPage = self.VVCommands ? VVCommands.mount(document.body, () => I.getLang()) : null;

// Office card (office.js): the embedded document editor.
const office = VVOffice.create({ t: (k) => I.t(k) });

// ---------------------------------------------------------------- music (YouTube card and embedded player, music.js)
// While a song plays the machine is in "music": voice detection is paused so the music cannot trigger it. Pausing
// or stopping the song (or the mic button, which pauses it) brings listening back; resuming re-enters "music".
const music = VVMusic.create({
  t: (k) => I.t(k),
  nowPlayingEl: $("nowPlaying"),
  autoNext: () => settings.autoNext,
  onPlayStart: () => { if (machine.state === "speaking") stopPlayback(); musicStarted(); },
  // A "playing" report during a turn (often a late message from a player that was just paused) must not take
  // over: finishTurn() goes back to "music" after the turn if the song really plays.
  onResume: () => { if (!["hearing", "thinking", "speaking", "command"].includes(machine.state)) musicStarted(); },
  onPause: () => musicStopped(),
  onPlayEnd: (reason, code) => {
    if (reason === "replaced") return;
    musicStopped();
    // Many label videos refuse to play embedded (player error 101/150, or 153) even when the API lists them as
    // embeddable: while auto-playing, try the card's next result instead of stopping at an error.
    const tr = st.musicTry;
    // (Song lists skip refused videos inside music.js; this covers single-song cards.)
    if (reason === "error" && [101, 150, 153].includes(code) && tr && tr.mode !== "list" && tr.card.isConnected &&
        tr.i + 1 < tr.list.length) {
      tr.i += 1;
      setTimeout(() => music.play(tr.list[tr.i], tr.card), 0);
    } else st.musicTry = null;
  },
  onReveal: (card) => { VVSections.go("home"); card.scrollIntoView({ block: "nearest", behavior: "smooth" }); },
  searchMore: async (query) => {
    const r = checkAuth(await fetch("/api/music/search", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, lang: /[\u3400-\u9fff]/.test(query) ? "zh" : "en" }) }));
    return r.json();
  },
});
function musicStarted() {
  if (machine.state === "music") return;
  if (["hearing", "thinking", "command"].includes(machine.state)) return;   // the user is talking: don't take over
  st.beforeMusic = C.restOf(machine.state);
  if (machine.state === "speaking") stopPlayback();
  machine.send("musicStart");
}
function musicStopped() {
  if (machine.state !== "music") return;
  restTo(st.beforeMusic || "listening");
}
// Return to an earlier microphone state (C.restOf): "idle" (never switched on), "muted", or "listening".
function restTo(target) {
  const s = machine.state;
  if (target === "idle") machine.send("restIdle");
  else if (target === "muted") machine.send("mute");
  else machine.send({ music: "musicEnd", thinking: "replyDone", speaking: "playEnd" }[s] || "unmute");
}

// Spoken/typed commands for the active song ("next song", 「下一首」, "stop the music", …), from the server.
function musicControl(action) {
  if (action === "next") music.next();
  else if (action === "previous") music.previous();
  else if (action === "stop") music.stop();
  else if (action === "pause") music.pause();
  else if (action === "resume") music.resume();
}
// ---------------------------------------------------------------- documents (docs.js): 📎 and drag-and-drop on the chat
if (window.VVDocs) {
  VVDocs.init({ go: (r) => VVSections.go(r) });
  const docUpload = $("docUpload");
  $("docBtn").addEventListener("click", () => docUpload.click());
  docUpload.addEventListener("change", () => { const f = [...docUpload.files]; docUpload.value = ""; VVDocs.uploadFiles(f); });
  const chat = $("chatPanel");
  const hasFiles = (e) => !!(e.dataTransfer && [...(e.dataTransfer.types || [])].includes("Files"));
  chat.addEventListener("dragover", (e) => { if (hasFiles(e)) { e.preventDefault(); chat.classList.add("vvd-dragover"); } });
  chat.addEventListener("dragleave", (e) => { if (!chat.contains(e.relatedTarget)) chat.classList.remove("vvd-dragover"); });
  chat.addEventListener("drop", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault(); chat.classList.remove("vvd-dragover");
    VVDocs.uploadFiles([...e.dataTransfer.files]);
  });
}
// ---------------------------------------------------------------- sections (launcher and section pages, sections.js)
// Leaving Home switches the microphone off (the assistant lives on Home); coming back restores listening.
VVSections.init({
  homeEl: $("home"), rootEl: $("sectionsRoot"), sectionsBtn: $("sectionsBtn"), t: I, getLang: () => settings.uiLang,
  onLeaveHome: () => {
    unduck();
    st.listenOnHome = ["listening", "hearing", "command"].includes(machine.state);
    if (st.listenOnHome) machine.send("mute");
    syncWake(machine.state);   // no wake word on Sections pages either
  },
  onEnterHome: () => {
    if (st.listenOnHome && machine.state === "muted") machine.send("unmute");
    st.listenOnHome = false;
    syncWake(machine.state);
  },
});

// ---------------------------------------------------------------- drawing pad (pad.js) and Kids mode (kids.js)
// The pad lies over Home and takes the orb and the status line with it, so listening and speaking go on as usual.
if (window.VVPad) {
  VVPad.init({ t: (k, l, v) => I.t(k, l, v), one: (k, l, v) => I.one(k, l, v), getLang: () => I.getLang(), kids: !!KID,
    canSave: () => !KID || !!KID.save, voiceEls: [els.orb, document.querySelector(".status-line")],
    onOpen: () => {}, onClose: () => {}, onSession401: () => toLogin("expired") });
}
if (KID) { VVKids.init({ onLeave: () => location.replace("/") }); if (window.VVPad) VVPad.open({ picker: true }); }

// ---------------------------------------------------------------- start
// ---------------------------------------------------------------- start by itself (UI v4)
// Listening starts as soon as the server is ready, without a click. Only if the browser refuses to start audio
// without a user gesture (autoplay policy) is the one "Tap to start" screen shown, at most once per tab session;
// after that a tap anywhere unlocks it. The desktop app allows audio without a gesture for its server.
async function audioAllowed() {
  try {
    if (navigator.getAutoplayPolicy) {
      const p = navigator.getAutoplayPolicy("audiocontext");
      if (p === "allowed") return true;
      if (p === "disallowed") return false;
    }
  } catch { /* not supported */ }
  const ctx = audioCtx();
  if (ctx.state === "running") return true;
  await Promise.race([ctx.resume().catch(() => {}), new Promise((r) => setTimeout(r, 400))]);
  return ctx.state === "running";
}
async function autoStart() {
  if (st.started) return;
  st.started = true;
  if (await audioAllowed()) { startListening(); return; }
  const unlock = () => {
    els.gate.hidden = true;
    try { sessionStorage.setItem("vv.gate", "1"); } catch { /* blocked */ }
    document.removeEventListener("pointerdown", unlock, true); document.removeEventListener("keydown", unlock, true);
    startListening();
  };
  let shown = false;
  try { shown = sessionStorage.getItem("vv.gate") === "1"; } catch { /* blocked */ }
  if (!shown) { els.gate.hidden = false; els.gateBtn.focus(); }
  else { st.stateKey = "gate.tap"; setStateLabel("gate.tap"); }
  document.addEventListener("pointerdown", unlock, true); document.addEventListener("keydown", unlock, true);
}
els.gateBtn.addEventListener("click", () => { /* the capture listener above does the work */ });

if (!window.isSecureContext) sys(I.t("sys.needHttps"), true);
fillForm();
applySettings(null);
onState("idle");
showViewer();
updateButtons();
pollHealth();
if (settings.camera) startCamera();
