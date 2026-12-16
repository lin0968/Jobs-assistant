"use strict";
// The library copy in static/office.js: "Save to my documents", the name form, Close, and the "office_saved" event, with a
// tiny fake page, a fake editor that answers like Collabora and a fake server. `win.log` is the order of what happened.
const test = require("node:test");
const assert = require("node:assert/strict");
const O = require("../../static/office.js");

const ORIGIN = "http://127.0.0.1:7871", FILE = "fedcba9876543210", FILE2 = "00000000000000aa";
const realTimeout = globalThis.setTimeout;       // long timers must not keep the test process alive
globalThis.setTimeout = (fn, ms, ...a) => { const t = realTimeout(fn, ms, ...a); if (ms >= 5000) t.unref(); return t; };
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(check, what) {
  for (let i = 0; i < 300; i++) { const v = check(); if (v) return v; await wait(10); }
  assert.fail(`timeout: ${what}`);
}

function fakePage() {
  const handlers = new Set(), keys = [], win = { log: [], dirty: true, saves: { stored: 0, failed: 0, last_ok: true } };
  const emit = (source, obj) => { for (const fn of [...handlers]) fn({ origin: ORIGIN, source, data: JSON.stringify(obj) }); };
  class El {
    constructor(tag) {
      this.tagName = tag.toUpperCase(); this.children = []; this.parent = null; this.attrs = {}; this.on = {}; this.text = ""; this.set = new Set(); this.shown = 0;
      this.classList = { add: (c) => this.set.add(c), remove: (c) => this.set.delete(c), toggle: (c, on) => (on ? this.set.add(c) : this.set.delete(c)), contains: (c) => this.set.has(c) };
      if (tag === "iframe") {
        const w = { sent: [], addEventListener() {}, postMessage: (t) => { const m = JSON.parse(t); w.sent.push(m); setTimeout(() => win.editor(w, m), 0); } };
        this.contentWindow = w;
      }
    }
    set className(v) { this.set = new Set(v.split(/\s+/)); }
    get textContent() { return this.text + this.children.map((c) => (typeof c === "string" ? c : c.textContent)).join(""); }
    set textContent(v) { this.text = v; this.children = []; }
    setAttribute(k, v) { this.attrs[k] = v; }
    getAttribute(k) { return this.attrs[k]; }
    put(c, i) { if (typeof c !== "string") { c.remove(); c.parent = this; } this.children.splice(i(), 0, c); return c; }
    appendChild(c) { return this.put(c, () => this.children.length); }
    append(...cs) { cs.forEach((c) => this.appendChild(c)); }
    remove() { if (this.parent) { this.parent.children = this.parent.children.filter((x) => x !== this); this.parent = null; } }
    after(c) { const p = this.parent; p.put(c, () => p.children.indexOf(this) + 1); }
    before(c) { const p = this.parent; p.put(c, () => p.children.indexOf(this)); }
    contains(e) { for (let x = e; x; x = x.parent) if (x === this) return true; return false; }
    addEventListener(type, fn) { this.on[type] = fn; }
    get isConnected() { return doc.body.contains(this); }
    all() { return this.children.filter((c) => typeof c !== "string").flatMap((c) => [c, ...c.all()]); }
    $(cls) { return this.all().filter((e) => e.set.has(cls)); }
    click() { if (!this.disabled) this.on.click(); }
    focus() { doc.activeElement = this; } select() { this.selected = true; } submit() {} scrollIntoView() { this.shown++; }
  }
  const doc = { createElement: (t) => new El(t), addEventListener: (t, fn) => { if (t === "keydown") keys.push(fn); }, activeElement: null, querySelectorAll: () => [] };
  doc.body = new El("body");
  Object.assign(win, { document: doc, location: { origin: ORIGIN }, crypto: globalThis.crypto, emit,
    key: (key, target, extra = {}) => { const e = { key, target, prevented: false, preventDefault() { e.prevented = true; }, stopPropagation() {}, ...extra }; keys.forEach((fn) => fn(e)); return e; },
    addEventListener: (t, fn) => { if (t === "message") handlers.add(fn); }, removeEventListener: (t, fn) => handlers.delete(fn),
    library: () => [200, { doc: { id: "d".repeat(16), title: "Report" } }],
    fetch: async (url, o) => {
      if (url === "/api/office/result") return { ok: true, status: 204 };
      if (url.startsWith("/api/office/saves/")) return { ok: true, status: 200, json: async () => ({ ...win.saves }) };
      const { title } = JSON.parse(o.body);
      assert.equal(url, `/api/office/${win.file || FILE}/library`); assert.equal(o.method, "POST");
      win.log.push(`copy ${title}`);
      const [status, body] = await win.library(title);
      return { ok: status === 200, status, json: async () => body };
    },
    editor: (w, m) => {
      if (m.MessageId === "Get_User_State") emit(w, { MessageId: "Get_User_State_Resp", Values: { State: "active" } });
      else if (m.MessageId === "CallPythonScript") {
        const req = JSON.parse(m.Values.request.value), body = { v: 1, id: req.id, ok: true, error: null, results: req.actions.map((a) => ({ op: a.op, ok: true })) };
        win.log.push("edit"); win.dirty = true;
        emit(w, { MessageId: "CallPythonScript-Result", Values: { commandName: "vnd.sun.star.script:vv_office.py$run?x", success: true, result: { type: "string", value: JSON.stringify(body) } } });
      } else if (m.MessageId === "Action_Save") {
        if (!win.dirty) { win.log.push("unmodified"); emit(w, { MessageId: "Action_Save_Resp", Values: { success: false, result: "unmodified" } }); return; }
        emit(w, { MessageId: "Action_Save_Resp", Values: { success: true } });
        setTimeout(() => {             // the upload to our server comes after the answer
          const ok = win.storeOk !== false;
          win.log.push(ok ? "stored" : "upload failed"); win.saves[ok ? "stored" : "failed"] += 1; win.saves.last_ok = ok; win.dirty = !ok;
        }, 20);
      }
    } });
  return win;
}

