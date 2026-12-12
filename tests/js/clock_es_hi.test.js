"use strict";
// Spanish / Hindi header clock (docs/handoff/lang-es-hi.md item 3). Run: $NODE --test tests/js/clock_es_hi.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const C = require("../../static/clock.js");

const d = new Date("2026-12-08T01:15:00Z");   // Tue 8 Dec 2026 09:15 in Taipei

test("es/hi use Intl es-ES / hi-IN names, Taipei time, year piece", () => {
  for (const [lang, loc] of [["es", "es-ES"], ["hi", "hi-IN"]]) {
    const s = C.format(d, lang);
    const wd = d.toLocaleDateString(loc, { timeZone: "Asia/Taipei", weekday: "short" });
    const dm = d.toLocaleDateString(loc, { timeZone: "Asia/Taipei", day: "numeric", month: "short" });
    assert.equal(s, `${wd} ${dm} 2026 09:15`, lang);
    const p = C.pieces ? C.pieces(d, lang) : null;
    if (p) assert.deepEqual(p.map((x) => x.cls), ["d", "", "y", ""]);
  }
});

test("en and zh unchanged", () => {
  assert.equal(C.format(d, "en"), "Tue 8 Dec 2026 09:15");
  assert.equal(C.format(d, "zh"), "2026年12月8日 星期二 09:15");
});
