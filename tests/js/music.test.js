"use strict";
// Unit tests for static/music.js: the pure helpers, and the controller's ducking with a tiny fake DOM. Run: $NODE --test tests/js/
const test = require("node:test");
const assert = require("node:assert/strict");
const M = require("../../static/music.js");

const ID = "dQw4w9WgXcQ";

test("isValidVideoId: exactly 11 of [A-Za-z0-9_-]", () => {
  for (const ok of [ID, "abc_DEF-123", "___________", "-----------"]) assert.equal(M.isValidVideoId(ok), true, ok);
  for (const bad of ["", "short", "dQw4w9WgXcQx", "dQw4w9WgXc!", "dQw4w9WgXc ", "dQw4w9WgXc\n", "../../etc/x",
    "dQw4w9Wg%cQ", "<script>a</", null, undefined, 12345678901, {}, ["dQw4w9WgXcQ"]]) {
    assert.equal(M.isValidVideoId(bad), false, String(bad));
  }
});

test("formatDuration", () => {
  assert.equal(M.formatDuration(269), "4:29");
  assert.equal(M.formatDuration(62), "1:02");
  assert.equal(M.formatDuration(5), "0:05");
  assert.equal(M.formatDuration(0), "0:00");
  assert.equal(M.formatDuration(3723), "1:02:03");
  assert.equal(M.formatDuration(36000), "10:00:00");
  assert.equal(M.formatDuration(59.6), "1:00");
  assert.equal(M.formatDuration("269"), "4:29");
  for (const bad of [null, undefined, "", "abc", NaN, Infinity, -1, true, {}]) assert.equal(M.formatDuration(bad), "", String(bad));
});

test("embedUrl: fixed host and parameters, origin encoded, invalid id -> null", () => {
  assert.equal(M.embedUrl(ID, "https://abc-7870.proxy.runpod.net"),
    `https://www.youtube-nocookie.com/embed/${ID}?enablejsapi=1&autoplay=1&playsinline=1&rel=0` +
    "&origin=https%3A%2F%2Fabc-7870.proxy.runpod.net");
  assert.equal(M.embedUrl(ID, "http://127.0.0.1:7871"), `https://www.youtube-nocookie.com/embed/${ID}?enablejsapi=1&autoplay=1&playsinline=1&rel=0&origin=http%3A%2F%2F127.0.0.1%3A7871`);
  // no usable origin (file://, "null", junk with a path or injection attempt) -> no origin parameter
  for (const o of [undefined, "null", "", "file://", "https://x.example/path", "https://x.example&autoplay=0"]) {
    assert.ok(!M.embedUrl(ID, o).includes("origin="), String(o));
  }
  assert.equal(M.embedUrl("bad", "https://x.example"), null);
  assert.equal(M.embedUrl("dQw4w9WgXcQ?x=1", "https://x.example"), null);
  const u = new URL(M.embedUrl(ID, "https://x.example"));
  assert.equal(u.origin, M.EMBED_ORIGIN);
  assert.equal(u.searchParams.get("origin"), "https://x.example");
  assert.equal(u.searchParams.get("enablejsapi"), "1");
});

test("thumbUrl / watchUrl / searchUrl", () => {
  assert.equal(M.thumbUrl(ID), `https://i.ytimg.com/vi/${ID}/mqdefault.jpg`);
  assert.equal(M.watchUrl(ID), `https://www.youtube.com/watch?v=${ID}`);
  assert.equal(M.thumbUrl("x"), null);
  assert.equal(M.watchUrl("javascript:a"), null);
  assert.equal(M.searchUrl("yellow coldplay"), "https://www.youtube.com/results?search_query=yellow+coldplay");
  assert.equal(M.searchUrl(" 周杰倫 晴天 "), "https://www.youtube.com/results?search_query=" +
    encodeURIComponent("周杰倫") + "+" + encodeURIComponent("晴天"));
  assert.equal(M.searchUrl("a&b=c#d?e/f\"<x>"), "https://www.youtube.com/results?search_query=a%26b%3Dc%23d%3Fe%2Ff%22%3Cx%3E");
  assert.equal(new URL(M.searchUrl("a&b c+d")).searchParams.get("search_query"), "a&b c+d");
  assert.equal(M.searchUrl(null), "https://www.youtube.com/results?search_query=");
});