function setup(library) {
  const win = fakePage(), path = require.resolve("../../static/office.js");
  if (library) win.library = library;
  const old = Object.getOwnPropertyDescriptor(globalThis, "self");
  Object.defineProperty(globalThis, "self", { value: win, configurable: true, writable: true });
  delete require.cache[path];
  let office;
  try { office = require(path).create({ t: (k) => k }); } finally {
    delete require.cache[path];
    if (old) Object.defineProperty(globalThis, "self", old); else delete globalThis.self;
  }
  const open = (file_id = FILE) => {
    const anchor = win.document.createElement("span"), li = win.document.createElement("li");
    li.appendChild(anchor); win.document.body.appendChild(li);
    const card = office.open({ app: "writer", file_id, title: "Document 2026", action: "/office/browser/x/cool.html?a=1", access_token: "t" }, anchor);
    const frame = card.all().find((e) => e.tagName === "IFRAME");
    if (li.contains(card)) win.emit(frame.contentWindow, { MessageId: "App_LoadingStatus", Values: { Status: "Document_Loaded" } });
    const one = (cls) => { const a = card.$(cls); assert.ok(a.length < 2, `${a.length} x ${cls}`); return a[0] || null; };
    return { card, li, frame, w: frame && frame.contentWindow, one, text: () => (one("oc-msg") ? one("oc-msg").textContent : ""), title: () => one("oc-title").textContent,
      click: (cls) => one(cls).click(), input: () => one("oc-input"), closed: () => card.classList.contains("is-closed"), idle: () => !one("oc-lib") || !one("oc-lib").disabled,
      enter: (v) => { if (v !== undefined) one("oc-input").value = v; one("oc-form").on.submit({ preventDefault() {} }); } };
  };
  const run = (actions) => office.run({ type: "office_actions", id: "1".repeat(16), app: "writer", file_id: FILE, actions, timeout_ms: 3000 });
  return { win, office, open, run };
}
const ask = (blank = false) => (title) => (title ? [200, { doc: { id: "d".repeat(16), title } }] : [409, { code: "name_needed", suggest: "Sales plan", blank }]);

