'use strict';
// Silent printing for the server's documents (contract C4, window.vvPrint). The server issues a one-time print
// job ({url: <server origin>/api/docs/print/<token>, copies, pages, duplex, color}); the page shows its own
// confirmation card and then calls vvPrint.print(job). Here (main process):
//   1. validate the job (server origin only, the print-job path only, bounded options);
//   2. download the PDF with the assistant session (no redirects, application/pdf, "%PDF-", at most 50 MB);
//      the bytes are kept in a temp file in the app's temp folder only while printing (deleted afterwards);
//   3. render it with pdf.js in a hidden, sandboxed window (print-render.html; no network, no Node.js; the
//      bytes are passed over IPC, never a path from the page);
//   4. webContents.print({silent: true, deviceName, copies, pageRanges, duplexMode, color}) with a timeout.
// No file paths, no shell, no openExternal. Settings (printer, duplex, color) in <userData>/print-settings.json.
// Fake printer for tests: VV_FAKE_PRINTER_DIR=<dir> -> one printer "VV Fake PDF Printer"; printing writes
// <dir>/<n>.pdf (printToPDF) and <dir>/<n>.json (the effective print options).
//
// The pure functions at the top have no Electron imports (unit-tested in test/unit/print.test.js).
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { originOf } = require('./policy');

const MAX_PDF_BYTES = 50 * 1024 * 1024;
const MAX_COPIES = 20;
const SETTINGS_FILE = 'print-settings.json';
const FAKE_PRINTER = 'VV Fake PDF Printer';
const JOB_PATH = /^\/api\/docs\/print\/[A-Za-z0-9._~-]{1,512}$/;
const ERRORS = ['no_printer', 'offline', 'download', 'not_pdf', 'too_large', 'bad_origin', 'failed'];
const DUPLEX = { simplex: 'simplex', long: 'longEdge', short: 'shortEdge' };
const DEFAULT_SETTINGS = Object.freeze({ printer: '', duplex: 'simplex', color: true });

class PrintError extends Error {
  constructor(code, detail) {
    super(detail || code);
    this.code = ERRORS.includes(code) ? code : 'failed';
  }
}

/** Is `url` a print-job URL of the configured server? Same origin and exactly /api/docs/print/<token>. */
function jobUrlOk(url, serverOrigin) {
  if (typeof url !== 'string' || !serverOrigin || url.length > 2048) return false;
  let u;
  try { u = new URL(url); } catch { return false; }
  if (u.username || u.password || u.search || u.hash) return false;
  return originOf(url) === serverOrigin && JOB_PATH.test(u.pathname);
}

/**
 * "1-3,5" -> [{from: 0, to: 2}, {from: 4, to: 4}] (zero-based, inclusive, as Electron's webContents.print
 * expects). "" / null -> [] (all pages). Throws PrintError('failed') on malformed input. Overlaps are merged,
 * ranges sorted; `total` (optional) clips ranges to the document (a range entirely beyond it is an error).
 */
function parsePageRanges(pages, total) {
  const s = String(pages == null ? '' : pages).replace(/\s+/g, '').replace(/[–—~]/g, '-');
  if (!s) return [];
  if (s.length > 200 || !/^\d+(-\d+)?(,\d+(-\d+)?)*$/.test(s)) throw new PrintError('failed', 'bad page range');
  const out = [];
  for (const part of s.split(',')) {
    const [a, b] = part.split('-').map(Number);
    const from = a, to = b === undefined ? a : b;
    if (from < 1 || to < from || to > 100000) throw new PrintError('failed', 'bad page range');
    out.push({ from: from - 1, to: to - 1 });
  }
  out.sort((x, y) => x.from - y.from);
  const merged = [];
  for (const r of out) {
    const last = merged[merged.length - 1];
    if (last && r.from <= last.to + 1) last.to = Math.max(last.to, r.to);
    else merged.push({ ...r });
  }
  if (Number.isInteger(total) && total > 0) {
    const clipped = merged.filter((r) => r.from < total).map((r) => ({ from: r.from, to: Math.min(r.to, total - 1) }));
    if (!clipped.length) throw new PrintError('failed', 'pages beyond the document');
    return clipped;
  }
  return merged;
}

