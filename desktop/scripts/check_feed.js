'use strict';
// Check the update feed written into the app (resources/app-update.yml): GitHub releases of the releases repo
// from app.config.json, over HTTPS (the same check the app runs before it enables self-update).
//   node scripts/check_feed.js <app-update.yml>
const fs = require('fs');
const path = require('path');
const { feedConfigOk } = require('../src/updater');
const { releases } = require('../app.config.json');

const file = process.argv[2];
let text = null;
try { text = fs.readFileSync(file, 'utf8'); } catch { /* reported below */ }
const r = feedConfigOk(text);
const right = text && new RegExp(`^owner: ${releases.owner}$`, 'm').test(text) && new RegExp(`^repo: ${releases.repo}$`, 'm').test(text);
if (!r.ok || !right) {
  console.error(`update feed check FAILED (${path.basename(file || '?')}): ${r.ok ? `not ${releases.owner}/${releases.repo}` : r.error}`);
  process.exit(1);
}
console.log(`update feed ok: github ${releases.owner}/${releases.repo}`);
