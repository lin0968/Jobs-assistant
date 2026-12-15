"use strict";
// run() / context() of static/office.js with a tiny fake page and a fake editor that answers like Collabora.
const test = require("node:test");
const assert = require("node:assert/strict");

const ORIGIN = "http://127.0.0.1:7873", FILE = "fedcba9876543210", FILE2 = "00000000000000aa";
const COMMAND = "vnd.sun.star.script:vv_office.py$run?language=Python&location=share";
const id = (n) => String(n).repeat(16).slice(0, 16);
const realTimeout = globalThis.setTimeout;       // long timers (error texts) must not keep the test process alive
globalThis.setTimeout = (fn, ms, ...a) => { const t = realTimeout(fn, ms, ...a); if (ms >= 5000) t.unref(); return t; };
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

function fakePage() {
  const handlers = new Set(), win = {};
  const emit = (source, obj) => { for (const fn of [...handlers]) fn({ origin: ORIGIN, source, data: JSON.stringify(obj) }); };
  class El {
    constructor(tag) {
      this.tagName = tag.toUpperCase(); this.children = []; this.parent = null; this.attrs = {}; this.on = {}; this.text = ""; this.set = new Set();
      this.classList = { add: (c) => this.set.add(c), remove: (c) => this.set.delete(c), toggle: (c, on) => (on ? this.set.add(c) : this.set.delete(c)), contains: (c) => this.set.has(c) };
      if (tag === "iframe") {
        const w = { sent: [], addEventListener() {}, postMessage: (t) => { const m = JSON.parse(t); w.sent.push(m); setTimeout(() => win.editor(w, m), 0); } };
        this.contentWindow = w;
      }
    }
    set className(v) { this.set = new Set(v.split(/\s+/)); }
    get textContent() { return this.text + this.children.map((c) => c.textContent).join(" "); }
    set textContent(v) { this.text = v; this.children = []; }
    setAttribute(k, v) { this.attrs[k] = v; }
    getAttribute(k) { return this.attrs[k]; }
    appendChild(c) { c.remove(); c.parent = this; this.children.push(c); return c; }
    append(...cs) { cs.forEach((c) => this.appendChild(c)); }
    remove() { if (this.parent) { this.parent.children = this.parent.children.filter((x) => x !== this); this.parent = null; } }
    after(c) { this.parent.appendChild(c); }
    before(c) { this.parent.appendChild(c); }
    addEventListener(type, fn) { this.on[type] = fn; }
    get isConnected() { let e = this; while (e.parent) e = e.parent; return e === doc.body; }
    submit() {}
  }
  const doc = { createElement: (t) => new El(t), addEventListener() {}, activeElement: null, querySelectorAll: () => [] };
  doc.body = new El("body");
  const posts = [];
  Object.assign(win, { document: doc, location: { origin: ORIGIN }, crypto: globalThis.crypto, emit, posts, saves: { stored: 0, failed: 0, last_ok: true },
    addEventListener: (t, fn) => { if (t === "message") handlers.add(fn); }, removeEventListener: (t, fn) => handlers.delete(fn),
    fetch: async (url, o) => {
      if (url === "/api/office/result") { posts.push(JSON.parse(o.body)); return { ok: false, status: 404 }; }
      return { ok: true, json: async () => ({ ...win.saves }) };
    },
    script: (m, req, answer) => answer({ v: 1, id: req.id, ok: true, error: null, results: req.actions.map((a) => ({ op: a.op, ok: true })) }),
    editor: (w, m) => {
      if (m.MessageId === "Get_User_State") emit(w, { MessageId: "Get_User_State_Resp", Values: { State: "active" } });
      else if (m.MessageId === "Action_Save") { win.saves.stored += win.storeOk === false ? 0 : 1; win.saves.failed += win.storeOk === false ? 1 : 0; emit(w, { MessageId: "Action_Save_Resp", Values: { success: true } }); }
      else if (m.MessageId === "CallPythonScript") {
        win.script(m, JSON.parse(m.Values.request.value), (body, commandName = COMMAND) =>
          emit(w, { MessageId: "CallPythonScript-Result", Values: { commandName, success: true, result: { type: "string", value: JSON.stringify(body) } } }));
      }
    } });
  return win;
}

function setup() {
  const win = fakePage(), path = require.resolve("../../static/office.js");
  const old = Object.getOwnPropertyDescriptor(globalThis, "self");
  Object.defineProperty(globalThis, "self", { value: win, configurable: true, writable: true });
  delete require.cache[path];
  let office;
  try { office = require(path).create({ t: (k) => k }); } finally {
    delete require.cache[path];
    if (old) Object.defineProperty(globalThis, "self", old); else delete globalThis.self;
  }
  const open = (file_id = FILE, app = "writer", load = true) => {
    const anchor = win.document.createElement("span"), li = win.document.createElement("li");
    li.appendChild(anchor); win.document.body.appendChild(li);
    const card = office.open({ app, file_id, title: "T", action: "/office/browser/x/cool.html?a=1", access_token: "t" }, anchor);
    const find = (e, tag) => (e.tagName === tag ? e : e.children.map((c) => find(c, tag)).find(Boolean));
    const frame = find(card, "IFRAME"), w = frame.contentWindow;
    const loaded = () => win.emit(w, { MessageId: "App_LoadingStatus", Values: { Status: "Document_Loaded" } });
    if (load) loaded();
    return { card, li, frame, w, loaded, calls: () => w.sent.filter((m) => m.MessageId === "CallPythonScript").map((m) => JSON.parse(m.Values.request.value)) };
  };
  const run = (n, actions, extra = {}) => office.run({ type: "office_actions", id: id(n), app: "writer", file_id: FILE, actions, timeout_ms: 3000, ...extra });
  return { win, office, open, run };
}

