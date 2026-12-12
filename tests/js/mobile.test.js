"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const M = require("../../static/mobile.js");

test("makeCap releases the oldest items over the cap", () => {
  const out = [];
  const c = M.makeCap(3, (x) => out.push(x));
  for (let i = 1; i <= 5; i++) c.push(i);
  assert.deepEqual(out, [1, 2]);
  assert.equal(c.size, 3);
});

test("makeCap clear releases everything once; remove does not release", () => {
  const out = [];
  const c = M.makeCap(4, (x) => out.push(x));
  c.push("a"); c.push("b"); c.push("c");
  assert.equal(c.remove("b"), true);
  assert.equal(c.remove("zz"), false);
  c.clear();
  assert.deepEqual(out, ["a", "c"]);
  assert.equal(c.size, 0);
  c.clear();
  assert.deepEqual(out, ["a", "c"]);
});

test("makeCap: a throwing release does not break the list", () => {
  const c = M.makeCap(1, () => { throw new Error("x"); });
  c.push(1); c.push(2);
  assert.equal(c.size, 1);
});

test("makeCap rejects a bad max", () => {
  assert.throws(() => M.makeCap(0, () => {}), RangeError);
  assert.throws(() => M.makeCap(1.5, () => {}), RangeError);
});

test("long session: 500 photos keep at most PHOTO_KEEP alive", () => {
  const live = new Set();
  const c = M.makeCap(M.PHOTO_KEEP, (u) => live.delete(u));
  for (let i = 0; i < 500; i++) { const u = `blob:${i}`; live.add(u); c.push(u); }
  assert.equal(live.size, M.PHOTO_KEEP);
  assert.ok(live.has("blob:499") && !live.has("blob:0"));
});

test("keyboardInset", () => {
  assert.equal(M.keyboardInset(844, 844, 0), 0);
  assert.equal(M.keyboardInset(844, 500, 0), 344);
  assert.equal(M.keyboardInset(844, 800, 0), 0);        // toolbar collapse, not a keyboard
  assert.equal(M.keyboardInset(844, 500, 20), 324);
  assert.equal(M.keyboardInset(NaN, 500), 0);
  assert.equal(M.keyboardInset(500, 844), 0);
});