test("safeSearchUrl keeps a plain YouTube search link, else rebuilds from the query", () => {
  const good = "https://www.youtube.com/results?search_query=yellow+coldplay";
  assert.equal(M.safeSearchUrl({ search_url: good, query: "zzz" }), good);
  for (const bad of ["javascript:alert(1)", "https://evil.example/results?search_query=x", "http://www.youtube.com/results?search_query=x",
    "https://www.youtube.com.evil.example/results?search_query=x", "https://www.youtube.com/results?search_query=x\"onclick", undefined]) {
    assert.equal(M.safeSearchUrl({ search_url: bad, query: "yellow coldplay" }), good, String(bad));
  }
});

test("cleanResults drops invalid ids, keeps at most 3, normalises fields", () => {
  const r = M.cleanResults({ results: [
    { id: ID, title: " Yellow ", channel: "Coldplay", duration_s: 269 },
    { id: "bad id", title: "x" },
    null,
    { id: "abc_DEF-123", title: "", channel: 5, duration_s: "12" },
    { id: "abc_DEF-124" }, { id: "abc_DEF-125" },
  ] });
  assert.equal(r.length, 3);
  assert.deepEqual(r[0], { id: ID, title: "Yellow", channel: "Coldplay", duration_s: 269 });
  assert.deepEqual(r[1], { id: "abc_DEF-123", title: "YouTube", channel: "", duration_s: null });
  assert.deepEqual(M.cleanResults({}), []);
  assert.deepEqual(M.cleanResults(null), []);
});

test("cleanResults keeps up to 10 in list mode", () => {
  const many = Array.from({ length: 14 }, (_, i) => ({ id: `abcdefghi${String(i).padStart(2, "0")}`, title: `S${i}` }));
  assert.equal(M.cleanResults({ mode: "list", results: many }).length, 10);
  assert.equal(M.cleanResults({ mode: "single", results: many }).length, 3);
  assert.equal(M.cleanResults({ results: many }).length, 3);
  assert.equal(M.isListMode({ mode: "list" }), true);
  for (const ev of [{ mode: "single" }, {}, null, { mode: "LIST" }]) assert.equal(M.isListMode(ev), false);
});

test("queueNext / queuePrev: neighbours, -1 at the ends", () => {
  assert.equal(M.queueNext(0, 3), 1);
  assert.equal(M.queueNext(1, 3), 2);
  assert.equal(M.queueNext(2, 3), -1);
  assert.equal(M.queuePrev(2, 3), 1);
  assert.equal(M.queuePrev(0, 3), -1);
  assert.equal(M.queueNext(0, 1), -1);
  assert.equal(M.queuePrev(0, 1), -1);
  for (const [i, n] of [[-1, 3], [3, 3], [0, 0], [1.5, 3], [NaN, 3], [null, 3], ["1", 3], [0, "3"]]) {
    assert.equal(M.queueNext(i, n), -1, `${i},${n}`);
    assert.equal(M.queuePrev(i, n), -1, `${i},${n}`);
  }
});

test("queueNext / queuePrev skip unavailable songs (Set or array)", () => {
  assert.equal(M.queueNext(0, 5, new Set([1, 2])), 3);
  assert.equal(M.queueNext(0, 5, [1, 2, 3, 4]), -1);
  assert.equal(M.queuePrev(4, 5, new Set([3, 2])), 1);
  assert.equal(M.queuePrev(2, 5, [0, 1]), -1);
  assert.equal(M.queueNext(1, 5, new Set([1])), 2);   // the current one itself may be unavailable
  assert.equal(M.queueNext(0, 3, null), 1);
});

test("queueVisible: folded after 5, the current song stays visible", () => {
  assert.equal(M.queueVisible(3, 0, false), 3);
  assert.equal(M.queueVisible(5, 4, false), 5);
  assert.equal(M.queueVisible(10, 0, false), 5);
  assert.equal(M.queueVisible(10, 4, false), 5);
  assert.equal(M.queueVisible(10, 6, false), 7);
  assert.equal(M.queueVisible(10, 9, false), 10);
  assert.equal(M.queueVisible(10, 0, true), 10);
  assert.equal(M.queueVisible(0, 0, false), 0);
  assert.equal(M.queueVisible(10, -1, false), 5);
});

