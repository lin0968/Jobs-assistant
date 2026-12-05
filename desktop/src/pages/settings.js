'use strict';
const $ = (id) => document.getElementById(id);

(async () => {
  const info = await window.vvApp.info();
  $('server').value = info.server;
  const SOURCES = {
    override: 'your address from this page (automatic address switched off)',
    published: 'automatic (the published server address)',
    'last-known': 'automatic (last known address; the published address could not be read just now)',
    default: info.automatic ? 'built-in address (the published address could not be read yet)' : 'built-in address',
  };
  $('source').textContent = SOURCES[info.source] || info.source;
  $('reset').hidden = info.source !== 'override';
  $('version').textContent = `${info.productName} ${info.version}`;
  if (info.update && info.update.downloaded) {
    $('updateText').textContent = `Update ${info.update.downloaded} is ready. `;
    $('update').hidden = false;
    $('restart').addEventListener('click', () => window.vvApp.restartToUpdate());
  }
  $('server').focus();
  $('reset').addEventListener('click', async () => {
    $('error').textContent = '';
    $('reset').disabled = true;
    await window.vvApp.reset();
  });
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