/** Zero-based ranges -> the 1-based string printToPDF takes ("1-3, 5"). */
function rangesToString(ranges) {
  return ranges.map((r) => (r.from === r.to ? `${r.from + 1}` : `${r.from + 1}-${r.to + 1}`)).join(', ');
}

function duplexMode(d) {
  return DUPLEX[d] || 'simplex';
}

function copiesOk(n) {
  return Number.isInteger(n) && n >= 1 && n <= MAX_COPIES;
}

/**
 * Validate a job from the page. Returns { url, title, copies, pages, ranges, duplex, color, printer }.
 * Throws PrintError('bad_origin') for a URL that is not a print job of the configured server and
 * PrintError('failed') for other bad fields.
 */
function validateJob(job, serverOrigin, defaults = DEFAULT_SETTINGS) {
  if (!job || typeof job !== 'object') throw new PrintError('failed', 'no job');
  if (!jobUrlOk(job.url, serverOrigin)) throw new PrintError('bad_origin', 'not a print job of the server');
  const copies = job.copies === undefined || job.copies === null ? 1 : Number(job.copies);
  if (!copiesOk(copies)) throw new PrintError('failed', 'copies must be 1-20');
  const ranges = parsePageRanges(job.pages);
  const duplex = job.duplex === undefined || job.duplex === null || job.duplex === '' ? defaults.duplex : job.duplex;
  if (!DUPLEX[duplex]) throw new PrintError('failed', 'bad duplex');
  const color = typeof job.color === 'boolean' ? job.color : Boolean(defaults.color);
  const printer = typeof job.printer === 'string' && job.printer.trim() ? job.printer.trim().slice(0, 256) : '';
  const title = typeof job.title === 'string' ? job.title.slice(0, 200) : '';
  return { url: job.url, title, copies, pages: String(job.pages || ''), ranges, duplex, color, printer };
}

/** Response checks: status, content type, size (header) -> null or an error code. */
function checkResponseHead(status, contentType, contentLength) {
  if (status !== 200) return 'download';
  const ct = String(contentType || '').split(';')[0].trim().toLowerCase();
  if (ct !== 'application/pdf') return 'not_pdf';
  if (contentLength !== null && contentLength !== undefined && contentLength !== '' && Number(contentLength) > MAX_PDF_BYTES) {
    return 'too_large';
  }
  return null;
}

/** Body checks: size and "%PDF-" magic -> null or an error code. */
function checkPdfBytes(buf) {
  if (!buf || buf.length > MAX_PDF_BYTES) return buf ? 'too_large' : 'download';
  if (buf.length < 5 || Buffer.from(buf.subarray(0, 5)).toString('latin1') !== '%PDF-') return 'not_pdf';
  return null;
}

function normalizeSettings(s, base = DEFAULT_SETTINGS) {
  const o = s && typeof s === 'object' ? s : {};
  return {
    printer: typeof o.printer === 'string' ? o.printer.trim().slice(0, 256) : base.printer,
    duplex: DUPLEX[o.duplex] ? o.duplex : base.duplex,
    color: typeof o.color === 'boolean' ? o.color : base.color,
  };
}

