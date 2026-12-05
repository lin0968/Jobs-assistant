'use strict';
// Stored settings, all in <userData> (on Windows %APPDATA%\<productName>). No passwords or tokens, ever.
//  - settings.json      {"version": 2, "server": "<address>"}: "server" only when the user set an address by hand
//                       in Settings (an override, mainly for testing). Without it the address is automatic.
//  - server-cache.json  {"server": "<address>", "updatedAt": "..."}: the last address read from the published
//                       server config (server.json in the releases repo); used when that file cannot be read.
// The 0.1.0 app wrote {"server": ...} without "version"; see loadOverride() for how that is treated.
const fs = require('fs');
const path = require('path');
const { normalizeServer } = require('./policy');
const { publishedServerOk } = require('./serverconfig');

const SETTINGS = 'settings.json';
const CACHE = 'server-cache.json';

function readJson(file) {
  try {
    const data = JSON.parse(fs.readFileSync(file, 'utf8'));
    return data && typeof data === 'object' ? data : null;
  } catch {
    return null; // missing or unreadable
  }
}

function writeJson(file, data) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = file + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(data, null, 2) + '\n');
  fs.renameSync(tmp, file); // atomic
}

/**
 * The user's override (an origin) or null.
 * A legacy 0.1.0 file ({"server"} without "version") holds whatever address was typed in back then, usually
 * just the pod of that time. When the automatic address is in use (migrateLegacy), that address becomes the
 * last known address instead of an override, so updated apps follow the published server config, and the file
 * is rewritten as version 2 without override. Without the automatic address (development, tests) it stays the
 * override, as before.
 */
function loadOverride(userDataDir, { migrateLegacy = false, allowLocalHttp = false } = {}) {
  const file = path.join(userDataDir, SETTINGS);
  const data = readJson(file);
  if (!data) return null;
  const n = normalizeServer(data.server);
  if (data.version === undefined && migrateLegacy) {
    // only an address that server.json could also give (https://<name>.proxy.runpod.net) becomes "last known"
    if (n.ok && publishedServerOk(n.origin, { allowLocalHttp }) && !loadCache(userDataDir, { allowLocalHttp })) {
      saveCache(userDataDir, n.origin);
    }
    writeJson(file, { version: 2 });
    return null;
  }
  return n.ok ? n.origin : null;
}

/** Validate and store an override; returns the normalizeServer() result. Written atomically. */
function saveServer(userDataDir, input) {
  const n = normalizeServer(input);
  if (!n.ok) return n;
  writeJson(path.join(userDataDir, SETTINGS), { version: 2, server: n.origin });
  return n;
}

/** Remove the override: back to the automatic address. */
function clearServer(userDataDir) {
  writeJson(path.join(userDataDir, SETTINGS), { version: 2 });
}

/** Last address read from the published server config (same rules as server.json; allowLocalHttp: tests), or null. */
function loadCache(userDataDir, { allowLocalHttp = false } = {}) {
  const data = readJson(path.join(userDataDir, CACHE));
  const n = normalizeServer(data && data.server);
  return n.ok && publishedServerOk(n.origin, { allowLocalHttp }) ? n.origin : null;
}

function saveCache(userDataDir, origin, now = new Date()) {
  writeJson(path.join(userDataDir, CACHE), { server: origin, updatedAt: now.toISOString() });
}

/** Override or the given default (without the automatic address). */
function loadServer(userDataDir, defaultServer) {
  return loadOverride(userDataDir) || normalizeServer(defaultServer).origin;
}

module.exports = { loadOverride, saveServer, clearServer, loadCache, saveCache, loadServer, SETTINGS, CACHE };
