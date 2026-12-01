'use strict';
const AUTO_RETRY_S = 15;
const params = new URLSearchParams(location.search);
const $ = (id) => document.getElementById(id);

(async () => {
  const info = await window.vvApp.info();
  if (params.has('checking')) {
    document.body.classList.add('checking');
    $('checking').hidden = false;
    $('checkingServer').textContent = info.server;
    return;
  }
  $('offline').hidden = false;
  $('server').textContent = info.server;
  const reason = params.get('reason');
  if (reason) $('reason').textContent = `(${reason})`;
  let left = AUTO_RETRY_S;
  const retry = () => {
    $('retry').disabled = true;
    $('auto').textContent = 'Checking…';
    window.vvApp.retry();
  };
  $('retry').addEventListener('click', retry);
  $('settings').addEventListener('click', () => window.vvApp.openSettings());
  const tick = () => {
    $('auto').textContent = `Trying again automatically in ${left} s.`;
    if (left-- <= 0) retry(); else setTimeout(tick, 1000);
  };
  tick();
})();
