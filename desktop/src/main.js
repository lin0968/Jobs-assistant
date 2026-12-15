'use strict';
// Desktop shell for the vision-voice assistant: one window showing the configured server's page.
// No models or passwords on this computer. Security model:
//  - the server page runs sandboxed, with context isolation, no Node.js and no app API (the preload exposes
//    an API only to the app's own local pages: offline screen and settings);
//  - navigation stays on the configured server origin; other http(s) links open in the normal browser;
//  - camera/microphone are granted only to the configured server origin; every other permission is denied;
//  - the login is the server's own (HttpOnly session cookie, persisted by Chromium until it expires).
// Automatic server address (serverconfig.js) and self-update (updater.js): see those files.
const { app, BrowserWindow, Menu, Notification, dialog, ipcMain, net, session, shell, systemPreferences } = require('electron');
const path = require('path');
const { pathToFileURL } = require('url');
const policy = require('./policy');
const settings = require('./settings');
const serverconfig = require('./serverconfig');
const { createUpdater, updatesEnabled, feedConfigOk } = require('./updater');
const { createPrintService } = require('./print');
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
// Published server config: always the built-in https URL in the installed app. Development and tests: none,
// unless VV_DESKTOP_SERVER_CONFIG_URL is set (http://localhost allowed there, for the tests only).
const SERVER_CONFIG_URL = app.isPackaged ? CONFIG.serverConfigUrl : (process.env.VV_DESKTOP_SERVER_CONFIG_URL || '');
const SERVER_CONFIG_REFRESH_MS = 6 * 60 * 60 * 1000;
const refreshAllowed = serverconfig.makeThrottle(60 * 1000); // offline screen: at most one fetch per minute
const LOCAL_HTTP = !app.isPackaged; // tests: http://localhost servers in the published config; never in the installed app

let win = null;
let settingsWin = null;
let ses = null;
let serverOrigin = null;
let serverSource = 'default';  // override | published | last-known | default
let updater = null;
let updateState = null;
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

// ------------------------------------------------------------------ server address (automatic)

/** Switch to another server origin: log out of the old one here and open the new one. */
async function switchServer(origin, source) {
  serverSource = source;
  if (origin === serverOrigin) return false;
  const old = serverOrigin;
  serverOrigin = origin;
  if (old && ses) await ses.clearStorageData({ origin: old }); // no old cookies kept
  if (win && !win.isDestroyed()) win.loadURL(pageUrl('offline.html', { checking: 1 }));
  return true;
}

/**
 * Read the published server config and switch to its address if it changed. Without an override only;
 * when it cannot be read, the last known address (or the built-in default) stays. Returns true on a switch.
 */
async function refreshServerConfig() {
  const userData = app.getPath('userData');
  if (!SERVER_CONFIG_URL || settings.loadOverride(userData)) return false;
  const r = await serverconfig.fetchServerConfig(SERVER_CONFIG_URL, (u, o) => net.fetch(u, o),
    { allowLocalHttp: LOCAL_HTTP });
  if (!r.ok) {
    console.warn(`server config not read (${r.error}); keeping ${serverOrigin}`);
    return false;
  }
  if (r.origin !== settings.loadCache(userData, { allowLocalHttp: LOCAL_HTTP })) settings.saveCache(userData, r.origin);
  return switchServer(r.origin, 'published');
}

function initialServer() {
  const userData = app.getPath('userData');
  return serverconfig.resolveServer({
    override: settings.loadOverride(userData, { migrateLegacy: Boolean(SERVER_CONFIG_URL), allowLocalHttp: LOCAL_HTTP }),
    published: null,
    cached: SERVER_CONFIG_URL ? settings.loadCache(userData, { allowLocalHttp: LOCAL_HTTP }) : null,
    defaultServer: CONFIG.defaultServer,
  });
}

// ------------------------------------------------------------------ self-update

function setupUpdater() {
  if (!updatesEnabled({ isPackaged: app.isPackaged, platform: process.platform, env: process.env })) return;
  let feed = null;
  try { feed = require('fs').readFileSync(path.join(process.resourcesPath, 'app-update.yml'), 'utf8'); } catch { /* none */ }
  const ok = feedConfigOk(feed);
  if (!ok.ok) { console.warn(`self-update disabled: ${ok.error}`); return; }
  const { autoUpdater } = require('electron-updater');
  autoUpdater.logger = console;
  updater = createUpdater({
    autoUpdater,
    log: (m) => console.warn(m),
    onChange: (st) => {
      const before = updateState && updateState.downloaded;
      updateState = st;
      if (st.downloaded !== before) buildMenu();
    },
    notify: (version) => {
      if (!Notification.isSupported()) return;
      const n = new Notification({
        title: `${CONFIG.productName} ${version} is ready`,
        body: 'Click to restart and update now, or it is installed when you quit the app.',
        silent: true,
      });
      n.on('click', () => updater.restartAndInstall());
      n.show();
    },
  });
  updater.start();
}

// ------------------------------------------------------------------ permissions

