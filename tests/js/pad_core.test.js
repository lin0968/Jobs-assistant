"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const C = require("../../static/pad_core.js");

const PAGE = { w: 1000, h: 1400 }, WIDE = { w: 1400, h: 1000 };
const inside = (b, page) => b.x >= 0 && b.y >= 0 && b.x + b.w <= page.w + 1e-6 && b.y + b.h <= page.h + 1e-6;
const circle = (cx, cy, r, from = 0, to = 2 * Math.PI, n = 90) =>
  Array.from({ length: n + 1 }, (_, i) => ({ x: cx + r * Math.cos(from + (to - from) * i / n), y: cy + r * Math.sin(from + (to - from) * i / n) }));
const rect = (x, y, w, h) => [{ x, y }, { x: x + w, y }, { x: x + w, y: y + h }, { x, y: y + h }, { x, y }];
// the spans as a mask, also checks order, limits and overlaps
function maskOf(res, w, h) {
  const m = new Uint8Array(w * h);
  for (let i = 0; i < res.spans.length; i += 3) {
    const [y, a, b] = res.spans.slice(i, i + 3);
    assert.ok(y >= 0 && y < h && a >= 0 && b > a && b <= w, `span ${y} ${a} ${b}`);
    for (let x = a; x < b; x++) { assert.equal(m[y * w + x], 0, "overlap"); m[y * w + x] = 1; }
  }
  return m;
}
const at = (m, w, x, y) => m[Math.round(y) * w + Math.round(x)];

// ---------------------------------------------------------------- geometry
test("pageFor: short side 1000, long side from the aspect, at most 1.7", () => {
  assert.deepEqual(C.pageFor(768, 1024), { w: 1000, h: 1333 });
  assert.deepEqual(C.pageFor(1024, 768), { w: 1333, h: 1000 });
  assert.deepEqual(C.pageFor(390, 844), { w: 1000, h: 1700 });
  assert.deepEqual(C.pageFor(500, 500), { w: 1000, h: 1000 });
  for (const bad of [[0, 0], [NaN, 5], [-3, 8], [Infinity, 1]]) {
    const p = C.pageFor(...bad);
    assert.ok(p.w >= 1000 && p.w <= 1700 && p.h >= 1000 && p.h <= 1700);
  }
});

test("fit: contains and centres the page", () => {
  assert.deepEqual(C.fit({ w: 1000, h: 1400 }, 500, 1400), { x: 0, y: 350, scale: 0.5 });
  assert.deepEqual(C.fit({ w: 1000, h: 1000 }, 2000, 1000), { x: 500, y: 0, scale: 1 });
  assert.equal(C.fit(PAGE, 0, 0).scale, 0);
});

test("boxesFor: on the page, apart from each other, one picture is big", () => {
  for (const page of [PAGE, WIDE, { w: 1000, h: 1000 }, { w: 1000, h: 1700 }, { w: 1700, h: 1000 }]) {
    for (let n = 1; n <= 3; n++) {
      const b = C.boxesFor(n, page);
      assert.equal(b.length, n);
      b.forEach((x, i) => {
        assert.ok(inside(x, page) && x.w > 200 && x.h > 200, JSON.stringify(x));
        for (const y of b.slice(i + 1)) assert.ok(x.x + x.w <= y.x || x.y + x.h <= y.y);
      });
    }
    const [one] = C.boxesFor(1, page), [pic] = [C.bounds(C.place([[[0, 255, 255, 0], [0, 0, 255, 255]]], one))];
    assert.ok(pic.w >= 740 && pic.w <= 800 && inside(pic, page));
    assert.ok(Math.abs(pic.x + pic.w / 2 - page.w / 2) < 1 && Math.abs(pic.y + pic.h / 2 - page.h / 2) < 1);
  }
  assert.ok(C.boxesFor(2, PAGE)[1].y > C.boxesFor(2, PAGE)[0].y);      // portrait: stacked
  assert.ok(C.boxesFor(2, WIDE)[1].x > C.boxesFor(2, WIDE)[0].x);      // landscape: side by side
  assert.equal(C.boxesFor(9, PAGE).length, 3);
  assert.equal(C.boxesFor(NaN, PAGE).length, 1);
});