test("afterStop: the queue model when a song ends or fails", () => {
  const base = { list: true, autoNext: true, n: 4 };
  // ended: list + autoNext -> next; last song, autoNext off, single card -> ended
  assert.deepEqual(M.afterStop({ ...base, kind: "ended", index: 0 }), { action: "next", index: 1 });
  assert.deepEqual(M.afterStop({ ...base, kind: "ended", index: 3 }), { action: "end", reason: "ended" });
  assert.deepEqual(M.afterStop({ ...base, kind: "ended", index: 0, autoNext: false }), { action: "end", reason: "ended" });
  assert.deepEqual(M.afterStop({ kind: "ended", list: false, index: 0, n: 3 }), { action: "end", reason: "ended" });
  // errors (refusals 101/150/153 and others) skip in list mode even with autoNext off, over unavailable songs
  for (const code of [101, 150, 153, 2, 5, 100]) {
    assert.deepEqual(M.afterStop({ ...base, kind: "error", code, index: 1, autoNext: false }), { action: "next", index: 2 });
  }
  assert.deepEqual(M.afterStop({ ...base, kind: "error", code: 150, index: 0, skip: new Set([0, 1, 2]) }), { action: "next", index: 3 });
  assert.deepEqual(M.afterStop({ ...base, kind: "error", code: 150, index: 3 }), { action: "end", reason: "error", code: 150 });
  assert.deepEqual(M.afterStop({ kind: "error", code: 101, list: false, index: 0, n: 3 }), { action: "end", reason: "error", code: 101 });
  // a whole list of refused videos: walks to the end, then one error
  let i = 0; const skip = new Set(); const seen = [];
  for (;;) {
    skip.add(i);
    const d = M.afterStop({ ...base, kind: "error", code: 150, index: i, skip });
    if (d.action === "end") { assert.equal(d.reason, "error"); break; }
    seen.push(d.index); i = d.index;
  }
  assert.deepEqual(seen, [1, 2, 3]);
});

test("strings: playlist keys", () => {
  for (const k of ["music.next", "music.previous", "music.showAll", "music.showLess", "music.queue", "music.unavailable"]) {
    assert.ok(M.STRINGS[k], k);
  }
  assert.ok(M.STRINGS["music.showAll"].en.includes("{n}") && M.STRINGS["music.showAll"].zh.includes("{n}"));
  assert.equal(M.STRINGS["music.next"].zh, "下一首");
  assert.equal(M.STRINGS["music.previous"].zh, "上一首");
});

test("parsePlayerMessage: YouTube's JSON strings", () => {
  assert.deepEqual(M.parsePlayerMessage('{"event":"onReady","id":1,"channel":"widget"}'), { kind: "ready" });
  assert.deepEqual(M.parsePlayerMessage('{"event":"onStateChange","info":1,"id":1}'), { kind: "state", state: 1 });
  for (const s of [-1, 0, 1, 2, 3, 5]) {
    assert.deepEqual(M.parsePlayerMessage(JSON.stringify({ event: "onStateChange", info: s })), { kind: "state", state: s });
  }
  assert.deepEqual(M.parsePlayerMessage('{"event":"infoDelivery","info":{"playerState":2,"currentTime":12.5},"id":1}'),
    { kind: "state", state: 2 });
  assert.equal(M.parsePlayerMessage('{"event":"infoDelivery","info":{"currentTime":12.5}}'), null);
  assert.deepEqual(M.parsePlayerMessage('{"event":"initialDelivery","info":{"playerState":-1,"videoData":{}}}'),
    { kind: "state", state: -1 });
  assert.deepEqual(M.parsePlayerMessage('{"event":"initialDelivery","info":{}}'), { kind: "ready" });
  assert.deepEqual(M.parsePlayerMessage('{"event":"onError","info":150}'), { kind: "error", code: 150 });
  assert.deepEqual(M.parsePlayerMessage('{"event":"onError"}'), { kind: "error", code: null });
});

