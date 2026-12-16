// Kids drawing pad, pure logic (contract C5): page geometry, placing and smoothing doodles, the drawing animation,
// the undoable document and the fill tool with gap closing. Loaded as window.VVPadCore; exported for Node tests
// (tests/js/pad_core.test.js). No DOM access. All coordinates are page units (short side 1000).
//
// Notes for the page (additions to C5 are marked +):
//  * spans: Int32Array of [y, x0, x1) triples, x1 is EXCLUSIVE: rect(x0, y, x1 - x0, 1). Put all rects of one fill into ONE path
//    and fill it once (or paint them 1:1 into a page-size canvas), else a scaled canvas shows hairlines between the rows.
//  + flatten(segments, step = 5) -> [{x,y},…]: the smoothed line as a dense polyline. Animate that one, so that the line never
//    moves behind the pencil: dense = placed.map(s => flatten(smooth(s))); tl = timeline(dense); partial(dense[i], frac).
//  + rasterLines(polylines, w, h, width, out?) -> Uint8Array mask (1 = line); a polyline is [{x,y},…] or [x,y,x,y,…].
//  + rasterOps(ops, w, h) -> {lines, paint}: both masks for fill() straight from doc.ops(), without reading a canvas back.
//  + bounds(placed) -> {x,y,w,h}: the real extent of placed strokes, better than the item's box for freeBox().
//  + createDoc.fromJSON(json) (also api.fromJSON) throws an Error when the saved drawing is not valid.
//  + doc.page, doc.pageOp() (the last page op or null), doc.size (number of ops), INK (line width of the doodle).
"use strict";
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.VVPadCore = api;
})(typeof self !== "undefined" ? self : this, function () {
  const SHORT = 1000, MAX_ASPECT = 1.7, INK = 8;
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  const num = Number.isFinite;

  // ---------------------------------------------------------------- page geometry
  function pageFor(cssW, cssH) {
    const w = num(cssW) && cssW > 0 ? cssW : 1, h = num(cssH) && cssH > 0 ? cssH : 1;
    const long = Math.round(SHORT * clamp(Math.max(w, h) / Math.min(w, h), 1, MAX_ASPECT));
    return w > h ? { w: long, h: SHORT } : { w: SHORT, h: long };
  }

  function fit(page, cssW, cssH) {
    const scale = Math.max(0, Math.min(cssW / page.w, cssH / page.h)) || 0;
    return { x: (cssW - page.w * scale) / 2, y: (cssH - page.h * scale) / 2, scale };
  }

  function boxesFor(n, page) {
    n = clamp(Math.round(n) || 1, 1, 3);
    const s = Math.min(page.w, page.h), tall = page.h >= page.w, long = Math.max(page.w, page.h);
    const across = n === 1 ? 0.78 * s : 0.8 * s, gap = 0.06 * s, edge = 0.08 * s;
    const len = n === 1 ? Math.min(0.8 * long, 1.2 * across) : Math.min(across, (long - 2 * edge - (n - 1) * gap) / n);
    const start = (long - n * len - (n - 1) * gap) / 2, side = (s - across) / 2;
    return Array.from({ length: n }, (_, i) => {
      const a = start + i * (len + gap);
      return tall ? { x: side, y: a, w: across, h: len } : { x: a, y: side, w: len, h: across };
    });
  }

  const overlap = (a, b) => Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) *
    Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));

  // The emptiest place for one more picture; a smaller box only when it avoids the others clearly better.
  function freeBox(page, usedBoxes) {
    const used = (usedBoxes || []).filter((b) => b && [b.x, b.y, b.w, b.h].every(num));
    const s = Math.min(page.w, page.h), edge = 0.03 * s;
    let best = null, bestScore = Infinity;
    for (const k of [0.45, 0.4, 0.35]) {
      const d = k * s, nx = 12, ny = 12;
      for (let j = 0; j <= ny; j++) for (let i = 0; i <= nx; i++) {
        const b = { x: edge + (page.w - d - 2 * edge) * i / nx, y: edge + (page.h - d - 2 * edge) * j / ny, w: d, h: d };
        let score = (0.45 - k) * 0.8;
        for (const u of used) score += overlap(b, u) / (d * d);
        // ties: the upper half first (sun, cloud, bird), then the middle of the free strip
        score += 0.02 * j / ny + 0.004 * Math.abs(i / nx - 0.5);
        if (score < bestScore - 1e-9) { bestScore = score; best = b; }
      }
    }
    return best;
  }

  // ---------------------------------------------------------------- doodles
  // [[x…],[y…]] strokes in 0–255 -> points in page units; the array of a stroke remembers the scale (.unit) for smooth().
  function place(strokes, box) {
    const list = (strokes || []).map((s) => {
      const xs = (s && s[0]) || [], ys = (s && s[1]) || [], pts = [];
      for (let i = 0; i < Math.min(xs.length, ys.length); i++) if (num(xs[i]) && num(ys[i])) pts.push({ x: xs[i], y: ys[i] });
      return pts;
    }).filter((p) => p.length);
    const b = bounds(list);
    if (!b) return [];
    const unit = b.w || b.h ? Math.min(b.w ? box.w / b.w : Infinity, b.h ? box.h / b.h : Infinity) : 1;
    const ox = box.x + (box.w - b.w * unit) / 2 - b.x * unit, oy = box.y + (box.h - b.h * unit) / 2 - b.y * unit;
    return list.map((p) => tag(p.map((q) => ({ x: ox + q.x * unit, y: oy + q.y * unit })), unit));
  }

  const tag = (pts, unit) => Object.defineProperty(pts, "unit", { value: unit, configurable: true });

  function bounds(placed) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const s of placed || []) for (const p of s) {
      x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x); y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y);
    }
    return x1 >= x0 ? { x: x0, y: y0, w: x1 - x0, h: y1 - y0 } : null;
  }

  const dist = (a, b) => Math.hypot(b.x - a.x, b.y - a.y);

  // Quadratic segments through the midpoints: rounded, inside the corner points (no overshoot). A real corner stays sharp.
  // Quick, Draw! lines are simplified with a tolerance of 2 of 255 units, so a small circle also has turns of 60–80°: a turn is
  // a real corner only when a curve through it would have left that tolerance.
  function smooth(points) {
    const p = (points || []).filter((q, i, a) => num(q.x) && num(q.y) && (i === 0 || q.x !== a[i - 1].x || q.y !== a[i - 1].y));
    const n = p.length, out = [], tol = 2.6 * clamp((points && points.unit) || 3, 0.5, 4);
    const seg = (a, c, b) => out.push({ x0: a.x, y0: a.y, cx: c.x, cy: c.y, x1: b.x, y1: b.y });
    const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
    if (!n) return out;
    if (n === 1) { seg(p[0], p[0], p[0]); return out; }
    const corner = (i) => {
      const a = p[i - 1], b = p[i], c = p[i + 1], l1 = dist(a, b), l2 = dist(b, c);
      const turn = Math.acos(clamp(((b.x - a.x) * (c.x - b.x) + (b.y - a.y) * (c.y - b.y)) / (l1 * l2), -1, 1));
      return turn > Math.PI / 3 && Math.min(l1, l2) / 2 * Math.tan(turn / 4) > tol || turn > 2.4;
    };
    const closed = n > 3 && dist(p[0], p[n - 1]) < 1e-6;
    let at = p[0];
    for (let i = 1; i < n - 1; i++) {
      if (corner(i)) { seg(at, mid(at, p[i]), p[i]); at = p[i]; continue; }
      if (i === 1 && !closed) { const m = mid(p[0], p[1]); seg(at, mid(at, m), m); at = m; }
      const m = mid(p[i], p[i + 1]);
      seg(at, p[i], m);
      at = m;
    }
    seg(at, mid(at, p[n - 1]), p[n - 1]);
    return out;
  }

  function flatten(segments, step = 5) {
    const out = [];
    for (const s of segments || []) {
      if (!out.length) out.push({ x: s.x0, y: s.y0 });
      const len = Math.hypot(s.cx - s.x0, s.cy - s.y0) + Math.hypot(s.x1 - s.cx, s.y1 - s.cy);
      const bend = Math.abs((s.cx - s.x0) * (s.y1 - s.y0) - (s.cy - s.y0) * (s.x1 - s.x0));
      const k = bend < 1e-3 * len * len ? 1 : clamp(Math.ceil(len / step), 1, 64);
      if (len > 0) for (let i = 1; i <= k; i++) {
        const t = i / k, u = 1 - t;
        out.push({ x: u * u * s.x0 + 2 * u * t * s.cx + t * t * s.x1, y: u * u * s.y0 + 2 * u * t * s.cy + t * t * s.y1 });
      }
    }
    return out;
  }

  // ---------------------------------------------------------------- animation
  const lengthOf = (pts) => { let l = 0; for (let i = 1; i < pts.length; i++) l += dist(pts[i - 1], pts[i]); return l; };

  function timeline(placed, { unitsPerSec = 1100, pauseMs = 160, minMs = 1500, maxMs = 6500 } = {}) {
    const ms = (placed || []).map((s) => Math.max(90, lengthOf(s) / unitsPerSec * 1000));
    if (!ms.length) return { total: 0, strokes: [] };
    const draw = ms.reduce((a, b) => a + b, 0);
    const pause = ms.length > 1 ? Math.min(pauseMs, 0.5 * draw / (ms.length - 1)) : 0;
    const raw = draw + pause * (ms.length - 1), total = clamp(raw, minMs, maxMs), k = total / raw;
    let t = 0;
    const strokes = ms.map((d) => { const s = { start: t * k, end: (t + d) * k }; t += d + pause; return s; });
    strokes[strokes.length - 1].end = total;
    return { total, strokes };
  }

  // Strokes that are (partly) on the page after ms; everything is complete at ms >= total.
  function visibleAt(tl, ms) {
    const out = [];
    tl.strokes.forEach((s, i) => {
      if (ms >= tl.total || ms >= s.end) out.push({ i, frac: 1 });
      else if (ms > s.start) out.push({ i, frac: (ms - s.start) / (s.end - s.start) });
    });
    return out;
  }

  function partial(points, frac) {
    if (!(frac > 0) || !points.length) return [];
    if (frac >= 1 || points.length === 1) return points;
    let left = lengthOf(points) * frac;
    const out = [points[0]];
    for (let i = 1; i < points.length; i++) {
      const a = points[i - 1], b = points[i], l = dist(a, b);
      if (l >= left) { const t = l ? left / l : 1; out.push({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t }); break; }
      out.push(b); left -= l;
    }
    return points.unit ? tag(out, points.unit) : out;
  }

  // ---------------------------------------------------------------- document with undo
  const MAX_OPS = 5000, MAX_POINTS = 40000, MAX_ITEMS = 12;

  function createDoc(page) {
    let ops = [], pos = 0;
    const from = () => {
      for (let i = pos - 1; i >= 0; i--) if (ops[i].t === "page") return i; else if (ops[i].t === "clear") return i + 1;
      return 0;
    };
    const doc = {
      page: { w: page.w, h: page.h },
      get size() { return pos; },
      push(op) {
        if (!op || !KINDS[op.t]) throw new TypeError("unknown op");
        ops.length = pos; ops.push(op); pos++;
        return op;
      },
      undo() { return pos > 0 ? ops[--pos] : null; },
      redo() { return pos < ops.length ? ops[pos++] : null; },
      canUndo: () => pos > 0,
      canRedo: () => pos < ops.length,
      ops: () => ops.slice(from(), pos),      // what must be painted: the last page op (if any) and everything after it
      items: () => doc.ops().flatMap((o) => (o.t === "page" || o.t === "add" ? o.items : [])),
      pageOp: () => { const o = ops[from()]; return pos && o && o.t === "page" ? o : null; },
      dirty: () => doc.ops().some((o) => o.t !== "page"),
      toJSON: () => ({ v: 1, page: doc.page, ops: doc.ops().map(packOp) }),
    };
    return doc;
  }

  const r1 = (v) => Math.round(v * 10) / 10;
  function packOp(o) {
    if (o.t === "stroke") return { ...o, pts: Array.from(o.pts, r1) };
    if (o.t === "fill") return { t: "fill", x: r1(o.x), y: r1(o.y), color: o.color, spans: packSpans(o.spans) };
    return o;
  }

  // Spans as text: differences to the span before, 5 bits per character (about 5 characters per span).
  const B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
  function packSpans(spans) {
    const out = [];
    const put = (v) => { let u = v < 0 ? -2 * v - 1 : 2 * v; do { out.push(B64[(u & 31) | (u > 31 ? 32 : 0)]); u >>>= 5; } while (u); };
    let y = 0, x = 0, l = 0;
    for (let i = 0; i + 2 < spans.length; i += 3) {
      const len = spans[i + 2] - spans[i + 1];
      put(spans[i] - y); put(spans[i + 1] - x); put(len - l);
      y = spans[i]; x = spans[i + 1]; l = len;
    }
    return out.join("");
  }

  const bad = (why) => { throw new Error("not a valid drawing: " + why); };

  function unpackSpans(text, page) {
    if (typeof text !== "string" || text.length > 400000) bad("spans");
    const v = [];
    let u = 0, shift = 0;
    for (let i = 0; i < text.length; i++) {
      const c = B64.indexOf(text[i]);
      if (c < 0 || shift > 15) bad("spans");
      u |= (c & 31) << shift; shift += 5;
      if (!(c & 32)) { v.push(u & 1 ? -(u + 1) / 2 : u / 2); u = 0; shift = 0; }
    }
    if (shift || v.length % 3) bad("spans");
    const out = new Int32Array(v.length);
    let y = 0, x = 0, l = 0;
    for (let i = 0; i < v.length; i += 3) {
      y += v[i]; x += v[i + 1]; l += v[i + 2];
      if (y < 0 || y >= page.h || x < 0 || l < 1 || x + l > page.w) bad("spans");
      out[i] = y; out[i + 1] = x; out[i + 2] = x + l;
    }
    return out;
  }

  // Saved drawings come back through the network: every op is rebuilt from checked values, nothing else is taken over.
  const KINDS = { page: cleanItems, add: cleanItems, stroke: cleanStroke, fill: cleanFill, clear: () => ({ t: "clear" }) };
  const TOOLS = ["brush", "pen", "eraser"];
  const isNum = (v, lo, hi) => typeof v === "number" && v >= lo && v <= hi;
  const isText = (v, max) => typeof v === "string" && v.length <= max;
  const color = (v) => (typeof v === "string" && /^#[0-9a-f]{6}$/i.test(v) ? v : bad("color"));

  function cleanStroke(o, page) {
    if (!TOOLS.includes(o.tool)) bad("tool");
    if (!isNum(o.size, 0.1, 400)) bad("size");
    if (!Array.isArray(o.pts) || !o.pts.length || o.pts.length % 2 || o.pts.length > MAX_POINTS) bad("points");
    if (!o.pts.every((v) => isNum(v, -2 * page.w - 2000, 2 * page.w + 2000))) bad("points");
    return { t: "stroke", tool: o.tool, color: o.tool === "eraser" && o.color == null ? null : color(o.color), size: o.size, pts: o.pts.slice() };
  }

  function cleanFill(o, page) {
    if (!isNum(o.x, 0, page.w) || !isNum(o.y, 0, page.h)) bad("fill");
    return { t: "fill", x: o.x, y: o.y, color: color(o.color), spans: unpackSpans(o.spans, page) };
  }

  function cleanItems(o, page) {
    if (!Array.isArray(o.items) || o.items.length > MAX_ITEMS) bad("items");
    return { t: o.t, items: o.items.map((it) => cleanItem(it, page)) };
  }

  function cleanItem(it, page) {
    if (!it || typeof it !== "object") bad("item");
    const b = it.box, label = {};
    if (!isText(it.word, 80)) bad("word");
    if (!b || typeof b !== "object" || ![b.x, b.y].every((v) => isNum(v, -page.w, 2 * page.w)) || ![b.w, b.h].every((v) => isNum(v, 0, 2 * page.w))) bad("box");
    if (it.label && typeof it.label === "object") for (const k of ["en", "zh", "es", "hi"]) if (isText(it.label[k], 120)) label[k] = it.label[k];
    if (!Array.isArray(it.strokes) || !it.strokes.length || it.strokes.length > 400) bad("strokes");
    let n = 0;
    const strokes = it.strokes.map((s) => {
      if (!Array.isArray(s) || !Array.isArray(s[0]) || !Array.isArray(s[1]) || s[0].length !== s[1].length || !s[0].length) bad("strokes");
      if ((n += s[0].length) > 20000) bad("strokes");
      return [0, 1].map((k) => s[k].map((v) => (isNum(v, -1, 1024) ? v : bad("strokes"))));
    });
    return { word: it.word, label, id: isText(it.id, 80) ? it.id : "", strokes, box: { x: b.x, y: b.y, w: b.w, h: b.h } };
  }

  function fromJSON(json) {
    const j = typeof json === "string" ? JSON.parse(json) : json;
    if (!j || typeof j !== "object" || j.v !== 1 || !Array.isArray(j.ops)) bad("format");
    const p = j.page, side = SHORT * MAX_ASPECT;
    if (!p || ![p.w, p.h].every((v) => Number.isInteger(v) && v >= 100 && v <= side)) bad("page");
    if (j.ops.length > MAX_OPS) bad("too many ops");
    const doc = createDoc(p);
    for (const o of j.ops) {
      if (!o || typeof o !== "object" || !Object.hasOwn(KINDS, o.t)) bad("unknown op");
      doc.push(KINDS[o.t](o, doc.page));
    }
    return doc;
  }
  createDoc.fromJSON = fromJSON;

  // ---------------------------------------------------------------- rasterising (1 px per page unit)
  // Calls put(y, x0, x1) (x1 exclusive) for the pixels whose centre is within width / 2 of the polyline.
  function rows(poly, w, h, width, put) {
    const flat = typeof poly[0] === "number", n = flat ? poly.length >> 1 : poly.length, r = Math.max(0.71, width / 2);
    const X = (i) => (flat ? poly[2 * i] : poly[i].x), Y = (i) => (flat ? poly[2 * i + 1] : poly[i].y);
    for (let i = 0; i < Math.max(1, n - 1) && n; i++) {
      const ax = X(i), ay = Y(i), k = Math.min(i + 1, n - 1), bx = X(k), by = Y(k), len = Math.hypot(bx - ax, by - ay);
      const nx = len ? -(by - ay) / len * r : 0, ny = len ? (bx - ax) / len * r : 0;
      const qx = [ax + nx, bx + nx, bx - nx, ax - nx], qy = [ay + ny, by + ny, by - ny, ay - ny];
      const y0 = Math.max(0, Math.ceil(Math.min(ay, by) - r - 0.5)), y1 = Math.min(h - 1, Math.floor(Math.max(ay, by) + r - 0.5));
      for (let y = y0; y <= y1; y++) {
        const c = y + 0.5;
        let lo = Infinity, hi = -Infinity;
        const da = r * r - (c - ay) * (c - ay), db = r * r - (c - by) * (c - by);
        if (da >= 0) { const s = Math.sqrt(da); lo = Math.min(lo, ax - s); hi = Math.max(hi, ax + s); }
        if (db >= 0) { const s = Math.sqrt(db); lo = Math.min(lo, bx - s); hi = Math.max(hi, bx + s); }
        if (len) for (let e = 0; e < 4; e++) {
          const f = (e + 1) & 3, u = qy[e], v = qy[f];
          if ((u <= c) !== (v <= c)) { const x = qx[e] + (qx[f] - qx[e]) * (c - u) / (v - u); if (x < lo) lo = x; if (x > hi) hi = x; }
        }
        const x0 = Math.max(0, Math.ceil(lo - 0.5)), x1 = Math.min(w, Math.floor(hi - 0.5) + 1);
        if (x1 > x0) put(y, x0, x1);
      }
    }
  }

  function rasterLines(polylines, w, h, width = INK, out) {
    const m = out || new Uint8Array(w * h);
    for (const p of polylines) rows(p, w, h, width, (y, x0, x1) => m.fill(1, y * w + x0, y * w + x1));
    return m;
  }

  // 0xRRGGBB + 2^24, so that black paint differs from "no paint" (0)
  const colorKey = (c) => 0x1000000 + parseInt(String(c).slice(1), 16);

  function rasterOps(ops, w, h) {
    const ink = new Uint8Array(w * h), pen = new Uint8Array(w * h), paint = new Uint32Array(w * h);
    for (const o of ops) {
      if (o.t === "page" || o.t === "add") {
        for (const it of o.items) rasterLines(place(it.strokes, it.box).map((s) => flatten(smooth(s))), w, h, INK, ink);
      } else if (o.t === "fill") {
        const c = colorKey(o.color), s = o.spans;
        for (let i = 0; i < s.length; i += 3) paint.fill(c, s[i] * w + s[i + 1], s[i] * w + s[i + 2]);
      } else if (o.t === "stroke") {
        const c = colorKey(o.color);
        rows(o.pts, w, h, o.size, (y, x0, x1) => {
          const a = y * w + x0, b = y * w + x1;
          if (o.tool === "pen") pen.fill(1, a, b);
          else { paint.fill(o.tool === "brush" ? c : 0, a, b); if (o.tool === "eraser") pen.fill(0, a, b); }
        });
      }
    }
    for (let i = 0; i < ink.length; i++) ink[i] |= pen[i];
    return { lines: ink, paint };
  }

  // ---------------------------------------------------------------- fill with gap closing
  // Doodle outlines are rarely closed. All areas of the page are found at once, independent of the tap: the distance to the
  // nearest line is a landscape (wide places are high), it is flooded from the page border with the widest ways first. Where
  // the flood has to pass a narrow place (the gap) and it becomes much wider behind it, a new area begins. So an area is closed
  // when its opening is small compared with its own size, and nothing leaks through the gap in either direction.
  // Work arrays have one extra pixel around the page (no range checks). Distances are chamfer distances, 3 = one pixel.
  const FAR = 60000, OUT = 1, WALL = 65535, MAX_AREAS = 60000;
  let S = null;
  function arrays(N) {
    if (!S || S.N !== N) S = { N, key: null, d: new Uint16Array(N), lab: new Uint16Array(N), next: new Int32Array(N), m: new Uint8Array(N) };
    return S;
  }

  // wall: 1 = line, page size; d: with the extra border
  function distances(wall, w, h, d) {
    const W = w + 2;
    d.fill(FAR, 0, W); d.fill(FAR, (h + 1) * W, (h + 2) * W);
    for (let y = 0, i = 0; y < h; y++) {
      let k = (y + 1) * W;
      d[k] = FAR; d[k + w + 1] = FAR;
      for (let left = FAR, x = 0; x < w; x++, i++) {
        k++;
        if (wall[i]) { left = d[k] = 0; continue; }
        let v = left + 3;
        const a = d[k - W] + 3, b = d[k - W - 1] + 4, c = d[k - W + 1] + 4;
        if (a < v) v = a;
        if (b < v) v = b;
        if (c < v) v = c;
        left = d[k] = v < FAR ? v : FAR;
      }
    }
    for (let y = h; y > 0; y--) {
      let k = y * W + w + 1;
      for (let right = FAR, x = 0; x < w; x++) {
        k--;
        let v = d[k];
        if (v) {
          const a = d[k + W] + 3, b = d[k + W - 1] + 4, c = d[k + W + 1] + 4;
          if (right + 3 < v) v = right + 3;
          if (a < v) v = a;
          if (b < v) v = b;
          if (c < v) v = c;
          d[k] = v;
        }
        right = v;
      }
    }
  }

  // -> {lab (area number per pixel, 0 = line), root (area number -> number of the joined area), peak}
  function segment(wall, w, h, maxGap) {
    const W = w + 2, N = W * (h + 2), { d, lab, next } = arrays(N), cap = 3 * 2 * maxGap;
    const head = new Int32Array(cap + 1), entry = [0, cap], parent = [0, OUT], peak = [0, FAR], gate = [0, 0];
    distances(wall, w, h, d);
    lab.fill(0);
    lab.fill(WALL, 0, W); lab.fill(WALL, N - W, N);
    for (let y = 1; y <= h; y++) lab[y * W] = lab[y * W + w + 1] = WALL;
    let level = 0;
    const visit = (j, i, b) => {
      const v = d[j];
      let l = v;
      if (v > level) {                         // it gets wider again: a new area, or still the inside of this one
        if (entry[b] !== level && entry.length < MAX_AREAS) {
          parent.push(b); entry.push(level); peak.push(v); gate.push(i);
          b = entry.length - 1;
        } else if (v > peak[b]) peak[b] = v;
        l = level;
      }
      lab[j] = b; next[j] = head[l]; head[l] = j;
    };
    const run = (from) => {
      for (level = from; level > 0; level--) {
        let i;
        while ((i = head[level])) {
          head[level] = next[i];
          const b = lab[i];
          if (!lab[i - 1] && d[i - 1]) visit(i - 1, i, b);
          if (!lab[i + 1] && d[i + 1]) visit(i + 1, i, b);
          if (!lab[i - W] && d[i - W]) visit(i - W, i, b);
          if (!lab[i + W] && d[i + W]) visit(i + W, i, b);
        }
      }
    };
    const seed = (i, b) => { if (d[i] && !lab[i]) { const l = Math.min(cap, d[i]); lab[i] = b; next[i] = head[l]; head[l] = i; } };
    for (let x = 1; x <= w; x++) { seed(W + x, OUT); seed(h * W + x, OUT); }
    for (let y = 1; y <= h; y++) { seed(y * W + 1, OUT); seed(y * W + w, OUT); }
    run(cap);
    // closed areas: the same from their widest place
    const m = S.m;
    m.fill(0);
    for (let s = W; s < N - W; s++) if (!lab[s] && d[s] && !m[s]) {
      let n = 1, top = s;
      next[0] = s; m[s] = 1;
      while (n) {
        const i = next[--n];
        if (d[i] > d[top]) top = i;
        if (!m[i - 1] && d[i - 1] && !lab[i - 1]) { m[i - 1] = 1; next[n++] = i - 1; }
        if (!m[i + 1] && d[i + 1] && !lab[i + 1]) { m[i + 1] = 1; next[n++] = i + 1; }
        if (!m[i - W] && d[i - W] && !lab[i - W]) { m[i - W] = 1; next[n++] = i - W; }
        if (!m[i + W] && d[i + W] && !lab[i + W]) { m[i + W] = 1; next[n++] = i + W; }
      }
      const l = Math.min(cap, d[top]);
      parent.push(0); entry.push(l); peak.push(d[top]); gate.push(0);
      lab[top] = entry.length - 1; next[top] = 0; head[l] = top;
      run(l);
    }
    // Join what is not divided by a real gap, widest passages first (that is the order of creation). Towards the outside every
    // narrow opening closes an area; between two areas of the drawing only a short one does: a long narrow passage is not a
    // gap in a line but for example the car body beside a window.
    const root = Array.from(parent, (_, i) => i), find = (i) => { while (root[i] !== i) i = root[i] = root[root[i]]; return i; };
    for (let i = 2; i < entry.length; i++) {
      if (!parent[i]) continue;
      const a = find(parent[i]), b = find(i), small = Math.min(peak[a], peak[b]), e = entry[i];
      if (small - e >= 6 && (a === OUT || b === OUT ? e < 0.5 * small : e < 0.35 * small && neck(gate[i], e, b) <= 12 + 2.8 * e / 3)) continue;
      root[Math.max(a, b)] = Math.min(a, b);
      peak[Math.min(a, b)] = Math.max(peak[a], peak[b]);
    }
    // Length of the narrow place at pixel g (distance e) up to where it is clearly wider, on both sides, in pixels.
    function neck(g, e, b) {
      const max = 14 + e, wide = 1.35 * e + 4;
      let total = 0;
      for (const side of [0, 1]) {
        const seen = new Set([g]), mine = (j) => lab[j] && lab[j] !== WALL && (find(lab[j]) === b) === (side === 1);
        let edge = [g], step = 0, found = false;
        while (edge.length && !found && step < max) {
          const more = [];
          step++;
          for (const i of edge) for (const j of [i - 1, i + 1, i - W, i + W]) {
            if (seen.has(j) || d[j] < e - 3 || !mine(j)) continue;
            seen.add(j); more.push(j);
            if (d[j] > wide) found = true;
          }
          edge = more;
        }
        total += step;
      }
      return total;
    }
    for (let i = 0; i < root.length; i++) root[i] = find(i);
    return { lab, root, peak, entry, gate };
  }

  function fill({ w, h, lines, paint = null, x, y, maxGap = 24, lineHalf = 4 }) {
    x = Math.floor(x); y = Math.floor(y);
    if (!(x >= 0 && y >= 0 && x < w && y < h) || !lines) return null;
    const s = nearestFree(lines, w, h, x, y);
    if (s < 0) return null;
    const own = paint ? paint[s] : 0, n = w * h, W = w + 2;
    let wall = lines;
    if (paint) { wall = new Uint8Array(n); for (let i = 0; i < n; i++) wall[i] = lines[i] || paint[i] !== own ? 1 : 0; }
    const { lab, root } = segment(wall, w, h, maxGap);
    const start = (y + 1) * W + x + 1 + (s - y * w - x) + 2 * (((s / w) | 0) - y);
    const id = root[lab[start]], m = S.m;
    m.fill(0);
    // the part of the area that is connected to the tap
    const q = S.next;
    let k = 1;
    q[0] = start; m[start] = 1;
    while (k) {
      const i = q[--k];
      for (const j of [i - 1, i + 1, i - W, i + W]) if (!m[j] && lab[j] && lab[j] !== WALL && root[lab[j]] === id) { m[j] = 1; q[k++] = j; }
    }
    return collect(lines, m, q, w, h, lineHalf, id === OUT);
  }

  // Nearest pixel (as y * w + x) that is not a line, at most 24 away.
  function nearestFree(lines, w, h, x, y) {
    if (!lines[y * w + x]) return y * w + x;
    let best = -1, bd = 24 * 24 + 1;
    for (let j = Math.max(0, y - 24); j <= Math.min(h - 1, y + 24); j++) for (let i = Math.max(0, x - 24); i <= Math.min(w - 1, x + 24); i++) {
      const e = (i - x) * (i - x) + (j - y) * (j - y);
      if (e < bd && !lines[j * w + i]) { bd = e; best = j * w + i; }
    }
    return best;
  }

  // Region 1 of m plus lineHalf steps under the lines, as spans.
  function collect(lines, m, q, w, h, lineHalf, background) {
    const W = w + 2, isLine = (i) => { const y = (i / W) | 0, x = i - y * W; return x > 0 && x <= w && y > 0 && y <= h && lines[(y - 1) * w + x - 1]; };
    let a = 0, b = 0;
    for (let y = 1; y <= h; y++) for (let x = 1, i = y * W + 1; x <= w; x++, i++) {
      if (m[i] && !(m[i - 1] && m[i + 1] && m[i - W] && m[i + W])) q[b++] = i;
    }
    for (let step = 0; step < lineHalf; step++) for (const end = b; a < end; a++) {
      const i = q[a];
      for (const j of [i - 1, i + 1, i - W, i + W]) if (!m[j] && isLine(j)) { m[j] = 1; q[b++] = j; }
    }
    const spans = [];
    let area = 0;
    for (let y = 0; y < h; y++) for (let x = 0, i = (y + 1) * W + 1; x < w; x++, i++) if (m[i]) {
      const x0 = x;
      while (x < w && m[i]) { x++; i++; }
      spans.push(y, x0, x); area += x - x0;
    }
    return area ? { spans: Int32Array.from(spans), area, background } : null;
  }

  return { pageFor, fit, boxesFor, freeBox, place, bounds, smooth, flatten, timeline, visibleAt, partial, createDoc, fromJSON, rasterLines,
    rasterOps, colorKey, fill, segment, INK, SHORT };
});
