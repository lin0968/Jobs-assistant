"use strict";
// Unit tests for the pure parts of static/panel.js (settings panel v4). Run: $NODE --test tests/js/panel.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const I = require("../../static/i18n.js");
const P = require("../../static/panel.js");

test("checkPassword: client-side rules", () => {
  assert.equal(P.checkPassword("", "abcdefghij", "abcdefghij"), "vvp.pw.oldEmpty");
  assert.equal(P.checkPassword("old", "short", "short"), "vvp.pw.short");
  assert.equal(P.checkPassword("old", "abcdefghi", "abcdefghi"), "vvp.pw.short");      // 9 characters
  assert.equal(P.checkPassword("old", "abcdefghij", "abcdefghik"), "vvp.pw.mismatch");
  assert.equal(P.checkPassword("abcdefghij", "abcdefghij", "abcdefghij"), "vvp.pw.same");
  assert.equal(P.checkPassword("old", "abcdefghij", "abcdefghij"), "");
  assert.equal(P.checkPassword("old", "a".repeat(72), "a".repeat(72)), "");
  assert.equal(P.checkPassword("old", "a".repeat(73), "a".repeat(73)), "vvp.pw.long");
  const zh = "密".repeat(25);                                                          // 25 chars, 75 bytes
  assert.equal(P.checkPassword("old", zh, zh), "vvp.pw.long");
  assert.equal(P.checkPassword("old", "密".repeat(10), "密".repeat(10)), "");             // 10 chars, 30 bytes
  assert.equal(P.utf8Len("密a"), 4);
});

// Minimal stand-in for the #log list: li.msg.<kind> with span.body.
function fakeLog(items) {
  const lis = items.map(([cls, text]) => ({
    classList: { contains: (c) => cls.split(" ").includes(c) },
    querySelector: (sel) => (sel === ".body" && text !== null ? { textContent: text } : null),
  }));
  return { querySelectorAll: (sel) => (sel === "li.msg" ? lis : []) };
}

test("extractTurns: last 5 user/bot turns, skips system lines, errors and empty bubbles", () => {
  const log = fakeLog([
    ["msg sys", "New chat"], ["msg user", "one"], ["msg bot", "two"], ["msg user", "three"], ["msg bot err", "oops"],
    ["msg bot", " four "], ["msg user", "five"], ["msg bot pending", "six"], ["msg user", "…"], ["msg bot", ""],
    ["msg bot", null],
  ]);
  assert.deepEqual(P.extractTurns(log), [
    { role: "assistant", text: "two" }, { role: "user", text: "three" }, { role: "assistant", text: "four" },
    { role: "user", text: "five" }, { role: "assistant", text: "six" },
  ]);
  assert.deepEqual(P.extractTurns(log, 2), [{ role: "user", text: "five" }, { role: "assistant", text: "six" }]);
  assert.deepEqual(P.extractTurns(null), []);
  const long = P.extractTurns(fakeLog([["msg user", "x".repeat(3000)]]));
  assert.equal(long[0].text.length, 2000);
});

test("app.js still uses the classes extractTurns reads", () => {
  const app = fs.readFileSync(path.join(__dirname, "../../static/app.js"), "utf8");
  assert.match(app, /li\.className = `msg \$\{kind\}`/);
  assert.match(app, /span\.className = "body"/);
  assert.match(app, /addMsg\("user"/);
  assert.match(app, /addMsg\("bot"/);
});

test("nextTabIndex: arrows wrap, Home/End, others ignored", () => {
  assert.equal(P.nextTabIndex(0, "ArrowRight", 6), 1);
  assert.equal(P.nextTabIndex(5, "ArrowRight", 6), 0);
  assert.equal(P.nextTabIndex(0, "ArrowLeft", 6), 5);
  assert.equal(P.nextTabIndex(3, "ArrowDown", 6), 4);
  assert.equal(P.nextTabIndex(3, "ArrowUp", 6), 2);
  assert.equal(P.nextTabIndex(3, "Home", 6), 0);
  assert.equal(P.nextTabIndex(3, "End", 6), 5);
  assert.equal(P.nextTabIndex(3, "Enter", 6), -1);
  assert.equal(P.nextTabIndex(0, "ArrowRight", 0), -1);
});

test("tabs in the contract order; validTab", () => {
  assert.deepEqual(P.TABS, ["settings", "device", "user", "kids", "conversations", "memory", "report"]);
  assert.equal(P.validTab("report"), "report");
  assert.equal(P.validTab("kids"), "kids");
  assert.equal(P.validTab("nope"), "settings");
  assert.equal(P.validTab(null), "settings");
});

test("reportBody and preview", () => {
  const turns = Array.from({ length: 7 }, (_, i) => ({ role: i % 2 ? "assistant" : "user", text: `t${i}` }));
  const b = P.reportBody("weird", "x".repeat(5000), turns);
  assert.equal(b.kind, "feedback");
  assert.equal(b.text.length, 4000);
  assert.equal(b.turns.length, 5);
  assert.equal(b.turns[0].text, "t2");
  assert.equal(P.reportBody("problem", "hi").kind, "problem");
  assert.deepEqual(P.reportBody("problem", "hi").turns, []);
  const pv = P.reportPreview({ kind: "problem", text: "Broken", turns: [{ role: "user", text: "hello" }, { role: "assistant", text: "hi" }] }, "en");
  assert.equal(pv, "[Problem]\nBroken\n\nYou: hello\nAssistant: hi");
  assert.match(P.reportPreview({ kind: "feedback", text: "好", turns: [] }, "zh"), /^\[意見\]\n好$/);
});

test("whoText: display name first, else user name", () => {
  assert.equal(P.whoText({ user: "alice", display_name: "Alice W" }), "Alice W");
  assert.equal(P.whoText({ user: "alice", display_name: "" }), "alice");
  assert.equal(P.whoText(null), "");
});

test("i18n: every panel string has en and zh, and every key the panel uses is registered", () => {
  for (const [k, v] of Object.entries(P.STRINGS)) {
    assert.ok(v.en && v.zh, k);
    assert.ok(I.has(k), k);
  }
  for (const t of P.TABS) assert.ok(I.has(`vvp.tab.${t}`), t);
  const src = fs.readFileSync(path.join(__dirname, "../../static/panel.js"), "utf8");
  const used = new Set([...src.matchAll(/["'`](vvp\.[a-zA-Z0-9.]+)["'`]/g)].map((m) => m[1]));
  for (const k of used) assert.ok(I.has(k), `missing i18n key ${k}`);
  for (const k of ["vvp.lvl.ok", "vvp.lvl.low", "vvp.lvl.none", "vvp.lvl.denied", "vvp.lvl.nodevice", "vvp.lvl.failed"]) {
    assert.ok(I.has(k), k);   // built as `vvp.lvl.${status}`
  }
  assert.ok(I.has("set.title"));
});

test("no inline style attributes in the new page files (CSP style-src 'self')", () => {
  for (const f of ["panel.js", "devices.js", "clock.js"]) {
    const src = fs.readFileSync(path.join(__dirname, "../../static", f), "utf8");
    assert.doesNotMatch(src, /style\s*=\s*["']/, f);
    assert.doesNotMatch(src, /setAttribute\(\s*["']style/, f);
    assert.doesNotMatch(src, /innerHTML/, f);
  }
});
