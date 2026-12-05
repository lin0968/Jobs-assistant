'use strict';
// Published server config (server.json): parsing, fetching (mocked fetch) and the order of precedence.
const test = require('node:test');
const assert = require('node:assert/strict');
const sc = require('../../src/serverconfig');

const POD = 'https://abc123xyz-7870.proxy.runpod.net';

function res(status, body, { url = '', headers = {} } = {}) {
  return { status, url, headers: { get: (k) => headers[k.toLowerCase()] ?? null }, text: async () => body };
}

test('parse: {"server": "https://..."} only', () => {
  assert.deepEqual(sc.parseServerConfig(JSON.stringify({ server: POD })), { ok: true, origin: POD });
  assert.deepEqual(sc.parseServerConfig(JSON.stringify({ server: `${POD}/`, note: 'x' })), { ok: true, origin: POD });
  for (const bad of [
    JSON.stringify({ server: 'http://abc123xyz-7870.proxy.runpod.net' }),
    JSON.stringify({ server: 'http://127.0.0.1:7870' }),      // no http, not even localhost, from the file
    JSON.stringify({ server: 'abc123xyz-7870.proxy.runpod.net' }), // scheme required in the file
    JSON.stringify({ server: `${POD}/path` }),
    JSON.stringify({ server: 'https://user:pw@example.org' }),
    JSON.stringify({ server: 'javascript:alert(1)' }),
    JSON.stringify({ server: 42 }),
    JSON.stringify({}),
    '[]', 'null', 'not json', '',
    JSON.stringify({ server: POD, pad: 'x'.repeat(sc.MAX_BYTES) }),
  ]) {
    assert.equal(sc.parseServerConfig(bad).ok, false, bad.slice(0, 80));
  }
});

test('parse: only https://<name>.proxy.runpod.net from server.json', () => {
  const parse = (server) => sc.parseServerConfig(JSON.stringify({ server }));
  assert.deepEqual(parse('https://NEWPOD123-7870.proxy.runpod.net'), { ok: true, origin: 'https://newpod123-7870.proxy.runpod.net' });
  for (const bad of [
    'https://example.org',                          // any other https site
    'https://proxy.runpod.net',                     // the suffix itself, no pod name
    'https://a.b.proxy.runpod.net',                 // nested name
    'https://abc-7870.proxy.runpod.net.evil.example', // suffix not at the end
    'https://abc-7870proxy.runpod.net',             // no dot before the suffix
    'https://evilproxy.runpod.net',
    'https://abc-7870.proxy.runpod.net:8443',       // non-default port
    'https://runpod.net',
    'http://abc-7870.proxy.runpod.net',             // not https
  ]) {
    const r = parse(bad);
    assert.equal(r.ok, false, bad);
  }
  assert.match(parse('https://example.org').error, /proxy\.runpod\.net/);
});

test('publishedServerOk', () => {
  assert.equal(sc.publishedServerOk('https://abc-7870.proxy.runpod.net'), true);
  assert.equal(sc.publishedServerOk('https://example.org'), false);
  assert.equal(sc.publishedServerOk('http://127.0.0.1:7881'), false);
  assert.equal(sc.publishedServerOk('http://127.0.0.1:7881', { allowLocalHttp: true }), true);
  assert.equal(sc.publishedServerOk('http://example.org', { allowLocalHttp: true }), false);
  assert.equal(sc.publishedServerOk('not a url'), false);
});

test('parse: http://localhost only with allowLocalHttp (tests of the unpackaged app)', () => {
  const t = JSON.stringify({ server: 'http://127.0.0.1:7881' });
  assert.equal(sc.parseServerConfig(t).ok, false);
  assert.deepEqual(sc.parseServerConfig(t, { allowLocalHttp: true }), { ok: true, origin: 'http://127.0.0.1:7881' });
  assert.equal(sc.parseServerConfig(JSON.stringify({ server: 'http://example.org' }), { allowLocalHttp: true }).ok, false);
});

