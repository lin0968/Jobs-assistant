'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const p = require('../../src/policy');
const settings = require('../../src/settings');

const S = 'https://abc123-7870.proxy.runpod.net';
const LOCAL = 'file:///C:/Users/u/AppData/Local/Programs/Vision%20Voice/resources/app.asar/src/pages/';

test('normalizeServer accepts https and normalises to the origin', () => {
  assert.deepEqual(p.normalizeServer(' https://abc123-7870.proxy.runpod.net/ '), { ok: true, origin: S });
  assert.deepEqual(p.normalizeServer('abc123-7870.proxy.runpod.net'), { ok: true, origin: S });
  assert.deepEqual(p.normalizeServer('HTTPS://ABC123-7870.Proxy.RunPod.net'), { ok: true, origin: S });
  assert.deepEqual(p.normalizeServer('https://vv.example.org:8443'), { ok: true, origin: 'https://vv.example.org:8443' });
  assert.deepEqual(p.normalizeServer('https://vv.example.org:443/'), { ok: true, origin: 'https://vv.example.org' });
});

test('normalizeServer allows http only for localhost', () => {
  assert.equal(p.normalizeServer('http://127.0.0.1:7871').origin, 'http://127.0.0.1:7871');
  assert.equal(p.normalizeServer('http://localhost:7871').origin, 'http://localhost:7871');
  assert.equal(p.normalizeServer('http://[::1]:7871').origin, 'http://[::1]:7871');
  assert.equal(p.normalizeServer('http://abc123-7870.proxy.runpod.net').ok, false);
  assert.equal(p.normalizeServer('http://localhost.evil.example').ok, false);
  assert.equal(p.normalizeServer('http://127.0.0.1.nip.io').ok, false);
});

test('normalizeServer rejects other schemes, credentials, paths, junk', () => {
  for (const bad of ['', '   ', 'ftp://x.example', 'file:///C:/x', 'javascript:alert(1)', 'https://user:pw@x.example',
    'https://x.example/path', 'https://x.example/?a=1', 'https://x.example/#f', 'https://', 'not a url at all ::']) {
    assert.equal(p.normalizeServer(bad).ok, false, bad);
    assert.equal(typeof p.normalizeServer(bad).error, 'string');
  }
});

test('navigationAction: server in app, other sites in the browser, the rest blocked', () => {
  assert.equal(p.navigationAction(`${S}/`, S, LOCAL), 'allow');
  assert.equal(p.navigationAction(`${S}/login?logout=1`, S, LOCAL), 'allow');
  assert.equal(p.navigationAction('https://other-7870.proxy.runpod.net/', S, LOCAL), 'external');
  assert.equal(p.navigationAction('https://abc123-8888.proxy.runpod.net/', S, LOCAL), 'external'); // other port
  assert.equal(p.navigationAction('http://abc123-7870.proxy.runpod.net/', S, LOCAL), 'external');  // other scheme
  assert.equal(p.navigationAction('https://www.example.org/x', S, LOCAL), 'external');
  assert.equal(p.navigationAction(`${LOCAL}offline.html`, S, LOCAL), 'local');
  assert.equal(p.navigationAction('file:///C:/Windows/system32/', S, LOCAL), 'block');
  assert.equal(p.navigationAction('javascript:alert(1)', S, LOCAL), 'block');
  assert.equal(p.navigationAction('ms-settings:privacy', S, LOCAL), 'block');
  assert.equal(p.navigationAction('data:text/html,hi', S, LOCAL), 'block');
  assert.equal(p.navigationAction('garbage', S, LOCAL), 'block');
});

test('isMainFrameEvent: event.isMainFrame, else the legacy argument, else main frame', () => {
  assert.equal(p.isMainFrameEvent({ isMainFrame: true }, false), true);
  assert.equal(p.isMainFrameEvent({ isMainFrame: false }, true), false);
  assert.equal(p.isMainFrameEvent({}, false), false);
  assert.equal(p.isMainFrameEvent({}, true), true);
  assert.equal(p.isMainFrameEvent({}, undefined), true);
  assert.equal(p.isMainFrameEvent(undefined, undefined), true);
  assert.equal(p.isMainFrameEvent({ isMainFrame: 'no' }, 0), true); // not booleans -> main frame (guarded)
});