test("cleanName, libraryAnswer, openErrorKey", () => {
  assert.equal(O.cleanName("  季報\n 2026\t\u0000Q4 ​"), "季報 2026 Q4");
  assert.equal([...O.cleanName("😀".repeat(200))].length, 120);
  for (const none of [undefined, null, 5, "", " \n\u0007 "]) assert.equal(O.cleanName(none), "");
  assert.deepEqual(O.libraryAnswer(200, { doc: { id: "ab", title: " 季報 ", pages: 1 } }), { title: "季報", id: "ab" });
  assert.deepEqual(O.libraryAnswer(409, { code: "name_needed", suggest: "Plan\n1", blank: true }), { ask: "Plan 1", blank: true });
  assert.deepEqual(O.libraryAnswer(409, { code: "name_needed" }), { ask: "", blank: false });
  for (const [status, body, key] of [[507, { code: "quota" }, "quota"], [413, { code: "too_large" }, "too_large"], [404, { code: "not_found" }, "not_found"],
    [422, { code: "convert_failed" }, "failed"], [415, { code: "bad_type" }, "failed"], [200, {}, "failed"], [200, { doc: { id: "" } }, "failed"], [500, null, "failed"],
    [409, {}, "failed"], [500, { code: "constructor" }, "failed"]]) {
    assert.deepEqual(O.libraryAnswer(status, body), { error: `office.lib.${key}` });
    assert.ok(O.STRINGS[`office.lib.${key}`]);
  }
  assert.deepEqual([{ code: "not_found" }, { code: "bad_type" }, { code: "x" }, null].map(O.openErrorKey),
    ["office.open.not_found", "office.open.bad_type", "office.open.failed", "office.open.failed"]);
});

test("button: the editor's text is stored on the server before the copy is made; title and line of the card", async () => {
  const { win, open } = setup();
  const d = open();
  d.click("oc-lib"); d.click("oc-lib"); d.click("oc-close");                 // a double click does nothing
  assert.equal(d.text(), "office.lib.saving"); assert.equal(d.one("oc-close").disabled, true);
  await until(d.idle, "saved");
  assert.deepEqual(win.log, ["stored", "copy null"]);
  assert.equal(d.text(), "office.lib.saved Report"); assert.equal(d.title(), "Report"); assert.equal(d.closed(), false);
  assert.equal(d.one("oc-close").textContent, "office.close");
  win.emit(d.w, { MessageId: "Doc_ModifiedStatus", Values: { Modified: false } });
  assert.equal(d.text(), "office.lib.saved Report");
  win.emit(d.w, { MessageId: "Doc_ModifiedStatus", Values: { Modified: true } });
  assert.equal(d.text(), "", "no longer true after the next change");
});

test("button: a failed editor save makes no copy", async () => {
  const { win, open } = setup();
  const d = open();
  win.storeOk = false; d.click("oc-lib"); await until(d.idle, "failed");
  assert.deepEqual(win.log, ["upload failed"]); assert.equal(d.text(), "office.voice.save"); assert.ok(d.one("oc-msg").classList.contains("is-error"));
  win.storeOk = true; d.click("oc-lib"); await until(d.idle, "saved");
  assert.equal(d.text(), "office.lib.saved Report");
});

test("new document: asks for its name in the card, voice commands go on meanwhile, the newest text is copied", async () => {
  const { win, open, run } = setup(ask());
  const d = open();
  d.click("oc-lib"); await until(d.input, "form");
  assert.equal(d.input().value, "Sales plan"); assert.equal(d.input().selected, true); assert.equal(win.document.activeElement, d.input());
  assert.equal(d.one("oc-nocopy"), null); assert.equal(d.text(), "");
  assert.ok(d.card.children.indexOf(d.one("oc-form")) < d.card.children.indexOf(d.frame), "above the editor");
  assert.equal((await run([{ op: "undo" }])).ok, true, "the queue is free while the person types a name");
  d.enter("  \n "); assert.equal(d.text(), "office.lib.nameEmpty"); assert.ok(d.input());
  d.enter(" 季報  2026 "); await until(() => !d.input(), "saved");
  assert.deepEqual(win.log, ["stored", "copy null", "edit", "stored", "copy 季報 2026"]);
  assert.equal(d.text(), "office.lib.saved 季報 2026"); assert.equal(d.title(), "季報 2026"); assert.equal(d.closed(), false);
});

