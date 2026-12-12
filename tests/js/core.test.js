"use strict";
// Unit tests for static/core.js. Run: $NODE --test tests/js/ (see docs/UI_V3_CONTRACTS.md)
const test = require("node:test");
const assert = require("node:assert/strict");
const C = require("../../static/core.js");
const I = require("../../static/i18n.js");

function memStorage(init = {}) {
  const m = new Map(Object.entries(init));
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), m };
}

test("hands-free happy path: listening -> hearing -> thinking -> speaking -> listening", () => {
  let s = "idle";
  for (const [ev, want] of [["start", "listening"], ["speechStart", "hearing"], ["speechEnd", "thinking"],
    ["firstAudio", "speaking"], ["playEnd", "listening"]]) {
    s = C.next(s, ev); assert.equal(s, want, ev);
  }
});

test("misfire returns to listening; reply without audio returns to listening", () => {
  assert.equal(C.next("hearing", "misfire"), "listening");
  assert.equal(C.next("thinking", "replyDone"), "listening");
  assert.equal(C.next("thinking", "turnError"), "listening");
});

test("mute from every active state; unmute resumes listening", () => {
  for (const s of ["idle", "listening", "hearing", "thinking", "speaking", "paused", "error"]) {
    assert.equal(C.next(s, "mute"), "muted", s);
  }
  assert.equal(C.next("muted", "unmute"), "listening");
  assert.equal(C.next("muted", "speechStart"), "muted", "VAD events are ignored while muted");
});

test("auto-pause only from listening, resume with one click", () => {
  assert.equal(C.next("listening", "timeout"), "paused");
  assert.equal(C.next("hearing", "timeout"), "hearing");
  assert.equal(C.next("speaking", "timeout"), "speaking");
  assert.equal(C.next("paused", "unmute"), "listening");
});

test("speech events while speaking are ignored (no barge-in yet)", () => {
  assert.equal(C.next("speaking", "speechStart"), "speaking");
  assert.equal(C.micShouldListen("speaking"), false);
  assert.equal(C.micShouldListen("thinking"), false);
  assert.equal(C.micShouldListen("listening"), true);
  assert.equal(C.micShouldListen("muted"), false);
});

test("hold-to-talk: holdStart -> hearing, release -> thinking, too short -> listening", () => {
  assert.equal(C.next("idle", "holdStart"), "hearing");
  assert.equal(C.next("hearing", "speechEnd"), "thinking");
  assert.equal(C.next("hearing", "holdCancel"), "listening");
});

test("errors and retry; typed text can be sent from any state", () => {
  assert.equal(C.next("listening", "fail"), "error");
  assert.equal(C.next("error", "retry"), "listening");
  for (const s of ["idle", "listening", "speaking", "muted", "paused", "error"]) assert.equal(C.next(s, "send"), "thinking", s);
  assert.throws(() => C.next("nope", "start"));
});

test("every state has an i18n label key (en and zh) and a transition row", () => {
  for (const s of C.STATES) {
    const e = I.entry(C.STATE_KEYS[s]);
    assert.ok(e && e.en && e.zh, s);
    assert.doesNotThrow(() => C.next(s, "x"));
  }
  assert.ok(C.STATES.includes("music"));
  assert.equal(C.next("idle", "musicStart"), "music");
  assert.equal(C.next("music", "musicEnd"), "listening");
  assert.equal(C.micShouldListen("music"), false);
});

test("state label key: hold-to-talk replaces listening only", () => {
  assert.equal(C.stateLabelKey("idle", "handsfree"), "state.idle");
  assert.equal(C.stateLabelKey("listening", "hold"), "state.hold");
  assert.equal(C.stateLabelKey("idle", "hold"), "state.idle");
  assert.equal(C.stateLabelKey("thinking", "hold"), "state.thinking");
  assert.equal(C.stateLabelKey("nope", "handsfree"), "state.error");
});

test("createMachine reports changes only", () => {
  const seen = [];
  const m = C.createMachine((s, p, e) => seen.push([p, s, e]));
  m.send("start"); m.send("timeout"); m.send("timeout");
  assert.equal(m.state, "paused");
  assert.deepEqual(seen, [["idle", "listening", "start"], ["listening", "paused", "timeout"]]);
});

