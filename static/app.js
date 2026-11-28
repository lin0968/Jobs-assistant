// Vision Voice page logic. No external libraries. Nothing is stored in the browser either:
// the current photo / camera frame live only in memory and are dropped on reload.
"use strict";

const $ = (id) => document.getElementById(id);
const els = {
  status: $("status"), reset: $("reset"), logout: $("logout"), who: $("who"), video: $("video"), photo: $("photo"), viewerEmpty: $("viewerEmpty"),
  liveBadge: $("liveBadge"), photoBadge: $("photoBadge"), camToggle: $("camToggle"), camFlip: $("camFlip"),
  upload: $("upload"), clearPhoto: $("clearPhoto"), imagePanel: $("imagePanel"), log: $("log"),
  textForm: $("textForm"), textInput: $("textInput"), sendBtn: $("sendBtn"), speakToggle: $("speakToggle"),
  talk: $("talk"), talkLabel: $("talkLabel"), recTime: $("recTime"),
};

const MAX_SIDE = 1024;          // frames/photos are downscaled before sending (server uses <= 768)
const MIN_RECORD_MS = 400;
const MAX_RECORD_MS = 60000;

const state = {
  ready: false, busy: false, browserImage: true,
  camStream: null,
  // phones/tablets start with the back camera (point it at things); desktops with the webcam
  facing: window.matchMedia("(pointer: coarse)").matches ? "environment" : "user", photoBlob: null, photoUrl: null,
  micStream: null, recorder: null, chunks: [], recStart: 0, recTimer: null, recording: false,
  audioCtx: null, playing: [], nextTime: 0, abort: null,
};

// ---------- session ----------
// Any 401 means the login session ended (logout elsewhere, idle 30 min, or 12 h): back to the login form.
function toLogin(reason) { location.replace(reason ? `/login?${reason}=1` : "/login"); }
function checkAuth(r) { if (r.status === 401) { toLogin("expired"); throw new Error("session ended"); } return r; }

// ---------- status ----------
function setStatus(text, s) { els.status.textContent = text; els.status.dataset.state = s; }

async function pollHealth() {
  try {
    const r = checkAuth(await fetch("/api/health", { cache: "no-store" }));
    const h = await r.json();
    if (h.user) els.who.textContent = h.user;
    state.browserImage = h.browser_image;
    document.getElementById("langTaigi").hidden = !h.taigi;
    els.imagePanel.hidden = !h.browser_image;
    if (h.ready) { state.ready = true; setStatus("Ready", "ready"); updateButtons(); return; }
    setStatus(h.error ? "Error" : "Starting…", h.error ? "error" : "loading");
  } catch { setStatus("Offline", "error"); }
  setTimeout(pollHealth, 3000);
}

function updateButtons() {
  els.talk.disabled = !state.ready;
  els.sendBtn.disabled = !state.ready || state.busy;
}

// ---------- conversation view ----------
function addMsg(kind, text = "", opts = {}) {
  const li = document.createElement("li");
  li.className = `msg ${kind}` + (opts.err ? " err" : "");
  if (opts.thumb) {
    const img = document.createElement("img");
    img.className = "thumb"; img.alt = "Image sent with this message"; img.src = opts.thumb;
    li.appendChild(img);
  }
  const span = document.createElement("span");
  span.className = "body"; span.textContent = text;
  li.appendChild(span);
  els.log.appendChild(li);
  els.log.scrollTop = els.log.scrollHeight;
  return li;
}
const sys = (t, err = false) => addMsg("sys", t, { err });
function setBody(li, text) { li.querySelector(".body").textContent = text; els.log.scrollTop = els.log.scrollHeight; }

// ---------- audio playback (Web Audio; unlocked by the first press) ----------
function audioCtx() {
  if (!state.audioCtx) state.audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  if (state.audioCtx.state === "suspended") state.audioCtx.resume();
  return state.audioCtx;
}
function stopPlayback() {
  for (const s of state.playing) { try { s.stop(); } catch { /* already stopped */ } }
  state.playing = []; state.nextTime = 0;
}
async function enqueueAudio(b64) {
  const ctx = audioCtx();
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const buf = await ctx.decodeAudioData(bytes.buffer);
  playBuffer(buf);
  return buf;
}
function playBuffer(buf) {
  const ctx = audioCtx();
  const src = ctx.createBufferSource();
  src.buffer = buf; src.connect(ctx.destination);
  const at = Math.max(ctx.currentTime + 0.02, state.nextTime);
  src.start(at); state.nextTime = at + buf.duration;
  state.playing.push(src);
  src.onended = () => { state.playing = state.playing.filter((x) => x !== src); };
}

