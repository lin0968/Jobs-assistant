"use strict";
// Unit tests for static/docs.js (VVDocs core: C2 actions, confirmation card, print path). Run: node --test tests/js/
const test = require("node:test");
const assert = require("node:assert/strict");
const I = require("../../static/i18n.js");
const D = require("../../static/docs.js");

const DOC = { id: "0123456789abcdef", title: "2026 Q3 季報", name: "q3.pdf", type: "pdf", pages: 12, size: 123456 };
const JOB = { id: "j1", doc_id: DOC.id, title: DOC.title, pages_total: 12, url: "/api/docs/print/tok", copies: 2,
  pages: "3-5", duplex: "long", color: false };

function harness({ bridge = null, ua = "Mozilla/5.0 (X11; Linux x86_64)", coarse = false, fetchStatus = 200 } = {}) {
  const calls = { card: [], close: 0, choose: [], library: [], preview: [], notify: [], browser: [], phone: [], fetch: [] };
  const core = D.createCore({
    fetch: async (url, opts) => {
      calls.fetch.push({ url, body: opts && opts.body ? JSON.parse(opts.body) : null });
      return { ok: fetchStatus < 300, status: fetchStatus, json: async () => ({ job: JOB }) };
    },
    vvPrint: () => bridge,
    env: () => ({ ua, coarse }),
    origin: "https://vv.example",
    ui: {
      card: (doc, opts, printer) => calls.card.push({ doc, opts, printer }),
      closeCard: () => calls.close++,
      choose: (l) => calls.choose.push(l),
      deleteHint: (n) => calls.deleteHint = n,
      library: (q) => calls.library.push(q),
      preview: (d) => calls.preview.push(d),
      notify: (k, v, e) => calls.notify.push({ k, v, e: !!e }),
      browserPrint: (u) => calls.browser.push(u),
      phonePrint: (u) => { calls.phone.push(u); return true; },
    },
  });
  return { core, calls };
}
function fakeBridge(result = { ok: true }) {
  const b = {
    version: 1, jobs: [],
    listPrinters: async () => [{ name: "HP", displayName: "HP LaserJet", isDefault: true, status: 0 }],
    getSettings: async () => ({ printer: "HP LaserJet", duplex: "short", color: true }),
    setSettings: async (s) => s,
    print: async (job) => { b.jobs.push(job); return result; },
    testPage: async () => ({ ok: true }),
  };
  return b;
}

