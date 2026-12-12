// Vision Voice phone helpers (ui-mobile): a bounded resource list (replay audio, photo previews) and the
// on-screen keyboard height from visualViewport. Loaded as window.VVMobile; exported for Node tests
// (tests/js/mobile.test.js). No DOM access at load time.
"use strict";
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.VVMobile = api;
})(typeof self !== "undefined" ? self : this, function () {
  const REPLAY_KEEP = 6;    // chat turns that keep their decoded reply audio (about 1-3 MB each)
  const PHOTO_KEEP = 8;     // photo previews (object URLs) kept in the chat

  // A first-in-first-out list holding at most `max` items; release(item) runs for every item that falls out
  // (on push over the cap, and on clear()). Keeps long phone sessions at a stable memory size.
  function makeCap(max, release) {
    if (!Number.isInteger(max) || max < 1) throw new RangeError("max must be a positive integer");
    let items = [];
    const drop = (x) => { try { release(x); } catch { /* releasing must never break the page */ } };
    return {
      push(x) { items.push(x); while (items.length > max) drop(items.shift()); return x; },
      remove(x) { const n = items.length; items = items.filter((y) => y !== x); return items.length !== n; },
      clear() { const old = items; items = []; old.forEach(drop); },
      get size() { return items.length; },
      get max() { return max; },
    };
  }

  // Height covered by the on-screen keyboard (px, >= 0): the layout viewport minus the visual viewport's
  // bottom edge. Under 80 px counts as 0 (browser toolbars collapsing, not a keyboard).
  function keyboardInset(layoutHeight, vvHeight, vvOffsetTop = 0) {
    if (![layoutHeight, vvHeight, vvOffsetTop].every(Number.isFinite)) return 0;
    const kb = Math.round(layoutHeight - vvHeight - vvOffsetTop);
    return kb >= 80 ? kb : 0;
  }

  return { makeCap, keyboardInset, REPLAY_KEEP, PHOTO_KEEP };
});