function mediaStatus(device) {
  try { return systemPreferences.getMediaAccessStatus(device); } catch { return 'unknown'; }
}

/**
 * Warn (once per device and run) when Windows' privacy settings block the microphone/camera. Called at start-up
 * for the microphone (the page starts listening hands-free, without a click) and on every media request.
 * The message box has no parent window, so it never blocks the assistant window; nothing waits for it.
 */
function warnIfWindowsBlocks(mediaTypes) {
  if (process.platform !== 'win32') return;
  const byKind = { blocked: [], restricted: [] };
  for (const t of (mediaTypes && mediaTypes.length ? mediaTypes : ['audio', 'video'])) {
    const d = t === 'audio' ? 'microphone' : t === 'video' ? 'camera' : null;
    if (!d || warnedDevices.has(d)) continue;
    const kind = policy.micStartupAdvice(mediaStatus(d), process.platform); // same rule for the camera
    if (kind) { byKind[kind].push(d); warnedDevices.add(d); }
  }
  for (const kind of ['blocked', 'restricted']) {
    const a = policy.mediaAdvice(byKind[kind], kind);
    if (!a) continue;
    const canOpen = kind === 'blocked';
    dialog.showMessageBox({
      type: 'warning',
      title: CONFIG.productName,
      message: a.message,
      detail: a.detail,
      buttons: canOpen ? ['Open Windows settings', 'Close'] : ['Close'],
      defaultId: 0,
      cancelId: canOpen ? 1 : 0,
      noLink: true,
    }).then((r) => {
      if (canOpen && r.response === 0) shell.openExternal(a.settingsUrl);
    }).catch(() => { /* window closed meanwhile */ });
  }
}

// The embedded YouTube player (origin www.youtube-nocookie.com) gets no camera/microphone or anything else: its
// requests carry its own requestingUrl, which is not the server origin.
// Must run before any window loads anything (app.whenReady order: setupSession, then createWindow), so the
// hands-free page's first getUserMedia / permissions.query is answered by these handlers, never by a default.
// Both handlers read `serverOrigin` at call time, so a switch to another server needs no re-registration.
function setupSession() {
  ses = session.fromPartition(PARTITION);
  ses.setPermissionRequestHandler((wc, permission, callback, details) => {
    const url = (details && details.requestingUrl) || wc.getURL();
    const ok = policy.allowPermission(permission, url, serverOrigin, details && details.mediaTypes);
    if (ok && permission === 'media') warnIfWindowsBlocks(details.mediaTypes);
    callback(ok);
  });
  ses.setPermissionCheckHandler((wc, permission, requestingOrigin, details) =>
    policy.allowPermissionCheck(permission, (details && details.requestingUrl) || requestingOrigin, serverOrigin,
      details && details.mediaType));
  ses.setDevicePermissionHandler(() => false); // HID / USB / serial
  ses.setSpellCheckerEnabled(false);
  // The default session (settings window: a local page) gets no permission at all (Electron's default is allow).
  session.defaultSession.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));
  session.defaultSession.setPermissionCheckHandler(() => false);
  session.defaultSession.setDevicePermissionHandler(() => false);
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
      // Hands-free (like a smart speaker): the server page starts listening and speaking on open, without a
      // click. Explicit (it is also Electron's default) so a future default change cannot silently break it.
      // It only lifts the user-gesture rule for sound; the only pages in this window are the server page and
      // the app's own offline page (which plays nothing); camera/microphone stay limited to the server origin
      // by the session's permission handlers.
      autoplayPolicy: 'no-user-gesture-required',
      // Keep listening and answering while the window is behind other windows or minimised (Chromium would
      // otherwise throttle timers/audio of an occluded window, e.g. at the first start behind the installer).
      backgroundThrottling: false,
    },
  });
  win.on('page-title-updated', (e) => e.preventDefault());
  win.once('ready-to-show', () => {
    win.show();
    warnIfWindowsBlocks(['audio']); // start-up check: hands-free listening needs the microphone at once
  });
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
}

function openSettings() {
  if (settingsWin && !settingsWin.isDestroyed()) { settingsWin.focus(); return; }
  settingsWin = new BrowserWindow({
    parent: win || undefined,
    modal: !!win,
    width: 600,
    height: 480,
    resizable: false,
    minimizable: false,
    maximizable: false,
    title: `${CONFIG.productName} – Settings`,
    autoHideMenuBar: true,
    show: false,
    webPreferences: {
      preload: PRELOAD, sandbox: true, contextIsolation: true, nodeIntegration: false, devTools: DEVTOOLS,
      autoplayPolicy: 'document-user-activation-required', // local page: nothing extra (it plays no sound)
    },
  });
  settingsWin.setMenu(null);
  settingsWin.once('ready-to-show', () => settingsWin.show());
  settingsWin.on('closed', () => { settingsWin = null; });
  settingsWin.loadURL(pageUrl('settings.html'));
}