test("freeBox: on the page, 0.35-0.45 of the short side, away from the picture", () => {
  for (const page of [PAGE, WIDE, { w: 1000, h: 1000 }]) {
    const used = { x: page.w / 2 - 300, y: page.h / 2 - 300, w: 600, h: 600 };
    const b = C.freeBox(page, [used]);
    assert.ok(inside(b, page) && b.w >= 349 && b.w <= 451 && b.w === b.h);
    const ox = Math.max(0, Math.min(b.x + b.w, used.x + 600) - Math.max(b.x, used.x));
    const oy = Math.max(0, Math.min(b.y + b.h, used.y + 600) - Math.max(b.y, used.y));
    assert.ok(ox * oy < 0.28 * b.w * b.h, JSON.stringify(b));
    const c = C.freeBox(page, [used, b]);
    assert.ok(Math.abs(c.x - b.x) + Math.abs(c.y - b.y) > 100);
  }
  assert.ok(inside(C.freeBox(PAGE, []), PAGE));
  assert.ok(inside(C.freeBox(PAGE, [null, { x: NaN }]), PAGE));
});

test("place: aspect kept, centred, flat and tiny doodles work", () => {
  const box = { x: 100, y: 200, w: 800, h: 600 };
  const [p] = C.place([[[0, 255], [0, 127]]], box);
  assert.ok(Math.abs((p[1].x - p[0].x) / (p[1].y - p[0].y) - 255 / 127) < 1e-9);
  const b = C.bounds([p]);
  assert.ok(Math.abs(b.x + b.w / 2 - 500) < 1e-9 && Math.abs(b.y + b.h / 2 - 500) < 1e-9 && b.w <= 800.001 && b.h <= 600.001);
  const flat = C.bounds(C.place([[[0, 255], [40, 40]]], box));
  assert.deepEqual([flat.x, flat.y, flat.w, flat.h], [100, 500, 800, 0]);
  assert.deepEqual(C.place([[[7], [9]]], box).map((s) => s.map((q) => [q.x, q.y])), [[[500, 500]]]);
  assert.deepEqual(C.place([], box), []);
  assert.deepEqual(C.place([[[], []], [[1, NaN], [2, 3]]], box).length, 1);
});

// ---------------------------------------------------------------- lines
const ends = (s) => [[s[0].x0, s[0].y0], [s.at(-1).x1, s.at(-1).y1]];

test("smooth: continuous, keeps both ends, stays inside the corner points", () => {
  const pts = circle(500, 500, 300, 0, 5, 12), s = C.smooth(pts);
  assert.deepEqual(ends(s), [[pts[0].x, pts[0].y], [pts.at(-1).x, pts.at(-1).y]]);
  for (let i = 1; i < s.length; i++) assert.ok(s[i].x0 === s[i - 1].x1 && s[i].y0 === s[i - 1].y1);
  for (const p of C.flatten(s)) assert.ok(Math.hypot(p.x - 500, p.y - 500) <= 300 + 1e-6);
});

test("smooth: a roof and a star keep their corners, a small circle is round", () => {
  const passes = (s, p) => s.some((q) => Math.hypot(q.x1 - p.x, q.y1 - p.y) < 1e-6);
  const roof = [{ x: 100, y: 500 }, { x: 400, y: 200 }, { x: 700, y: 500 }];
  assert.ok(passes(C.smooth(roof), roof[1]));
  const star = Array.from({ length: 6 }, (_, i) => ({ x: 500 + 300 * Math.sin(i * 4 * Math.PI / 5), y: 500 - 300 * Math.cos(i * 4 * Math.PI / 5) }));
  for (const p of star) assert.ok(passes(C.smooth(star), p) || p === star[0]);
  const eye = circle(300, 300, 25, 0, 2 * Math.PI, 6);          // a circle of 8 doodle units with 6 corners
  assert.ok(!passes(C.smooth(eye), eye[2]));
});

