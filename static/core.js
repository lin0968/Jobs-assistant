// Vision Voice core logic with no browser APIs, so it can be unit-tested in Node (tests/js/).
// The state machine, language choice and settings schema. Loaded in the page as window.VVCore.
"use strict";
// Interface strings come from i18n.js (window.VVI18n in the page, require in Node).
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory(require("./i18n.js"));
  else root.VVCore = factory(root.VVI18n);
})(typeof self !== "undefined" ? self : this, function (I18N) {
  // ---------------------------------------------------------------- state machine
  // UI v4 (hands-free, like a smart speaker). Listening starts by itself and comes back after every reply.
  //  idle      not started yet (page loading, or the browser wants one tap before audio may start)
  //  listening VAD on, waiting for speech             hearing   the user is speaking (VAD or hold-to-talk)
  //  thinking  the turn is being answered             speaking  the reply is being spoken
  //  music     a song plays                           command   the wake word was heard while busy: music ducked /
  //                                                             own speech stopped, VAD on for the command
  //  muted     microphone off (Sections page, M key)  paused    auto-pause after silence (option, off by default)
  //  blocked   the browser / OS refuses the microphone          error     something else failed
  // While busy (speaking, music) the VAD is off; only the wake-word spotter listens (isBusy, wakeShouldListen).
  const STATES = ["idle", "listening", "hearing", "thinking", "speaking", "muted", "paused", "error", "music",
    "command", "blocked"];

  // Events every state accepts unless its row overrides them.
  const COMMON = { mute: "muted", fail: "error", blocked: "blocked", send: "thinking", musicStart: "music" };
  // transitions[state][event] = next state. Events not listed leave the state unchanged.
  const ROWS = {
    idle:      { start: "listening", holdStart: "hearing" },
    listening: { speechStart: "hearing", holdStart: "hearing", timeout: "paused" },
    hearing:   { speechEnd: "thinking", misfire: "listening", holdCancel: "listening", send: null, musicStart: null },
    thinking:  { firstAudio: "speaking", replyDone: "listening", turnError: "listening", restIdle: "idle" },
    speaking:  { playEnd: "listening", stop: "listening", wake: "command", restIdle: "idle" },
    muted:     { unmute: "listening", start: "listening", mute: null },
    paused:    { unmute: "listening", start: "listening" },
    error:     { retry: "listening", unmute: "listening", start: "listening" },
    // music: the end of the song (or Stop) brings listening back; the wake word (or a tap on the orb) -> command.
    music:     { musicEnd: "listening", wake: "command", unmute: "command", start: "listening", holdStart: "hearing",
                 restIdle: "idle", musicStart: null },
    // command: speech -> hearing (the turn then runs as usual); no speech in time -> back to music or listening.
    command:   { speechStart: "hearing", holdStart: "hearing", timeout: "listening", musicBack: "music",
                 misfire: "command" },
    blocked:   { retry: "listening", unmute: "listening", start: "listening", blocked: null },
  };
  const T = {};
  for (const [s, row] of Object.entries(ROWS)) {
    T[s] = { ...COMMON, ...row };
    for (const k of Object.keys(T[s])) if (T[s][k] === null) delete T[s][k];
  }

  function next(state, event) {
    const row = T[state];
    if (!row) throw new Error(`unknown state ${state}`);
    return row[event] || state;
  }

  // Where to return after a typed turn or a song: the microphone stays as it was before ("idle" = never started,
  // "muted" = switched off by the user, auto-pause or a failure, "listening" = on).
  function restOf(state) {
    if (state === "idle") return "idle";
    if (state === "muted" || state === "paused" || state === "error" || state === "blocked") return "muted";
    return "listening";
  }

  // The VAD (start/end of speech) runs only in these states.
  function micShouldListen(state) {
    return state === "listening" || state === "hearing" || state === "command";
  }

  // Busy: music plays or the assistant speaks. Normal speech must not trigger anything then; only the wake word.
  function isBusy(state) {
    return state === "speaking" || state === "music";
  }

  // The wake-word spotter runs while busy (if enabled). Audio goes to the server only in these states.
  function wakeShouldListen(state, wakeEnabled = true) {
    return !!wakeEnabled && isBusy(state);
  }

  // Microphone status dot in the header: "listening" | "paused" | "blocked" | "off".
  function micDot(state, streamLive) {
    if (state === "blocked" || state === "error") return "blocked";
    if (!streamLive) return "off";
    return micShouldListen(state) ? "listening" : "paused";
  }

  // What to do on a wake word, by state: "duck" the music, "stopSpeech" (barge-in), or nothing.
  function wakeAction(state) {
    if (state === "music") return "duck";
    if (state === "speaking") return "stopSpeech";
    return null;
  }

  // The microphone start: decide what to do after a getUserMedia error (name), attempt number (1-based).
  // "retry" after a delay (transient: device busy, aborted), "blocked" (permission / OS privacy setting),
  // "nodevice", or "fail".
  const MIC_RETRY_DELAYS_MS = [500, 1500, 4000];
  function micErrorAction(name, attempt) {
    if (name === "NotAllowedError" || name === "SecurityError" || name === "PermissionDeniedError") return "blocked";
    if (name === "NotFoundError" || name === "DevicesNotFoundError" || name === "OverconstrainedError") {
      return attempt <= 1 ? "retry" : "nodevice";
    }
    return attempt <= MIC_RETRY_DELAYS_MS.length ? "retry" : "fail";
  }
  function micRetryDelay(attempt) {
    return MIC_RETRY_DELAYS_MS[Math.min(attempt, MIC_RETRY_DELAYS_MS.length) - 1];
  }

  // The message key for a blocked microphone: in the desktop app (Windows) point to the Windows privacy setting.
  function micBlockedKey(isDesktop, platform) {
    return isDesktop && /win/i.test(platform || "") ? "sys.micBlockedWindows" : "sys.micBlocked";
  }

  // Wake words from the settings text: split on commas / 、 / ， / newlines, trimmed, unique, at most 5 of <= 30 chars.
  function parseWakeWords(text) {
    const out = [];
    for (const w of String(text || "").split(/[,，、;\n]+/)) {
      const t = w.trim().replace(/\s+/g, " ");
      if (t && t.length <= 30 && !out.includes(t)) out.push(t);
      if (out.length >= 5) break;
    }
    return out;
  }

  // A small observable machine around next(). onChange(state, prev, event) is called on every change.
  function createMachine(onChange, initial = "idle") {
    let state = initial;
    return {
      get state() { return state; },
      send(event) {
        const prev = state;
        state = next(state, event);
        if (state !== prev && onChange) onChange(state, prev, event);
        return state;
      },
    };
  }

  // Status line text: the i18n key for each state ("state.<name>"; strings live in i18n.js).
  const STATE_KEYS = Object.fromEntries(STATES.map((s) => [s, `state.${s}`]));

  // The key shown for a state: in hold-to-talk mode listening says "Hold the orb to talk".
  function stateLabelKey(state, inputMode) {
    if (inputMode === "hold" && state === "listening") return "state.hold";
    return STATE_KEYS[state] || "state.error";
  }

  // ---------------------------------------------------------------- language
  const LANG_SETTINGS = ["auto", "zh", "nan", "en", "es", "hi"];
  const LANG_NAMES = { zh: "國語", nan: "台語", en: "English", es: "Español", hi: "हिन्दी" };
  const CJK = /[㐀-鿿]/;
  const DEVANAGARI = /[\u0900-\u097F]/;
  // Spanish in typed text: a Spanish-only letter or sign, or a few very common words.
  const SPANISH = /[ñ¿¡áéíóú]|(^|[^a-z])(el|la|que|hola|gracias|por favor)(?=$|[^a-z])/i;

  // The `lang` field sent with a voice turn: "" = auto (the server detects the language).
  function speechLangParam(setting) {
    return setting === "auto" || !LANG_SETTINGS.includes(setting) ? "" : setting;
  }

  // Reply language for typed text: the override wins (台語 replies in 國語), else detect from the text
  // (Devanagari -> hi, CJK -> zh, Spanish letters or common words -> es, else en).
  function textReplyLang(setting, text) {
    if (setting === "en" || setting === "es" || setting === "hi") return setting;
    if (setting === "zh" || setting === "nan") return "zh";
    const s = text || "";
    if (DEVANAGARI.test(s)) return "hi";
    if (CJK.test(s)) return "zh";
    return SPANISH.test(s) ? "es" : "en";
  }

  // The "Heard: English" / "聽到：國語" chip for the language the server reports, in the interface language
  // (uiLang "en" | "zh" | "es" | "hi"; default: the current i18n language). Language names stay as they are.
  function heardTag(lang, uiLang) {
    return LANG_NAMES[lang] ? I18N.one("heard", uiLang, { lang: LANG_NAMES[lang] }) : "";
  }

  // ---------------------------------------------------------------- settings
  const SETTINGS_KEY = "vv.settings.v1";
  const DEFAULT_WAKE_WORDS = "Hey Jarvis, 嘿 賈維斯, 賈維斯";
  // Every setting: default and validator. Only settings are stored, never content.
  const SCHEMA = {
    language:   { def: "auto", ok: (v) => LANG_SETTINGS.includes(v) },
    inputMode:  { def: "handsfree", ok: (v) => v === "handsfree" || v === "hold" },
    silenceMs:  { def: 800, ok: (v) => Number.isFinite(v) && v >= 300 && v <= 3000 },
    speak:      { def: true, ok: (v) => typeof v === "boolean" },
    camera:     { def: false, ok: (v) => typeof v === "boolean" },
    cameraId:   { def: "", ok: (v) => typeof v === "string" && v.length <= 200 },  // "" | "user" | "environment" | deviceId
    transcript: { def: true, ok: (v) => typeof v === "boolean" },
    autoPauseMin: { def: 0, ok: (v) => [0, 1, 2, 5].includes(v) },              // 0 = never (UI v4 default)
    uiLang:     { def: "en", ok: (v) => ["en", "zh", "es", "hi"].includes(v) },             // interface: English first / 中文 first
    autoNext:   { def: true, ok: (v) => typeof v === "boolean" },              // song lists: play the next song by itself
    wakeEnabled: { def: true, ok: (v) => typeof v === "boolean" },             // wake word while music / speaking
    wakeWords:  { def: DEFAULT_WAKE_WORDS, ok: (v) => typeof v === "string" && v.length <= 200 && parseWakeWords(v).length > 0 },
  };
  const SETTINGS_VERSION = 2;   // v2 (UI v4): auto-pause is off by default, also for settings saved before

  function defaults() {
    const out = {};
    for (const [k, s] of Object.entries(SCHEMA)) out[k] = s.def;
    return out;
  }

  // Unknown keys are dropped; invalid or missing values fall back to their default.
  function validate(obj) {
    const out = defaults();
    if (obj && typeof obj === "object") {
      for (const [k, s] of Object.entries(SCHEMA)) {
        if (k in obj && s.ok(obj[k])) out[k] = obj[k];
      }
    }
    return out;
  }

  function loadSettings(storage) {
    try {
      const raw = storage && storage.getItem(SETTINGS_KEY);
      const obj = raw ? JSON.parse(raw) : null;
      // Settings from before UI v4 always carried autoPauseMin (default 2 then): drop it, so it becomes "never".
      if (obj && typeof obj === "object" && obj.ver !== SETTINGS_VERSION) delete obj.autoPauseMin;
      return validate(obj);
    } catch {
      return defaults();
    }
  }

  function saveSettings(storage, settings) {
    const clean = validate(settings);
    try { storage.setItem(SETTINGS_KEY, JSON.stringify({ ...clean, ver: SETTINGS_VERSION })); } catch { /* storage full or blocked */ }
    return clean;
  }

  function resetSettings(storage) {
    try { storage.removeItem(SETTINGS_KEY); } catch { /* blocked */ }
    return defaults();
  }

  // ---------------------------------------------------------------- audio helper
  // 16 kHz mono Float32 samples -> 16-bit PCM WAV bytes (the server decodes WAV with PyAV).
  function encodeWav(samples, sampleRate = 16000) {
    const n = samples.length;
    const buf = new ArrayBuffer(44 + n * 2);
    const v = new DataView(buf);
    const str = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
    str(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); str(8, "WAVE");
    str(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
    v.setUint32(24, sampleRate, true); v.setUint32(28, sampleRate * 2, true); v.setUint16(32, 2, true);
    v.setUint16(34, 16, true); str(36, "data"); v.setUint32(40, n * 2, true);
    for (let i = 0; i < n; i++) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    }
    return new Uint8Array(buf);
  }

  return {
    STATES, next, micShouldListen, isBusy, wakeShouldListen, micDot, wakeAction, restOf, createMachine, STATE_KEYS,
    stateLabelKey, micErrorAction, micRetryDelay, MIC_RETRY_DELAYS_MS, micBlockedKey, parseWakeWords,
    DEFAULT_WAKE_WORDS, SETTINGS_VERSION,
    LANG_SETTINGS, LANG_NAMES, speechLangParam, textReplyLang, heardTag,
    SETTINGS_KEY, SCHEMA, defaults, validate, loadSettings, saveSettings, resetSettings,
    encodeWav,
  };
});