function loadSettings(userDataDir) {
  try {
    return normalizeSettings(JSON.parse(fs.readFileSync(path.join(userDataDir, SETTINGS_FILE), 'utf8')));
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
}

/** Merge `patch` into the stored settings, write atomically, return the result. */
function saveSettings(userDataDir, patch) {
  const next = normalizeSettings(patch, loadSettings(userDataDir));
  const file = path.join(userDataDir, SETTINGS_FILE);
  fs.mkdirSync(userDataDir, { recursive: true });
  fs.writeFileSync(file + '.tmp', JSON.stringify({ version: 1, ...next }, null, 2) + '\n');
  fs.renameSync(file + '.tmp', file);
  return next;
}

// Windows PRINTER_STATUS_* flags (getPrintersAsync().status on Windows); CUPS: options['printer-state'] 5 = stopped.
const WIN_OFFLINE = 0x80 | 0x1000 | 0x400000;   // OFFLINE | NOT_AVAILABLE | (SERVER_)UNKNOWN
const WIN_PAPER = 0x10 | 0x40;                   // PAPER_OUT | PAPER_PROBLEM
const WIN_ERROR = 0x2 | 0x8 | 0x100000 | 0x200000; // ERROR | PAPER_JAM | NO_TONER | USER_INTERVENTION

/** Best-effort printer status: 'ready' | 'offline' | 'paper' | 'error' | 'unknown'. */
function printerStatus(p, platform = process.platform) {
  const opts = (p && p.options) || {};
  if (platform === 'win32') {
    const st = Number(p && p.status) || 0;
    if (st & WIN_OFFLINE) return 'offline';
    if (st & WIN_PAPER) return 'paper';
    if (st & WIN_ERROR) return 'error';
    return 'ready';
  }
  const cups = Number(opts['printer-state']);
  if (cups === 5) return 'offline';
  if (cups === 3 || cups === 4) return 'ready';
  return p && p.status === 0 ? 'ready' : 'unknown';
}

function toPrinterInfo(p, platform) {
  return {
    name: String(p.name),
    displayName: String(p.displayName || p.name),
    isDefault: Boolean(p.isDefault),
    status: printerStatus(p, platform),
  };
}

/** Which printer to use: the job's, else the saved one, else the system default (must exist in `list`). */
function choosePrinter(list, wanted, saved) {
  if (!list.length) return null;
  for (const n of [wanted, saved]) {
    if (n) {
      const p = list.find((x) => x.name === n);
      if (p) return p;
      if (n === wanted) return null; // an explicitly requested printer that is not there
    }
  }
  return list.find((x) => x.isDefault) || list[0];
}

// ------------------------------------------------------------------ Electron part

/**
 * The print service. deps: { getServerOrigin(), getSession() (assistant session: downloads), app, BrowserWindow,
 * session (Electron module), env, log }.
 */
function createPrintService(deps) {
  const { app, BrowserWindow, getServerOrigin, getSession } = deps;
  const env = deps.env || process.env;
  const log = deps.log || ((m) => console.warn(m));
  const fakeDir = env.VV_FAKE_PRINTER_DIR || '';
  const RENDER_PAGE = path.join(__dirname, 'print-render.html');
  const RENDER_PRELOAD = path.join(__dirname, 'print-render-preload.js');
  const RENDER_TIMEOUT_MS = Number(env.VV_PRINT_RENDER_TIMEOUT_MS) || 120000;
  const PRINT_TIMEOUT_MS = Number(env.VV_PRINT_TIMEOUT_MS) || 120000;
  const DOWNLOAD_TIMEOUT_MS = 60000;
  let queue = Promise.resolve();
  let renderSession = null;

  const userData = () => app.getPath('userData');

  async function listPrinters() {
    if (fakeDir) return [{ name: FAKE_PRINTER, displayName: FAKE_PRINTER, isDefault: true, status: 'ready' }];
    const wins = BrowserWindow.getAllWindows();
    const host = wins.find((w) => !w.isDestroyed());
    if (!host) return [];
    const list = await host.webContents.getPrintersAsync();
    return list.map((p) => toPrinterInfo(p));
  }

  async function download(url) {
    const ses = getSession();
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), DOWNLOAD_TIMEOUT_MS);
    try {
      let r;
      try {
        // redirect: 'error' -> no redirect is followed at all (not to another origin, not anywhere).
        r = await ses.fetch(url, { redirect: 'error', cache: 'no-store', signal: ctrl.signal, credentials: 'omit' });
      } catch {
        throw new PrintError('download', 'cannot download');
      }
      const head = checkResponseHead(r.status, r.headers.get('content-type'), r.headers.get('content-length'));
      if (head) throw new PrintError(head, `download: ${head} (HTTP ${r.status})`);
      const chunks = [];
      let size = 0;
      const reader = r.body.getReader();
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        size += value.length;
        if (size > MAX_PDF_BYTES) { ctrl.abort(); throw new PrintError('too_large'); }
        chunks.push(Buffer.from(value));
      }
      const buf = Buffer.concat(chunks);
      const bad = checkPdfBytes(buf);
      if (bad) throw new PrintError(bad);
      return buf;
    } finally {
      clearTimeout(timer);
    }
  }

  function getRenderSession() {
    if (renderSession) return renderSession;
    const { session } = deps;
    renderSession = session.fromPartition('vv-print-render'); // in memory, separate from the assistant
    const prefix = require('url').pathToFileURL(__dirname + path.sep).href;
    // The render window loads only the app's own files: no network for the (untrusted) PDF content.
    renderSession.webRequest.onBeforeRequest((d, cb) => cb({ cancel: !(d.url.startsWith(prefix) || d.url.startsWith('blob:') || d.url.startsWith('data:')) }));
    renderSession.setPermissionRequestHandler((_wc, _p, cb) => cb(false));
    renderSession.setPermissionCheckHandler(() => false);
    return renderSession;
  }

  /** Render `payload` ({kind:'pdf', data} or {kind:'test', lines}) in a hidden window; resolves with {win, pages}. */
  async function render(payload) {
    const w = new BrowserWindow({
      show: false,
      width: 800,
      height: 1000,
      webPreferences: {
        session: getRenderSession(),
        preload: RENDER_PRELOAD,
        sandbox: true,
        contextIsolation: true,
        nodeIntegration: false,
        webviewTag: false,
        spellcheck: false,
        devTools: false,
        backgroundThrottling: false,
        javascript: true,
      },
    });
    const wc = w.webContents;
    const nonce = crypto.randomBytes(16).toString('hex');
    try {
      const done = new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new PrintError('failed', 'render timeout')), RENDER_TIMEOUT_MS);
        const onDone = (e, n, result) => {
          if (e.sender !== wc || n !== nonce) return;
          clearTimeout(timer);
          require('electron').ipcMain.removeListener('vvprint-render:done', onDone);
          if (result && result.ok && Number.isInteger(result.pages) && result.pages > 0) resolve(result.pages);
          else reject(new PrintError('failed', `render: ${(result && result.error) || 'failed'}`));
        };
        require('electron').ipcMain.on('vvprint-render:done', onDone);
        wc.once('render-process-gone', () => { clearTimeout(timer); reject(new PrintError('failed', 'render crashed')); });
      });
      done.catch(() => {});
      await w.loadFile(RENDER_PAGE);
      wc.send('vvprint-render:job', nonce, payload);
      const pages = await done;
      return { win: w, pages };
    } catch (e) {
      if (!w.isDestroyed()) w.destroy();
      throw e;
    }
  }

  function nextFakeIndex() {
    fs.mkdirSync(fakeDir, { recursive: true });
    const used = fs.readdirSync(fakeDir).map((f) => parseInt(f, 10)).filter((n) => Number.isInteger(n));
    return (used.length ? Math.max(...used) : 0) + 1;
  }

  /** Print the rendered window: real printer (silent) or the fake one (printToPDF + options json). */
  async function printWindow(w, opts) {
    const options = {
      silent: true,
      printBackground: true,
      deviceName: opts.deviceName,
      copies: opts.copies,
      color: opts.color,
      duplexMode: opts.duplexMode,
      margins: { marginType: 'none' },
      ...(opts.pageRanges.length ? { pageRanges: opts.pageRanges } : {}),
    };
    if (fakeDir) {
      const n = nextFakeIndex();
      const pdf = await w.webContents.printToPDF({
        printBackground: true,
        landscape: false,
        preferCSSPageSize: true,
        margins: { marginType: 'none' },
        ...(opts.pageRanges.length ? { pageRanges: rangesToString(opts.pageRanges) } : {}),
      });
      fs.writeFileSync(path.join(fakeDir, `${n}.pdf`), pdf);
      fs.writeFileSync(path.join(fakeDir, `${n}.json`), JSON.stringify({ ...options, kind: opts.kind }, null, 2) + '\n');
      return;
    }
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new PrintError('failed', 'print timeout')), PRINT_TIMEOUT_MS);
      w.webContents.print(options, (ok, reason) => {
        clearTimeout(timer);
        if (ok) resolve();
        else reject(new PrintError('failed', `print: ${reason || 'failed'}`));
      });
    });
  }

  async function pickPrinter(wanted) {
    const list = await listPrinters();
    const p = choosePrinter(list, wanted, loadSettings(userData()).printer);
    if (!p) throw new PrintError('no_printer');
    if (p.status === 'offline') throw new PrintError('offline');
    return p;
  }

  function serial(fn) {
    const run = queue.then(fn, fn);
    queue = run.catch(() => {});
    return run;
  }

  function result(promise, what) {
    return promise.then(() => ({ ok: true }), (e) => {
      const code = e instanceof PrintError ? e.code : 'failed';
      log(`${what} failed: ${code}${e && e.message && e.message !== code ? ` (${e.message})` : ''}`);
      return { ok: false, error: code };
    });
  }

  /** vvPrint.print(job) -> {ok:true} | {ok:false, error}. Never throws. */
  function print(job) {
    return result(serial(async () => {
      const settings = loadSettings(userData());
      const j = validateJob(job, getServerOrigin(), settings);
      const printer = await pickPrinter(j.printer);
      const data = await download(j.url);
      // Kept on disk only while printing (private file in the app's temp folder; deleted below).
      const tmp = path.join(app.getPath('temp'), `vv-print-${crypto.randomBytes(8).toString('hex')}.pdf`);
      fs.writeFileSync(tmp, data, { mode: 0o600 });
      let w = null;
      try {
        const r = await render({ kind: 'pdf', data: new Uint8Array(data) });
        w = r.win;
        const ranges = parsePageRanges(j.pages, r.pages);
        await printWindow(w, {
          kind: 'job', deviceName: printer.name, copies: j.copies, color: j.color,
          duplexMode: duplexMode(j.duplex), pageRanges: ranges,
        });
        log(`printed: ${r.pages} pages, ${ranges.length ? ranges.length + ' ranges' : 'all'}, ${j.copies} copies, ${data.length} bytes`);
      } finally {
        if (w && !w.isDestroyed()) w.destroy();
        fs.rmSync(tmp, { force: true });
      }
    }), 'print');
  }

  /** vvPrint.testPage(): one page with app name, version, printer and date on the chosen printer. */
  function testPage() {
    return result(serial(async () => {
      const settings = loadSettings(userData());
      const printer = await pickPrinter('');
      const lines = [
        `${app.getName()} – printer test page`,
        `Version ${app.getVersion()}`,
        `Printer: ${printer.displayName || printer.name}`,
        `Date: ${new Date().toLocaleString()}`,
        `Duplex: ${settings.duplex}, colour: ${settings.color ? 'yes' : 'no'}`,
      ];
      const r = await render({ kind: 'test', lines });
      try {
        await printWindow(r.win, {
          kind: 'test', deviceName: printer.name, copies: 1, color: settings.color,
          duplexMode: duplexMode(settings.duplex), pageRanges: [],
        });
      } finally {
        if (!r.win.isDestroyed()) r.win.destroy();
      }
    }), 'test page');
  }

  return {
    listPrinters: () => listPrinters().catch(() => []),
    getSettings: async () => loadSettings(userData()),
    setSettings: async (s) => saveSettings(userData(), s),
    print,
    testPage,
  };
}

module.exports = {
  MAX_PDF_BYTES, MAX_COPIES, SETTINGS_FILE, FAKE_PRINTER, ERRORS, DEFAULT_SETTINGS, PrintError,
  jobUrlOk, parsePageRanges, rangesToString, duplexMode, copiesOk, validateJob, checkResponseHead, checkPdfBytes,
  normalizeSettings, loadSettings, saveSettings, printerStatus, toPrinterInfo, choosePrinter, createPrintService,
};