test("smooth: a dot gives one visible segment, nonsense gives nothing", () => {
  assert.deepEqual(C.smooth([{ x: 5, y: 6 }]), [{ x0: 5, y0: 6, cx: 5, cy: 6, x1: 5, y1: 6 }]);
  assert.equal(C.smooth([{ x: 5, y: 6 }, { x: 5, y: 6 }]).length, 1);
  assert.deepEqual(C.smooth([]), []);
  assert.deepEqual(C.smooth([{ x: NaN, y: 1 }]), []);
});

// ---------------------------------------------------------------- animation
const line = (...xy) => Array.from({ length: xy.length / 2 }, (_, i) => ({ x: xy[2 * i], y: xy[2 * i + 1] }));

test("timeline: constant speed, pauses, clamped total", () => {
  const tl = C.timeline([line(0, 0, 1100, 0), line(0, 0, 0, 2200)]);
  assert.deepEqual(tl, { total: 3160, strokes: [{ start: 0, end: 1000 }, { start: 1160, end: 3160 }] });
  assert.equal(C.timeline([line(0, 0, 100, 0)]).total, 1500);
  const long = C.timeline(Array.from({ length: 30 }, () => line(0, 0, 900, 0)));
  assert.equal(long.total, 6500);
  assert.equal(long.strokes.at(-1).end, 6500);
  assert.ok(long.strokes.every((s, i) => s.end > s.start && (i === 0 || s.start > long.strokes[i - 1].end)));
  assert.deepEqual(C.timeline([]), { total: 0, strokes: [] });
  assert.ok(C.timeline([line(5, 5)]).strokes[0].end > 0);                // a dot also takes a moment
});

test("visibleAt and partial: smooth, complete at the end", () => {
  const strokes = [line(0, 0, 1100, 0), line(0, 0, 0, 1100, 1100, 1100)], tl = C.timeline(strokes);
  assert.deepEqual(C.visibleAt(tl, 0), []);
  assert.deepEqual(C.visibleAt(tl, 500), [{ i: 0, frac: 0.5 }]);
  assert.deepEqual(C.visibleAt(tl, 1080), [{ i: 0, frac: 1 }]);          // the pause
  assert.deepEqual(C.visibleAt(tl, tl.total), [{ i: 0, frac: 1 }, { i: 1, frac: 1 }]);
  assert.deepEqual(C.visibleAt(tl, 1e9), [{ i: 0, frac: 1 }, { i: 1, frac: 1 }]);
  assert.deepEqual(C.partial(strokes[0], 0.25), line(0, 0, 275, 0));
  assert.deepEqual(C.partial(strokes[1], 0.75), line(0, 0, 0, 1100, 550, 1100));
  assert.equal(C.partial(strokes[1], 1), strokes[1]);
  assert.deepEqual(C.partial(strokes[1], 0), []);
  assert.deepEqual(C.partial(line(5, 5), 0.2), line(5, 5));
  let last = -1;
  for (let ms = 0; ms <= tl.total; ms += 16) {
    let sum = 0;
    for (const v of C.visibleAt(tl, ms)) { const p = C.partial(strokes[v.i], v.frac); for (let i = 1; i < p.length; i++) sum += Math.hypot(p[i].x - p[i - 1].x, p[i].y - p[i - 1].y); }
    assert.ok(sum >= last - 1e-6 && sum - Math.max(0, last) < 1100 * 0.017 + 1e-6);
    last = sum;
  }
});

// ---------------------------------------------------------------- document
const item = (word = "cat") => ({ word, label: { en: word, zh: "貓" }, id: "123", strokes: [[[0, 255, 100], [0, 10, 255]], [[40], [50]]], box: { x: 110, y: 310, w: 780, h: 780 } });
const stroke = (tool = "brush", color = "#e53935") => ({ t: "stroke", tool, color, size: 20, pts: [10, 10, 60.25, 80, 100, 100] });
const fillOp = () => ({ t: "fill", x: 5, y: 5, color: "#00ff00", spans: Int32Array.from([0, 0, 10, 1, 2, 9, 1, 12, 14, 7, 0, 1000]) });

