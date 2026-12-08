'use strict';
// The build configuration has what self-update and the no-questions install need (checked without building).
const test = require('node:test');
const assert = require('node:assert/strict');
const cfg = require('../../app.config.json');
const pkg = require('../../package.json');
const builder = require('../../electron-builder.config.js');
const { normalizeServer } = require('../../src/policy');
const { configUrlOk } = require('../../src/serverconfig');

test('NSIS target: one click, per user, no elevation, shortcuts, keeps user data, 0.1.0 registry keys', () => {
  assert.deepEqual(builder.win.target, [{ target: 'nsis', arch: ['x64'] }]);
  const n = builder.nsis;
  assert.equal(n.oneClick, true);
  assert.equal(n.perMachine, false);
  assert.equal(n.allowElevation, false);
  assert.equal(n.createDesktopShortcut, 'always');
  assert.equal(n.createStartMenuShortcut, true);
  assert.equal(n.deleteAppDataOnUninstall, false);
  assert.equal(n.guid, cfg.appId); // same uninstall key as the 0.1.0 installer: it is replaced, not duplicated
  assert.equal(n.shortcutName, cfg.productName);
  assert.match(n.artifactName, new RegExp(`^${cfg.executableName}-Setup-\\$\\{version\\}\\.\\$\\{ext\\}$`));
});

test('publish: GitHub releases of the public releases repo; no token in the config', () => {
  assert.equal(builder.publish.length, 1);
  const p = builder.publish[0];
  assert.equal(p.provider, 'github');
  assert.equal(`${p.owner}/${p.repo}`, 'lin0968/Jobs-assistant-releases');
  assert.ok(!('token' in p));
  assert.equal(p.releaseType, 'draft'); // published only by scripts/github_release.js after the checks
  assert.doesNotMatch(JSON.stringify(builder) + JSON.stringify(cfg), /gh[pousr]_[A-Za-z0-9]{20,}|github_pat_/);
});

test('electron-updater is a runtime dependency (pinned); version is x.y.z', () => {
  assert.match(pkg.dependencies['electron-updater'], /^\d+\.\d+\.\d+$/);
  assert.match(pkg.version, /^\d+\.\d+\.\d+$/);
});

test('server config URL is https and the default server is a valid https address', () => {
  assert.equal(configUrlOk(cfg.serverConfigUrl), true);
  assert.match(cfg.serverConfigUrl, /^https:\/\/raw\.githubusercontent\.com\/lin0968\/Jobs-assistant-releases\/main\/server\.json$/);
  const d = normalizeServer(cfg.defaultServer);
  assert.equal(d.ok, true);
  assert.ok(d.origin.startsWith('https://'));
});

test('app version: package-lock.json top-level fields match package.json (release: sed both files)', () => {
  const lock = require('../../package-lock.json');
  assert.equal(lock.version, pkg.version);
  assert.equal(lock.packages[''].version, pkg.version);
});
