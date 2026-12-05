'use strict';
// Stored settings: override, last known address, migration of the 0.1.0 settings file.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const s = require('../../src/settings');

const POD = 'https://abc123xyz-7870.proxy.runpod.net';
const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'vv-settings-'));
const read = (dir, f) => JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8'));

test('no files: no override, no cache', () => {
  const d = tmp();
  assert.equal(s.loadOverride(d), null);
  assert.equal(s.loadOverride(d, { migrateLegacy: true }), null);
  assert.equal(s.loadCache(d), null);
});

test('override: any https address (not limited to RunPod), save (validated, normalised), load, clear', () => {
  const o = tmp();
  assert.equal(s.saveServer(o, 'https://example.org').ok, true);
  assert.equal(s.loadOverride(o, { migrateLegacy: true }), 'https://example.org');
});

test('override: save (validated, normalised), load, clear', () => {
  const d = tmp();
  assert.equal(s.saveServer(d, 'http://example.org').ok, false);
  assert.equal(fs.existsSync(path.join(d, s.SETTINGS)), false);
  assert.equal(s.saveServer(d, `${POD}/`).ok, true);
  assert.deepEqual(read(d, s.SETTINGS), { version: 2, server: POD });
  assert.equal(s.loadOverride(d), POD);
  assert.equal(s.loadOverride(d, { migrateLegacy: true }), POD); // a version-2 override is kept
  s.clearServer(d);
  assert.deepEqual(read(d, s.SETTINGS), { version: 2 });
  assert.equal(s.loadOverride(d), null);
});

test('0.1.0 file with automatic address: becomes the last known address, no override', () => {
  const d = tmp();
  fs.writeFileSync(path.join(d, s.SETTINGS), JSON.stringify({ server: POD }));
  assert.equal(s.loadOverride(d, { migrateLegacy: true }), null);
  assert.deepEqual(read(d, s.SETTINGS), { version: 2 });
  assert.equal(s.loadCache(d), POD);
});

test('0.1.0 file: an existing cache is not replaced; an http or non-RunPod address is not cached', () => {
  const d = tmp();
  s.saveCache(d, 'https://newer-7870.proxy.runpod.net');
  fs.writeFileSync(path.join(d, s.SETTINGS), JSON.stringify({ server: POD }));
  s.loadOverride(d, { migrateLegacy: true });
  assert.equal(s.loadCache(d), 'https://newer-7870.proxy.runpod.net');
  const d3 = tmp();
  fs.writeFileSync(path.join(d3, s.SETTINGS), JSON.stringify({ server: 'https://example.org' }));
  assert.equal(s.loadOverride(d3, { migrateLegacy: true }), null);
  assert.equal(s.loadCache(d3), null);
  const d2 = tmp();
  fs.writeFileSync(path.join(d2, s.SETTINGS), JSON.stringify({ server: 'http://127.0.0.1:7870' }));
  assert.equal(s.loadOverride(d2, { migrateLegacy: true }), null);
  assert.equal(s.loadCache(d2), null);
});

test('0.1.0 file without automatic address (development, tests): still the override, file untouched', () => {
  const d = tmp();
  fs.writeFileSync(path.join(d, s.SETTINGS), JSON.stringify({ server: POD }));
  assert.equal(s.loadOverride(d), POD);
  assert.deepEqual(read(d, s.SETTINGS), { server: POD });
});

test('cache: https://<name>.proxy.runpod.net only, unreadable files ignored', () => {
  const d = tmp();
  s.saveCache(d, POD, new Date('2026-12-05T00:00:00Z'));
  assert.deepEqual(read(d, s.CACHE), { server: POD, updatedAt: '2026-12-05T00:00:00.000Z' });
  assert.equal(s.loadCache(d), POD);
  fs.writeFileSync(path.join(d, s.CACHE), JSON.stringify({ server: 'http://localhost:7870' }));
  assert.equal(s.loadCache(d), null);
  fs.writeFileSync(path.join(d, s.CACHE), JSON.stringify({ server: 'https://example.org' })); // edited by hand
  assert.equal(s.loadCache(d), null);
  fs.writeFileSync(path.join(d, s.CACHE), '{broken');
  assert.equal(s.loadCache(d), null);
  fs.writeFileSync(path.join(d, s.SETTINGS), '{broken');
  assert.equal(s.loadOverride(d, { migrateLegacy: true }), null);
});
