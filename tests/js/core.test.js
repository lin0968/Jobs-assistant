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

test("state label key: hold-to-talk replaces idle/listening only", () => {
  assert.equal(C.stateLabelKey("idle", "handsfree"), "state.idle");
  assert.equal(C.stateLabelKey("listening", "hold"), "state.hold");
  assert.equal(C.stateLabelKey("idle", "hold"), "state.hold");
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
