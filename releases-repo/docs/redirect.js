'use strict';
// Permanent link: read ./server.json (same origin, cache-busted), check the address and go there.
// Same rule as scripts/endpoint.py (and a stricter subset of what the desktop app accepts).
(function () {
  var URL_RE = /^https:\/\/[a-z0-9]{8,20}-7870\.proxy\.runpod\.net$/;
  var LAST_KEY = 'vv-last-server';
  var TIMEOUT_MS = 10000;

  function el(id) { return document.getElementById(id); }

  function cleanUrl(value) {
    if (typeof value !== 'string') return null;
    var v = value.trim().replace(/\/$/, '');
    return URL_RE.test(v) ? v : null;
  }

  function lastKnown() {
    try { return cleanUrl(window.localStorage.getItem(LAST_KEY)); } catch (e) { return null; }
  }

  function showFallback(reason) {
    el('status').textContent = 'Could not reach the address service (' + reason + ').';
    var last = lastKnown();
    if (last) {
      el('last-link').href = last;
      el('last-link').textContent = last;
      el('last-wrap').hidden = false;
    }
    el('fallback').hidden = false;
    el('retry').disabled = false;
  }

  function connect() {
    el('fallback').hidden = true;
    el('retry').disabled = true;
    el('status').textContent = 'Connecting to the assistant…';
    var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, TIMEOUT_MS) : null;
    fetch('./server.json?ts=' + Date.now(), { cache: 'no-store', credentials: 'omit', signal: ctrl ? ctrl.signal : undefined })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (data) {
        if (timer) clearTimeout(timer);
        var url = cleanUrl(data && data.server);
        if (!url) { showFallback('invalid address'); return; }
        try { window.localStorage.setItem(LAST_KEY, url); } catch (e) { /* private mode */ }
        el('status').textContent = 'Opening ' + url + ' …';
        window.location.replace(url + '/');
      })
      .catch(function (e) {
        if (timer) clearTimeout(timer);
        showFallback(e && e.name === 'AbortError' ? 'timed out' : (e && /^HTTP /.test(e.message) ? e.message : 'network error'));
      });
  }

  document.addEventListener('DOMContentLoaded', function () {
    el('retry').addEventListener('click', connect);
    connect();
  });
})();
