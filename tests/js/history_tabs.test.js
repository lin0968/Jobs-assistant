"use strict";
// Unit tests for the pure parts of static/history_tabs.js. Run: $NODE --test tests/js/history_tabs.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const H = require("../../static/history_tabs.js");

test("exports the mount functions and helpers", () => {
  for (const k of ["mountConversations", "mountMemory", "formatWhen", "convLabel", "validMemoryText", "t"]) {
    assert.equal(typeof H[k], "function", k);
  }
});

test("t: lookup, zh, en fallback, placeholders", () => {
  assert.equal(H.t("conv.delete", "en"), "Delete");
  assert.equal(H.t("conv.delete", "zh"), "刪除");
  assert.equal(H.t("conv.delete", "fr"), "Delete");
  assert.equal(H.t("conv.delete"), "Delete");
  assert.equal(H.t("no.such.key", "en"), "no.such.key");
  assert.equal(H.t("conv.turns", "en", { n: 3 }), "3 turns");
  assert.equal(H.t("conv.turns", "zh", { n: 3 }), "3 則");
});

test("every string has en and zh", () => {
  for (const [k, v] of Object.entries(H.STRINGS)) {
    assert.ok(v.en && v.zh, k);
  }
});

test("formatWhen: valid and invalid input", () => {
  const s = H.formatWhen("2026-12-12T01:50:00Z", "en");
  assert.equal(typeof s, "string");
  assert.ok(s.length > 0 && s.length < 30, s);
  assert.ok(H.formatWhen("2026-12-12T01:50:00Z", "zh").length > 0);
  assert.equal(H.formatWhen("", "en"), "");
  assert.equal(H.formatWhen("not a date", "en"), "");
  assert.equal(H.formatWhen(null, "en"), "");
  assert.equal(H.formatWhen(42, "en"), "");
});

test("convLabel: date, first line truncated to 60 characters, turns", () => {
  const conv = { id: "a", started_utc: "2026-12-12T01:50:00Z", first: "Hello there\nsecond line", turns: 4 };
  const l = H.convLabel(conv, "en");
  assert.ok(l.startsWith(H.formatWhen(conv.started_utc, "en")), l);
  assert.ok(l.includes("Hello there"), l);
  assert.ok(!l.includes("second line"), l);
  assert.ok(l.endsWith("4 turns"), l);
  const long = H.convLabel({ first: "x".repeat(100), turns: 1 }, "en");
  const mid = long.split(" · ")[0];
  assert.equal(Array.from(mid).length, 60);
  assert.ok(mid.endsWith("…"));
  const zh = H.convLabel({ first: "記".repeat(80), turns: 2 }, "zh");
  assert.equal(Array.from(zh.split(" · ")[0]).length, 60);
  assert.ok(zh.endsWith("2 則"));
  assert.equal(H.convLabel({}, "en"), "0 turns");
  assert.equal(H.convLabel(null, "en"), "0 turns");
});

test("validMemoryText: trims, rejects empty, too long and non-strings", () => {
  assert.equal(H.validMemoryText("  my cat is Mimi  "), "my cat is Mimi");
  assert.equal(H.validMemoryText(""), null);
  assert.equal(H.validMemoryText("   "), null);
  assert.equal(H.validMemoryText(null), null);
  assert.equal(H.validMemoryText(5), null);
  assert.equal(H.validMemoryText("a".repeat(200)), "a".repeat(200));
  assert.equal(H.validMemoryText("a".repeat(201)), null);
  assert.equal(H.validMemoryText("記".repeat(200)), "記".repeat(200));
  assert.equal(H.validMemoryText("abcdef", 5), null);
  assert.equal(H.validMemoryText(" abcde ", 5), "abcde");
});