// ---------- images ----------
async function downscaleToJpeg(source, w, h) {
  const scale = Math.min(1, MAX_SIDE / Math.max(w, h));
  const c = document.createElement("canvas");
  c.width = Math.round(w * scale); c.height = Math.round(h * scale);
  c.getContext("2d").drawImage(source, 0, 0, c.width, c.height);
  // Re-encoding also strips EXIF metadata (e.g. GPS) from uploaded photos.
  return new Promise((res) => c.toBlob(res, "image/jpeg", 0.85));
}
async function grabFrame() {
  const v = els.video;
  if (!state.camStream || !v.videoWidth) return null;
  return downscaleToJpeg(v, v.videoWidth, v.videoHeight);
}
async function currentImage() {
  if (!state.browserImage) return null;
  if (state.photoBlob) return state.photoBlob;
  if (state.camStream) return grabFrame();
  return null;
}
function showViewer() {
  const cam = !!state.camStream, photo = !!state.photoBlob;
  els.photo.hidden = !photo;
  els.video.hidden = photo || !cam;
  els.viewerEmpty.hidden = photo || cam;
  els.liveBadge.hidden = !cam || photo;
  els.photoBadge.hidden = !photo;
  els.clearPhoto.hidden = !photo;
  els.camFlip.hidden = !cam || photo;
  els.camToggle.textContent = cam ? "Stop camera" : "Start camera";
}
async function startCamera() {
  try {
    stopCamera();
    state.camStream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: state.facing, width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false });
    els.video.srcObject = state.camStream;
    els.video.style.transform = state.facing === "user" ? "scaleX(-1)" : "";  // mirror selfie preview only
  } catch (e) {
    sys(`Camera not available: ${e.message || e.name}`, true);
  }
  showViewer();
}
function stopCamera() {
  if (state.camStream) state.camStream.getTracks().forEach((t) => t.stop());
  state.camStream = null; els.video.srcObject = null; showViewer();
}
els.camToggle.addEventListener("click", () => (state.camStream ? stopCamera() : startCamera()));
els.camFlip.addEventListener("click", () => { state.facing = state.facing === "user" ? "environment" : "user"; startCamera(); });
els.upload.addEventListener("change", async () => {
  const f = els.upload.files[0]; els.upload.value = "";
  if (!f) return;
  try {
    const bmp = await createImageBitmap(f, { imageOrientation: "from-image" });
    const blob = await downscaleToJpeg(bmp, bmp.width, bmp.height);
    bmp.close();
    setPhoto(blob);
  } catch { sys("Could not read that image.", true); }
});
function setPhoto(blob) {
  if (state.photoUrl) URL.revokeObjectURL(state.photoUrl);
  state.photoBlob = blob; state.photoUrl = blob ? URL.createObjectURL(blob) : null;
  els.photo.src = state.photoUrl || "";
  showViewer();
}
els.clearPhoto.addEventListener("click", () => setPhoto(null));

// ---------- microphone (hold to talk) ----------
function pickMime() {
  for (const m of ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"]) {
    if (window.MediaRecorder && MediaRecorder.isTypeSupported(m)) return m;
  }
  return "";
}
async function ensureMic() {
  if (state.micStream) return true;
  try {
    state.micStream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    return true;
  } catch (e) {
    sys(`Microphone not available: ${e.message || e.name}`, true);
    return false;
  }
}
let pendingFrame = null;
let pressId = 0;
async function pressStart() {
  if (!state.ready || state.recording) return;
  const myPress = ++pressId;
  audioCtx();                 // unlock audio on this user gesture (iOS/Safari autoplay rules)
  stopPlayback();             // barge-in: stop the previous reply
  if (state.abort) state.abort.abort();
  const hadMic = !!state.micStream;
  if (!(await ensureMic())) return;
  if (!hadMic && myPress !== pressId) return;
  if (!hadMic && !holding) { sys("Microphone is ready. Hold the button while you speak."); return; }
  pendingFrame = currentImage();  // the still frame is taken at the moment of pressing
  state.chunks = [];
  const mime = pickMime();
  state.recorder = new MediaRecorder(state.micStream, mime ? { mimeType: mime } : undefined);
  state.recorder.ondataavailable = (e) => { if (e.data.size) state.chunks.push(e.data); };
  state.recorder.onstop = onRecordStop;
  state.recorder.start();
  state.recording = true; state.recStart = performance.now();
  els.talk.classList.add("recording"); els.talkLabel.textContent = "Release to send";
  state.recTimer = setInterval(() => {
    const ms = performance.now() - state.recStart;
    els.recTime.textContent = `${(ms / 1000).toFixed(1)} s`;
    if (ms > MAX_RECORD_MS) pressEnd();
  }, 100);
}
function pressEnd() {
  if (!state.recording) return;
  state.recording = false;
  clearInterval(state.recTimer); els.recTime.textContent = "";
  els.talk.classList.remove("recording"); els.talkLabel.textContent = "Hold to talk";
  state.recDuration = performance.now() - state.recStart;
  state.recorder.stop();
}
async function onRecordStop() {
  const type = state.recorder.mimeType || "audio/webm";
  const blob = new Blob(state.chunks, { type }); state.chunks = [];
  if (state.recDuration < MIN_RECORD_MS || blob.size < 1000) {
    sys("Too short. Hold the button while you speak."); return;
  }
  const image = await pendingFrame;
  const ext = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
  send({ audio: blob, audioName: `speech.${ext}`, image });
}
let holding = false;
els.talk.addEventListener("pointerdown", (e) => {
  if (e.button !== 0) return;
  e.preventDefault(); holding = true;
  try { els.talk.setPointerCapture(e.pointerId); } catch { /* not supported */ }
  pressStart();
});
for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) {
  els.talk.addEventListener(ev, () => { holding = false; pressEnd(); });
}
els.talk.addEventListener("contextmenu", (e) => e.preventDefault());
// Desktop: hold the space bar (not while a form control such as the text box or language radio has focus).
const inFormControl = () => ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName);
document.addEventListener("keydown", (e) => {
  if (e.code !== "Space" || e.repeat || inFormControl()) return;
  e.preventDefault(); holding = true; pressStart();
});
document.addEventListener("keyup", (e) => {
  if (e.code !== "Space" || (inFormControl() && !state.recording)) return;
  e.preventDefault(); holding = false; pressEnd();
});

