'use strict';
// Check that latest.yml (electron-updater's metadata) matches the installer: version, file name, size and the
// sha512 that the installed apps verify before installing an update.
//   node scripts/check_latest_yml.js <latest.yml> <installer.exe> [<expected version>]
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const [yml, exe, wantVersion] = process.argv.slice(2);
if (!yml || !exe) { console.error('usage: node check_latest_yml.js <latest.yml> <installer.exe> [version]'); process.exit(2); }
const text = fs.readFileSync(yml, 'utf8');
const top = (k) => {
  const m = new RegExp(`^${k}:\\s*(.+?)\\s*$`, 'm').exec(text);
  return m ? m[1].replace(/^(['"])(.*)\1$/, '$2') : '';
};
const sha = crypto.createHash('sha512').update(fs.readFileSync(exe)).digest('base64');
const size = fs.statSync(exe).size;
const problems = [];
if (wantVersion && top('version') !== wantVersion) problems.push(`version ${top('version')} != ${wantVersion}`);
if (top('path') !== path.basename(exe)) problems.push(`path ${top('path')} != ${path.basename(exe)}`);
if (top('sha512') !== sha) problems.push('sha512 does not match the installer');
if (!new RegExp(`^\\s*(- )?url:\\s*${path.basename(exe).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*$`, 'm').test(text)) problems.push('files[].url is not the installer');
if (!new RegExp(`^\\s*size:\\s*${size}\\s*$`, 'm').test(text)) problems.push(`size ${size} not listed`);
if (problems.length) { console.error(`latest.yml check FAILED: ${problems.join('; ')}`); process.exit(1); }
console.log(`latest.yml ok: ${top('version')} ${path.basename(exe)} ${size} bytes sha512 ${sha.slice(0, 16)}…`);
