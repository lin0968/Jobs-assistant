'use strict';
// Self-update logic with a mocked electron-updater and fake timers (no network, no Electron).
const test = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { createUpdater, updatesEnabled, feedConfigOk, SIX_HOURS_MS } = require('../../src/updater');

function mockUpdater({ fail = false } = {}) {
  const u = new EventEmitter();
  u.checks = 0;
  u.installs = [];
  u.checkForUpdates = async () => {
    u.checks += 1;
    if (fail) { const e = new Error('net::ERR_INTERNET_DISCONNECTED'); u.emit('error', e); throw e; }
    return null;
  };
  u.quitAndInstall = (...args) => { u.installs.push(args); };
  return u;
}

function fakeTimers() {
  const t = { timeouts: [], intervals: [], cleared: [] };
  t.setTimeout = (fn, ms) => { t.timeouts.push({ fn, ms }); return { id: `t${t.timeouts.length}` }; };
  t.setInterval = (fn, ms) => { t.intervals.push({ fn, ms }); return { id: `i${t.intervals.length}` }; };
  t.clearTimeout = (h) => t.cleared.push(h);
  t.clearInterval = (h) => t.cleared.push(h);
  return t;
}

test('updates only in the packaged Windows app, and can be switched off', () => {
  assert.equal(updatesEnabled({ isPackaged: true, platform: 'win32', env: {} }), true);
  assert.equal(updatesEnabled({ isPackaged: false, platform: 'win32', env: {} }), false); // dev / e2e tests
  assert.equal(updatesEnabled({ isPackaged: true, platform: 'linux', env: {} }), false);
  assert.equal(updatesEnabled({ isPackaged: true, platform: 'win32', env: { VV_DESKTOP_NO_UPDATE: '1' } }), false);
});

test('configures electron-updater: background download, install on quit, no pre-releases or downgrades', () => {
  const u = mockUpdater();
  createUpdater({ autoUpdater: u, timers: fakeTimers() });
  assert.equal(u.autoDownload, true);
  assert.equal(u.autoInstallOnAppQuit, true);
  assert.equal(u.allowPrerelease, false);
  assert.equal(u.allowDowngrade, false);
  assert.equal(u.autoRunAppAfterInstall, true);
});

test('checks 10 s after start and then every 6 hours; start() twice does not double the timers', async () => {
  const u = mockUpdater();
  const t = fakeTimers();
  const up = createUpdater({ autoUpdater: u, timers: t });
  up.start();
  up.start();
  assert.equal(t.timeouts.length, 1);
  assert.equal(t.timeouts[0].ms, 10000);
  assert.equal(t.intervals.length, 1);
  assert.equal(t.intervals[0].ms, SIX_HOURS_MS);
  assert.equal(SIX_HOURS_MS, 6 * 3600 * 1000);
  await t.timeouts[0].fn();
  await t.intervals[0].fn();
  assert.equal(u.checks, 2);
  up.stop();
  assert.equal(t.cleared.length, 1); // the first-check timer already ran; only the interval is left
});

test('no overlapping checks', async () => {
  const u = mockUpdater();
  let release;
  u.checkForUpdates = () => { u.checks += 1; return new Promise((r) => { release = r; }); };
  const up = createUpdater({ autoUpdater: u, timers: fakeTimers() });
  const first = up.check();
  assert.equal(await up.check(), false);
  release();
  assert.equal(await first, true);
  assert.equal(u.checks, 1);
});

test('a failed check (offline) is logged, never thrown, and retried at the next interval', async () => {
  const u = mockUpdater({ fail: true });
  const logs = [];
  const up = createUpdater({ autoUpdater: u, timers: fakeTimers(), log: (m) => logs.push(m) });
  assert.equal(await up.check(), false);
  assert.equal(up.getState().status, 'error');
  assert.ok(logs.some((m) => /ERR_INTERNET_DISCONNECTED/.test(m)));
  assert.equal(await up.check(), false); // next interval: tries again
  assert.equal(u.checks, 2);
});

test('downloaded update: one notice per version, state and menu callback, restart installs silently', () => {
  const u = mockUpdater();
  const notices = [];
  const states = [];
  const up = createUpdater({ autoUpdater: u, timers: fakeTimers(), notify: (v) => notices.push(v), onChange: (s) => states.push(s) });
  assert.equal(up.restartAndInstall(), false); // nothing downloaded yet
  assert.equal(u.installs.length, 0);
  u.emit('update-available', { version: '0.3.0' });
  assert.equal(up.getState().status, 'downloading');
  u.emit('update-downloaded', { version: '0.3.0' });
  u.emit('update-downloaded', { version: '0.3.0' }); // again (e.g. after the next check): no second notice
  assert.deepEqual(notices, ['0.3.0']);
  assert.equal(up.getState().downloaded, '0.3.0');
  assert.equal(states.at(-1).status, 'downloaded');
  // a later check that finds nothing newer keeps the "downloaded" state (it is installed on quit)
  u.emit('update-not-available', {});
  assert.equal(up.getState().status, 'downloaded');
  assert.equal(up.restartAndInstall(), true);
  assert.deepEqual(u.installs, [[true, true]]); // isSilent, isForceRunAfter
});

test('a failing notice does not break the updater', () => {
  const u = mockUpdater();
  const up = createUpdater({ autoUpdater: u, timers: fakeTimers(), notify: () => { throw new Error('no toast'); } });
  u.emit('update-downloaded', { version: '0.3.0' });
  assert.equal(up.getState().downloaded, '0.3.0');
});

test('feed config: GitHub over https or a generic https URL only', () => {
  const gh = 'owner: lin0968\nrepo: Jobs-assistant-releases\nprovider: github\nupdaterCacheDirName: vision-voice-desktop-updater\n';
  assert.equal(feedConfigOk(gh).ok, true);
  assert.equal(feedConfigOk(gh + 'protocol: http\n').ok, false);
  assert.equal(feedConfigOk(gh.replace('owner: lin0968\n', '')).ok, false);
  assert.equal(feedConfigOk(gh + 'host: evil.example\n').ok, false);
  assert.equal(feedConfigOk('provider: generic\nurl: https://example.org/updates\n').ok, true);
  assert.equal(feedConfigOk('provider: generic\nurl: http://example.org/updates\n').ok, false);
  assert.equal(feedConfigOk('provider: s3\nbucket: x\n').ok, false);
  assert.equal(feedConfigOk(null).ok, false);
});