test("speech language parameter", () => {
  assert.equal(C.speechLangParam("auto"), "");
  assert.equal(C.speechLangParam("zh"), "zh");
  assert.equal(C.speechLangParam("nan"), "nan");
  assert.equal(C.speechLangParam("en"), "en");
  assert.equal(C.speechLangParam("xx"), "");
});

test("typed text reply language: override wins, auto detects Chinese characters", () => {
  assert.equal(C.textReplyLang("auto", "今天天氣如何"), "zh");
  assert.equal(C.textReplyLang("auto", "What is this?"), "en");
  assert.equal(C.textReplyLang("auto", "這是 iPhone 嗎"), "zh");
  assert.equal(C.textReplyLang("en", "今天"), "en");
  assert.equal(C.textReplyLang("zh", "hello"), "zh");
  assert.equal(C.textReplyLang("nan", "hello"), "zh", "台語 replies in 國語");
  assert.equal(C.textReplyLang("auto", ""), "en");
});

test("heard tag follows the interface language; language names stay", () => {
  assert.equal(C.heardTag("zh", "zh"), "聽到：國語");
  assert.equal(C.heardTag("en", "zh"), "聽到：English");
  assert.equal(C.heardTag("nan", "zh"), "聽到：台語");
  assert.equal(C.heardTag("en", "en"), "Heard: English");
  assert.equal(C.heardTag("zh", "en"), "Heard: 國語");
  assert.equal(C.heardTag(undefined, "en"), "");
  assert.equal(C.heardTag("fr", "zh"), "");
  assert.equal(C.heardTag("en"), "Heard: English", "default: the current i18n language (en)");
});

test("Spanish and Hindi: language settings, names, speech parameter", () => {
  assert.ok(C.LANG_SETTINGS.includes("es") && C.LANG_SETTINGS.includes("hi"));
  assert.deepEqual(C.LANG_SETTINGS.slice(0, 4), ["auto", "zh", "nan", "en"]);
  assert.equal(C.LANG_NAMES.es, "Español");
  assert.equal(C.LANG_NAMES.hi, "हिन्दी");
  assert.equal(C.speechLangParam("es"), "es");
  assert.equal(C.speechLangParam("hi"), "hi");
  assert.equal(C.validate({ language: "hi" }).language, "hi");
});

test("typed text reply language: Spanish and Hindi overrides and detection", () => {
  assert.equal(C.textReplyLang("es", "What is this?"), "es");
  assert.equal(C.textReplyLang("hi", "今天"), "hi");
  assert.equal(C.textReplyLang("auto", "यह क्या है?"), "hi");
  assert.equal(C.textReplyLang("auto", "यह iPhone है"), "hi");
  assert.equal(C.textReplyLang("auto", "¿Qué es esto?"), "es");
  assert.equal(C.textReplyLang("auto", "Hola, ayúdame"), "es");
  assert.equal(C.textReplyLang("auto", "dime lo que ves por favor"), "es");
  assert.equal(C.textReplyLang("auto", "Gracias"), "es");
  assert.equal(C.textReplyLang("auto", "Mira el perro"), "es");
  assert.equal(C.textReplyLang("auto", "Please help me with the label"), "en", "words are matched whole");
  assert.equal(C.textReplyLang("auto", "今天 hola"), "zh", "CJK before Spanish");
});

test("heard tag in Spanish and Hindi", () => {
  assert.equal(C.heardTag("es", "es"), "Oído: Español");
  assert.equal(C.heardTag("hi", "hi"), "सुना: हिन्दी");
  assert.equal(C.heardTag("zh", "hi"), "सुना: 國語");
  assert.equal(C.heardTag("hi", "en"), "Heard: हिन्दी");
});

test("settings: defaults, validation, unknown keys dropped", () => {
  const d = C.defaults();
  assert.equal(d.language, "auto"); assert.equal(d.inputMode, "handsfree"); assert.equal(d.silenceMs, 800);
  assert.equal(d.uiLang, "en", "interface: English first by default");
  assert.equal(C.validate({ uiLang: "zh" }).uiLang, "zh");
  for (const bad of ["fr", "zh-TW", "", 1, null]) assert.equal(C.validate({ uiLang: bad }).uiLang, "en", String(bad));
  const v = C.validate({ language: "en", silenceMs: 99999, speak: "yes", evil: 1, autoPauseMin: 5 });
  assert.equal(v.language, "en"); assert.equal(v.silenceMs, 800); assert.equal(v.speak, true);
  assert.equal(v.autoPauseMin, 5); assert.ok(!("evil" in v));
  assert.deepEqual(C.validate(null), d);
  assert.deepEqual(C.validate("str"), d);
});

