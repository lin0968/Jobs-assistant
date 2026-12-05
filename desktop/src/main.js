'use strict';
// Desktop shell for the vision-voice assistant: one window showing the configured server's page.
// No models or passwords on this computer. Security model:
//  - the server page runs sandboxed, with context isolation, no Node.js and no app API (the preload exposes
//    an API only to the app's own local pages: offline screen and settings);
//  - navigation stays on the configured server origin; other http(s) links open in the normal browser;
//  - camera/microphone are granted only to the configured server origin; every other permission is denied;
//  - the login is the server's own (HttpOnly session cookie, persisted by Chromium until it expires).
const { app, BrowserWindow, Menu, dialog, ipcMain, session, shell, systemPreferences } = require('electron');
const path = require('path');
const { pathToFileURL } = require('url');
const policy = require('./policy');
const settings = require('./settings');
const CONFIG = require('../app.config.json');

// Profile folder (settings, login cookie): %APPDATA%\<productName> on Windows. Tests use a throw-away one.
app.setName(CONFIG.productName);
app.setPath('userData', process.env.VV_DESKTOP_USER_DATA || path.join(app.getPath('appData'), CONFIG.productName));

const PARTITION = 'persist:assistant';
const PAGES = path.join(__dirname, 'pages');
const LOCAL_PREFIX = pathToFileURL(PAGES + path.sep).href; // file:///.../pages/
const PRELOAD = path.join(__dirname, 'preload.js');
const PROBE_TIMEOUT_MS = 8000;
const DEVTOOLS = process.env.VV_DESKTOP_DEVTOOLS === '1';

let win = null;
let settingsWin = null;
let ses = null;
let serverOrigin = null;
const warnedDevices = new Set();

function pageUrl(name, query = {}) {
  const u = pathToFileURL(path.join(PAGES, name));
  for (const [k, v] of Object.entries(query)) u.searchParams.set(k, String(v));
  return u.href;
}

function openExternal(url) {
  if (policy.originOf(url) !== null) shell.openExternal(url); // http(s) only
}

// ------------------------------------------------------------------ server reachability

async function probe(origin) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), PROBE_TIMEOUT_MS);
  try {
    const url = origin + '/login';
    const r = await ses.fetch(url, { signal: ctrl.signal, cache: 'no-store' });
    const body = r.status === 200 ? (await r.text()).slice(0, 50000) : '';
    // Electron's fetch may leave Response.url empty; then it is the requested URL (a redirect to another
    // site would still fail the page check, and the window's navigation guard blocks it anyway).
    return { status: r.status, url: r.url || url, body };
  } catch (e) {
    return { error: e && e.name === 'AbortError' ? 'no answer within 8 s' : 'cannot connect' };
  } finally {
    clearTimeout(timer);
  }
}

function showOffline(reason) {
  if (win && !win.isDestroyed()) win.loadURL(pageUrl('offline.html', { reason: reason || '' }));
}

async function openServer() {
  const origin = serverOrigin;
  const p = policy.classifyProbe(await probe(origin), origin);
  if (!win || win.isDestroyed() || origin !== serverOrigin) return;
  if (p.online) win.loadURL(origin + '/');
  else showOffline(p.reason);
}

// ------------------------------------------------------------------ permissions

function warnIfWindowsBlocks(mediaTypes) {
  if (process.platform !== 'win32') return;
  const devices = (mediaTypes && mediaTypes.length ? mediaTypes : ['audio', 'video'])
    .map((t) => (t === 'audio' ? 'microphone' : 'camera'))
    .filter((d) => !warnedDevices.has(d) && systemPreferences.getMediaAccessStatus(d) === 'denied');
  if (!devices.length) return;
  devices.forEach((d) => warnedDevices.add(d));
  const what = devices.join(' and ');
  dialog.showMessageBox(win, {
    type: 'warning',
    title: CONFIG.productName,
    message: `Windows is blocking the ${what}.`,
    detail: `Open Windows Settings → Privacy & security → ${devices.map((d) => (d === 'microphone' ? 'Microphone' : 'Camera')).join(' / ')}, ` +
      `switch on "${devices.map((d) => `Let desktop apps access your ${d}`).join('" and "')}", then try again in the assistant.`,
    buttons: ['Open Windows settings', 'Close'],
    defaultId: 0,
    cancelId: 1,
  }).then((r) => {
    if (r.response === 0) shell.openExternal(devices[0] === 'microphone' ? 'ms-settings:privacy-microphone' : 'ms-settings:privacy-webcam');
  });
}