test("name form: cancel and Escape end the question only; a typed name survives the Close button and an error", async () => {
  const { win, open } = setup(ask());
  const d = open();
  d.click("oc-lib"); await until(d.input, "form"); d.click("oc-cancel");
  assert.equal(d.input(), null); assert.equal(d.closed(), false);
  d.click("oc-full"); d.click("oc-lib"); await until(d.input, "form");
  win.key("Escape", d.input(), { isComposing: true }); assert.ok(d.input(), "an input method uses Escape itself");
  assert.equal(win.key("Escape", d.input()).prevented, true);
  assert.equal(d.input(), null); assert.ok(d.card.classList.contains("is-full"), "still full screen");
  win.key("Escape", d.frame); assert.equal(d.card.classList.contains("is-full"), false);
  d.click("oc-lib"); await until(d.input, "form"); d.input().value = "Budget";
  d.click("oc-close"); await until(() => d.one("oc-nocopy"), "closing form"); assert.equal(d.input().value, "Budget");
  win.library = () => [507, { code: "quota" }]; d.enter(); await until(d.idle, "error");
  assert.equal(d.text(), "office.lib.quota"); assert.equal(d.input().value, "Budget"); assert.equal(d.closed(), false); assert.ok(d.frame.isConnected);
  win.library = ask(); d.enter(); await until(d.closed, "closed");
  assert.equal(d.text(), "office.lib.saved Budget"); assert.equal(d.input(), null);
});

test("close: a document of the library is stored, copied, checked again, then closed", async () => {
  const { win, office, open } = setup();
  const d = open();
  d.click("oc-close"); assert.equal(d.one("oc-close").textContent, "office.saving"); d.click("oc-close");
  await until(d.closed, "closed");
  assert.deepEqual(win.log, ["stored", "copy null", "unmodified"]);
  assert.equal(d.text(), "office.lib.saved Report"); assert.equal(d.frame.isConnected, false); assert.equal(office.context(), null);
  assert.equal(d.one("oc-lib"), null);
});

test("close: text typed while the copy was made is copied too", async () => {
  let n = 0;
  const { win, open } = setup(() => { if (!n++) win.dirty = true; return [200, { doc: { id: "d".repeat(16), title: "Report" } }]; });
  const d = open();
  d.click("oc-close"); await until(d.closed, "closed");
  assert.deepEqual(win.log, ["stored", "copy null", "stored", "copy null", "unmodified"]);
});

test("close: an empty new document just closes; a failed save keeps the editor as before", async () => {
  const { win, open } = setup(ask(true));
  win.storeOk = false;
  const d = open();
  d.click("oc-close"); await until(d.idle, "failed");
  assert.deepEqual(win.log, ["upload failed"]); assert.equal(d.text(), "office.notSaved"); assert.equal(d.one("oc-close").textContent, "office.closeAnyway");
  win.storeOk = true; d.click("oc-lib"); await until(d.input, "form");          // stored now: an ordinary Close again
  assert.equal(d.one("oc-close").textContent, "office.close");
  d.click("oc-close"); await until(d.closed, "closed");
  assert.equal(d.text(), "office.lib.empty"); assert.equal(d.input(), null);
});

test("close: a new document asks for its name; closing without a copy says so and can still be copied later", async () => {
  const { win, open } = setup(ask());
  const d = open();
  d.click("oc-close"); await until(d.input, "form");
  assert.equal(d.closed(), false); assert.ok(d.frame.isConnected); assert.deepEqual([...d.one("oc-row").children].map((b) => b.textContent), ["office.lib.ok", "office.lib.cancel", "office.lib.noCopy"]);
  win.dirty = true; d.click("oc-nocopy"); await until(d.closed, "closed");
  assert.deepEqual(win.log, ["stored", "copy null", "stored"], "what was typed last is stored");
  assert.equal(d.text(), "office.lib.closedNoCopy");
  d.click("oc-lib"); await until(d.input, "form"); assert.equal(d.one("oc-nocopy"), null);
  d.enter("Late"); await until(() => d.text().startsWith("office.lib.saved"), "saved");
  assert.deepEqual(win.log.slice(3), ["copy null", "copy Late"], "no editor any more"); assert.equal(d.title(), "Late"); assert.equal(d.one("oc-lib"), null);
});