test("settings: save/load round trip, corrupt storage, reset", () => {
  const st = memStorage();
  C.saveSettings(st, { ...C.defaults(), language: "nan", inputMode: "hold", silenceMs: 1200, transcript: false, uiLang: "zh" });
  const l = C.loadSettings(st);
  assert.equal(l.uiLang, "zh");
  assert.equal(l.language, "nan"); assert.equal(l.inputMode, "hold"); assert.equal(l.silenceMs, 1200); assert.equal(l.transcript, false);
  st.setItem(C.SETTINGS_KEY, "{not json");
  assert.deepEqual(C.loadSettings(st), C.defaults());
  C.resetSettings(st);
  assert.equal(st.getItem(C.SETTINGS_KEY), null);
  const throwing = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } };
  assert.deepEqual(C.loadSettings(throwing), C.defaults());
  assert.doesNotThrow(() => C.saveSettings(throwing, C.defaults()));
});

test("encodeWav writes a valid 16-bit mono header and clamps samples", () => {
  const w = C.encodeWav(new Float32Array([0, 1, -1, 2]), 16000);
  const v = new DataView(w.buffer);
  assert.equal(w.length, 44 + 8);
  assert.equal(String.fromCharCode(...w.slice(0, 4)), "RIFF");
  assert.equal(v.getUint32(24, true), 16000);
  assert.equal(v.getInt16(46, true), 32767);
  assert.equal(v.getInt16(48, true), -32768);
  assert.equal(v.getInt16(50, true), 32767);
});

test("typed turns and songs return to the earlier microphone state (restOf / restIdle)", () => {
  assert.equal(C.restOf("idle"), "idle");
  for (const s of ["muted", "paused", "error"]) assert.equal(C.restOf(s), "muted", s);
  for (const s of ["listening", "hearing", "thinking", "speaking", "music"]) assert.equal(C.restOf(s), "listening", s);
  for (const s of ["thinking", "speaking", "music"]) assert.equal(C.next(s, "restIdle"), "idle", s);
  assert.equal(C.next("listening", "restIdle"), "listening");   // not a way to switch the mic off
});

// ---------------------------------------------------------------- UI v4: always listening, wake word while busy
test("v4: listening comes back after every reply, never pauses by itself by default", () => {
  assert.equal(C.defaults().autoPauseMin, 0);
  assert.equal(C.next("speaking", "playEnd"), "listening");
  assert.equal(C.next("thinking", "replyDone"), "listening");
  assert.equal(C.next("thinking", "turnError"), "listening");
});

test("v4: settings saved before v4 lose their auto-pause value; v4 settings keep it", () => {
  const old = memStorage({ [C.SETTINGS_KEY]: JSON.stringify({ autoPauseMin: 2, speak: false }) });
  const s1 = C.loadSettings(old);
  assert.equal(s1.autoPauseMin, 0); assert.equal(s1.speak, false);
  const st = memStorage();
  C.saveSettings(st, { ...C.defaults(), autoPauseMin: 5 });
  assert.equal(JSON.parse(st.m.get(C.SETTINGS_KEY)).ver, C.SETTINGS_VERSION);
  assert.equal(C.loadSettings(st).autoPauseMin, 5);
});

test("v4: busy = speaking or music; only then the wake word spotter runs, the VAD does not", () => {
  for (const s of C.STATES) {
    assert.equal(C.isBusy(s), s === "speaking" || s === "music", s);
    assert.equal(C.wakeShouldListen(s, true), C.isBusy(s), s);
    assert.equal(C.wakeShouldListen(s, false), false, s);
    if (C.isBusy(s)) assert.equal(C.micShouldListen(s), false, `VAD gated off while ${s}`);
  }
  assert.equal(C.micShouldListen("command"), true);
});

test("v4: normal speech while busy is ignored; only the wake word acts", () => {
  for (const s of ["speaking", "music"]) {
    for (const ev of ["speechStart", "speechEnd", "misfire", "timeout"]) assert.equal(C.next(s, ev), s, `${s}/${ev}`);
    assert.equal(C.next(s, "wake"), "command");
  }
  assert.equal(C.wakeAction("music"), "duck");
  assert.equal(C.wakeAction("speaking"), "stopSpeech");
  assert.equal(C.wakeAction("listening"), null);
  assert.equal(C.next("listening", "wake"), "listening", "the wake word does nothing when not busy");
});