// The embedded YouTube player (origin www.youtube-nocookie.com) gets no camera/microphone or anything else: its
// requests carry its own requestingUrl, which is not the server origin.
function setupSession() {
  ses = session.fromPartition(PARTITION);
  ses.setPermissionRequestHandler((wc, permission, callback, details) => {
    const url = (details && details.requestingUrl) || wc.getURL();
    const ok = policy.allowPermission(permission, url, serverOrigin, details && details.mediaTypes);
    if (ok && permission === 'media') warnIfWindowsBlocks(details.mediaTypes);
    callback(ok);
  });
  ses.setPermissionCheckHandler((wc, permission, requestingOrigin, details) =>
    policy.allowPermission(permission, (details && details.requestingUrl) || requestingOrigin, serverOrigin, []));
  ses.setDevicePermissionHandler(() => false); // HID / USB / serial
  ses.setSpellCheckerEnabled(false);
}

// ------------------------------------------------------------------ navigation guard (all windows)

app.on('web-contents-created', (_e, wc) => {
  wc.on('will-attach-webview', (e) => e.preventDefault());
  // New windows (window.open, target="_blank") from any frame of this webContents land here: the page's own
  // links ("Open on YouTube", "Search on YouTube") and links inside the embedded YouTube player (logo,
  // "Watch on YouTube") alike. Nothing opens inside the app; other http(s) sites go to the normal browser.
  wc.setWindowOpenHandler(({ url }) => {
    const a = policy.navigationAction(url, serverOrigin, LOCAL_PREFIX);
    if (a === 'external') openExternal(url);
    else if (a === 'allow' && win && !win.isDestroyed()) win.loadURL(url);
    return { action: 'deny' };
  });
  // Main-frame navigations only. 'will-redirect' (and 'will-navigate' in newer Electron) also fire for
  // sub-frames: without this check a redirect inside the embedded YouTube player would be cancelled and opened
  // in the browser. Sub-frames are limited by the server page's CSP (frame-src: only the YouTube player).
  // A sub-frame trying to navigate the whole window is a main-frame navigation and is still guarded.
  const guard = (e, url, _isInPlace, legacyIsMainFrame) => {
    const a = policy.guardAction(url, serverOrigin, LOCAL_PREFIX, policy.isMainFrameEvent(e, legacyIsMainFrame), wc.getURL());
    if (a === 'ignore' || a === 'allow') return;
    e.preventDefault();
    if (a === 'external') openExternal(url);
  };
  wc.on('will-navigate', guard);
  wc.on('will-redirect', guard);
});

// ------------------------------------------------------------------ windows

function createWindow() {
  win = new BrowserWindow({
    width: 1100,
    height: 820,
    minWidth: 420,
    minHeight: 500,
    title: CONFIG.productName,
    backgroundColor: '#ffffff',
    autoHideMenuBar: true,
    show: false,
    webPreferences: {
      partition: PARTITION,
      preload: PRELOAD,
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      webviewTag: false,
      spellcheck: false,
      devTools: DEVTOOLS,
      // autoplayPolicy is left at Electron's default, 'no-user-gesture-required': the spoken replies and the
      // embedded YouTube player (allow="autoplay") may start sound without a click in the page.
    },
  });
  win.on('page-title-updated', (e) => e.preventDefault());
  win.once('ready-to-show', () => win.show());
  const wc = win.webContents;
  wc.on('did-fail-load', (_e, code, desc, url, isMainFrame) => {
    if (!isMainFrame || code === -3) return; // -3: aborted (replaced by another navigation)
    if (policy.isServerUrl(url, serverOrigin)) showOffline(desc);
  });
  wc.on('did-navigate', (_e, url, httpCode) => {
    if (policy.isServerUrl(url, serverOrigin) && policy.isOfflineStatus(httpCode)) showOffline(`HTTP ${httpCode}`);
  });
  win.on('closed', () => { win = null; });
  win.loadURL(pageUrl('offline.html', { checking: 1 })); // "Connecting ..." until the probe answers
  openServer();
}

