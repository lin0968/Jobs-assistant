"use strict";
// Unit tests for the pure parts of static/kids.js (Kids mode). Run: $NODE --test tests/js/kids.test.js
// The page itself is checked in a real browser by scripts/kids_screens.py.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const I = require("../../static/i18n.js");
const K = require("../../static/kids.js");
const read = (f) => fs.readFileSync(path.join(__dirname, "../../static", f), "utf8");

test("exports the page functions of the contract", () => {
  for (const f of ["active", "init", "askPin", "enter", "mountPanel", "boot"]) assert.equal(typeof K[f], "function", f);
  assert.equal(K.active(), null);   // no page: normal mode
});

test("validPin: 4 to 8 digits, nothing else", () => {
  for (const p of ["2580", "12345678", "0071"]) assert.ok(K.validPin(p), p);
  for (const p of ["258", "123456789", "25a0", " 2580", "2580\n", "２５８０", "", null, undefined, 2580]) assert.ok(!K.validPin(p), String(p));
  assert.equal(K.normDigits(" ２５８０ "), "2580");   // a Chinese input method
  assert.equal(K.normDigits("25８0a"), "2580a");
  assert.equal(K.normDigits(null), "");
});

test("easyPin: the same rule as the server (equal digits, counting up or down)", () => {
  for (const p of ["0000", "77777777", "1234", "4321", "7890", "0987", "345678"]) assert.ok(K.easyPin(p), p);
  for (const p of ["2580", "1235", "1122", "1357", "9753"]) assert.ok(!K.easyPin(p), p);
});

test("checkPinForm: the first problem, in the order of the form", () => {
  assert.equal(K.checkPinForm("", "2580", "2580"), "kids.err.pw");
  assert.equal(K.checkPinForm("pw", "", ""), "kids.err.pinLen");
  assert.equal(K.checkPinForm("pw", "25x0", "25x0"), "kids.err.digits");
  assert.equal(K.checkPinForm("pw", "258", "258"), "kids.err.pinLen");
  assert.equal(K.checkPinForm("pw", "1234", "1234"), "kids.err.pinEasy");
  assert.equal(K.checkPinForm("pw", "2580", "2581"), "kids.err.pinSame");
  assert.equal(K.checkPinForm("pw", "2580", "２５８０"), "");
});

test("pinKey: digits up to 8, delete, clear", () => {
  let d = "";
  for (const k of "123456789") d = K.pinKey(d, k);
  assert.equal(d, "12345678");
  assert.equal(K.pinKey(d, "back"), "1234567");
  assert.equal(K.pinKey("", "back"), "");
  assert.equal(K.pinKey("12", "clear"), "");
  assert.equal(K.pinKey("12", "x"), "12");
  assert.equal(K.pinKey("12", "34"), "12");
});

test("names: spaces, length, duplicates", () => {
  assert.equal(K.cleanName("  Emma　 Lee "), "Emma Lee");
  assert.equal(Array.from(K.cleanName("安".repeat(40))).length, K.NAME_MAX);
  assert.equal(K.cleanName(null), "");
  assert.equal(K.checkName("  ", []), "kids.err.name");
  assert.equal(K.checkName("emma ", ["Emma"]), "kids.err.nameDup");
  assert.equal(K.checkName("小安", ["Emma"]), "");
  assert.equal(K.checkName("小安"), "");
});

test("profileBody: only the given, known fields; switches are real booleans", () => {
  assert.deepEqual(K.profileBody({ id: "a1", music: true }), { id: "a1", music: true });
  assert.deepEqual(K.profileBody({ id: "a1", save: "yes" }), { id: "a1", save: false });
  assert.deepEqual(K.profileBody({ name: " Emma ", avatar: "🐰", lang: "fr", voice: true, pin: "2580" }), { name: "Emma", avatar: "🐰", lang: "auto" });
  assert.deepEqual(K.profileBody({ name: "小安", lang: "zh", music: false, save: true }), { name: "小安", lang: "zh", music: false, save: true });
});

test("parseChild: damaged data is still a locked child without permissions", () => {
  const none = { id: "", name: "", avatar: "", lang: "auto", music: false, save: false };
  for (const bad of ["", "{", "null", "[]", "5", '"x"', undefined, null]) assert.deepEqual(K.parseChild(bad), none, String(bad));
  assert.deepEqual(K.parseChild('{"id":"a1","name":"Emma","avatar":"🐰","lang":"en","music":true,"save":false}'),
    { id: "a1", name: "Emma", avatar: "🐰", lang: "en", music: true, save: false });
  const odd = K.parseChild('{"id":7,"name":"x<b>","lang":"fr","music":"true","save":1,"pin":"2580"}');
  assert.deepEqual(odd, { ...none, name: "x<b>" });      // only true is true; unknown fields are dropped
  assert.deepEqual(K.parseChild({ id: "a1", save: true }), { ...none, id: "a1", save: true });   // an object from GET /api/kids
});

test("pingDue: every 4 minutes, only if the page was used in the last 10 minutes", () => {
  const min = 60000;
  assert.ok(!K.pingDue(3 * min, 3 * min, 0));
  assert.ok(K.pingDue(4 * min, 1 * min, 0));
  assert.ok(K.pingDue(14 * min, 4 * min, 10 * min));
  assert.ok(!K.pingDue(15 * min, 4 * min, 10 * min));
});