test("doc: undo and redo across page, strokes, fills and clear", () => {
  const d = C.createDoc(PAGE);
  assert.ok(!d.canUndo() && !d.canRedo() && !d.dirty() && d.undo() === null && d.redo() === null);
  d.push({ t: "page", items: [item()] });
  assert.ok(d.canUndo() && !d.dirty());
  d.push(stroke()); d.push(fillOp());
  assert.ok(d.dirty());
  d.push({ t: "page", items: [item("dog")] });
  assert.deepEqual(d.items().map((i) => i.word), ["dog"]);
  assert.equal(d.ops().length, 1);
  assert.ok(!d.dirty());
  d.push({ t: "add", items: [item("sun")] });
  assert.deepEqual(d.items().map((i) => i.word), ["dog", "sun"]);
  assert.equal(d.pageOp().items[0].word, "dog");
  d.push({ t: "clear" });
  assert.deepEqual([d.ops(), d.items(), d.dirty(), d.pageOp()], [[], [], false, null]);
  d.push(stroke());
  assert.ok(d.dirty() && d.ops().length === 1);
  for (let i = 0; i < 4; i++) d.undo();
  assert.deepEqual(d.ops().map((o) => o.t), ["page", "stroke", "fill"]);
  assert.deepEqual(d.items().map((i) => i.word), ["cat"]);
  d.redo();
  assert.deepEqual(d.items().map((i) => i.word), ["dog"]);
  d.push(stroke("pen"));                                                 // a new op drops the redo tail
  assert.ok(!d.canRedo() && d.redo() === null);
  assert.deepEqual(d.ops().map((o) => o.t), ["page", "stroke"]);
  assert.throws(() => d.push({ t: "script" }));
});

test("doc: saved and loaded again, spans stay exact and small", () => {
  const d = C.createDoc(PAGE);
  d.push({ t: "page", items: [item("dog")] });
  d.push(stroke());
  d.push({ t: "page", items: [item()] });
  d.push(stroke()); d.push(stroke("eraser")); d.push(fillOp()); d.push(stroke("pen")); d.undo();
  const text = JSON.stringify(d), e = C.createDoc.fromJSON(JSON.parse(text));
  assert.ok(!text.includes("dog"));                                      // only what is on the page is saved
  assert.deepEqual(e.page, PAGE);
  assert.deepEqual(e.ops().map((o) => o.t), ["page", "stroke", "stroke", "fill"]);
  assert.deepEqual(e.ops()[3].spans, fillOp().spans);
  assert.deepEqual(e.ops()[1].pts, [10, 10, 60.3, 80, 100, 100]);
  assert.deepEqual(e.items(), [item()]);
  assert.deepEqual(JSON.parse(JSON.stringify(e)), JSON.parse(text));
  assert.equal(C.createDoc.fromJSON(text).size, 4);
});