test("parsePlayerMessage: objects, junk and unknown events", () => {
  assert.deepEqual(M.parsePlayerMessage({ event: "onStateChange", info: 0 }), { kind: "state", state: 0 });
  assert.deepEqual(M.parsePlayerMessage({ event: "infoDelivery", info: { playerState: 1 } }), { kind: "state", state: 1 });
  for (const junk of [null, undefined, "", "hello", "{", "[1,2]", "null", "42", '"onReady"', 42, true, [], ["onReady"],
    {}, { event: 5 }, { type: "onReady" }, '{"event":"onStateChange","info":4}', '{"event":"onStateChange","info":"1"}',
    '{"event":"onStateChange"}', '{"event":"infoDelivery","info":5}', '{"event":"infoDelivery","info":{"playerState":9}}',
    '{"event":"onPlaybackQualityChange","info":"hd720"}', '{"event":"apiInfoDelivery","info":{}}', "x".repeat(300000)]) {
    assert.equal(M.parsePlayerMessage(junk), null, typeof junk === "string" ? junk.slice(0, 40) : JSON.stringify(junk));
  }
});

test("commandMessage / listeningMessage: the IFrame API's wire format", () => {
  assert.deepEqual(JSON.parse(M.commandMessage("pauseVideo")), { event: "command", func: "pauseVideo", args: [], id: 1, channel: "widget" });
  assert.deepEqual(JSON.parse(M.commandMessage("addEventListener", ["onStateChange"], "vv-yt-2")),
    { event: "command", func: "addEventListener", args: ["onStateChange"], id: "vv-yt-2", channel: "widget" });
  assert.deepEqual(JSON.parse(M.commandMessage("playVideo", "nope")).args, []);
  assert.equal(typeof M.commandMessage("playVideo"), "string");
  assert.deepEqual(JSON.parse(M.listeningMessage("vv-yt-1")), { event: "listening", id: "vv-yt-1", channel: "widget" });
  assert.deepEqual(JSON.parse(M.listeningMessage()), { event: "listening", id: 1, channel: "widget" });
});

test("strings: every key has en and zh; fallback statuses covered", () => {
  for (const [k, v] of Object.entries(M.STRINGS)) {
    assert.match(k, /^music\./);
    assert.ok(v.en && v.zh, k);
  }
  assert.ok(M.STRINGS["music.empty"].en.includes("{q}") && M.STRINGS["music.empty"].zh.includes("{q}"));
});

test("create() needs a document (Node has none)", () => {
  assert.throws(() => M.create({}), /document/);
});

// ---------------------------------------------------------------- the controller with a tiny fake DOM
// Just enough of a document for create() / card() / play(): elements with classes, attributes, children and
// single-class querySelector. Every <iframe> gets a contentWindow that records what the page posts to it.
function fakeWindow() {
  class El {
    constructor(tag, doc) {
      this.tagName = tag.toUpperCase(); this.doc = doc; this.children = []; this.parent = null;
      this.attrs = {}; this.listeners = {}; this._cls = new Set(); this._text = "";
      const self = this;
      this.classList = {
        add: (...c) => c.forEach((x) => self._cls.add(x)),
        remove: (...c) => c.forEach((x) => self._cls.delete(x)),
        contains: (c) => self._cls.has(c),
        toggle: (c, force) => { const on = force === undefined ? !self._cls.has(c) : !!force; if (on) self._cls.add(c); else self._cls.delete(c); return on; },
      };
      if (this.tagName === "IFRAME") {
        const posted = [];
        this.contentWindow = { posted, postMessage: (msg, origin) => posted.push({ msg: JSON.parse(msg), origin }) };
      }
    }
    get className() { return [...this._cls].join(" "); }
    set className(v) { this._cls = new Set(String(v).split(/\s+/).filter(Boolean)); }
    set textContent(v) { this.children.forEach((c) => { c.parent = null; }); this.children = []; this._text = String(v); }
    get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }
    set innerHTML(v) { this.textContent = ""; this._html = v; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    removeAttribute(k) { delete this.attrs[k]; }
    appendChild(c) { if (c.parent) c.remove(); c.parent = this; this.children.push(c); return c; }
    append(...cs) { cs.forEach((c) => this.appendChild(c)); }
    remove() { if (this.parent) { this.parent.children = this.parent.children.filter((x) => x !== this); this.parent = null; } }
    replaceWith(n) { const p = this.parent; if (!p) return; const i = p.children.indexOf(this); this.remove(); n.parent = p; p.children.splice(i, 0, n); }
    addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
    get isConnected() { let e = this; while (e.parent) e = e.parent; return e === this.doc.body; }
    *walk() { for (const c of this.children) { yield c; yield* c.walk(); } }
    querySelectorAll(sel) { const want = sel.split(".").filter(Boolean); return [...this.walk()].filter((e) => want.every((c) => e._cls.has(c))); }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
    focus() {}
    scrollIntoView() {}
  }
  const doc = { createElement: (tag) => new El(tag, doc), querySelectorAll: () => [] };
  doc.body = new El("body", doc);
  const handlers = [];
  const win = { document: doc, location: { origin: "http://127.0.0.1:7871" }, addEventListener: (t, fn) => { if (t === "message") handlers.push(fn); } };
  win.deliver = (iframe, obj) => handlers.forEach((fn) => fn({ origin: M.EMBED_ORIGIN, source: iframe.contentWindow, data: JSON.stringify(obj) }));
  return win;
}