test('guardAction: sub-frames (the embedded YouTube player) are ignored, the main frame is guarded', () => {
  const YT = 'https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ?enablejsapi=1';
  // sub-frame navigations and redirects: not cancelled, not opened externally (CSP frame-src limits them)
  assert.equal(p.guardAction(YT, S, LOCAL, false, `${S}/`), 'ignore');
  assert.equal(p.guardAction('https://www.youtube.com/embed/x', S, LOCAL, false, `${S}/`), 'ignore');
  assert.equal(p.guardAction('https://accounts.google.com/x', S, LOCAL, false, `${S}/`), 'ignore');
  // main frame: as before
  assert.equal(p.guardAction(`${S}/`, S, LOCAL, true, `${LOCAL}offline.html`), 'allow');
  assert.equal(p.guardAction(YT, S, LOCAL, true, `${S}/`), 'external');
  assert.equal(p.guardAction('https://www.youtube.com/watch?v=dQw4w9WgXcQ', S, LOCAL, true, `${S}/`), 'external');
  assert.equal(p.guardAction('javascript:alert(1)', S, LOCAL, true, `${S}/`), 'block');
  assert.equal(p.guardAction('file:///C:/Windows/', S, LOCAL, true, `${S}/`), 'block');
  // local pages only from local pages
  assert.equal(p.guardAction(`${LOCAL}settings.html`, S, LOCAL, true, `${LOCAL}offline.html`), 'allow');
  assert.equal(p.guardAction(`${LOCAL}settings.html`, S, LOCAL, true, `${S}/`), 'block');
  assert.equal(p.guardAction(`${LOCAL}settings.html`, S, LOCAL, true, undefined), 'block');
  // unknown frame (undefined) counts as the main frame
  assert.equal(p.guardAction(YT, S, LOCAL, undefined, `${S}/`), 'external');
  assert.equal(p.guardAction(YT, S, LOCAL, p.isMainFrameEvent({}, undefined), `${S}/`), 'external');
});

test('allowPermission: the embedded YouTube player gets nothing', () => {
  for (const perm of ['media', 'fullscreen', 'notifications', 'clipboard-read', 'geolocation']) {
    assert.equal(p.allowPermission(perm, 'https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ', S, ['audio', 'video']), false, perm);
  }
});

test('allowPermission: only camera/microphone, only for the configured server', () => {
  assert.equal(p.allowPermission('media', `${S}/`, S, ['audio']), true);
  assert.equal(p.allowPermission('media', `${S}/`, S, ['audio', 'video']), true);
  assert.equal(p.allowPermission('media', `${S}/`, S, []), true);
  assert.equal(p.allowPermission('media', 'https://other-7870.proxy.runpod.net/', S, ['audio']), false);
  assert.equal(p.allowPermission('media', `${LOCAL}offline.html`, S, ['audio']), false);
  assert.equal(p.allowPermission('media', `${S}/`, S, ['screen']), false);
  for (const perm of ['notifications', 'geolocation', 'clipboard-read', 'fullscreen', 'display-capture', 'midi', 'hid', 'openExternal']) {
    assert.equal(p.allowPermission(perm, `${S}/`, S, []), false, perm);
  }
});

test('classifyProbe: login page or assistant page from the server = online; everything else offline', () => {
  assert.equal(p.classifyProbe({ status: 200, url: `${S}/login`, body: '<form id="loginForm">' }, S).online, true);
  assert.equal(p.classifyProbe({ status: 200, url: `${S}/`, body: '<button id="logout">' }, S).online, true);
  assert.equal(p.classifyProbe({ status: 502, url: `${S}/login`, body: '' }, S).online, false);
  assert.equal(p.classifyProbe({ status: 404, url: `${S}/login`, body: '' }, S).reason, 'HTTP 404');
  assert.equal(p.classifyProbe({ status: 200, url: `${S}/login`, body: '<html>RunPod</html>' }, S).online, false);
  assert.equal(p.classifyProbe({ status: 200, url: 'https://evil.example/login', body: 'id="loginForm"' }, S).online, false);
  assert.equal(p.classifyProbe({ error: 'cannot connect' }, S).reason, 'cannot connect');
  assert.equal(p.classifyProbe(null, S).online, false);
});

test('isOfflineStatus', () => {
  for (const c of [404, 502, 503, 504, 524]) assert.equal(p.isOfflineStatus(c), true);
  for (const c of [200, 303, 401, 403, 429]) assert.equal(p.isOfflineStatus(c), false);
});