test("v4: wake -> command -> hearing -> thinking -> speaking -> listening (then music again)", () => {
  let s = "music";
  for (const [ev, want] of [["wake", "command"], ["speechStart", "hearing"], ["speechEnd", "thinking"],
    ["firstAudio", "speaking"], ["playEnd", "listening"], ["musicStart", "music"]]) {
    s = C.next(s, ev); assert.equal(s, want, ev);
  }
});

test("v4: command without speech times out back to music or listening; a misfire keeps waiting", () => {
  assert.equal(C.next("command", "musicBack"), "music");
  assert.equal(C.next("command", "timeout"), "listening");
  assert.equal(C.next("command", "misfire"), "command");
  assert.equal(C.next("command", "send"), "thinking");
});

test("v4: barge-in: the wake word while speaking -> command (VAD on for the new question)", () => {
  assert.equal(C.next("speaking", "wake"), "command");
  assert.equal(C.micShouldListen(C.next("speaking", "wake")), true);
});

test("v4: blocked microphone: from any state, retry/tap brings listening back", () => {
  for (const s of C.STATES) if (s !== "blocked") assert.equal(C.next(s, "blocked"), "blocked", s);
  assert.equal(C.next("blocked", "retry"), "listening");
  assert.equal(C.next("blocked", "start"), "listening");
  assert.equal(C.restOf("blocked"), "muted");
});

test("v4: idle starts by itself (no tap needed unless the browser asks)", () => {
  assert.equal(C.next("idle", "start"), "listening");
  assert.equal(C.next("muted", "start"), "listening");
  assert.equal(C.next("error", "start"), "listening");
});

test("v4: mic dot", () => {
  assert.equal(C.micDot("listening", true), "listening");
  assert.equal(C.micDot("command", true), "listening");
  assert.equal(C.micDot("music", true), "paused");
  assert.equal(C.micDot("speaking", true), "paused");
  assert.equal(C.micDot("blocked", false), "blocked");
  assert.equal(C.micDot("error", true), "blocked");
  assert.equal(C.micDot("muted", false), "off");
});

test("v4: microphone start errors: retry transient ones with backoff, blocked on permission", () => {
  assert.equal(C.micErrorAction("NotAllowedError", 1), "blocked");
  assert.equal(C.micErrorAction("SecurityError", 1), "blocked");
  assert.equal(C.micErrorAction("NotReadableError", 1), "retry");
  assert.equal(C.micErrorAction("AbortError", 3), "retry");
  assert.equal(C.micErrorAction("NotReadableError", C.MIC_RETRY_DELAYS_MS.length + 1), "fail");
  assert.equal(C.micErrorAction("NotFoundError", 1), "retry");
  assert.equal(C.micErrorAction("NotFoundError", 2), "nodevice");
  assert.deepEqual([1, 2, 3, 9].map(C.micRetryDelay), [500, 1500, 4000, 4000]);
  assert.equal(C.micBlockedKey(true, "Win32"), "sys.micBlockedWindows");
  assert.equal(C.micBlockedKey(false, "Win32"), "sys.micBlocked");
  assert.equal(C.micBlockedKey(true, "Linux x86_64"), "sys.micBlocked");
  for (const k of ["sys.micBlocked", "sys.micBlockedWindows", "sys.micNoDevice", "gate.tap"]) assert.ok(I.entry(k), k);
});

test("v4: wake words from the settings text", () => {
  assert.deepEqual(C.parseWakeWords(C.DEFAULT_WAKE_WORDS), ["Hey Jarvis", "嘿 賈維斯", "賈維斯"]);
  assert.deepEqual(C.parseWakeWords(" hey  computer ，電腦、電腦\n"), ["hey computer", "電腦"]);
  assert.equal(C.parseWakeWords("a,b,c,d,e,f,g").length, 5);
  assert.deepEqual(C.parseWakeWords("x".repeat(31)), []);
  assert.equal(C.validate({ wakeWords: " , " }).wakeWords, C.DEFAULT_WAKE_WORDS);
  assert.equal(C.validate({ wakeWords: "Hey Robot" }).wakeWords, "Hey Robot");
  assert.equal(C.defaults().wakeEnabled, true);
});