// A fresh copy of music.js bound to a fake window (the UMD wrapper picks `self` as its root).
function loadWithWindow() {
  const win = fakeWindow();
  const path = require.resolve("../../static/music.js");
  const had = Object.prototype.hasOwnProperty.call(globalThis, "self");
  const old = globalThis.self;
  globalThis.self = win;
  delete require.cache[path];
  try { return { win, VM: require(path) }; } finally {
    delete require.cache[path];
    if (had) globalThis.self = old; else delete globalThis.self;
  }
}

const SONGS = [
  { id: "abcdefghi01", title: "One" }, { id: "abcdefghi02", title: "Two" }, { id: "abcdefghi03", title: "Three" },
];

function setup(opts = {}) {
  const { win, VM } = loadWithWindow();
  const events = [];
  const music = VM.create({ ...opts, onPlayEnd: (r) => events.push(["end", r]), onPlayStart: (x) => events.push(["start", x.id]) });
  const c = music.card({ type: "music", status: "ok", mode: "list", results: SONGS });
  win.document.body.appendChild(c);
  const iframe = () => c.querySelector(".mc-frame");
  const volumes = (f = iframe()) => f.contentWindow.posted.filter((p) => p.msg.func === "setVolume").map((p) => p.msg.args[0]);
  return { win, music, c, events, iframe, volumes };
}

test("duck / unduck: setVolume to the player, previous volume restored, isDucked", () => {
  const { music, c, iframe, volumes } = setup();
  assert.equal(music.duck(), false, "no player -> no-op");
  assert.equal(music.isDucked(), false);
  assert.equal(music.unduck(), false, "not ducked -> no-op");
  music.play(SONGS[0], c);
  const f = iframe();
  assert.equal(music.duck(), true);
  assert.equal(music.isDucked(), true);
  assert.deepEqual(volumes(f), [20]);
  const last = f.contentWindow.posted.at(-1);
  assert.equal(last.origin, M.EMBED_ORIGIN);
  assert.deepEqual({ event: last.msg.event, func: last.msg.func, args: last.msg.args }, { event: "command", func: "setVolume", args: [20] });
  assert.equal(music.unduck(), true);
  assert.equal(music.isDucked(), false);
  assert.deepEqual(volumes(f), [20, 100], "default volume 100 restored");
  assert.equal(music.unduck(), false);
  assert.deepEqual(volumes(f), [20, 100]);
  music.duck(35);
  assert.deepEqual(volumes(f), [20, 100, 35], "custom level");
  music.stop();
});

test("duck is idempotent: ducking twice keeps the original volume to restore", () => {
  const { win, music, c, iframe, volumes } = setup();
  music.play(SONGS[0], c);
  const f = iframe();
  // the player reports the user's volume (60); later reports while ducked do not replace it
  win.deliver(f, { event: "initialDelivery", info: { playerState: -1, volume: 60 } });
  music.duck();
  win.deliver(f, { event: "infoDelivery", info: { volume: 20 } });
  music.duck(10);
  assert.equal(music.isDucked(), true);
  music.unduck();
  assert.deepEqual(volumes(f), [20, 10, 60]);
  music.stop();
});

