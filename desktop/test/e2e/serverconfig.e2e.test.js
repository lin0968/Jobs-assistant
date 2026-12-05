'use strict';
// End-to-end tests of the automatic server address: the real app (Linux Electron, under Xvfb) reads a published
// server config served by this test (VV_DESKTOP_SERVER_CONFIG_URL; http://localhost is accepted only because
// the app is not packaged), against the real FastAPI app with fake models (tests/desktop_fake_server.py).
// Ports 7881/7882 (servers), 7885 (config), 7889 (nothing listens). Run via: bash desktop/scripts/build.sh e2e
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('child_process');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { _electron } = require('playwright-core');
const electronPath = require('electron');

const REPO = process.env.VV_REPO || path.resolve(__dirname, '../../..');
const APP_DIR = path.resolve(__dirname, '../..');
const PY = path.join(REPO, '.venv/bin/python');
const PASSWORD = 'e2e-test-password-1';
const S1 = 'http://127.0.0.1:7881';
const S2 = 'http://127.0.0.1:7882';
const DEAD = 'http://127.0.0.1:7889';
const CONFIG_URL = 'http://127.0.0.1:7885/server.json';
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'vv-desktop-cfg-e2e-'));
const children = [];
let configBody = JSON.stringify({ server: S1 });
let configHits = 0;
let configServer;

function startFake(port) {
  const out = [];
  const child = spawn(PY, ['-I', path.join(REPO, 'tests/desktop_fake_server.py'), String(port), path.join(TMP, `users-${port}.json`)],
    { env: { ...process.env, VV_TEST_PASSWORD: PASSWORD, PYTHONUNBUFFERED: '1' }, stdio: ['ignore', 'pipe', 'pipe'] });
  children.push(child);
  child.stderr.on('data', (d) => out.push(String(d)));
  child.stdout.on('data', (d) => out.push(String(d)));
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error(`fake server ${port} did not start: ${out.join('')}`)), 90000);
    const poll = () => http.get(`http://127.0.0.1:${port}/login`, (r) => { r.resume(); clearTimeout(t); resolve(); })
      .on('error', () => setTimeout(poll, 300));
    poll();
  });
}

function profile(name, files = {}) {
  const dir = path.join(TMP, name);
  fs.mkdirSync(dir, { recursive: true });
  for (const [f, data] of Object.entries(files)) fs.writeFileSync(path.join(dir, f), JSON.stringify(data));
  return dir;
}

const readJson = (dir, f) => JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8'));

async function launch(userData, configUrl = CONFIG_URL) {
  const app = await _electron.launch({
    executablePath: electronPath,
    args: ['--no-sandbox', APP_DIR],
    env: { ...process.env, VV_DESKTOP_USER_DATA: userData, VV_DESKTOP_SERVER_CONFIG_URL: configUrl },
  });
  return { app, win: await app.firstWindow() };
}

const info = (win) => win.evaluate(() => window.vvApp.info());

test.before(async () => {
  configServer = http.createServer((req, res) => {
    configHits += 1;
    if (req.url !== '/server.json') { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(configBody);
  });
  await new Promise((r) => configServer.listen(7885, '127.0.0.1', r));
  await Promise.all([startFake(7881), startFake(7882)]);
});

test.after(() => {
  for (const c of children) c.kill('SIGTERM');
  configServer.close();
  fs.rmSync(TMP, { recursive: true, force: true });
});

test('fresh install: the published address is used and remembered', async () => {
  configBody = JSON.stringify({ server: S1 });
  const dir = profile('fresh');
  const { app, win } = await launch(dir);
  try {
    await win.waitForURL(`${S1}/login`, { timeout: 20000 });
    assert.equal(readJson(dir, 'server-cache.json').server, S1);
    assert.equal(fs.existsSync(path.join(dir, 'settings.json')), false); // no override written
  } finally {
    await app.close().catch(() => {});
  }
});

test('published config unreachable: the last known address is used', async () => {
  const dir = profile('lastknown', { 'server-cache.json': { server: S2 } });
  const { app, win } = await launch(dir, 'http://127.0.0.1:7889/server.json');
  try {
    await win.waitForURL(`${S2}/login`, { timeout: 20000 });
  } finally {
    await app.close().catch(() => {});
  }
});

test('published address that is not https://<name>.proxy.runpod.net is ignored', async () => {
  configBody = JSON.stringify({ server: 'https://example.org' });
  const dir = profile('invalid', { 'server-cache.json': { server: S2 } });
  const { app, win } = await launch(dir);
  try {
    await win.waitForURL(`${S2}/login`, { timeout: 20000 });
    assert.equal(readJson(dir, 'server-cache.json').server, S2);
  } finally {
    await app.close().catch(() => {});
    configBody = JSON.stringify({ server: S1 });
  }
});

test('0.1.0 settings file: its address is not an override; the published address wins', async () => {
  configBody = JSON.stringify({ server: S1 });
  const dir = profile('legacy', { 'settings.json': { server: S2 } });
  const { app, win } = await launch(dir);
  try {
    await win.waitForURL(`${S1}/login`, { timeout: 20000 });
    assert.deepEqual(readJson(dir, 'settings.json'), { version: 2 });
  } finally {
    await app.close().catch(() => {});
  }
});

test('override from Settings wins; "Use automatic address" returns to the published address', async () => {
  configBody = JSON.stringify({ server: S1 });
  const dir = profile('override', { 'settings.json': { version: 2, server: S2 } });
  const { app, win } = await launch(dir);
  try {
    await win.waitForURL(`${S2}/login`, { timeout: 20000 });
    const settingsWin = app.waitForEvent('window');
    await app.evaluate(({ Menu }) => Menu.getApplicationMenu().items[0].submenu.items[0].click());
    const sw = await settingsWin;
    await sw.waitForSelector('#source');
    assert.match(await sw.textContent('#source'), /your address/);
    assert.equal(await sw.isVisible('#reset'), true);
    const closed = sw.waitForEvent('close');
    await sw.click('#reset');
    await closed;
    await win.waitForURL(`${S1}/login`, { timeout: 20000 });
    assert.deepEqual(readJson(dir, 'settings.json'), { version: 2 });
  } finally {
    await app.close().catch(() => {});
  }
});

test('server moved while the app runs: the offline screen re-reads the published address', async () => {
  configBody = JSON.stringify({ server: DEAD });
  const dir = profile('moved');
  const { app, win } = await launch(dir);
  try {
    await win.waitForSelector('#retry', { timeout: 20000 }); // offline screen for the dead address
    const i = await info(win);
    assert.equal(i.server, DEAD);
    assert.equal(i.source, 'published');
    assert.equal(i.update, null); // no self-update in the unpackaged app
    configBody = JSON.stringify({ server: S1 });
    await win.click('#retry');
    await win.waitForURL(`${S1}/login`, { timeout: 20000 });
    assert.equal(readJson(dir, 'server-cache.json').server, S1);
  } finally {
    await app.close().catch(() => {});
  }
});

test('without a config URL (development): no request to any config server', async () => {
  const before = configHits;
  const dir = profile('nourl', { 'settings.json': { server: S2 } });
  const { app, win } = await launch(dir, '');
  try {
    await win.waitForURL(`${S2}/login`, { timeout: 20000 });
    assert.equal(configHits, before);
    assert.deepEqual(readJson(dir, 'settings.json'), { server: S2 }); // legacy file untouched
  } finally {
    await app.close().catch(() => {});
  }
});
