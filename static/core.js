// Vision Voice core logic with no browser APIs, so it can be unit-tested in Node (tests/js/).
// The state machine, language choice and settings schema. Loaded in the page as window.VVCore.
"use strict";
// Interface strings come from i18n.js (window.VVI18n in the page, require in Node).
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory(require("./i18n.js"));
  else root.VVCore = factory(root.VVI18n);
})(typeof self !== "undefined" ? self : this, function (I18N) {
  // ---------------------------------------------------------------- state machine
  // States shown by the orb. "paused" = listening stopped automatically after no speech (a kind of muted).
  // "music" = a YouTube song plays in the chat: voice detection is paused so the music does not trigger it.
  const STATES = ["idle", "listening", "hearing", "thinking", "speaking", "muted", "paused", "error", "music"];

  // transitions[state][event] = next state. Events not listed leave the state unchanged.
  const T = {
    idle:      { start: "listening", holdStart: "hearing", mute: "muted", fail: "error", send: "thinking", musicStart: "music" },
    listening: { speechStart: "hearing", holdStart: "hearing", mute: "muted", timeout: "paused", fail: "error", send: "thinking", musicStart: "music" },
    hearing:   { speechEnd: "thinking", misfire: "listening", holdCancel: "listening", mute: "muted", fail: "error" },
    thinking:  { firstAudio: "speaking", replyDone: "listening", turnError: "listening", mute: "muted", fail: "error", send: "thinking", musicStart: "music", restIdle: "idle" },
    speaking:  { playEnd: "listening", stop: "listening", mute: "muted", fail: "error", send: "thinking", musicStart: "music", restIdle: "idle" },
    muted:     { unmute: "listening", fail: "error", send: "thinking", musicStart: "music" },
    paused:    { unmute: "listening", start: "listening", mute: "muted", fail: "error", send: "thinking", musicStart: "music" },
    error:     { retry: "listening", unmute: "listening", mute: "muted", send: "thinking", musicStart: "music" },
    // music: the end of the song (or Stop) and the mic button (unmute/start) bring listening back; hold-to-talk too.
    music:     { musicEnd: "listening", unmute: "listening", start: "listening", holdStart: "hearing", mute: "muted",
                 fail: "error", send: "thinking", restIdle: "idle" },
  };

  function next(state, event) {
    const row = T[state];
    if (!row) throw new Error(`unknown state ${state}`);
    return row[event] || state;
  }

  // Microphone/VAD should be running only in these states. During "speaking" the VAD is paused so the
  // assistant does not hear itself (barge-in comes later), and during "thinking" nothing new is taken.
  // Where to return after a typed turn or a song: the microphone stays as it was before ("idle" = never switched on,
  // "muted" = switched off by the user or auto-pause, "listening" = on).
  function restOf(state) {
    if (state === "idle") return "idle";
    if (state === "muted" || state === "paused" || state === "error") return "muted";
    return "listening";
  }

  function micShouldListen(state) {
    return state === "listening" || state === "hearing";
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

  // The key shown for a state: in hold-to-talk mode idle/listening say "Hold the orb to talk".
  function stateLabelKey(state, inputMode) {
    if (inputMode === "hold" && (state === "listening" || state === "idle")) return "state.hold";
    return STATE_KEYS[state] || "state.error";
  }

  // ---------------------------------------------------------------- language
  const LANG_SETTINGS = ["auto", "zh", "nan", "en"];
  const LANG_NAMES = { zh: "國語", nan: "台語", en: "English" };
  const CJK = /[㐀-鿿]/;

  // The `lang` field sent with a voice turn: "" = auto (the server detects 國語 or English).
  function speechLangParam(setting) {
    return setting === "auto" || !LANG_SETTINGS.includes(setting) ? "" : setting;
  }

  // Reply language for typed text: the override wins (台語 replies in 國語), else detect from the text.
  function textReplyLang(setting, text) {
    if (setting === "en") return "en";
    if (setting === "zh" || setting === "nan") return "zh";
    return CJK.test(text || "") ? "zh" : "en";
  }

  // The "Heard: English" / "聽到：國語" chip for the language the server reports, in the interface language
  // (uiLang "en" | "zh"; default: the current i18n language). Language names stay as they are.
  function heardTag(lang, uiLang) {
    return LANG_NAMES[lang] ? I18N.one("heard", uiLang, { lang: LANG_NAMES[lang] }) : "";
  }

  // ---------------------------------------------------------------- settings
  const SETTINGS_KEY = "vv.settings.v1";
  // Every setting: default and validator. Only settings are stored, never content.
  const SCHEMA = {
    language:   { def: "auto", ok: (v) => LANG_SETTINGS.includes(v) },
    inputMode:  { def: "handsfree", ok: (v) => v === "handsfree" || v === "hold" },
    silenceMs:  { def: 800, ok: (v) => Number.isFinite(v) && v >= 300 && v <= 3000 },
    speak:      { def: true, ok: (v) => typeof v === "boolean" },
    camera:     { def: false, ok: (v) => typeof v === "boolean" },
    cameraId:   { def: "", ok: (v) => typeof v === "string" && v.length <= 200 },  // "" | "user" | "environment" | deviceId
    transcript: { def: true, ok: (v) => typeof v === "boolean" },
    autoPauseMin: { def: 2, ok: (v) => [0, 1, 2, 5].includes(v) },              // 0 = never
    uiLang:     { def: "en", ok: (v) => v === "en" || v === "zh" },             // interface: English first / 中文 first
    autoNext:   { def: true, ok: (v) => typeof v === "boolean" },              // song lists: play the next song by itself
  };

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
      return validate(raw ? JSON.parse(raw) : null);
    } catch {
      return defaults();
    }
  }

  function saveSettings(storage, settings) {
    const clean = validate(settings);
    try { storage.setItem(SETTINGS_KEY, JSON.stringify(clean)); } catch { /* storage full or blocked */ }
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
    STATES, next, micShouldListen, restOf, createMachine, STATE_KEYS, stateLabelKey,
    LANG_SETTINGS, LANG_NAMES, speechLangParam, textReplyLang, heardTag,
    SETTINGS_KEY, SCHEMA, defaults, validate, loadSettings, saveSettings, resetSettings,
    encodeWav,
  };
});