test("context: the most recently used open card; closed and cleared cards don't count", async () => {
  const { office, open, run } = setup();
  assert.equal(office.context(), null);
  const a = open(FILE), b = open(FILE2, "calc");
  assert.deepEqual(office.context(), { app: "calc", file_id: FILE2 });
  a.card.on.pointerenter();
  assert.deepEqual(office.context(), { app: "writer", file_id: FILE });
  assert.equal((await run(1, [{ op: "close" }])).ok, true);
  assert.deepEqual(office.context(), { app: "calc", file_id: FILE2 });
  b.li.remove(); office.cleanup();
  assert.equal(office.context(), null);
});

test("run: waits for the editor, then one script call per group; save in between; the result is posted", async () => {
  const { win, open, run } = setup();
  const d = open(FILE, "writer", false);
  const p = run(1, [{ op: "insert_text", text: "hi" }, { op: "undo" }, { op: "save" }, { op: "redo" }]);
  await wait(150); assert.equal(d.calls().length, 0);
  d.loaded();
  const r = await p;
  assert.deepEqual(r, { ok: true, error: null, results: ["insert_text", "undo", "save", "redo"].map((op) => ({ op, ok: true })) });
  assert.deepEqual(d.calls().map((c) => c.actions.map((a) => a.op)), [["insert_text", "undo"], ["redo"]]);
  assert.equal(d.calls()[0].id, id(1)); assert.match(d.calls()[1].id, /^[0-9a-f]{16}$/); assert.notEqual(d.calls()[1].id, id(1));
  assert.deepEqual(win.posts, [{ id: id(1), ...r }]);
});

test("run: every failure is reported and nothing invalid reaches the editor", async () => {
  const { win, open, run } = setup();
  assert.equal((await run(1, [{ op: "undo" }])).error, "no_document");
  const d = open();
  assert.equal((await run(2, [{ op: "undo" }, { op: "macro" }])).error, "bad_action");
  assert.equal((await run(3, [{ op: "goto", cell: "A1" }], { app: "calc" })).error, "unsupported");
  assert.equal(d.calls().length, 0);
  win.script = (m, req, answer) => answer({ v: 1, id: req.id, ok: false, error: "not_found", results: [{ op: "select", ok: false }] });
  assert.deepEqual(await run(4, [{ op: "select", target: "text", find: "x" }, { op: "save" }]), { ok: false, error: "not_found", results: [{ op: "select", ok: false }] });
  assert.equal(win.saves.stored, 0, "nothing runs after a failure");
  assert.deepEqual(win.posts.map((p) => [p.id, p.error]), [[id(1), "no_document"], [id(2), "bad_action"], [id(3), "unsupported"], [id(4), "not_found"]]);
});

test("run: a missing answer times out and does not block the next command; late answers are ignored", async () => {
  const { win, open, run } = setup();
  open();
  const normal = win.script;
  let late;
  win.script = (m, req, answer) => { late = () => answer({ v: 1, id: req.id, ok: true, results: [] }); };
  const first = run(1, [{ op: "undo" }], { timeout_ms: 1000 }), second = run(2, [{ op: "redo" }]);
  assert.equal((await first).error, "timeout");
  win.script = (m, req, answer) => { late(); normal(m, req, answer); };
  assert.equal((await second).ok, true);
});

test("run: one request in flight per editor; another command's result only re-opens the answer slot", async () => {
  const { win, open, run } = setup();
  const d = open();
  let busy = 0, most = 0;
  win.script = (m, req, answer) => {
    if (!req.actions.length) return;                            // the empty request that opens the slot again
    most = Math.max(most, ++busy);
    answer({}, ".uno:Save");
    setTimeout(() => { busy--; answer({ v: 1, id: req.id, ok: true, results: [] }); }, 20);
  };
  const r = await Promise.all([run(1, [{ op: "undo" }]), run(2, [{ op: "undo" }]), run(3, [{ op: "undo" }])]);
  assert.deepEqual(r.map((x) => x.ok), [true, true, true]); assert.equal(most, 1);
  assert.equal(d.calls().filter((c) => !c.actions.length).length, 3);
});

test("run: save and close only count when the file is stored; a closed chat ends a waiting command", async () => {
  const { win, office, open, run } = setup();
  const d = open();
  win.storeOk = false;
  assert.deepEqual(await run(1, [{ op: "save" }]), { ok: false, error: "failed", results: [{ op: "save", ok: false }], notSaved: true });
  assert.equal((await run(2, [{ op: "close" }])).ok, false);
  assert.deepEqual(office.context(), { app: "writer", file_id: FILE }, "still open");
  assert.equal("notSaved" in win.posts[0], false);
  win.storeOk = true; win.script = () => {};
  const p = run(3, [{ op: "undo" }]);
  await wait(50); d.li.remove(); office.cleanup();
  assert.equal((await p).error, "no_document");
});
