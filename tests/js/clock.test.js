"use strict";
// Unit tests for static/clock.js (header clock, always Asia/Taipei, 24-hour).
// Run: $NODE --test tests/js/clock.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const K = require("../../static/clock.js");

test("en and zh formats (Taipei = UTC+8)", () => {
  const d = new Date(Date.UTC(2026, 11, 8, 1, 15));   // 2026-12-08 01:15 UTC = 09:15 Taipei
  assert.equal(K.format(d, "en"), "Tue 8 Dec 2026 09:15");
  assert.equal(K.format(d, "zh"), "2026年12月8日 星期二 09:15");
  assert.equal(K.isoTaipei(d), "2026-12-08T09:15+08:00");
});

test("across midnight UTC: Taipei is already the next day", () => {
  const d = new Date(Date.UTC(2026, 11, 31, 16, 5));  // 2026-12-31 16:05 UTC = 2027-01-01 00:05 Taipei
  assert.equal(K.format(d, "en"), "Fri 1 Jan 2027 00:05");
  assert.equal(K.format(d, "zh"), "2027年1月1日 星期五 00:05");
  const e = new Date(Date.UTC(2026, 11, 8, 15, 59));  // 23:59 Taipei, same day
  assert.equal(K.format(e, "en"), "Tue 8 Dec 2026 23:59");
});

test("24-hour with zero padding; unknown lang -> English", () => {
  const d = new Date(Date.UTC(2026, 2, 4, 23, 7));    // 2026-03-05 07:07 Taipei
  assert.equal(K.format(d, "en"), "Thu 5 Mar 2026 07:07");
  assert.equal(K.format(d, "xx"), "Thu 5 Mar 2026 07:07");
  const noon = new Date(Date.UTC(2026, 5, 1, 4, 0)); // 12:00 Taipei
  assert.equal(K.format(noon, "zh"), "2026年6月1日 星期一 12:00");
  const mid = new Date(Date.UTC(2026, 5, 1, 16, 0)); // 00:00 Taipei (never "24:00")
  assert.match(K.format(mid, "en"), / 00:00$/);
});

test("pieces mark weekday and year (hidden on phones) and join to format()", () => {
  const d = new Date(Date.UTC(2026, 11, 8, 1, 15));
  for (const lang of ["en", "zh"]) {
    const p = K.pieces(d, lang);
    assert.equal(p.map((x) => x.text).join(""), K.format(d, lang));
    assert.ok(p.some((x) => x.cls === "d") && p.some((x) => x.cls === "y"));
    assert.equal(p.filter((x) => !x.cls).map((x) => x.text).join("").trim().endsWith("09:15"), true);
  }
});

test("msToNextMinute", () => {
  assert.equal(K.msToNextMinute(0), 60050);
  assert.equal(K.msToNextMinute(59000), 1050);
  assert.equal(K.msToNextMinute(120001), 59999 + 50);
});