test("doc: hostile saved files are refused", () => {
  const ok = () => { const d = C.createDoc(PAGE); d.push({ t: "page", items: [item()] }); d.push(stroke()); d.push(fillOp()); return JSON.parse(JSON.stringify(d)); };
  assert.equal(C.fromJSON(ok()).size, 3);
  const cases = {
    "no object": () => null, "a number": () => 5, "bad text": () => "{", "no ops": () => ({ v: 1, page: PAGE }),
    "other version": (j) => ({ ...j, v: 2 }),
    "huge page": (j) => ({ ...j, page: { w: 1e6, h: 1e6 } }), "page text": (j) => ({ ...j, page: { w: "1000", h: 1000 } }),
    "unknown op": (j) => { j.ops.push({ t: "eval" }); return j; }, "prototype op": (j) => { j.ops.push({ t: "constructor" }); return j; },
    "null op": (j) => { j.ops.push(null); return j; }, "too many ops": (j) => { j.ops = Array(5001).fill({ t: "clear" }); return j; },
    "bad colour": (j) => { j.ops[1].color = "url(javascript:1)"; return j; }, "bad tool": (j) => { j.ops[1].tool = "laser"; return j; },
    "big size": (j) => { j.ops[1].size = 1e9; return j; }, "NaN size": (j) => { j.ops[1].size = null; return j; },
    "odd points": (j) => { j.ops[1].pts.pop(); return j; }, "text points": (j) => { j.ops[1].pts[0] = "1"; return j; },
    "far points": (j) => { j.ops[1].pts[0] = 1e300; return j; }, "many points": (j) => { j.ops[1].pts = Array(40002).fill(1); return j; },
    "bad spans": (j) => { j.ops[2].spans = "!!"; return j; }, "span list": (j) => { j.ops[2].spans = [0, 0, 5]; return j; },
    "spans off the page": (j) => { j.ops[2].spans = C.createDoc(PAGE) && "gggggggB"; return j; },
    "fill off the page": (j) => { j.ops[2].x = -5; return j; },
    "no items": (j) => { delete j.ops[0].items; return j; }, "many items": (j) => { j.ops[0].items = Array(50).fill(item()); return j; },
    "bad box": (j) => { j.ops[0].items[0].box = { x: 0, y: 0, w: 1e12, h: 1 }; return j; },
    "bad strokes": (j) => { j.ops[0].items[0].strokes = [[[1, 2], [1]]]; return j; },
    "stroke text": (j) => { j.ops[0].items[0].strokes[0][0][0] = "<img>"; return j; },
    "long word": (j) => { j.ops[0].items[0].word = "x".repeat(5000); return j; },
  };
  for (const [name, change] of Object.entries(cases)) assert.throws(() => C.fromJSON(change(ok())), undefined, name);
  const j = ok();                                                        // extra keys do not survive
  j.ops[0].items[0].evil = "<script>"; j.ops[0].items[0].label.onclick = "x"; j.ops[1].extra = 1; j.extra = 1;
  const t = JSON.stringify(C.fromJSON(j));
  assert.ok(!/evil|onclick|extra/.test(t));
});

// ---------------------------------------------------------------- fill
const W = 600, H = 800;
const draw = (...polys) => C.rasterLines(polys, W, H, 8);

test("rasterLines: thickness, dots, cut at the page border", () => {
  const m = C.rasterLines([line(100, 100, 200, 100), line(300, 300), [400, 400, 400, 450], line(-50, 10, 900, 10)], W, H, 8);
  let col = 0, dot = 0;
  for (let y = 0; y < H; y++) { col += y > 50 ? m[y * W + 150] : 0; for (let x = 250; x < 350; x++) dot += y > 250 && y < 350 ? m[y * W + x] : 0; }
  assert.equal(col, 8);
  assert.ok(Math.abs(dot - Math.PI * 16) < 8, dot);
  assert.ok(at(m, W, 400, 425) && !at(m, W, 406, 425) && m[10 * W] && m[10 * W + W - 1]);
});

test("fill: a closed circle, to the middle of the line and no further", () => {
  const r = C.fill({ w: W, h: H, lines: draw(circle(300, 400, 150)), x: 300, y: 400 }), m = maskOf(r, W, H);
  assert.equal(r.background, false);
  for (let a = 0; a < 6.28; a += 0.05) {
    assert.ok(at(m, W, 300 + 145 * Math.cos(a), 400 + 145 * Math.sin(a)), "white halo");
    assert.ok(!at(m, W, 300 + 155 * Math.cos(a), 400 + 155 * Math.sin(a)), "behind the line");
  }
  assert.equal(r.area, m.reduce((s, v) => s + v, 0));
});

test("fill: gaps are closed, from inside and from outside", () => {
  for (const gap of [4, 12, 24, 36]) {
    const a = (gap + 8) / 150, lines = draw(circle(300, 400, 150, a / 2, 2 * Math.PI - a / 2));
    const inner = C.fill({ w: W, h: H, lines, x: 280, y: 420 }), outer = C.fill({ w: W, h: H, lines, x: 30, y: 30 });
    assert.ok(!inner.background && Math.abs(inner.area - Math.PI * 150 * 150) < 3500, `gap ${gap}: ${inner.area}`);
    assert.ok(outer.background && !at(maskOf(outer, W, H), W, 300, 400), `gap ${gap}`);
    assert.ok(at(maskOf(outer, W, H), W, 590, 790));
  }
});