test("printPath: desktop bridge first, then phone, then browser", () => {
  assert.equal(D.printPath({ vvPrint: fakeBridge(), ua: "iPhone" }), "desktop");
  assert.equal(D.printPath({ ua: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)" }), "phone");
  assert.equal(D.printPath({ ua: "Mozilla/5.0 (Linux; Android 14)" }), "phone");
  assert.equal(D.printPath({ ua: "Mozilla/5.0 (Windows NT 10.0)", coarse: true }), "phone");
  assert.equal(D.printPath({ ua: "Mozilla/5.0 (Windows NT 10.0)" }), "browser");
  assert.equal(D.printPath({ vvPrint: {} }), "browser");   // no print() -> not a bridge
});

test("errorKey for upload statuses and printErrorKey for bridge codes", () => {
  for (const s of [413, 415, 422, 507]) assert.equal(D.errorKey(s), `docs.err${s}`);
  assert.equal(D.errorKey(500), "docs.errOther");
  assert.equal(D.errorKey(0), "docs.errNet");
  assert.equal(D.printErrorKey("no_printer"), "docs.perrNoPrinter");
  assert.equal(D.printErrorKey("offline"), "docs.perrOffline");
  assert.equal(D.printErrorKey("weird"), "docs.perrFailed");
  assert.equal(D.printErrorKey(undefined), "docs.perrFailed");
});

test("every docs string has en and zh; every key used in docs.js / documents.js exists", () => {
  const fs = require("node:fs"), path = require("node:path");
  for (const [k, v] of Object.entries(D.STRINGS)) {
    assert.match(k, /^docs\.[A-Za-z0-9]+$/);
    assert.ok(v.en && v.zh, k);
    assert.equal(I.has(k), true, k);
  }
  for (const f of ["static/docs.js", "static/sections/documents.js"]) {
    const src = fs.readFileSync(path.join(__dirname, "../..", f), "utf8");
    for (const m of src.matchAll(/"(docs\.[A-Za-z0-9]+)"(?! \+)/g)) assert.ok(I.has(m[1]), `${f}: ${m[1]}`);
  }
  for (const c of ["no_printer", "offline", "download", "not_pdf", "too_large", "bad_origin", "failed", "expired"]) {
    assert.ok(I.has(D.printErrorKey(c)), c);
  }
  for (const s of [413, 415, 422, 507, 500, 0]) assert.ok(I.has(D.errorKey(s)), String(s));
  for (const d of ["simplex", "long", "short"]) assert.ok(I.has(`docs.${d}`));
  assert.equal(I.one("docs.sent", "zh"), "已送到印表機。");
});

test("defaultOpts clamps copies and validates duplex", () => {
  assert.deepEqual(D.defaultOpts({}), { copies: 1, pages: "", duplex: "simplex", color: true });
  assert.deepEqual(D.defaultOpts({ copies: "500", pages: " 3-5 ", duplex: "long", color: false }),
    { copies: 99, pages: "3-5", duplex: "long", color: false });
  assert.equal(D.defaultOpts({ copies: -2, duplex: "both" }).duplex, "simplex");
});

test("apply: list, open, choose, none, unknown", async () => {
  const { core, calls } = harness();
  assert.equal(await core.apply({ type: "docs", op: "list", q: "季報" }), true);
  assert.deepEqual(calls.library, ["季報"]);
  await core.apply({ type: "docs", op: "open", doc: DOC });
  assert.deepEqual(calls.preview, [DOC]);
  await core.apply({ type: "docs", op: "choose", candidates: [DOC, DOC] });
  assert.equal(calls.choose[0].length, 2);
  assert.equal(await core.apply({ type: "docs", op: "none" }), true);
  assert.equal(await core.apply({ type: "docs", op: "explode" }), false);
  assert.equal(await core.apply({ type: "timer", op: "start" }), false);
  assert.equal(await core.apply(null), false);
});

test("print_confirm shows the card and never prints by itself", async () => {
  const b = fakeBridge();
  const { core, calls } = harness({ bridge: b });
  await core.apply({ type: "docs", op: "print_confirm", doc: DOC, opts: { copies: 2, pages: "3-5" } });
  assert.equal(calls.card.length, 1);
  assert.equal(calls.card[0].printer, "HP LaserJet");
  assert.deepEqual(calls.card[0].opts, { copies: 2, pages: "3-5", duplex: "short", color: true });   // printer defaults
  assert.equal(b.jobs.length, 0);
  assert.equal(calls.fetch.length, 0);
  assert.ok(core.pending());
});

test("print_cancel and cancel close the card without printing", async () => {
  const b = fakeBridge();
  const { core, calls } = harness({ bridge: b });
  await core.showCard(DOC, {});
  await core.apply({ type: "docs", op: "print_cancel" });
  assert.equal(core.pending(), null);
  assert.ok(calls.close >= 1);
  await core.showCard(DOC, {});
  core.cancel();
  assert.equal(calls.notify.at(-1).k, "docs.canceled");
  assert.equal(b.jobs.length, 0);
  assert.equal(await core.confirmPrint(), null);   // nothing pending -> nothing to print
});

test("print_go on the desktop calls vvPrint.print with the absolute URL and the default printer", async () => {
  const b = fakeBridge();
  const { core, calls } = harness({ bridge: b });
  const r = await core.apply({ type: "docs", op: "print_go", doc: DOC, job: JOB });
  assert.equal(r, true);
  assert.equal(b.jobs.length, 1);
  assert.equal(b.jobs[0].url, "https://vv.example/api/docs/print/tok");
  assert.equal(b.jobs[0].printer, "HP LaserJet");
  assert.equal(b.jobs[0].copies, 2);
  assert.equal(b.jobs[0].pages, "3-5");
  assert.equal(calls.notify.at(-1).k, "docs.sent");
});

test("desktop print errors are shown per code; a throwing bridge is 'failed'", async () => {
  const off = harness({ bridge: fakeBridge({ ok: false, error: "offline" }) });
  await off.core.printJob(JOB, DOC);
  assert.deepEqual(off.calls.notify.at(-1), { k: "docs.perrOffline", v: null, e: true });
  const bad = fakeBridge(); bad.print = async () => { throw new Error("boom"); };
  const thr = harness({ bridge: bad });
  await thr.core.printJob(JOB, DOC);
  assert.equal(thr.calls.notify.at(-1).k, "docs.perrFailed");
});

test("tap on Print: POST print-job with the card options, then print", async () => {
  const b = fakeBridge();
  const { core, calls } = harness({ bridge: b });
  await core.showCard(DOC, { copies: 1 });
  const r = await core.confirmPrint({ copies: "3", pages: "1-2", duplex: "long", color: false });
  assert.equal(r.path, "desktop");
  assert.equal(calls.fetch.length, 1);
  assert.equal(calls.fetch[0].url, `/api/docs/${DOC.id}/print-job`);
  assert.deepEqual(calls.fetch[0].body, { copies: 3, pages: "1-2", duplex: "long", color: false });
  assert.equal(b.jobs.length, 1);
  assert.equal(core.pending(), null);
});

test("tap on Print: a server error shows text and prints nothing", async () => {
  const b = fakeBridge();
  const { core, calls } = harness({ bridge: b, fetchStatus: 404 });
  await core.showCard(DOC, {});
  assert.equal(await core.confirmPrint(), null);
  assert.equal(b.jobs.length, 0);
  assert.equal(calls.notify.at(-1).e, true);
});

test("browser and phone paths use /api/docs/{id}/pdf", async () => {
  const br = harness();
  await br.core.showCard(DOC, {});
  assert.deepEqual(br.calls.card[0].printer, { key: "docs.browserDialog" });
  const r = await br.core.confirmPrint();
  assert.equal(r.path, "browser");
  assert.deepEqual(br.calls.browser, [`/api/docs/${DOC.id}/pdf`]);
  assert.equal(br.calls.notify.at(-1).k, "docs.browserOpened");

  const ph = harness({ ua: "Mozilla/5.0 (iPhone)" });
  await ph.core.apply({ type: "docs", op: "print_go", doc: DOC, job: JOB });
  assert.deepEqual(ph.calls.phone, [`/api/docs/${DOC.id}/pdf`]);
  assert.equal(ph.calls.notify.at(-1).k, "docs.phoneHint");
});

test("printer_status: from vvPrint, or no desktop printer", async () => {
  const d = harness({ bridge: fakeBridge() });
  await d.core.apply({ type: "docs", op: "printer_status" });
  assert.deepEqual(d.calls.notify.at(-1), { k: "docs.printerNow", v: { printer: "HP LaserJet" }, e: false });
  const n = harness();
  await n.core.apply({ type: "docs", op: "printer_status" });
  assert.equal(n.calls.notify.at(-1).k, "docs.noDesktopPrinter");
  const b = fakeBridge(); b.getSettings = async () => ({ printer: "" }); b.listPrinters = async () => [];
  const e = harness({ bridge: b });
  await e.core.apply({ type: "docs", op: "printer_status" });
  assert.equal(e.calls.notify.at(-1).k, "docs.noPrinterSet");
});

test("fmtSize and typeIcon", () => {
  assert.equal(D.fmtSize(500), "500 B");
  assert.equal(D.fmtSize(2048), "2 KB");
  assert.equal(D.fmtSize(5 * 1024 * 1024), "5.0 MB");
  assert.equal(D.fmtSize(1024 * 1024 * 1024), "1.0 GB");
  assert.equal(D.typeIcon("pdf"), "📕");
  assert.equal(D.typeIcon("zzz"), "📄");
});

test("Cancel / close clears the server's pending confirmation; a server print_cancel does not", async () => {
  const b = fakeBridge();
  const { core, calls } = harness({ bridge: b });
  await core.apply({ type: "docs", op: "print_confirm", doc: DOC, opts: {} });
  core.cancel();
  assert.deepEqual(calls.fetch.map((f) => f.url), ["/api/docs/pending"]);
  await core.apply({ type: "docs", op: "print_confirm", doc: DOC, opts: {} });
  await core.apply({ type: "docs", op: "print_cancel" });
  assert.equal(calls.fetch.length, 1);
  assert.equal(b.jobs.length, 0);
});

test("delete_confirm shows the voice hint; summary/ask answers (op none) need no UI", async () => {
  const { core, calls } = harness();
  assert.equal(await core.apply({ type: "docs", op: "delete_confirm", count: 7 }), true);
  assert.equal(calls.deleteHint, 7);
  assert.equal(await core.apply({ type: "docs", op: "none", data: { doc_id: DOC.id } }), true);
  assert.equal(calls.fetch.length, 0);
});

test("no printer chosen yet: the listPrinters() default is used for the card and the job", async () => {
  const b = fakeBridge();
  b.getSettings = async () => ({ printer: "", duplex: "simplex", color: true });
  b.listPrinters = async () => [{ name: "Other", isDefault: false }, { name: "Brother HL", displayName: "Brother", isDefault: true, status: "ready" }];
  const { core, calls } = harness({ bridge: b });
  await core.showCard(DOC, {});
  assert.equal(calls.card[0].printer, "Brother HL");
  await core.printJob(JOB, DOC);
  assert.equal(b.jobs[0].printer, "Brother HL");
  assert.equal((await D.effectiveSettings(null)), null);
});

test("a failed desktop print followed by a retry tap posts a new print-job (tokens work once)", async () => {
  const b = fakeBridge({ ok: false, error: "offline" });
  const { core, calls } = harness({ bridge: b });
  await core.showCard(DOC, {});
  await core.confirmPrint();
  await core.showCard(DOC, {});
  await core.confirmPrint();
  assert.equal(calls.fetch.filter((f) => f.url.endsWith("/print-job")).length, 2);
});
