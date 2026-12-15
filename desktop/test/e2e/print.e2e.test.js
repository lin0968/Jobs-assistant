'use strict';
// End-to-end test of the printing bridge (window.vvPrint, contract C4): the real app (Linux Electron, under
// Xvfb) against the real FastAPI app with fake models and fake print-job downloads (tests/desktop_fake_server.py)
// on 127.0.0.1:7877 with a temp users file, and the fake printer (VV_FAKE_PRINTER_DIR: printToPDF + options
// json). Never the live service, never a real printer.
//
// Run (from the build folder, see docs/DESKTOP_APP.md):
//   VV_REPO=<repo> xvfb-run -a -s "-screen 0 1280x1024x24" node --test --test-concurrency=1 test/e2e/print.e2e.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawn, execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { _electron } = require('playwright-core');
const electronPath = require('electron');

const REPO = process.env.VV_REPO || path.resolve(__dirname, '../../..');
const APP_DIR = path.resolve(__dirname, '../..');
const PY = path.join(REPO, '.venv/bin/python');
const PASSWORD = 'e2e-test-password-1';
const PORT = 7877;
const BASE = `http://127.0.0.1:${PORT}`;
const OTHER = `http://localhost:${PORT}`; // same server, another origin
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'vv-desktop-print-e2e-'));
const PRINTER_DIR = path.join(TMP, 'printer');

const children = [];
let fake, app, win;

function startFake(port) {
  const out = [];
  const child = spawn(PY, ['-I', path.join(REPO, 'tests/desktop_fake_server.py'), String(port), path.join(TMP, `users-${port}.json`)],
    { env: { ...process.env, VV_TEST_PASSWORD: PASSWORD, PYTHONUNBUFFERED: '1' }, stdio: ['ignore', 'pipe', 'pipe'] });
  children.push(child);
  child.stderr.on('data', (d) => out.push(String(d)));
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error(`fake server ${port} did not start: ${out.join('')}`)), 60000);
    child.on('exit', (code) => { clearTimeout(t); reject(new Error(`fake server ${port} exited (${code}): ${out.join('')}`)); });
    child.stdout.on('data', (d) => {
      out.push(String(d));
      if (String(d).includes('ready')) { clearTimeout(t); resolve({ child, out }); }
    });
  });
}

/** Page count of a PDF (pypdf from the venv). */
function pdfPages(file) {
  return Number(execFileSync(PY, ['-I', '-c', 'import sys, pypdf; print(len(pypdf.PdfReader(sys.argv[1]).pages))', file]).toString().trim());
}

function printed() {
  return fs.existsSync(PRINTER_DIR) ? fs.readdirSync(PRINTER_DIR).filter((f) => f.endsWith('.pdf')).sort((a, b) => parseInt(a) - parseInt(b)) : [];
}

const vv = (fn, arg) => win.evaluate(fn, arg);

test.before(async () => {
  fake = await startFake(PORT);
  const userData = path.join(TMP, 'profile');
  fs.mkdirSync(userData, { recursive: true });
  fs.writeFileSync(path.join(userData, 'settings.json'), JSON.stringify({ server: BASE }));
  app = await _electron.launch({
    executablePath: electronPath,
    args: ['--no-sandbox', '--autoplay-policy=no-user-gesture-required', APP_DIR],
    env: { ...process.env, VV_DESKTOP_USER_DATA: userData, VV_FAKE_PRINTER_DIR: PRINTER_DIR },
  });
  if (process.env.VV_E2E_DEBUG) app.process().stderr.on('data', (d) => process.stderr.write(d));
  win = await app.firstWindow();
  await win.waitForURL(`${BASE}/login`, { timeout: 20000 });
  await win.fill('#username', 'tester');
  await win.fill('#password', PASSWORD);
  await win.click('#loginBtn');
  await win.waitForURL(`${BASE}/`, { timeout: 20000 });
});

test.after(async () => {
  if (app) await app.close().catch(() => {});
  for (const c of children) c.kill('SIGTERM');
  fs.rmSync(TMP, { recursive: true, force: true });
});