test("fill: a tap on the line, a tiny eye, corners, the page border", () => {
  const lines = draw(circle(300, 400, 150), circle(260, 370, 12), rect(40, 40, 100, 60));
  const onLine = C.fill({ w: W, h: H, lines, x: 449, y: 400 });
  assert.ok(onLine && !onLine.background);
  const eye = C.fill({ w: W, h: H, lines, x: 260, y: 370 });
  assert.ok(!eye.background && eye.area < 700 && eye.area > 200, eye.area);
  const body = maskOf(C.fill({ w: W, h: H, lines, x: 330, y: 430 }), W, H);
  assert.ok(!at(body, W, 260, 370) && at(body, W, 260, 355));            // the eye stays free
  const box = maskOf(C.fill({ w: W, h: H, lines, x: 90, y: 70 }), W, H);
  assert.ok(at(box, W, 45, 45) && at(box, W, 135, 95));
  assert.equal(C.fill({ w: W, h: H, lines, x: -5, y: 10 }), null);
  assert.equal(C.fill({ w: W, h: H, lines, x: NaN, y: 10 }), null);
  assert.equal(C.fill({ w: W, h: H, lines: new Uint8Array(W * H), x: 5, y: 10 }).area, W * H);
});

test("fill: shapes open on one side are closed by an invisible straight wall", () => {
  const arc = (r) => circle(300, 600, r, Math.PI, 2 * Math.PI, 60);
  const rainbow = [arc(250), arc(180), arc(110)], lines = draw(...rainbow), opt = { w: W, h: H, lines, strokes: [rainbow] };
  assert.ok(C.fill({ w: W, h: H, lines, x: 300, y: 385 }).background);        // without the strokes nobody knows
  const band = C.fill({ ...opt, x: 300, y: 385 }), m = maskOf(band, W, H);
  assert.ok(!band.background && at(m, W, 85, 590) && at(m, W, 515, 590) && !at(m, W, 300, 450) && !at(m, W, 300, 640));
  assert.ok(Math.abs(band.area - Math.PI / 2 * (250 * 250 - 180 * 180)) < 4000, band.area);
  const under = C.fill({ ...opt, x: 300, y: 560 });
  assert.ok(!under.background && under.area < 25000);
  for (const [x, y] of [[300, 700], [20, 20], [590, 590], [300, 630]]) assert.ok(C.fill({ ...opt, x, y }).background, `${x},${y}`);

  const trunk = [circle(300, 250, 120), line(270, 360, 260, 600), line(330, 360, 340, 600)], tree = { w: W, h: H, lines: draw(...trunk), strokes: [trunk] };
  const t = C.fill({ ...tree, x: 300, y: 500 });
  assert.ok(!t.background && t.area > 12000 && t.area < 20000, t.area);
  assert.ok(C.fill({ ...tree, x: 150, y: 500 }).background);
  const flat = [[100, 500, 300, 200, 500, 500]], peak = C.fill({ w: W, h: H, lines: draw(...flat), strokes: [flat], x: 300, y: 400 });
  assert.ok(!peak.background && peak.area < 62000);                            // polylines may be flat lists as well
});

test("fill: a band is closed although the feet of its arcs end at different heights", () => {
  const arc = (r, up) => [{ x: 300 - r, y: 560 + up }, ...circle(300, 500, r, Math.PI, 2 * Math.PI, 60), { x: 300 + r, y: 600 - up }];
  const arcs = [arc(250, 0), arc(170, 40), arc(100, 10)], opt = { w: W, h: H, lines: draw(...arcs), strokes: [arcs] };
  for (const y of [290, 365]) {
    const r = C.fill({ ...opt, x: 300, y });
    assert.ok(!r.background && r.area < 80000, `${y}: ${r.area}`);
  }
  assert.ok(C.fill({ ...opt, x: 300, y: 700 }).background);
});

