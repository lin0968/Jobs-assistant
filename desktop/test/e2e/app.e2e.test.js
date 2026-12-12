'use strict';
// End-to-end tests: the real app (Linux Electron, under Xvfb) against the real FastAPI app with fake models
// (tests/desktop_fake_server.py) on 127.0.0.1:7871/7872 and temp users files. Never the live service.
// Run via: bash desktop/scripts/build.sh e2e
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
const S1 = 'http://127.0.0.1:7871';
const S2 = 'http://127.0.0.1:7872';
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'vv-desktop-e2e-'));
const children = [];
const servers = [];

function startFake(port) {
  const out = [];
  const child = spawn(PY, ['-I', path.join(REPO, 'tests/desktop_fake_server.py'), String(port), path.join(TMP, `users-${port}.json`)],
    { env: { ...process.env, VV_TEST_PASSWORD: PASSWORD, PYTHONUNBUFFERED: '1' }, stdio: ['ignore', 'pipe', 'pipe'] });
  children.push(child);
  child.stderr.on('data', (d) => out.push(String(d)));
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error(`fake server ${port} did not start: ${out.join('')}`)), 60000);   // 60 s: a cold start on a busy pod can take ~30 s
    child.stdout.on('data', (d) => {
      out.push(String(d));
      if (String(d).includes('ready')) { clearTimeout(t); resolve({ child, out }); }
    });
  });
}

function startHttp(port, handler) {
  const srv = http.createServer(handler);
  servers.push(srv);
  return new Promise((resolve) => srv.listen(port, '127.0.0.1', () => resolve(srv)));
}

function profile(name, server) {
  const dir = path.join(TMP, name);
  fs.mkdirSync(dir, { recursive: true });
  if (server) fs.writeFileSync(path.join(dir, 'settings.json'), JSON.stringify({ server }));
  return dir;
}

async function launch(userData) {
  const app = await _electron.launch({
    executablePath: electronPath,
    // --no-sandbox: Chromium refuses to run as root (the pod) with its OS sandbox; the app's own
    // web-content sandboxing (sandbox: true, contextIsolation) is unaffected.
    args: ['--no-sandbox', '--use-fake-device-for-media-stream', APP_DIR],
    env: { ...process.env, VV_DESKTOP_USER_DATA: userData },
  });
  const win = await app.firstWindow();
  return { app, win };
}

async function login(win, base) {
  await win.waitForURL(`${base}/login`, { timeout: 20000 });
  await win.fill('#username', 'tester');
  await win.fill('#password', PASSWORD);
  await win.click('#loginBtn');
  await win.waitForURL(`${base}/`, { timeout: 20000 });
  await win.waitForSelector('#logout');
}

let fake1;
test.before(async () => { fake1 = await startFake(7871); });
test.after(() => {
  for (const c of children) c.kill('SIGTERM');
  for (const s of servers) s.close();
  fs.rmSync(TMP, { recursive: true, force: true });
});