function openSettings() {
  if (settingsWin && !settingsWin.isDestroyed()) { settingsWin.focus(); return; }
  settingsWin = new BrowserWindow({
    parent: win || undefined,
    modal: !!win,
    width: 600,
    height: 430,
    resizable: false,
    minimizable: false,
    maximizable: false,
    title: `${CONFIG.productName} – Settings`,
    autoHideMenuBar: true,
    show: false,
    webPreferences: { preload: PRELOAD, sandbox: true, contextIsolation: true, nodeIntegration: false, devTools: DEVTOOLS },
  });
  settingsWin.setMenu(null);
  settingsWin.once('ready-to-show', () => settingsWin.show());
  settingsWin.on('closed', () => { settingsWin = null; });
  settingsWin.loadURL(pageUrl('settings.html'));
}

function about() {
  dialog.showMessageBox(win, {
    type: 'info',
    title: CONFIG.productName,
    message: `${CONFIG.productName} ${app.getVersion()}`,
    detail: `Server: ${serverOrigin}\nElectron ${process.versions.electron} (Chromium ${process.versions.chrome})\n` +
      'The assistant runs on the server; nothing is installed or stored here except the server address and ' +
      'the login cookie.',
  });
}

function buildMenu() {
  const template = [
    {
      label: 'App',
      submenu: [
        { label: 'Settings…', accelerator: 'CmdOrCtrl+,', click: openSettings },
        { label: 'Reload', accelerator: 'CmdOrCtrl+R', click: () => openServer() },
        { type: 'separator' },
        { role: 'zoomIn' }, { role: 'zoomOut' }, { role: 'resetZoom' }, { role: 'togglefullscreen' },
        { type: 'separator' },
        { role: 'quit' },
      ],
    },
    { role: 'editMenu' },
    {
      label: 'Help',
      submenu: [{ label: `About ${CONFIG.productName}`, click: about }, ...(DEVTOOLS ? [{ role: 'toggleDevTools' }] : [])],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// ------------------------------------------------------------------ IPC (local pages only)

function fromLocalPage(e) {
  const u = e.senderFrame && e.senderFrame.url;
  return typeof u === 'string' && u.startsWith(LOCAL_PREFIX);
}

function handle(channel, fn) {
  ipcMain.handle(channel, (e, ...args) => {
    if (!fromLocalPage(e)) throw new Error('not allowed');
    return fn(e, ...args);
  });
}

function setupIpc() {
  handle('vv:info', () => ({
    productName: CONFIG.productName,
    version: app.getVersion(),
    server: serverOrigin,
    defaultServer: policy.normalizeServer(CONFIG.defaultServer).origin,
  }));
  handle('vv:retry', () => { openServer(); });
  handle('vv:open-settings', () => { openSettings(); });
  handle('vv:check', (_e, input) => policy.normalizeServer(input));
  handle('vv:save', async (_e, input) => {
    const r = settings.saveServer(app.getPath('userData'), input);
    if (!r.ok) return r;
    if (r.origin !== serverOrigin) {
      const old = serverOrigin;
      serverOrigin = r.origin;
      await ses.clearStorageData({ origin: old }); // log out of the old server here; no old cookies kept
    }
    if (settingsWin && !settingsWin.isDestroyed()) settingsWin.close();
    if (win && !win.isDestroyed()) win.loadURL(pageUrl('offline.html', { checking: 1 }));
    openServer();
    return r;
  });
  handle('vv:close', (e) => { BrowserWindow.fromWebContents(e.sender)?.close(); });
}

// ------------------------------------------------------------------ start

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win) { if (win.isMinimized()) win.restore(); win.focus(); }
  });
  app.whenReady().then(() => {
    serverOrigin = settings.loadServer(app.getPath('userData'), CONFIG.defaultServer);
    setupSession();
    setupIpc();
    buildMenu();
    createWindow();
  });
  app.on('before-quit', () => { if (ses) ses.cookies.flushStore(); });
  app.on('window-all-closed', () => app.quit());
}
