'use strict';
// The app's only stored setting: the server address, in <userData>/settings.json (on Windows:
// %APPDATA%\<productName>\settings.json). No passwords or tokens are ever stored here.
const fs = require('fs');
const path = require('path');
const { normalizeServer } = require('./policy');

function file(userDataDir) {
  return path.join(userDataDir, 'settings.json');
}

/** The configured server origin; the built-in default when nothing (valid) is stored. */
function loadServer(userDataDir, defaultServer) {
  try {
    const data = JSON.parse(fs.readFileSync(file(userDataDir), 'utf8'));
    const n = normalizeServer(data.server);
    if (n.ok) return n.origin;
  } catch {
    // missing or unreadable: use the default
  }
  return normalizeServer(defaultServer).origin;
}

/** Validate and store; returns the normalizeServer() result. Written atomically (temp file + rename). */
function saveServer(userDataDir, input) {
  const n = normalizeServer(input);
  if (!n.ok) return n;
  fs.mkdirSync(userDataDir, { recursive: true });
  const tmp = file(userDataDir) + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify({ server: n.origin }, null, 2) + '\n');
  fs.renameSync(tmp, file(userDataDir));
  return n;
}

module.exports = { loadServer, saveServer };