test('login, cookie kept across app restarts, Origin accepted, logout', async () => {
  const dir = profile('login', S1);
  let { app, win } = await launch(dir);
  try {
    await login(win, S1);
    // The server page has no access to the app or to Node.js.
    assert.equal(await win.evaluate(() => typeof window.vvApp), 'undefined');
    assert.equal(await win.evaluate(() => typeof require), 'undefined');
    assert.equal(await win.evaluate(() => typeof process), 'undefined');
    // A POST from the app's page carries the server's own Origin and passes the server's CSRF check.
    assert.equal(await win.evaluate(() => fetch('/api/reset', { method: 'POST' }).then((r) => r.status)), 200);
    await new Promise((r) => setTimeout(r, 300));
    assert.ok(fake1.out.join('').includes(`POST /api/reset origin=${S1} status=200`), fake1.out.join(''));
    // Session cookie: HttpOnly, Secure, SameSite=Strict, persistent (expires with the server's 12 h limit).
    const cookies = await app.evaluate(async ({ session }) =>
      (await session.fromPartition('persist:assistant').cookies.get({ name: '__Host-vv_session' }))
        .map((c) => ({ secure: c.secure, httpOnly: c.httpOnly, sameSite: c.sameSite, session: c.session, exp: c.expirationDate })));
    assert.equal(cookies.length, 1);
    assert.deepEqual({ ...cookies[0], exp: undefined }, { secure: true, httpOnly: true, sameSite: 'strict', session: false, exp: undefined });
    const hours = (cookies[0].exp - Date.now() / 1000) / 3600;
    assert.ok(hours > 11.9 && hours <= 12.01, `cookie lifetime ${hours} h`);
    // Nothing secret in the stored settings.
    assert.deepEqual(JSON.parse(fs.readFileSync(path.join(dir, 'settings.json'), 'utf8')), { server: S1 });
    await app.close();

    ({ app, win } = await launch(dir)); // restart: still logged in
    await win.waitForURL(`${S1}/`, { timeout: 20000 });
    await win.waitForSelector('#logout');
    await win.click('#logout');
    await win.waitForURL(/\/login\?logout=1$/, { timeout: 20000 });
    await app.close();

    ({ app, win } = await launch(dir)); // restart after logout: login form again
    await win.waitForURL(`${S1}/login`, { timeout: 20000 });
    const left = await app.evaluate(async ({ session }) =>
      (await session.fromPartition('persist:assistant').cookies.get({ name: '__Host-vv_session' })).length);
    assert.equal(left, 0);
    const passwordFiles = fs.readdirSync(dir, { recursive: true }).filter((f) => /login data|password/i.test(String(f)));
    assert.deepEqual(passwordFiles, []); // Chromium's password store is not used
  } finally {
    await app.close().catch(() => {});
  }
});

test('offline screen with retry; RunPod-style 502 page counts as offline', async () => {
  const dir = profile('offline', S2); // nothing listens on 7872 yet
  const { app, win } = await launch(dir);
  let fake2;
  try {
    await win.waitForSelector('#offline:not([hidden])', { timeout: 20000 });
    assert.match(await win.textContent('#offline h1'), /offline/);
    assert.equal(await win.textContent('#server'), S2);
    assert.match(await win.textContent('#auto'), /Trying again automatically in \d+ s/);
    fake2 = await startFake(7872);
    // On a busy machine the fake server can take ~30 s to start: the app's own automatic retry (every 15 s) may
    // already have reached it, and then there is no Retry button left to click.
    if (await win.isVisible('#retry').catch(() => false)) await win.click('#retry', { timeout: 5000 }).catch(() => {});
    await win.waitForURL(`${S2}/login`, { timeout: 20000 });
  } finally {
    await app.close().catch(() => {});
    if (fake2) fake2.child.kill('SIGTERM');
  }
  await startHttp(7873, (req, res) => { res.writeHead(502, { 'content-type': 'text/html' }); res.end('<h1>502 Bad Gateway</h1>'); });
  const p = await launch(profile('502', 'http://127.0.0.1:7873'));
  try {
    await p.win.waitForSelector('#offline:not([hidden])', { timeout: 20000 });
    assert.match(await p.win.textContent('#reason'), /HTTP 502/);
  } finally {
    await p.app.close().catch(() => {});
  }
});

test('links to other sites open in the browser, not in the app', async () => {
  const { app, win } = await launch(profile('links', S1));
  try {
    await win.waitForURL(`${S1}/login`, { timeout: 20000 });
    await app.evaluate(({ shell }) => {
      global.__opened = [];
      shell.openExternal = async (u) => { global.__opened.push(u); };
    });
    await win.evaluate(() => {
      const a = document.createElement('a');
      a.href = 'https://example.org/page'; document.body.appendChild(a); a.click();
      const b = document.createElement('a');
      b.href = 'https://example.net/'; b.target = '_blank'; document.body.appendChild(b); b.click();
      window.open('https://example.com/x');
      window.open('file:///etc/passwd');
      window.open('javascript:alert(1)');
    });
    await new Promise((r) => setTimeout(r, 800));
    const opened = await app.evaluate(() => global.__opened);
    assert.deepEqual(opened.sort(), ['https://example.com/x', 'https://example.net/', 'https://example.org/page']);
    assert.equal(win.url(), `${S1}/login`);
    assert.equal(app.windows().length, 1);
  } finally {
    await app.close().catch(() => {});
  }
});

