'use strict';
// Unit tests of the printing bridge's pure parts (src/print.js): job validation, page ranges, copies, duplex,
// download checks, settings file, printer choice and status.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const p = require('../../src/print');

const S = 'https://abc-7870.proxy.runpod.net';
const URL_OK = `${S}/api/docs/print/AbC_123.x-y~z`;

function code(fn) {
  try { fn(); } catch (e) { assert.ok(e instanceof p.PrintError); return e.code; }
  return null;
}

test('job URL: server origin and the print-job path only', () => {
  assert.equal(p.jobUrlOk(URL_OK, S), true);
  assert.equal(p.jobUrlOk('http://localhost:7877/api/docs/print/t1', 'http://localhost:7877'), true);
  for (const u of [
    'https://evil.example/api/docs/print/t1',
    'http://abc-7870.proxy.runpod.net/api/docs/print/t1',          // other scheme
    'https://abc-7870.proxy.runpod.net:8443/api/docs/print/t1',    // other port
    'https://abc-7871.proxy.runpod.net/api/docs/print/t1',         // other pod port
    `${S}/api/docs/print/`, `${S}/api/docs/print/a/b`, `${S}/api/docs/1/pdf`, `${S}/api/docs/print/..%2Fx`,
    `${S}/api/docs/print/t1?x=1`, `${S}/api/docs/print/t1#f`, `https://u:p@abc-7870.proxy.runpod.net/api/docs/print/t1`,
    '/api/docs/print/t1', 'file:///api/docs/print/t1', 'javascript:alert(1)', '', null, 42, `${S}/api/docs/print/${'a'.repeat(3000)}`,
  ]) assert.equal(p.jobUrlOk(u, S), false, String(u));
  assert.equal(p.jobUrlOk(URL_OK, null), false);
});

test('page ranges: "1-3,5" -> zero-based {from,to}', () => {
  assert.deepEqual(p.parsePageRanges('1-3,5'), [{ from: 0, to: 2 }, { from: 4, to: 4 }]);
  assert.deepEqual(p.parsePageRanges(''), []);
  assert.deepEqual(p.parsePageRanges(null), []);
  assert.deepEqual(p.parsePageRanges(' 3 - 5 '), [{ from: 2, to: 4 }]);
  assert.deepEqual(p.parsePageRanges('3–5'), [{ from: 2, to: 4 }]);           // en dash
  assert.deepEqual(p.parsePageRanges('5,1-2,2-3'), [{ from: 0, to: 2 }, { from: 4, to: 4 }]); // sorted, merged
  assert.deepEqual(p.parsePageRanges('2-9', 4), [{ from: 1, to: 3 }]);       // clipped to the document
  for (const bad of ['0', '3-1', 'a', '1-', '-2', '1,,2', '1-2-3', '1;2']) assert.equal(code(() => p.parsePageRanges(bad)), 'failed', bad);
  assert.equal(code(() => p.parsePageRanges('7-9', 4)), 'failed');
  assert.equal(p.rangesToString([{ from: 0, to: 2 }, { from: 4, to: 4 }]), '1-3, 5');
});

test('copies 1-20, duplex mapping', () => {
  assert.equal(p.copiesOk(1), true);
  assert.equal(p.copiesOk(20), true);
  for (const n of [0, 21, 1.5, -1, NaN, '2']) assert.equal(p.copiesOk(n), false, String(n));
  assert.equal(p.duplexMode('simplex'), 'simplex');
  assert.equal(p.duplexMode('long'), 'longEdge');
  assert.equal(p.duplexMode('short'), 'shortEdge');
  assert.equal(p.duplexMode('weird'), 'simplex');
});

test('validateJob: fields, defaults and error codes', () => {
  const j = p.validateJob({ url: URL_OK, title: 'Q3', copies: 2, pages: '1-3,5', duplex: 'long', color: false, printer: ' HP ' }, S);
  assert.deepEqual(j, { url: URL_OK, title: 'Q3', copies: 2, pages: '1-3,5', ranges: [{ from: 0, to: 2 }, { from: 4, to: 4 }], duplex: 'long', color: false, printer: 'HP' });
  const d = p.validateJob({ url: URL_OK }, S, { printer: 'X', duplex: 'short', color: false });
  assert.equal(d.copies, 1);
  assert.equal(d.duplex, 'short');
  assert.equal(d.color, false);
  assert.equal(d.printer, '');
  assert.equal(p.validateJob({ url: URL_OK, copies: '3' }, S).copies, 3);
  assert.equal(code(() => p.validateJob({ url: 'https://evil.example/api/docs/print/t' }, S)), 'bad_origin');
  assert.equal(code(() => p.validateJob({ url: URL_OK }, null)), 'bad_origin');
  assert.equal(code(() => p.validateJob(null, S)), 'failed');
  assert.equal(code(() => p.validateJob({ url: URL_OK, copies: 21 }, S)), 'failed');
  assert.equal(code(() => p.validateJob({ url: URL_OK, copies: 0 }, S)), 'failed');
  assert.equal(code(() => p.validateJob({ url: URL_OK, duplex: 'both' }, S)), 'failed');
  assert.equal(code(() => p.validateJob({ url: URL_OK, pages: 'all of them' }, S)), 'failed');
});

