'use strict';
// Automatic server address: every installed app reads a small published file (server.json in the public
// releases repo, served over HTTPS) to learn the current server, so moving the server to a new pod needs no
// work on the PCs. Order of precedence (resolveServer):
//   1. the user's override from Settings (for testing),
//   2. the published server.json, when it could be read now,
//   3. the last address read from it (server-cache.json),
//   4. the built-in default (app.config.json defaultServer).
// Only https://<name>.proxy.runpod.net addresses (default port) are accepted from the file, and the file itself
// must be fetched over https. (The Settings override may be any https address.)
// The file: {"server": "https://<POD_ID>-7870.proxy.runpod.net"} (other keys are ignored).
const { normalizeServer } = require('./policy');

const MAX_BYTES = 4096;
const LOCAL_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]']);
const PUBLISHED_HOST_SUFFIX = '.proxy.runpod.net';

/**
 * May an address from server.json (or the cache of it) be used? Only https://<name>.proxy.runpod.net on the
 * default port; allowLocalHttp: also http://localhost (tests of the unpackaged app only). `origin` must already be
 * normalised (normalizeServer).
 */
function publishedServerOk(origin, { allowLocalHttp = false } = {}) {
  let u;
  try { u = new URL(origin); } catch { return false; }
  if (allowLocalHttp && u.protocol === 'http:' && LOCAL_HOSTS.has(u.hostname)) return true;
  const host = u.hostname.toLowerCase();
  return u.protocol === 'https:' && u.port === '' && host.endsWith(PUBLISHED_HOST_SUFFIX)
    && host.length > PUBLISHED_HOST_SUFFIX.length && !host.slice(0, -PUBLISHED_HOST_SUFFIX.length).includes('.');
}

/** Is `url` an acceptable location for the server config? https only; http://localhost only when allowed (tests). */
function configUrlOk(url, { allowLocalHttp = false } = {}) {
  let u;
  try { u = new URL(url); } catch { return false; }
  if (u.username || u.password) return false;
  if (u.protocol === 'https:') return true;
  return allowLocalHttp && u.protocol === 'http:' && LOCAL_HOSTS.has(u.hostname);
}

/**
 * Parse the text of server.json: {ok: true, origin} or {ok: false, error}. Only https:// servers
 * (allowLocalHttp: also http://localhost, for the tests of the unpackaged app only).
 */
function parseServerConfig(text, { allowLocalHttp = false } = {}) {
  if (typeof text !== 'string' || text.length > MAX_BYTES) return { ok: false, error: 'missing or too large' };
  let data;
  try { data = JSON.parse(text); } catch { return { ok: false, error: 'not JSON' }; }
  if (!data || typeof data !== 'object' || typeof data.server !== 'string') return { ok: false, error: 'no "server" string' };
  if (!/^https:\/\//i.test(data.server.trim()) && !(allowLocalHttp && configUrlOk(data.server.trim(), { allowLocalHttp }))) {
    return { ok: false, error: 'server must start with https://' };
  }
  const n = normalizeServer(data.server);
  if (!n.ok) return { ok: false, error: n.error };
  if (!publishedServerOk(n.origin, { allowLocalHttp })) return { ok: false, error: `server must be https://<name>${PUBLISHED_HOST_SUFFIX}` };
  return { ok: true, origin: n.origin };
}

/**
 * Fetch and parse the server config. `fetchFn` is a fetch()-like function (Electron's net.fetch in the app,
 * a mock in tests). Never throws: {ok: true, origin} or {ok: false, error}.
 */
async function fetchServerConfig(url, fetchFn, { timeoutMs = 5000, allowLocalHttp = false } = {}) {
  if (!configUrlOk(url, { allowLocalHttp })) return { ok: false, error: 'config URL must be https' };
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const r = await fetchFn(url, { signal: ctrl.signal, cache: 'no-store', redirect: 'follow' });
    // A redirect must not leave https (Response.url may be empty in Electron: then it is the requested URL).
    if (r.url && !configUrlOk(r.url, { allowLocalHttp })) return { ok: false, error: 'redirected away from https' };
    if (r.status !== 200) return { ok: false, error: `HTTP ${r.status}` };
    const len = Number(r.headers && r.headers.get && r.headers.get('content-length'));
    if (len > MAX_BYTES) return { ok: false, error: 'too large' };
    return parseServerConfig(await r.text(), { allowLocalHttp });
  } catch (e) {
    return { ok: false, error: e && e.name === 'AbortError' ? 'timeout' : 'cannot connect' };
  } finally {
    clearTimeout(timer);
  }
}

/** Pick the server: {origin, source} with source 'override' | 'published' | 'last-known' | 'default'. */
function resolveServer({ override, published, cached, defaultServer }) {
  if (override) return { origin: override, source: 'override' };
  if (published) return { origin: published, source: 'published' };
  if (cached) return { origin: cached, source: 'last-known' };
  return { origin: normalizeServer(defaultServer).origin, source: 'default' };
}

/**
 * Rate limiter for refreshes triggered by the offline screen (it retries every 15 s): at most one fetch per
 * `minIntervalMs`. Returns true when a fetch may run now.
 */
function makeThrottle(minIntervalMs, now = () => Date.now()) {
  let last = -Infinity;
  return () => {
    const t = now();
    if (t - last < minIntervalMs) return false;
    last = t;
    return true;
  };
}

module.exports = { configUrlOk, publishedServerOk, parseServerConfig, fetchServerConfig, resolveServer, makeThrottle, MAX_BYTES };
