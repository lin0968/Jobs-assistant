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
//  + rasterOps(ops, w, h) -> {lines, paint, strokes}: all that fill() needs straight from doc.ops(), without reading a canvas back.
//  + fill({…, strokes}): the polylines in `lines`, one list per drawing. With them shapes that are open on a whole side (rainbow,
//    mountain, tree trunk, hand) are closed by a straight invisible wall between their line ends, else a tap fills the page.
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
    const ink = new Uint8Array(w * h), pen = new Uint8Array(w * h), paint = new Uint32Array(w * h), strokes = [], own = [];
    for (const o of ops) {
      if (o.t === "page" || o.t === "add") {
        for (const it of o.items) {
          const g = place(it.strokes, it.box).map((s) => flatten(smooth(s)));
          rasterLines(g, w, h, INK, ink); strokes.push(g);
        }
      } else if (o.t === "fill") {
        const c = colorKey(o.color), s = o.spans;
        for (let i = 0; i < s.length; i += 3) paint.fill(c, s[i] * w + s[i + 1], s[i] * w + s[i + 2]);
      } else if (o.t === "stroke") {
        const c = colorKey(o.color);
        if (o.tool === "pen") own.push(o.pts);
        rows(o.pts, w, h, o.size, (y, x0, x1) => {
          const a = y * w + x0, b = y * w + x1;
          if (o.tool === "pen") pen.fill(1, a, b);
          else { paint.fill(o.tool === "brush" ? c : 0, a, b); if (o.tool === "eraser") pen.fill(0, a, b); }
        });
      }
    }
    for (let i = 0; i < ink.length; i++) ink[i] |= pen[i];
    if (own.length) strokes.push(own);
    return { lines: ink, paint, strokes };
  }

  // ---------------------------------------------------------------- fill with gap closing
  // Doodle outlines are rarely closed. All areas of the page are found at once, independent of the tap: the distance to the
  // nearest line is a landscape (wide places are high), it is flooded from the page border with the widest ways first. Where
  // the flood has to pass a narrow place (the gap) and it becomes much wider behind it, a new area begins. So an area is closed
  // when its opening is small compared with its own size, and nothing leaks through the gap in either direction.
  // This runs on a page of half size (a cell is a wall when one of its 4 pixels is one), the edges are then exact again.
  // Work arrays have one extra cell around the page (no range checks). Distances are chamfer distances, 3 = one cell.
  const FAR = 60000, OUT = 1, WALL = 65535, MAX_AREAS = 60000;
  const pool = new Map();
  function arrays(w, h) {
    const key = w + "x" + h, N = (w + 2) * (h + 2);
    if (!pool.has(key)) {
      if (pool.size > 3) pool.clear();
      pool.set(key, { d: new Uint16Array(N), lab: new Uint16Array(N), next: new Int32Array(N), m: new Uint8Array(N) });
    }
    return pool.get(key);
  }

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

  // wall: 1 = line, w * h cells of `px` page units each -> {at(cell) -> number of the area (OUT = background, 0 = wall), lab, root}
  function segment(wall, w, h, px, maxGap) {
    const W = w + 2, N = W * (h + 2), { d, lab, next, m } = arrays(w, h), cap = Math.round(3 * 2 * maxGap / px);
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
      if (small - e >= 6 / px && (a === OUT || b === OUT ? e < 0.5 * small : e < 0.35 * small && neck(gate[i], e, b) <= 12 / px + 2.8 * e / 3)) continue;
      root[Math.max(a, b)] = Math.min(a, b);
      peak[Math.min(a, b)] = Math.max(peak[a], peak[b]);
    }
    for (let i = 0; i < root.length; i++) root[i] = find(i);
    return { lab, root, peak, at: (x, y) => { const l = lab[(y + 1) * W + x + 1]; return l ? root[l] : 0; } };

    // Length of the narrow place at cell g (distance e) up to where it is clearly wider, on both sides, in cells.
    function neck(g, e, b) {
      const max = 14 / px + e, wide = 1.35 * e + 4 / px;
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
  }

  // A smaller page for segment(): a cell is a wall when one of its pixels is a line or has another paint colour than `own`.
  function shrink(lines, paint, own, w, h, shift) {
    const cw = ((w - 1) >> shift) + 1, ch = ((h - 1) >> shift) + 1, wall = new Uint8Array(cw * ch);
    for (let y = 0, i = 0; y < h; y++) {
      const o = (y >> shift) * cw;
      if (paint) { for (let x = 0; x < w; x++, i++) if (lines[i] || paint[i] !== own) wall[o + (x >> shift)] = 1; }
      else for (let x = 0; x < w; x++, i++) if (lines[i]) wall[o + (x >> shift)] = 1;
    }
    return { wall, w: cw, h: ch, px: 1 << shift };
  }
  const areas = (g, maxGap) => segment(g.wall, g.w, g.h, g.px, maxGap);
  const addWalls = (g, walls) => {
    const out = { ...g, wall: g.wall.slice() };
    rasterLines(walls.map((v) => v.map((c) => c / g.px)), g.w, g.h, 1.5, out.wall);
    return out;
  };

  // ---------------------------------------------------------------- shapes with one side open (rainbow, mountain, trunk, hand)
  // Straight walls between free line ends: the two ends of one open line (or chain of lines), and the ends of two lines that
  // point to the same side. -> [[x0,y0,x1,y1],…], shortest first. strokes: one list of polylines per drawing.
  const TOUCH = 18;
  function openSides(strokes) {
    const out = [];
    for (const group of strokes || []) {
      const lines = group.map((p) => (typeof p[0] === "number" ? Array.from({ length: p.length >> 1 }, (_, i) => ({ x: p[2 * i], y: p[2 * i + 1] })) : p))
        .map((pts) => ({ pts, len: lengthOf(pts) })).filter((l) => l.len > 40).slice(0, 60);
      const b = bounds(lines.map((l) => l.pts));
      if (!b) continue;
      const size = Math.hypot(b.w, b.h), n = lines.length, find = (a, i) => { while (a[i] !== i) i = a[i]; return i; };
      const chain = lines.map((_, i) => i), joined = chain.slice();            // end to end; touching in any way
      // ends with their direction, seen from a third of the line back (a trunk often bends outwards at the roots)
      const all = lines.flatMap((l, i) => [l.pts, l.pts.slice().reverse()].map((pts) => {
        const p = pts[0], back = pts.find((q) => dist(p, q) > Math.max(40, l.len / 3)) || pts[pts.length - 1], r = dist(back, p) || 1;
        return { i, pts, p, ux: (p.x - back.x) / r, uy: (p.y - back.y) / r };
      }));
      const ends = all.filter((e) => {
        let free = touch(e.p, tail(e.pts, 3 * TOUCH)) > TOUCH;
        for (let k = 0; k < n; k++) if (k !== e.i && touch(e.p, lines[k].pts) <= TOUCH) {
          const o = all.slice(2 * k, 2 * k + 2).find((q) => dist(q.p, e.p) <= 1.6 * TOUCH);
          joined[find(joined, e.i)] = find(joined, k);
          if (o && o.ux * e.ux + o.uy * e.uy > 0.5) continue;                  // side by side like the feet of two arcs: still open
          if (o) chain[find(chain, e.i)] = find(chain, k);
          free = false;
        }
        return free;
      });
      const bend = (i) => {
        const a = lines[i].pts[0], c = lines[i].pts[lines[i].pts.length - 1], l = dist(a, c) || 1;
        return Math.max(...lines[i].pts.map((q) => Math.abs((q.x - a.x) * (c.y - a.y) - (q.y - a.y) * (c.x - a.x)))) / (l * l);
      };
      const open = lines.map((_, i) => ends.filter((e) => e.i === i).length), bent = lines.map((_, i) => bend(i) >= 0.15);
      const loose = ends.filter((e, k) => (open[e.i] === 1 || !bent[e.i]) && ends.findIndex((q) => q.i === e.i) === k);
      for (let i = 0; i < ends.length; i++) for (let j = i + 1; j < ends.length; j++) {
        const a = ends[i], c = ends[j], l = dist(a.p, c.p), vx = (c.p.x - a.p.x) / (l || 1), vy = (c.p.y - a.p.y) / (l || 1);
        if (l < 8 || l > 0.95 * size) continue;
        if (a.i === c.i) {
          if (!bent[a.i]) continue;            // nothing to fill beside a straight line
        } else if (find(chain, a.i) !== find(chain, c.i)) {
          const same = find(joined, a.i) === find(joined, c.i), min = Math.min(lines[a.i].len, lines[c.i].len);
          if (a.ux * c.ux + a.uy * c.uy < (same ? 0 : 0.7) || Math.abs(a.ux * vx + a.uy * vy) > 0.93) continue;
          if (l > (same ? 0.8 : 0.6) * size || l > 1.5 * min) continue;
          // two lines side by side are a trunk or an arm, many are rays, whiskers or legs: what lies between those is background
          const like = loose.filter((e) => lines[e.i].len > 0.4 * min), mx = a.ux + c.ux, my = a.uy + c.uy, m = Math.hypot(mx, my) || 1;
          if (loose.some((e) => e.i === a.i) && loose.some((e) => e.i === c.i) && (like.length >= 5 && l > 0.5 * min ||
            like.filter((e) => ends.some((q) => q.i === e.i && (q.ux * mx + q.uy * my) / m > 0.75)).length >= 3)) continue;
        }
        out.push([a.p.x, a.p.y, c.p.x, c.p.y, l]);
      }
    }
    return out.sort((a, b) => a[4] - b[4]).slice(0, 64).map((v) => v.slice(0, 4));
  }
  // the polyline without its first `skip` units
  function tail(pts, skip) {
    let i = 1;
    for (let l = 0; i < pts.length && (l += dist(pts[i - 1], pts[i])) < skip; i++);
    return pts.slice(i);
  }
  function touch(p, pts) {
    let best = Infinity;
    for (let i = 0; i < pts.length; i++) {
      const a = pts[i], b = pts[i + 1] || a, dx = b.x - a.x, dy = b.y - a.y, q = dx * dx + dy * dy;
      const t = q ? clamp(((p.x - a.x) * dx + (p.y - a.y) * dy) / q, 0, 1) : 0;
      best = Math.min(best, Math.hypot(a.x + t * dx - p.x, a.y + t * dy - p.y));
    }
    return best;
  }

  // The fewest, shortest of these walls that close the area around (x, y), or null.
  function closeSides(g, walls, x, y, maxGap) {
    if (!walls.length) return null;
    const small = shrink(g.wall, null, 0, g.w, g.h, 1);
    small.px = g.px * 2;
    const cx = Math.floor(x / small.px), cy = Math.floor(y / small.px);
    const closed = (list) => { const a = areas(addWalls(small, list), maxGap).at(cx, cy); return a > OUT; };
    if (!closed(walls)) return null;
    let lo = 0, hi = walls.length;             // the first lo walls do not close it, the first hi do
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (closed(walls.slice(0, mid))) hi = mid; else lo = mid; }
    let list = walls.slice(0, hi);
    if (hi <= 9) for (let i = hi - 2; i >= 0; i--) { const less = list.filter((v) => v !== walls[i]); if (closed(less)) list = less; }
    return list;
  }

  function fill({ w, h, lines, paint = null, strokes = null, x, y, maxGap = 24, lineHalf = 4 }) {
    x = Math.floor(x); y = Math.floor(y);
    if (!(x >= 0 && y >= 0 && x < w && y < h) || !lines) return null;
    let g = shrink(lines, null, 0, w, h, 1), a = areas(g, maxGap);
    const t = pick(a, g, x, y);
    if (!t) return null;
    let id = t.id;
    const cx = t.x, cy = t.y, s = Math.min(h - 1, 2 * cy) * w + Math.min(w - 1, 2 * cx), own = paint ? paint[s] : 0;
    if (id === OUT) {
      // The background: lines of the child's brush close an area too, and so do the open sides of the drawing.
      if (paint && paint.some((v) => v !== own)) { g = shrink(lines, paint, own, w, h, 1); a = areas(g, maxGap); id = a.at(cx, cy) || OUT; }
      const walls = id === OUT && strokes ? closeSides(g, openSides(strokes), 2 * cx, 2 * cy, maxGap) : null;
      if (walls) { a = areas(addWalls(g, walls), maxGap); id = a.at(cx, cy) || OUT; }
    }
    return collect(a, id, lines, paint, own, s, w, h, lineHalf);
  }

  // The area a tap means: the one under the finger; on a line or right beside it the nearest one, rather an area of the drawing
  // than the background, rather a real area than a sliver between two lines. -> {id, x, y} (cell)
  function pick(a, g, x, y) {
    const R = 24 / g.px, tx = (x + 0.5) / g.px - 0.5, ty = (y + 0.5) / g.px - 0.5;
    let best = null;
    for (let j = Math.max(0, Math.ceil(ty - R)); j <= Math.min(g.h - 1, ty + R); j++) {
      for (let i = Math.max(0, Math.ceil(tx - R)); i <= Math.min(g.w - 1, tx + R); i++) {
        const id = a.at(i, j);
        if (!id) continue;
        const cost = Math.hypot(i - tx, j - ty) * g.px + (id === OUT ? 13 : a.peak[id] < 9 / g.px ? 10 : 0);
        if (!best || cost < best.cost) best = { id, x: i, y: j, cost };
      }
    }
    return best;
  }

  // Area `id` around pixel s in full resolution: up to the lines, then lineHalf steps under them, as spans.
  function collect(a, id, lines, paint, own, s, w, h, lineHalf) {
    const W = w + 2, { m, next: q } = arrays(w, h), CW = ((w - 1) >> 1) + 3, { lab, root } = a;
    const is = new Uint8Array(root.length);    // area number -> belongs to the region
    for (let i = 1; i < root.length; i++) is[i] = root[i] === id ? 1 : 0;
    // 0 = free to take, 1 = region, 2 = line, 3 = other area or the edge of the page, 4 = cell of a wall without a line
    m.fill(3);
    for (let y = 0, i = 0; y < h; y++) {
      const c = ((y >> 1) + 1) * CW + 1;
      for (let x = 0, k = (y + 1) * W + 1; x < w; x++, i++, k++) {
        if (lines[i]) { m[k] = 2; continue; }
        const l = lab[c + (x >> 1)];
        if (l ? is[l] : true) { if (!paint || paint[i] === own) m[k] = l ? 0 : 4; }
      }
    }
    const start = (((s / w) | 0) + 1) * W + (s % w) + 1;
    let n = 1, e = 0;
    q[0] = start; m[start] = 1;
    while (n) {
      const i = q[--n];
      if (m[i - 1] === 0) { m[i - 1] = 1; q[n++] = i - 1; }
      if (m[i + 1] === 0) { m[i + 1] = 1; q[n++] = i + 1; }
      if (m[i - W] === 0) { m[i - W] = 1; q[n++] = i - W; }
      if (m[i + W] === 0) { m[i + W] = 1; q[n++] = i + W; }
    }
    for (let y = 1; y <= h; y++) for (let x = 1, i = y * W + 1; x <= w; x++, i++) {
      if (m[i] === 1 && (m[i - 1] !== 1 || m[i + 1] !== 1 || m[i - W] !== 1 || m[i + W] !== 1)) q[e++] = i;
    }
    let b = 0;
    const step = (kind) => {
      for (const end = e; b < end; b++) {
        const i = q[b];
        if (m[i - 1] === kind) { m[i - 1] = 1; q[e++] = i - 1; }
        if (m[i + 1] === kind) { m[i + 1] = 1; q[e++] = i + 1; }
        if (m[i - W] === kind) { m[i - W] = 1; q[e++] = i - W; }
        if (m[i + W] === kind) { m[i + W] = 1; q[e++] = i + W; }
      }
    };
    const again = () => { b = 0; };
    step(4); again(); step(4); again();
    for (let k = 0; k < lineHalf; k++) { step(2); }
    const spans = [];
    let area = 0;
    for (let y = 0; y < h; y++) for (let x = 0, i = (y + 1) * W + 1; x < w; x++, i++) if (m[i] === 1) {
      const x0 = x;
      while (x < w && m[i] === 1) { x++; i++; }
      spans.push(y, x0, x); area += x - x0;
    }
    return area ? { spans: Int32Array.from(spans), area, background: id === OUT } : null;
  }

  return { pageFor, fit, boxesFor, freeBox, place, bounds, smooth, flatten, timeline, visibleAt, partial, createDoc, fromJSON, rasterLines,
    rasterOps, colorKey, fill, areas, shrink, openSides, INK, SHORT };
});