test('camera/microphone only for the configured server; other permissions denied', async () => {
  await startHttp(7874, (req, res) => { res.writeHead(200, { 'content-type': 'text/html' }); res.end('<p>other site</p>'); });
  const { app, win } = await launch(profile('perm', S1));
  try {
    await win.waitForURL(`${S1}/login`, { timeout: 20000 });
    const tracks = await win.evaluate(() => navigator.mediaDevices.getUserMedia({ audio: true, video: true })
      .then((s) => { const n = s.getTracks().map((t) => t.kind).sort(); s.getTracks().forEach((t) => t.stop()); return n; }, (e) => e.name));
    assert.deepEqual(tracks, ['audio', 'video']);
    assert.equal(await win.evaluate(() => Notification.requestPermission()), 'denied');
    assert.equal(await win.evaluate(() => navigator.permissions.query({ name: 'geolocation' }).then((p) => p.state)), 'denied');
    // Another origin in the same session (can only happen if the server's page were somehow replaced): refused.
    const other = await app.evaluate(async ({ BrowserWindow }) => {
      const w = new BrowserWindow({ show: false, webPreferences: { partition: 'persist:assistant', sandbox: true, contextIsolation: true } });
      await w.loadURL('http://127.0.0.1:7874/');
      const r = await w.webContents.executeJavaScript(
        "navigator.mediaDevices.getUserMedia({audio:true}).then(() => 'granted', (e) => e.name)");
      w.destroy();
      return r;
    });
    assert.equal(other, 'NotAllowedError');
  } finally {
    await app.close().catch(() => {});
  }
});

test('hands-free (UI v4): listening starts by itself, without any click or "Tap to start"', async () => {
  const { app, win } = await launch(profile('handsfree', S1));
  try {
    await login(win, S1);
    // No click anywhere: the app allows sound and the microphone for its server without a user gesture.
    await win.waitForSelector('#orb[data-state="listening"]', { timeout: 20000 });
    await win.waitForSelector('#micDot[data-mic="listening"]', { timeout: 5000 });
    assert.equal(await win.isVisible('#gate'), false);
    assert.equal(await win.evaluate(() => navigator.permissions.query({ name: 'microphone' }).then((p) => p.state)), 'granted');
    assert.equal(await win.evaluate(() => new AudioContext().state), 'running');
  } finally {
    await app.close().catch(() => {});
  }
});

test('settings: change the server address (validated), old server cookies cleared', async () => {
  const dir = profile('settings', S1);
  const fake2 = await startFake(7872);
  const { app, win } = await launch(dir);
  try {
    await login(win, S1);
    const settingsWin = app.waitForEvent('window');
    await app.evaluate(({ Menu }) => Menu.getApplicationMenu().items[0].submenu.items[0].click());
    const sw = await settingsWin;
    await sw.waitForSelector('#server');
    assert.equal(await sw.inputValue('#server'), S1);
    assert.equal(await sw.evaluate(() => typeof window.vvApp), 'object'); // local page: has the app API
    await sw.fill('#server', 'http://example.org');
    await sw.click('#save');
    await sw.waitForFunction(() => document.getElementById('error').textContent.length > 0);
    assert.match(await sw.textContent('#error'), /https:\/\//);
    await sw.fill('#server', `${S2}/`);
    const closed = sw.waitForEvent('close');
    await sw.click('#save');
    await closed;
    await win.waitForURL(`${S2}/login`, { timeout: 20000 });
    assert.deepEqual(JSON.parse(fs.readFileSync(path.join(dir, 'settings.json'), 'utf8')), { version: 2, server: S2 });
    const left = await app.evaluate(async ({ session }) =>
      (await session.fromPartition('persist:assistant').cookies.get({ name: '__Host-vv_session' })).length);
    assert.equal(left, 0);
  } finally {
    await app.close().catch(() => {});
    fake2.child.kill('SIGTERM');
  }
});