test('settings: default, save, reload, invalid input keeps the old value, corrupt file -> default', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vv-settings-'));
  try {
    assert.equal(settings.loadServer(dir, S + '/'), S);
    assert.equal(settings.saveServer(dir, 'https://new.example').ok, true);
    assert.equal(settings.loadServer(dir, S), 'https://new.example');
    assert.equal(settings.saveServer(dir, 'http://new.example').ok, false);
    assert.equal(settings.loadServer(dir, S), 'https://new.example');
    const stored = JSON.parse(fs.readFileSync(path.join(dir, 'settings.json'), 'utf8'));
    assert.deepEqual(Object.keys(stored).sort(), ['server', 'version']); // nothing else (no passwords, no tokens)
    fs.writeFileSync(path.join(dir, 'settings.json'), '{broken');
    assert.equal(settings.loadServer(dir, S), S);
    fs.writeFileSync(path.join(dir, 'settings.json'), JSON.stringify({ server: 'javascript:alert(1)' }));
    assert.equal(settings.loadServer(dir, S), S);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('app.config.json: placeholders present and default server valid', () => {
  const cfg = require('../../app.config.json');
  for (const k of ['productName', 'appId', 'executableName', 'defaultServer', 'publisher']) assert.ok(cfg[k], k);
  assert.equal(p.normalizeServer(cfg.defaultServer).ok, true);
  assert.match(cfg.executableName, /^[A-Za-z0-9_-]+$/);
});

test('allowPermissionCheck: microphone/camera checks answer true only for the configured server', () => {
  // navigator.permissions.query({ name: 'microphone' }) -> check 'media' with mediaType 'audio' -> 'granted'
  assert.equal(p.allowPermissionCheck('media', `${S}/`, S, 'audio'), true);
  assert.equal(p.allowPermissionCheck('media', S, S, 'audio'), true); // requestingOrigin form (no path)
  assert.equal(p.allowPermissionCheck('media', `${S}/`, S, 'video'), true);
  assert.equal(p.allowPermissionCheck('media', `${S}/`, S, 'unknown'), true);
  assert.equal(p.allowPermissionCheck('media', `${S}/`, S, undefined), true);
  assert.equal(p.allowPermissionCheck('media', `${S}/`, S, 'screen'), false);
  assert.equal(p.allowPermissionCheck('media', 'https://other-7870.proxy.runpod.net', S, 'audio'), false);
  assert.equal(p.allowPermissionCheck('media', 'https://www.youtube-nocookie.com', S, 'audio'), false);
  assert.equal(p.allowPermissionCheck('media', `${LOCAL}offline.html`, S, 'audio'), false);
  assert.equal(p.allowPermissionCheck('media', '', S, 'audio'), false);
  for (const perm of ['speaker-selection', 'audio-capture', 'notifications', 'clipboard-read', 'geolocation',
    'fullscreen', 'display-capture', 'midi', 'hid', 'serial', 'usb', 'openExternal']) {
    assert.equal(p.allowPermissionCheck(perm, `${S}/`, S, 'audio'), false, perm);
  }
});

test('micStartupAdvice: only Windows denied/restricted microphone gives a message', () => {
  assert.equal(p.micStartupAdvice('denied', 'win32'), 'blocked');
  assert.equal(p.micStartupAdvice('restricted', 'win32'), 'restricted');
  for (const st of ['granted', 'not-determined', 'unknown', undefined]) {
    assert.equal(p.micStartupAdvice(st, 'win32'), null, String(st));
  }
  for (const plat of ['linux', 'darwin']) {
    assert.equal(p.micStartupAdvice('denied', plat), null, plat);
  }
});

test('mediaAdvice: explains the Windows privacy switch and the Settings page to open', () => {
  const a = p.mediaAdvice(['microphone']);
  assert.match(a.message, /Windows is blocking the microphone/);
  assert.match(a.detail, /Settings → Privacy & security → Microphone/);
  assert.match(a.detail, /"Let desktop apps access your microphone"/);
  assert.equal(a.settingsUrl, 'ms-settings:privacy-microphone');
  const both = p.mediaAdvice(['microphone', 'camera']);
  assert.match(both.message, /microphone and camera/);
  assert.match(both.detail, /Microphone \/ Camera/);
  assert.match(both.detail, /"Let desktop apps access your camera"/);
  assert.equal(p.mediaAdvice(['camera']).settingsUrl, 'ms-settings:privacy-webcam');
  const r = p.mediaAdvice(['microphone'], 'restricted');
  assert.match(r.message, /does not allow/);
  assert.match(r.detail, /administrator/);
  assert.equal(p.mediaAdvice([]), null);
  assert.equal(p.mediaAdvice(undefined), null);
  assert.equal(p.mediaAdvice(['speaker']), null);
});