// ---------- text fallback ----------
els.textForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = els.textInput.value.trim();
  if (!text || !state.ready) return;
  audioCtx(); stopPlayback();
  els.textInput.value = "";
  send({ text, image: await currentImage() });
});

// ---------- one turn ----------
async function send({ audio, audioName, text, image }) {
  if (state.abort) state.abort.abort();
  const ctrl = new AbortController(); state.abort = ctrl;
  state.busy = true; updateButtons(); setStatus("Thinking…", "busy");
  const fd = new FormData();
  if (audio) fd.append("audio", audio, audioName);
  if (text) fd.append("text", text);
  if (image) fd.append("image", image, "frame.jpg");
  fd.append("speak", els.speakToggle.checked ? "1" : "0");
  // speech language chosen on the page (國語 / 台語 / English); 台語 replies come back in Mandarin
  if (audio) fd.append("lang", document.querySelector('input[name="lang"]:checked').value);

  const thumb = image ? URL.createObjectURL(image) : null;
  const userLi = addMsg("user", text || "…", { thumb });
  let botLi = null, replyText = "";
  const buffers = [];
  try {
    const r = checkAuth(await fetch("/api/turn", { method: "POST", body: fd, signal: ctrl.signal }));
    if (!r.ok) {
      let msg = `Error ${r.status}`;
      try { msg = (await r.json()).error || msg; } catch { /* not JSON */ }
      if (!text) userLi.remove();
      sys(msg, true); return;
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
          setBody(userLi, ev.text || "(nothing recognised)");
        } else if (ev.type === "delta") {
          if (!botLi) { botLi = addMsg("bot", ""); botLi.classList.add("pending"); }
          replyText += ev.text; setBody(botLi, replyText);
        } else if (ev.type === "audio") {
          if (ctrl.signal.aborted) continue;
          buffers.push(await enqueueAudio(ev.wav));
        } else if (ev.type === "done") {
          if (!botLi) botLi = addMsg("bot", "");
          setBody(botLi, ev.text);
          addMeta(botLi, ev.timings, buffers);
        } else if (ev.type === "error") {
          sys(ev.message, true);
        }
      }
    }
  } catch (e) {
    if (e.name !== "AbortError" && e.message !== "session ended") sys("Connection problem. Please try again.", true);
  } finally {
    if (botLi) botLi.classList.remove("pending");
    if (state.abort === ctrl) { state.abort = null; state.busy = false; updateButtons(); setStatus("Ready", "ready"); }
  }
}
function addMeta(li, t, buffers) {
  const meta = document.createElement("span");
  meta.className = "meta";
  const parts = [];
  if (t.first_audio_s) parts.push(`voice in ${t.first_audio_s.toFixed(1)} s`);
  else if (t.first_token_s) parts.push(`reply in ${t.first_token_s.toFixed(1)} s`);
  meta.textContent = parts.join(" · ");
  li.appendChild(meta);
  if (buffers.length) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "replay"; b.textContent = "▶ Replay";
    b.addEventListener("click", () => { stopPlayback(); buffers.forEach(playBuffer); });
    li.appendChild(b);
  }
}

els.reset.addEventListener("click", async () => {
  stopPlayback(); if (state.abort) state.abort.abort();
  try { checkAuth(await fetch("/api/reset", { method: "POST" })); } catch { return; }
  els.log.replaceChildren(); sys("New conversation.");
});

els.logout.addEventListener("click", async () => {
  stopPlayback(); if (state.abort) state.abort.abort();
  stopCamera();
  if (state.micStream) state.micStream.getTracks().forEach((t) => t.stop());
  try { await fetch("/api/logout", { method: "POST" }); } catch { /* server unreachable: still leave */ }
  toLogin("logout");
});

// ---------- start ----------
if (!window.isSecureContext) sys("This page needs HTTPS for the camera and microphone.", true);
if (!window.MediaRecorder) sys("This browser cannot record audio; use the text box instead.", true);
showViewer();
updateButtons();
pollHealth();