test("stop / end while ducked clears the duck (normal volume sent first)", () => {
  const { win, music, c, iframe, volumes, events } = setup();
  music.play(SONGS[0], c);
  const f = iframe();
  music.duck();
  music.stop();
  assert.equal(music.isDucked(), false);
  assert.deepEqual(volumes(f), [20, 100]);
  assert.deepEqual(events.at(-1), ["end", "stopped"]);
  assert.equal(music.unduck(), false);
  // a song started later plays at the normal volume (no setVolume)
  music.play(SONGS[1], c);
  assert.deepEqual(volumes(), []);
  // the last song of the list ends by itself while ducked -> duck cleared too
  music.play(SONGS[2], c);
  const f3 = iframe();
  music.duck();
  win.deliver(f3, { event: "onStateChange", info: 0 });
  assert.equal(music.isActive(), false);
  assert.equal(music.isDucked(), false);
  assert.deepEqual(events.at(-1), ["end", "ended"]);
});

test("next / previous / a new song while ducked keep the duck until unduck", () => {
  const { win, music, c, iframe, volumes } = setup();
  music.play(SONGS[0], c);
  win.deliver(iframe(), { event: "infoDelivery", info: { playerState: 1, volume: 80 } });
  music.duck();
  assert.equal(music.next(), true);
  const f2 = iframe();
  assert.equal(music.isDucked(), true);
  assert.deepEqual(volumes(f2), [20], "the new player starts ducked");
  // the new player answers: the ducked volume is sent again (it may have missed the first one)
  win.deliver(f2, { event: "onReady" });
  assert.deepEqual(volumes(f2), [20, 20]);
  music.pause();
  music.resume();
  assert.equal(music.isDucked(), true, "pause / resume do not touch the duck");
  assert.equal(music.previous(), true);
  const f1 = iframe();
  assert.deepEqual(volumes(f1), [20]);
  music.unduck();
  assert.deepEqual(volumes(f1), [20, 80], "the volume from before the duck");
  music.stop();
});

test("auto-next while ducked keeps the duck; the new player is ducked when it becomes ready", () => {
  const { win, music, c, iframe, volumes, events } = setup();
  music.play(SONGS[0], c);
  music.duck(15);
  win.deliver(iframe(), { event: "onStateChange", info: 0 });   // song 1 ended -> song 2
  assert.deepEqual(events.slice(-2), [["end", "replaced"], ["start", SONGS[1].id]]);
  assert.equal(music.isDucked(), true);
  const f2 = iframe();
  win.deliver(f2, { event: "initialDelivery", info: { playerState: -1, volume: 100 } });
  assert.deepEqual(volumes(f2), [15, 15]);
  music.unduck();
  assert.deepEqual(volumes(f2), [15, 15, 100]);
  music.stop();
});

test("parsePlayerMessage: volume in infoDelivery / initialDelivery", () => {
  assert.deepEqual(M.parsePlayerMessage('{"event":"infoDelivery","info":{"volume":40,"muted":false}}'), { kind: "volume", volume: 40 });
  assert.deepEqual(M.parsePlayerMessage('{"event":"infoDelivery","info":{"playerState":1,"volume":55.4}}'), { kind: "state", state: 1, volume: 55 });
  assert.deepEqual(M.parsePlayerMessage('{"event":"initialDelivery","info":{"volume":70}}'), { kind: "ready", volume: 70 });
  for (const bad of [-1, 101, "50", null, NaN]) {
    assert.equal(M.parsePlayerMessage({ event: "infoDelivery", info: { volume: bad } }), null, String(bad));
  }
  assert.equal(M.cleanVolume(100), 100);
  assert.equal(M.cleanVolume(0), 0);
  assert.equal(M.cleanVolume(Infinity), null);
});

test("queueFold: 3 on phones, 5 otherwise; works with queueVisible", () => {
  assert.equal(M.queueFold(true), 3);
  assert.equal(M.queueFold(false), 5);
  assert.equal(M.queueVisible(10, 0, false, M.queueFold(true)), 3);
  assert.equal(M.queueVisible(10, 6, false, M.queueFold(true)), 7);   // the current song stays visible
  assert.equal(M.queueVisible(10, 0, true, M.queueFold(true)), 10);
});
