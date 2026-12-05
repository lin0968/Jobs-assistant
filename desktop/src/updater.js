'use strict';
// Self-update with electron-updater (installed app on Windows only). Policy:
//  - check 10 s after start and then every 6 hours; download in the background, without asking;
//  - electron-updater verifies the download against the sha512 in latest.yml; the feed is GitHub releases of
//    the public releases repo over HTTPS (resources/app-update.yml, written at build time; checked here);
//  - the update is installed when the user quits the app (silent, per user, no admin rights), or at once
//    with "Restart to update" (notification and App menu);
//  - no token or account in the app; failures (offline, GitHub down) are only logged and retried next time.
// The electron-updater object and the timers are injected, so the logic is unit-tested with mocks.

const SIX_HOURS_MS = 6 * 60 * 60 * 1000;
const FIRST_CHECK_DELAY_MS = 10 * 1000;

/** Updates run only in the installed (packaged) Windows app, and never when VV_DESKTOP_NO_UPDATE=1. */
function updatesEnabled({ isPackaged, platform, env = {} }) {
  return Boolean(isPackaged) && platform === 'win32' && env.VV_DESKTOP_NO_UPDATE !== '1';
}

/**
 * Check the update feed config (text of resources/app-update.yml): only the GitHub provider (always https) or
 * a generic https:// URL. Returns {ok, error?}. A simple "key: value" reader is enough for this file.
 */
function feedConfigOk(yamlText) {
  if (typeof yamlText !== 'string') return { ok: false, error: 'no app-update.yml' };
  const kv = {};
  for (const line of yamlText.split(/\r?\n/)) {
    const m = /^([A-Za-z]+):\s*(.*?)\s*$/.exec(line);
    if (m) kv[m[1]] = m[2].replace(/^['"]|['"]$/g, '');
  }
  if (kv.provider === 'github') {
    if (kv.protocol && kv.protocol !== 'https') return { ok: false, error: 'github feed must use https' };
    if (kv.host && kv.host !== 'github.com') return { ok: false, error: 'unexpected github host' };
    if (!kv.owner || !kv.repo) return { ok: false, error: 'github feed without owner/repo' };
    return { ok: true };
  }
  if (kv.provider === 'generic') {
    return /^https:\/\//.test(kv.url || '') ? { ok: true } : { ok: false, error: 'generic feed must be https' };
  }
  return { ok: false, error: `unsupported provider ${kv.provider || '(none)'}` };
}

/**
 * Create the updater. deps:
 *   autoUpdater  electron-updater's autoUpdater (or a mock: EventEmitter + checkForUpdates + quitAndInstall)
 *   notify(version)          show the "Restart to update" notice (called once per downloaded version)
 *   onChange(state)          state changed (menu, settings page)
 *   log(msg)                 logging
 *   setTimeout/setInterval/clearTimeout/clearInterval  timers (injected in tests)
 */
function createUpdater({
  autoUpdater, notify = () => {}, onChange = () => {}, log = () => {},
  intervalMs = SIX_HOURS_MS, firstDelayMs = FIRST_CHECK_DELAY_MS,
  timers = { setTimeout, setInterval, clearTimeout, clearInterval },
}) {
  const state = { status: 'idle', available: null, downloaded: null, lastCheck: null, lastError: null };
  const notified = new Set();
  let checking = false;
  let firstTimer = null;
  let intervalTimer = null;

  autoUpdater.autoDownload = true;          // background download, no question
  autoUpdater.autoInstallOnAppQuit = true;  // install when the user quits
  autoUpdater.allowPrerelease = false;
  autoUpdater.allowDowngrade = false;
  autoUpdater.autoRunAppAfterInstall = true; // the app comes back after "Restart to update"
  // Unsigned app: no Authenticode publisher check (electron-updater skips it when no publisherName is
  // configured); integrity comes from the sha512 in latest.yml, fetched over HTTPS from GitHub.

  const set = (patch) => { Object.assign(state, patch); onChange({ ...state }); };

  autoUpdater.on('checking-for-update', () => set({ status: 'checking' }));
  autoUpdater.on('update-not-available', () => set({ status: state.downloaded ? 'downloaded' : 'up-to-date' }));
  autoUpdater.on('update-available', (info) => set({ status: 'downloading', available: info && info.version }));
  autoUpdater.on('update-downloaded', (info) => {
    const version = (info && info.version) || state.available;
    set({ status: 'downloaded', downloaded: version, lastError: null });
    if (version && !notified.has(version)) {
      notified.add(version);
      try { notify(version); } catch (e) { log(`notice failed: ${e && e.message}`); }
    }
  });
  autoUpdater.on('error', (err) => {
    log(`update error: ${err && err.message ? err.message : err}`);
    set({ status: state.downloaded ? 'downloaded' : 'error', lastError: String((err && err.message) || err) });
  });

  async function check() {
    if (checking) return false;
    checking = true;
    try {
      set({ lastCheck: new Date().toISOString() });
      await autoUpdater.checkForUpdates();
      return true;
    } catch (e) {
      // also reported through 'error'; never crash the app because of an update check
      log(`update check failed: ${e && e.message ? e.message : e}`);
      return false;
    } finally {
      checking = false;
    }
  }

  function start() {
    if (firstTimer || intervalTimer) return;
    firstTimer = timers.setTimeout(() => { firstTimer = null; check(); }, firstDelayMs);
    intervalTimer = timers.setInterval(() => { check(); }, intervalMs);
  }

  function stop() {
    if (firstTimer) timers.clearTimeout(firstTimer);
    if (intervalTimer) timers.clearInterval(intervalTimer);
    firstTimer = intervalTimer = null;
  }

  /** "Restart to update": quit, install silently, start the new version. False when nothing is downloaded. */
  function restartAndInstall() {
    if (!state.downloaded) return false;
    autoUpdater.quitAndInstall(true, true); // isSilent, isForceRunAfter
    return true;
  }

  return { check, start, stop, restartAndInstall, getState: () => ({ ...state }) };
}

module.exports = { createUpdater, updatesEnabled, feedConfigOk, SIX_HOURS_MS, FIRST_CHECK_DELAY_MS };