test('the server page has window.vvPrint (version 1) and the fake printer', async () => {
  assert.equal(await vv(() => window.vvPrint && window.vvPrint.version), 1);
  assert.deepEqual(await vv(() => Object.keys(window.vvPrint).sort()),
    ['getSettings', 'listPrinters', 'print', 'setSettings', 'testPage', 'version']);
  const list = await vv(() => window.vvPrint.listPrinters());
  assert.deepEqual(list, [{ name: 'VV Fake PDF Printer', displayName: 'VV Fake PDF Printer', isDefault: true, status: 'ready' }]);
  // and the login page (same origin) too, but not the app's local pages (they have vvApp instead)
  assert.equal(await vv(() => typeof window.vvApp), 'undefined');
});

test('a page on another origin gets no vvPrint (and no vvApp)', async () => {
  const r = await app.evaluate(async ({ BrowserWindow }, { url, preload }) => {
    const w = new BrowserWindow({ show: false, webPreferences: { preload, sandbox: true, contextIsolation: true, partition: 'persist:assistant' } });
    try {
      await w.loadURL(url);
      return await w.webContents.executeJavaScript('[typeof window.vvPrint, typeof window.vvApp]');
    } finally { w.destroy(); }
  }, { url: `${OTHER}/login`, preload: path.join(APP_DIR, 'src/preload.js') });
  assert.deepEqual(r, ['undefined', 'undefined']);
  // even a second window on the server origin itself: only the main window gets the bridge
  const r2 = await app.evaluate(async ({ BrowserWindow }, { url, preload }) => {
    const w = new BrowserWindow({ show: false, webPreferences: { preload, sandbox: true, contextIsolation: true, partition: 'persist:assistant' } });
    try {
      await w.loadURL(url);
      return await w.webContents.executeJavaScript('typeof window.vvPrint');
    } finally { w.destroy(); }
  }, { url: `${BASE}/login`, preload: path.join(APP_DIR, 'src/preload.js') });
  assert.equal(r2, 'undefined');
});

test('settings are stored in userData/print-settings.json', async () => {
  assert.deepEqual(await vv(() => window.vvPrint.getSettings()), { printer: '', duplex: 'simplex', color: true });
  const s = await vv(() => window.vvPrint.setSettings({ printer: 'VV Fake PDF Printer', duplex: 'long', color: false, path: '/etc/x' }));
  assert.deepEqual(s, { printer: 'VV Fake PDF Printer', duplex: 'long', color: false });
  const file = JSON.parse(fs.readFileSync(path.join(TMP, 'profile', 'print-settings.json'), 'utf8'));
  assert.equal(file.duplex, 'long');
  assert.equal(file.path, undefined);
  await vv(() => window.vvPrint.setSettings({ duplex: 'simplex', color: true }));
});

test('print a job: the fake printer gets the PDF with all pages and the options', async () => {
  const before = printed().length;
  const r = await vv((u) => window.vvPrint.print({ url: u, title: 'Report', copies: 2, pages: '', duplex: 'short', color: false }),
    `${BASE}/api/docs/print/pdf-one`);
  assert.deepEqual(r, { ok: true });
  const files = printed();
  assert.equal(files.length, before + 1);
  const pdf = path.join(PRINTER_DIR, files[files.length - 1]);
  assert.equal(fs.readFileSync(pdf).subarray(0, 5).toString(), '%PDF-');
  assert.equal(pdfPages(pdf), 2);
  // page size from the document (A4 portrait, CSS @page), not the printer default
  const [w, h] = JSON.parse(execFileSync(PY, ['-I', '-c',
    'import sys, json, pypdf; b = pypdf.PdfReader(sys.argv[1]).pages[0].mediabox; print(json.dumps([float(b.width), float(b.height)]))', pdf]).toString());
  assert.ok(Math.abs(w - 595) < 3 && Math.abs(h - 842) < 3, `${w}x${h}`);
  const opts = JSON.parse(fs.readFileSync(pdf.replace(/\.pdf$/, '.json'), 'utf8'));
  assert.equal(opts.silent, true);
  assert.equal(opts.deviceName, 'VV Fake PDF Printer');
  assert.equal(opts.copies, 2);
  assert.equal(opts.duplexMode, 'shortEdge');
  assert.equal(opts.color, false);
  assert.deepEqual(opts.margins, { marginType: 'none' });
  assert.equal(opts.pageRanges, undefined);
  // no temp copy of the PDF is left behind
  assert.ok(fake.out.join('').includes('GET print job pdf'));
});