test('config URL: https only (http://localhost only when allowed, for tests)', () => {
  assert.equal(sc.configUrlOk('https://raw.githubusercontent.com/o/r/main/server.json'), true);
  assert.equal(sc.configUrlOk('http://raw.githubusercontent.com/o/r/main/server.json'), false);
  assert.equal(sc.configUrlOk('http://127.0.0.1:7874/server.json'), false);
  assert.equal(sc.configUrlOk('http://127.0.0.1:7874/server.json', { allowLocalHttp: true }), true);
  assert.equal(sc.configUrlOk('http://example.org/server.json', { allowLocalHttp: true }), false);
  assert.equal(sc.configUrlOk('file:///etc/passwd'), false);
  assert.equal(sc.configUrlOk('not a url'), false);
});

test('fetch: an allowed https site that is not a RunPod proxy is refused', async () => {
  const r = await sc.fetchServerConfig('https://cfg.example/server.json', async (u) => res(200, JSON.stringify({ server: 'https://example.org' }), { url: u }));
  assert.equal(r.ok, false);
  assert.match(r.error, /proxy\.runpod\.net/);
});

test('fetch: good answer', async () => {
  const calls = [];
  const r = await sc.fetchServerConfig('https://cfg.example/server.json', async (u, o) => {
    calls.push([u, o]);
    return res(200, JSON.stringify({ server: POD }), { url: u });
  });
  assert.deepEqual(r, { ok: true, origin: POD });
  assert.equal(calls[0][1].cache, 'no-store');
});

test('fetch: failures never throw', async () => {
  const url = 'https://cfg.example/server.json';
  const cases = [
    [async () => res(404, ''), /HTTP 404/],
    [async () => res(200, 'oops'), /not JSON/],
    [async () => res(200, JSON.stringify({ server: POD }), { url: 'http://cfg.example/server.json' }), /redirected/],
    [async () => res(200, JSON.stringify({ server: POD }), { headers: { 'content-length': '999999' } }), /too large/],
    [async () => { throw new TypeError('fetch failed'); }, /cannot connect/],
  ];
  for (const [fn, want] of cases) {
    const r = await sc.fetchServerConfig(url, fn);
    assert.equal(r.ok, false);
    assert.match(r.error, want);
  }
  assert.match((await sc.fetchServerConfig('http://cfg.example/server.json', async () => res(200, '{}'))).error, /https/);
});

test('fetch: times out', async () => {
  const hang = (_u, o) => new Promise((_res, rej) => o.signal.addEventListener('abort', () => {
    const e = new Error('aborted'); e.name = 'AbortError'; rej(e);
  }));
  const r = await sc.fetchServerConfig('https://cfg.example/server.json', hang, { timeoutMs: 20 });
  assert.deepEqual(r, { ok: false, error: 'timeout' });
});

test('precedence: override > published > last known > default', () => {
  const d = 'https://default.example';
  const o = 'https://override.example';
  const p = 'https://published.example';
  const c = 'https://cached.example';
  assert.deepEqual(sc.resolveServer({ override: o, published: p, cached: c, defaultServer: d }), { origin: o, source: 'override' });
  assert.deepEqual(sc.resolveServer({ override: null, published: p, cached: c, defaultServer: d }), { origin: p, source: 'published' });
  assert.deepEqual(sc.resolveServer({ override: null, published: null, cached: c, defaultServer: d }), { origin: c, source: 'last-known' });
  assert.deepEqual(sc.resolveServer({ override: null, published: null, cached: null, defaultServer: d }), { origin: d, source: 'default' });
});

test('throttle: at most one refresh per interval', () => {
  let now = 0;
  const allow = sc.makeThrottle(60000, () => now);
  assert.equal(allow(), true);
  now = 15000; assert.equal(allow(), false);
  now = 59999; assert.equal(allow(), false);
  now = 60000; assert.equal(allow(), true);
});
