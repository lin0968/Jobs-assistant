'use strict';
const $ = (id) => document.getElementById(id);

(async () => {
  const info = await window.vvApp.info();
  $('server').value = info.server;
  $('default').textContent = info.defaultServer;
  $('version').textContent = `${info.productName} ${info.version}`;
  $('server').focus();
  $('reset').addEventListener('click', () => { $('server').value = info.defaultServer; $('error').textContent = ''; });
  $('cancel').addEventListener('click', () => window.vvApp.close());
  $('form').addEventListener('submit', async (e) => {
    e.preventDefault();
    $('save').disabled = true;
    const r = await window.vvApp.save($('server').value);
    $('save').disabled = false;
    if (!r.ok) $('error').textContent = r.error;
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') window.vvApp.close(); });
})();