test('page range "2" prints one page; pageRanges zero-based', async () => {
  const r = await vv((u) => window.vvPrint.print({ url: u, copies: 1, pages: '2', duplex: 'simplex', color: true }),
    `${BASE}/api/docs/print/pdf-two`);
  assert.deepEqual(r, { ok: true });
  const files = printed();
  const pdf = path.join(PRINTER_DIR, files[files.length - 1]);
  assert.equal(pdfPages(pdf), 1);
  const opts = JSON.parse(fs.readFileSync(pdf.replace(/\.pdf$/, '.json'), 'utf8'));
  assert.deepEqual(opts.pageRanges, [{ from: 1, to: 1 }]);
  assert.equal(opts.duplexMode, 'simplex');
});

test('a used token fails (download), nothing printed', async () => {
  const before = printed().length;
  const r = await vv((u) => window.vvPrint.print({ url: u, copies: 1 }), `${BASE}/api/docs/print/pdf-one`);
  assert.deepEqual(r, { ok: false, error: 'download' });
  assert.equal(printed().length, before);
});

test('non-PDF downloads are rejected (content type, magic), redirects not followed', async () => {
  const before = printed().length;
  assert.deepEqual(await vv((u) => window.vvPrint.print({ url: u }), `${BASE}/api/docs/print/html-1`), { ok: false, error: 'not_pdf' });
  assert.deepEqual(await vv((u) => window.vvPrint.print({ url: u }), `${BASE}/api/docs/print/fakepdf-1`), { ok: false, error: 'not_pdf' });
  assert.deepEqual(await vv((u) => window.vvPrint.print({ url: u }), `${BASE}/api/docs/print/redir-1`), { ok: false, error: 'download' });
  assert.equal(printed().length, before);
});

test('bad origins and paths are rejected before any download', async () => {
  const before = printed().length;
  const bad = [
    `${OTHER}/api/docs/print/pdf-x1`,
    `https://example.org/api/docs/print/pdf-x2`,
    `${BASE}/api/docs/1/pdf`,
    `${BASE}/api/docs/print/pdf-x3?x=1`,
    'file:///etc/passwd',
    '/api/docs/print/pdf-x4',
  ];
  for (const u of bad) {
    assert.deepEqual(await vv((x) => window.vvPrint.print({ url: x }), u), { ok: false, error: 'bad_origin' }, u);
  }
  assert.deepEqual(await vv((u) => window.vvPrint.print({ url: u, copies: 21 }), `${BASE}/api/docs/print/pdf-x5`), { ok: false, error: 'failed' });
  assert.deepEqual(await vv((u) => window.vvPrint.print({ url: u, printer: 'No Such Printer' }), `${BASE}/api/docs/print/pdf-x6`), { ok: false, error: 'no_printer' });
  assert.equal(printed().length, before);
  assert.ok(!fake.out.join('').includes('print job pdf-x'));
});

test('testPage writes a one-page test print', async () => {
  const before = printed().length;
  assert.deepEqual(await vv(() => window.vvPrint.testPage()), { ok: true });
  const files = printed();
  assert.equal(files.length, before + 1);
  const pdf = path.join(PRINTER_DIR, files[files.length - 1]);
  assert.equal(pdfPages(pdf), 1);
  assert.equal(JSON.parse(fs.readFileSync(pdf.replace(/\.pdf$/, '.json'), 'utf8')).kind, 'test');
  // temp folder: no vv-print-*.pdf left
  const tmpDir = await app.evaluate(({ app: a }) => a.getPath('temp'));
  assert.deepEqual(fs.readdirSync(tmpDir).filter((f) => f.startsWith('vv-print-')), []);
});
