'use strict';
// Preload of the hidden print window (print-render.html only): receives the job (PDF bytes or test-page lines)
// from the main process and reports when the pages are rendered. Nothing else is exposed.
const { contextBridge, ipcRenderer } = require('electron');

if (location.protocol === 'file:' && /\/print-render\.html$/.test(location.pathname)) {
  let nonce = null;
  let pending = null;
  let handler = null;
  // The job may arrive before or after the page registers its handler.
  ipcRenderer.once('vvprint-render:job', (_e, n, payload) => {
    nonce = n;
    if (handler) handler(payload); else pending = payload;
  });
  contextBridge.exposeInMainWorld('vvRender', {
    onJob: (cb) => {
      if (handler) return;
      handler = cb;
      if (pending) { const p = pending; pending = null; cb(p); }
    },
    done: (result) => ipcRenderer.send('vvprint-render:done', nonce, {
      ok: Boolean(result && result.ok), pages: Number(result && result.pages) || 0,
      error: result && result.error ? String(result.error).slice(0, 200) : undefined,
    }),
  });
}