test("fill: a ring painted with the brush holds the colour too, even with a gap", () => {
  const lines = new Uint8Array(W * H), paint = new Uint32Array(W * H), blue = C.colorKey("#0000ff");
  C.rasterLines([circle(300, 400, 120, 0.15, 6.2)], W, H, 24).forEach((v, i) => { if (v) paint[i] = blue; });
  const r = C.fill({ w: W, h: H, lines, paint, x: 300, y: 400 }), m = maskOf(r, W, H);
  assert.ok(!r.background && r.area < Math.PI * 125 * 125 && !at(m, W, 300, 100));
  const out = C.fill({ w: W, h: H, lines, paint, x: 50, y: 50 });
  assert.ok(out.background && !at(maskOf(out, W, H), W, 300, 400));
});

test("fill: between sun rays is sky, not a closed area", () => {
  const ray = (a) => line(300 + 110 * Math.cos(a), 400 + 110 * Math.sin(a), 300 + 200 * Math.cos(a), 400 + 200 * Math.sin(a));
  const sun = [circle(300, 400, 100), ...Array.from({ length: 10 }, (_, i) => ray(i * Math.PI / 5))];
  const r = C.fill({ w: W, h: H, lines: draw(...sun), strokes: [sun], x: 300 + 160 * Math.cos(0.3), y: 400 + 160 * Math.sin(0.3) });
  assert.ok(r.background && r.area > 300000);
});

test("fill: recolours a filled area and stops at other colours", () => {
  const lines = draw(circle(300, 400, 150)), paint = new Uint32Array(W * H), first = C.fill({ w: W, h: H, lines, x: 300, y: 400 });
  const red = C.colorKey("#ff0000"), m = maskOf(first, W, H);
  for (let i = 0; i < m.length; i++) if (m[i]) paint[i] = red;
  const again = C.fill({ w: W, h: H, lines, paint, x: 310, y: 380 });
  assert.deepEqual(again.spans, first.spans);
  C.rasterLines([line(300, 200, 300, 600)], W, H, 20).forEach((v, i) => { if (v) paint[i] = C.colorKey("#0000ff"); });
  const left = C.fill({ w: W, h: H, lines, paint, x: 200, y: 400 }), lm = maskOf(left, W, H);
  assert.ok(at(lm, W, 280, 400) && !at(lm, W, 320, 400) && !at(lm, W, 300, 400));
});

test("rasterOps: both masks from the document", () => {
  const d = C.createDoc({ w: W, h: H });
  d.push({ t: "page", items: [{ ...item(), box: { x: 100, y: 100, w: 400, h: 400 } }] });
  d.push({ t: "stroke", tool: "brush", color: "#112233", size: 30, pts: [50, 700, 500, 700] });
  d.push({ t: "stroke", tool: "pen", color: "#000000", size: 8, pts: [50, 600, 500, 600] });
  d.push({ t: "stroke", tool: "eraser", color: null, size: 40, pts: [300, 50, 300, 790] });
  const { lines, paint, strokes } = C.rasterOps(d.ops(), W, H);
  assert.deepEqual(strokes.map((g) => g.length), [2, 1]);                // the doodle and the child's own pen lines
  assert.ok(at(lines, W, 100, 600) && !at(lines, W, 300, 600) && at(lines, W, 103, 103));
  assert.equal(at(paint, W, 100, 700), C.colorKey("#112233"));
  assert.equal(at(paint, W, 300, 700), 0);
});

test("fill: fast enough on a full page", () => {
  const w = 1000, h = 1600, lines = C.rasterLines([circle(500, 800, 380, 0.1, 6.2), circle(400, 700, 30), circle(600, 700, 30)], w, h, 8);
  C.fill({ w, h, lines, x: 500, y: 800 });
  const t = process.hrtime.bigint();
  for (let i = 0; i < 4; i++) { C.fill({ w, h, lines, x: 500, y: 800 }); C.fill({ w, h, lines, x: 20, y: 20 }); }
  const ms = Number(process.hrtime.bigint() - t) / 8e6;
  assert.ok(ms < 1500, `${ms} ms`);                                      // the target is 120; CI machines are slower
});