test("retrySeconds and countdown", () => {
  assert.equal(K.retrySeconds({ retry_s: 12.2 }), 13);
  assert.equal(K.retrySeconds({ retry_s: 99999 }), 3600);
  for (const bad of [{}, null, { retry_s: 0 }, { retry_s: -4 }, { retry_s: "soon" }]) assert.equal(K.retrySeconds(bad), 30);
  assert.equal(K.countdown(29.2), "0:30");
  assert.equal(K.countdown(59.5), "1:00");
  assert.equal(K.countdown(61), "1:01");
  assert.equal(K.countdown(0), "0:00");
  assert.equal(K.countdown(-3), "0:00");
});

test("leaveResult: only a 2xx answer opens the lock", () => {
  assert.equal(K.leaveResult(200), "ok");
  assert.equal(K.leaveResult(403), "wrong");
  assert.equal(K.leaveResult(429), "wait");
  assert.equal(K.leaveResult(401), "login");
  for (const s of [0, 304, 400, 404, 409, 500, 503]) assert.equal(K.leaveResult(s), "error", s);
});

test("isHomeHash: every other address is sent back Home", () => {
  for (const h of ["", "#", "#/", "#/home", "#home", "#/Home/"]) assert.ok(K.isHomeHash(h), h);
  for (const h of ["#/documents", "#/sections", "#/draw", "#/camera?x=1", "#/homework", "#//"]) assert.ok(!K.isHomeHash(h), h);
});

test("blockedKey: print, save, open, source and mute; typing and undo still work", () => {
  for (const key of ["p", "P", "s", "o", "u"]) {
    assert.ok(K.blockedKey({ key, ctrlKey: true }, false), key);
    assert.ok(K.blockedKey({ key, metaKey: true }, true), key);
  }
  assert.ok(K.blockedKey({ key: "m" }, false));
  assert.ok(!K.blockedKey({ key: "m" }, true));
  for (const e of [{ key: "z", ctrlKey: true }, { key: "5" }, { key: "p" }, { key: "Enter" }, { key: "Tab" }, {}]) assert.ok(!K.blockedKey(e, false), JSON.stringify(e));
});

test("linkAllowed: links inside the page only", () => {
  assert.ok(K.linkAllowed("#/"));
  for (const h of ["/", "/api/docs/1/pdf", "https://www.youtube.com/watch?v=x", "//evil.example", "javascript:alert(1)", "blob:x", "", null]) assert.ok(!K.linkAllowed(h), String(h));
});

test("joinPcm and loudness: recorded frames", () => {
  const pcm = K.joinPcm([Int16Array.of(0, 16384), Int16Array.of(-32768)]);
  assert.deepEqual([...pcm], [0, 0.5, -1]);
  assert.equal(K.loudness(new Float32Array(0)), 0);
  assert.ok(Math.abs(K.loudness(Float32Array.of(0.5, -0.5)) - 0.5) < 1e-6);
});

test("i18n: every string has en and zh, every used key exists, placeholders agree", () => {
  const src = read("kids.js");
  const used = new Set([...src.matchAll(/["'`](kids\.[a-zA-Z0-9.]+)["'`]/g)].map((m) => m[1]));
  for (const k of ["kids.voice.s1", "kids.voice.s2", "kids.voice.s3", "kids.lang.auto", "kids.lang.zh", "kids.lang.en", "kids.music", "kids.musicNote",
    "kids.save", "kids.saveNote", "kids.avatar", "kids.lang", "kids.edit", "kids.delete"]) used.add(k);   // built from parts
  for (const k of used) assert.ok(I.has(k), `missing i18n key ${k}`);
  const vars = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join();
  for (const [k, v] of Object.entries(K.STRINGS)) {
    assert.ok(v.en && v.zh, k);
    assert.ok(used.has(k), `unused string ${k}`);
    assert.equal(vars(v.en), vars(v.zh), k);
    assert.match(v.zh, /[㐀-鿿]/, k);
  }
});

test("the PIN never reaches storage, a URL or the console; no inline styles or HTML strings (CSP)", () => {
  const src = read("kids.js");
  assert.doesNotMatch(src, /localStorage|sessionStorage|document\.cookie|indexedDB/);
  assert.doesNotMatch(src, /console\.(log|info|warn|debug)/);
  assert.doesNotMatch(src, /[?&]pin=|[?&]password=/);
  assert.doesNotMatch(src, /style\s*=\s*["']|setAttribute\(\s*["']style|innerHTML|insertAdjacentHTML/);
});

test("kids.css hides the grown-up interface of index.html from the first paint", () => {
  const css = read("kids.css"), page = read("index.html");
  const rule = css.match(/body\.kids > header\.top[^{]*\{([^}]*)\}/);
  assert.match(rule[1], /display:\s*none\s*!important/);
  for (const sel of ["> header.top", "> footer.privacy", "#chatPanel", "#textForm", "#viewer", "#sectionsRoot", "#settings"]) {
    assert.ok(rule[0].includes(`body.kids ${sel}`), sel);
    const id = sel.startsWith("#") && sel.slice(1);
    assert.ok(id ? page.includes(`id="${id}"`) : /<header class="top">[\s\S]*<footer class="privacy">/.test(page), `${sel} is in index.html`);
  }
});

test("app.js still keeps what Kids mode leaves in the page", () => {
  // #micDotText and #log are written at run time: their parents are hidden, not removed.
  const src = read("kids.js"), app = read("app.js");
  const removed = src.match(/const REMOVE = \[([^\]]*)\]/)[1];
  for (const sel of ["#micDot", "#micDotText", "#log", "#chatPanel", "header.top"]) assert.ok(!removed.includes(`"${sel}"`), sel);
  assert.match(app, /\$\("micDotText"\)/);
});