function updateLine() {
  if (!updater) return 'Automatic updates: off (development build)';
  const st = updater.getState();
  if (st.downloaded) return `Update ${st.downloaded} downloaded: installed when you quit (or App → Restart to update)`;
  return `Automatic updates: on${st.lastCheck ? ` (last check ${st.lastCheck.replace('T', ' ').slice(0, 16)} UTC)` : ''}`;
}

function about() {
  dialog.showMessageBox(win, {
    type: 'info',
    title: CONFIG.productName,
    message: `${CONFIG.productName} ${app.getVersion()}`,
    detail: `Server: ${serverOrigin} (${serverSource})\n${updateLine()}\nElectron ${process.versions.electron} (Chromium ${process.versions.chrome})\n` +
      'The assistant runs on the server; nothing is installed or stored here except the server address and ' +
      'the login cookie.',
  });
}

function buildMenu() {
  const template = [
    {
      label: 'App',
      submenu: [
        ...(updateState && updateState.downloaded
          ? [{ label: `Restart to update (${updateState.downloaded})`, click: () => updater.restartAndInstall() }, { type: 'separator' }]
          : []),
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
    source: serverSource,
    automatic: Boolean(SERVER_CONFIG_URL),
    defaultServer: policy.normalizeServer(CONFIG.defaultServer).origin,
    update: updater ? updater.getState() : null,
  }));
  // Offline screen (also its automatic retry every 15 s): maybe the server moved, so re-read the published
  // server config first (at most once a minute), then try again.
  handle('vv:retry', async () => {
    if (refreshAllowed()) await refreshServerConfig();
    openServer();
  });
  handle('vv:restart-to-update', () => (updater ? updater.restartAndInstall() : false));
  // "Use automatic address": drop the override.
  handle('vv:reset', async () => {
    settings.clearServer(app.getPath('userData'));
    const r = initialServer();
    await switchServer(r.origin, r.source);
    if (settingsWin && !settingsWin.isDestroyed()) settingsWin.close();
    if (win && !win.isDestroyed()) win.loadURL(pageUrl('offline.html', { checking: 1 }));
    await refreshServerConfig();
    openServer();
    return { ok: true, origin: serverOrigin, source: serverSource };
  });
  handle('vv:open-settings', () => { openSettings(); });
  handle('vv:check', (_e, input) => policy.normalizeServer(input));
  handle('vv:save', async (_e, input) => {
    const r = settings.saveServer(app.getPath('userData'), input);
    if (!r.ok) return r;
    await switchServer(r.origin, 'override'); // logs out of the old server here; no old cookies kept
    if (settingsWin && !settingsWin.isDestroyed()) settingsWin.close();
    if (win && !win.isDestroyed()) win.loadURL(pageUrl('offline.html', { checking: 1 }));
    openServer();
    return r;
  });
  handle('vv:close', (e) => { BrowserWindow.fromWebContents(e.sender)?.close(); });
  setupPrintIpc();
}

// ------------------------------------------------------------------ printing (server page only; print.js)

/** Is this IPC call from the main window's top frame showing the configured server? */
function fromServerPage(e) {
  if (!win || win.isDestroyed() || e.sender !== win.webContents) return false;
  const f = e.senderFrame;
  return Boolean(f && f === e.sender.mainFrame && policy.isServerUrl(f.url, serverOrigin));
}

function setupPrintIpc() {
  const printer = createPrintService({
    app, BrowserWindow, session,
    getServerOrigin: () => serverOrigin,
    getSession: () => ses,
  });
  // Sync (preload, before the page runs): the server origin for the main window, null for anything else.
  ipcMain.on('vvprint:origin', (e) => {
    e.returnValue = win && !win.isDestroyed() && e.sender === win.webContents ? serverOrigin : null;
  });
  const serverHandle = (channel, fn) => ipcMain.handle(channel, (e, ...args) => {
    if (!fromServerPage(e)) throw new Error('not allowed');
    return fn(...args);
  });
  serverHandle('vvprint:list', () => printer.listPrinters());
  serverHandle('vvprint:get', () => printer.getSettings());
  serverHandle('vvprint:set', (s) => printer.setSettings(s));
  serverHandle('vvprint:print', (job) => printer.print(job));
  serverHandle('vvprint:test', () => printer.testPage());
}

// ------------------------------------------------------------------ start

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win) { if (win.isMinimized()) win.restore(); win.focus(); }
  });
  app.whenReady().then(async () => {
    if (process.platform === 'win32') app.setAppUserModelId(CONFIG.appId); // notifications (same ID as the shortcuts)
    ({ origin: serverOrigin, source: serverSource } = initialServer());
    setupSession();
    setupIpc();
    buildMenu();
    createWindow();
    await refreshServerConfig(); // at most ~5 s; the window shows "Connecting ..." meanwhile
    openServer();
    if (SERVER_CONFIG_URL) {
      setInterval(async () => { if (await refreshServerConfig()) openServer(); }, SERVER_CONFIG_REFRESH_MS);
    }
    setupUpdater();
  });
  app.on('before-quit', () => { if (ses) ses.cookies.flushStore(); });
  app.on('window-all-closed', () => app.quit());
}
