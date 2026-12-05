'use strict';
// Pure decision functions (no Electron imports), unit-tested in test/unit/policy.test.js.

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]']);

/**
 * Validate and normalise a server address typed by the user.
 * Returns { ok: true, origin } or { ok: false, error }.
 * Rules: https only (http only for localhost, for development); no user:password@; no path, query or
 * fragment beyond "/". A bare host ("abc-7870.proxy.runpod.net") gets https:// added.
 */
function normalizeServer(input) {
  let s = String(input || '').trim();
  if (!s) return { ok: false, error: 'Please enter the server address.' };
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) s = 'https://' + s;
  let u;
  try {
    u = new URL(s);
  } catch {
    return { ok: false, error: 'This is not a valid address.' };
  }
  if (u.username || u.password) return { ok: false, error: 'The address must not contain a user name or password.' };
  if (u.protocol === 'http:') {
    if (!LOCAL_HOSTS.has(u.hostname)) {
      return { ok: false, error: 'The address must start with https:// (http:// only for localhost).' };
    }
  } else if (u.protocol !== 'https:') {
    return { ok: false, error: 'The address must start with https://.' };
  }
  if ((u.pathname && u.pathname !== '/') || u.search || u.hash) {
    return { ok: false, error: 'Enter only the server address, without a path (e.g. https://example.org).' };
  }
  return { ok: true, origin: u.origin };
}

function originOf(url) {
  try {
    const u = new URL(url);
    return u.protocol === 'http:' || u.protocol === 'https:' ? u.origin : null;
  } catch {
    return null;
  }
}

/** True when `url` belongs to the configured server (same scheme, host and port). */
function isServerUrl(url, serverOrigin) {
  return originOf(url) !== null && originOf(url) === serverOrigin;
}

/**
 * What to do with a navigation or a new window request inside the app:
 *  'allow'    : the configured server; load it in the app
 *  'local'    : one of the app's own pages (file:// inside the app folder)
 *  'external' : another http(s) site; open it in the normal browser
 *  'block'    : anything else (javascript:, file: outside the app, custom schemes, ...)
 */
function navigationAction(url, serverOrigin, localPrefix) {
  if (isServerUrl(url, serverOrigin)) return 'allow';
  if (localPrefix && typeof url === 'string' && url.startsWith(localPrefix)) return 'local';
  if (originOf(url) !== null) return 'external';
  return 'block';
}

/**
 * Did a 'will-navigate' / 'will-redirect' event come from the main frame? Electron 45 passes an event object
 * with `isMainFrame` (and still the deprecated positional arguments (event, url, isInPlace, isMainFrame, ...)).
 * Defensive: when neither is a boolean, treat it as the main frame (the guard then applies, as before).
 */
function isMainFrameEvent(event, legacyIsMainFrame) {
  if (event && typeof event.isMainFrame === 'boolean') return event.isMainFrame;
  if (typeof legacyIsMainFrame === 'boolean') return legacyIsMainFrame;
  return true;
}

/**
 * Navigation guard decision for one 'will-navigate' / 'will-redirect' event:
 *  'ignore'   : a sub-frame (e.g. the embedded YouTube player and its own redirects); not the app's business:
 *               the page's CSP frame-src limits which sites may load in frames at all
 *  'allow'    : the configured server, or one of the app's local pages navigated from a local page
 *  'external' : cancel and open in the normal browser (another http(s) site)
 *  'block'    : cancel (other schemes, local pages requested by a non-local page)
 * `currentUrl` is the URL of the window's page now (the local-page rule needs it).
 */
function guardAction(url, serverOrigin, localPrefix, isMainFrame, currentUrl) {
  if (isMainFrame === false) return 'ignore';
  const a = navigationAction(url, serverOrigin, localPrefix);
  if (a === 'local') {
    return localPrefix && typeof currentUrl === 'string' && currentUrl.startsWith(localPrefix) ? 'allow' : 'block';
  }
  return a;
}

/**
 * Permission decision: only camera/microphone ("media"), only for the configured server, nothing else
 * (no notifications, geolocation, clipboard, fullscreen, screen capture, MIDI, HID/USB/serial ...).
 */
function allowPermission(permission, requestingUrl, serverOrigin, mediaTypes) {
  if (permission !== 'media' || !isServerUrl(requestingUrl, serverOrigin)) return false;
  const types = mediaTypes || [];
  return types.every((t) => t === 'audio' || t === 'video');
}

/**
 * Is the server answering with our app? Input: the probe of <server>/login with redirects followed:
 * { status, url (final URL), body } or { error }.
 * Online: HTTP 200 from the configured server with the login page (id="loginForm") or, when the session is
 * still valid (/login redirects to /), the assistant page (id="logout"). Anything else (RunPod's 502/404 page
 * while the pod or the app is down, timeouts, a redirect to another site) counts as offline.
 */
function classifyProbe(p, serverOrigin) {
  if (!p || p.error) return { online: false, reason: p && p.error ? p.error : 'no answer' };
  if (p.status !== 200) return { online: false, reason: `HTTP ${p.status}` };
  if (!isServerUrl(p.url, serverOrigin)) return { online: false, reason: 'redirected to another site' };
  if (/id="(loginForm|logout)"/.test(p.body || '')) return { online: true };
  return { online: false, reason: 'not the assistant' };
}

/** Main-frame HTTP status codes that mean "server not really there" (RunPod proxy pages, gateway errors). */
function isOfflineStatus(code) {
  return code === 404 || code === 502 || code === 503 || code === 504 || code === 520 || code === 521 ||
    code === 522 || code === 523 || code === 524;
}

module.exports = {
  normalizeServer, originOf, isServerUrl, navigationAction, isMainFrameEvent, guardAction, allowPermission, classifyProbe,
  isOfflineStatus,
};