test('download checks: status, content type, size, magic', () => {
  assert.equal(p.checkResponseHead(200, 'application/pdf', '1000'), null);
  assert.equal(p.checkResponseHead(200, 'Application/PDF; charset=binary', null), null);
  assert.equal(p.checkResponseHead(410, 'application/pdf', null), 'download');
  assert.equal(p.checkResponseHead(302, 'application/pdf', null), 'download');
  assert.equal(p.checkResponseHead(200, 'text/html', null), 'not_pdf');
  assert.equal(p.checkResponseHead(200, '', null), 'not_pdf');
  assert.equal(p.checkResponseHead(200, 'application/pdf', String(p.MAX_PDF_BYTES + 1)), 'too_large');
  assert.equal(p.checkPdfBytes(Buffer.from('%PDF-1.7\n...')), null);
  assert.equal(p.checkPdfBytes(new Uint8Array(Buffer.from('%PDF-1.4'))), null);
  assert.equal(p.checkPdfBytes(Buffer.from('<html>')), 'not_pdf');
  assert.equal(p.checkPdfBytes(Buffer.from('%PD')), 'not_pdf');
  assert.equal(p.checkPdfBytes(Buffer.alloc(0)), 'not_pdf');
  assert.equal(p.checkPdfBytes(null), 'download');
  assert.equal(p.checkPdfBytes({ length: p.MAX_PDF_BYTES + 1, subarray: () => Buffer.from('%PDF-') }), 'too_large');
});

test('settings: defaults, merge, validation, atomic file in userData', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vv-print-settings-'));
  try {
    assert.deepEqual(p.loadSettings(dir), { printer: '', duplex: 'simplex', color: true });
    assert.deepEqual(p.saveSettings(dir, { printer: 'HP LaserJet', duplex: 'long' }), { printer: 'HP LaserJet', duplex: 'long', color: true });
    assert.deepEqual(p.saveSettings(dir, { color: false, duplex: 'sideways', extra: 'x' }), { printer: 'HP LaserJet', duplex: 'long', color: false });
    const raw = JSON.parse(fs.readFileSync(path.join(dir, p.SETTINGS_FILE), 'utf8'));
    assert.deepEqual(raw, { version: 1, printer: 'HP LaserJet', duplex: 'long', color: false });
    assert.deepEqual(p.loadSettings(dir), { printer: 'HP LaserJet', duplex: 'long', color: false });
    assert.equal(fs.existsSync(path.join(dir, p.SETTINGS_FILE + '.tmp')), false);
    fs.writeFileSync(path.join(dir, p.SETTINGS_FILE), '{broken');
    assert.deepEqual(p.loadSettings(dir), { printer: '', duplex: 'simplex', color: true });
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('printer choice: job printer, saved printer, system default', () => {
  const list = [{ name: 'A', isDefault: false }, { name: 'B', isDefault: true }];
  assert.equal(p.choosePrinter(list, 'A', 'B').name, 'A');
  assert.equal(p.choosePrinter(list, '', 'A').name, 'A');
  assert.equal(p.choosePrinter(list, '', 'Gone').name, 'B');     // saved printer removed -> default
  assert.equal(p.choosePrinter(list, '', '').name, 'B');
  assert.equal(p.choosePrinter(list, 'Gone', 'A'), null);        // an explicit printer that is not there
  assert.equal(p.choosePrinter([], '', ''), null);
  assert.equal(p.choosePrinter([{ name: 'C', isDefault: false }], '', '').name, 'C');
});

test('printer status (best effort)', () => {
  assert.equal(p.printerStatus({ status: 0 }, 'win32'), 'ready');
  assert.equal(p.printerStatus({ status: 0x80 }, 'win32'), 'offline');
  assert.equal(p.printerStatus({ status: 0x10 }, 'win32'), 'paper');
  assert.equal(p.printerStatus({ status: 0x2 }, 'win32'), 'error');
  assert.equal(p.printerStatus({ options: { 'printer-state': '5' } }, 'linux'), 'offline');
  assert.equal(p.printerStatus({ options: { 'printer-state': '3' } }, 'linux'), 'ready');
  assert.equal(p.printerStatus({}, 'linux'), 'unknown');
  assert.deepEqual(p.toPrinterInfo({ name: 'HP', displayName: 'HP LaserJet', isDefault: 1, status: 0, options: {} }, 'win32'),
    { name: 'HP', displayName: 'HP LaserJet', isDefault: true, status: 'ready' });
  assert.deepEqual(p.ERRORS, ['no_printer', 'offline', 'download', 'not_pdf', 'too_large', 'bad_origin', 'failed']);
});