test("close: when the copy fails the editor stays open; next click closes without a copy, or the copy is tried again", async () => {
  const { win, open } = setup(() => [422, { code: "convert_failed" }]);
  const d = open(), e = open(FILE2);
  d.click("oc-close"); await until(d.idle, "error");
  assert.equal(d.text(), "office.lib.failed"); assert.equal(d.closed(), false); assert.equal(d.one("oc-close").textContent, "office.lib.noCopy");
  win.library = () => [200, { doc: { id: "d".repeat(16), title: "Report" } }];
  d.click("oc-lib"); await until(d.idle, "saved"); assert.equal(d.one("oc-close").textContent, "office.close");
  win.file = FILE2; win.library = async () => { throw new Error("offline"); };
  const real = console.error; console.error = () => {};
  try { e.click("oc-close"); await until(e.idle, "error"); } finally { console.error = real; }
  assert.equal(e.text(), "office.lib.failed"); e.click("oc-close"); await until(e.closed, "closed");
  assert.equal(e.text(), "office.lib.closedNoCopy"); assert.ok(e.one("oc-lib"));
});

test("voice close says Saved; office_saved then updates the closed card, or offers the copy", async () => {
  const { win, office, open, run } = setup(ask());
  const d = open();
  assert.equal((await run([{ op: "close" }])).ok, true);
  assert.equal(d.text(), "office.closed"); assert.deepEqual(win.log, ["stored"], "the server makes this copy"); assert.equal(d.one("oc-lib"), null);
  assert.equal(office.saved({ type: "office_saved", file_id: FILE, doc: null, code: "name_needed" }), true);
  assert.equal(d.text(), "office.lib.name_needed"); assert.ok(d.one("oc-lib"));
  assert.match(O.STRINGS["office.lib.name_needed"].en, /^Saved/);
  office.saved({ file_id: FILE, doc: null, code: "quota" });
  assert.equal(d.text(), "office.lib.quota"); d.click("oc-lib"); await until(d.input, "form");
  office.saved({ file_id: FILE, doc: { id: "d".repeat(16), title: "季報" } });       // said meanwhile
  assert.equal(d.text(), "office.lib.saved 季報"); assert.equal(d.title(), "季報"); assert.equal(d.input(), null); assert.equal(d.one("oc-lib"), null);
  assert.equal(office.saved({ file_id: FILE2, doc: null }), false); assert.equal(office.saved(null), false);
});

test("voice save: office_saved on the open card; a voice close during a copy; a cleared chat", async () => {
  const { win, office, open, run } = setup();
  const d = open();
  office.saved({ file_id: FILE, doc: { id: "d".repeat(16), title: "Plan" } });
  assert.equal(d.text(), "office.lib.saved Plan"); assert.equal(d.closed(), false); assert.ok(d.one("oc-lib"));
  let answer; win.library = () => new Promise((r) => { answer = r; });
  d.click("oc-lib"); await until(() => answer, "copy"); assert.equal((await run([{ op: "close" }])).ok, true);
  assert.ok(d.closed()); answer([200, { doc: { id: "d".repeat(16), title: "Plan" } }]); await until(() => d.text() === "office.lib.saved Plan", "line");
  const e = open(); answer = null; e.click("oc-lib"); await until(() => answer, "copy");
  e.li.remove(); office.cleanup(); answer([409, { code: "name_needed" }]); await wait(30);
  assert.equal(e.input(), null); assert.equal(office.saved({ file_id: FILE, doc: null, code: "quota" }), true, "the closed card is still there");
  d.li.remove(); office.cleanup(); assert.equal(office.saved({ file_id: FILE, doc: null, code: "quota" }), false);
});

test("a document that is open keeps its one card", async () => {
  const { win, office, open } = setup();
  const a = open(), b = open(FILE2), again = open();
  assert.equal(again.card, a.card); assert.equal(again.li.contains(a.card), false); assert.equal(a.card.shown, 1); assert.equal(b.card.shown, 0);
  assert.equal(office.context().file_id, FILE, "spoken commands mean it now");
  a.click("oc-close"); await until(a.closed, "closed");
  const c = open(); assert.notEqual(c.card, a.card); assert.equal(c.card.getAttribute("data-file-id"), FILE); assert.ok(win.log.length);
});
