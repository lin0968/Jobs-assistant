'use strict';
// Runs in every window, but exposes the small app API only to the app's own local pages (file://): the
// server's page gets nothing. The main process checks the sender of every call again.
const { contextBridge, ipcRenderer } = require('electron');

if (location.protocol === 'file:') {
  contextBridge.exposeInMainWorld('vvApp', {
    info: () => ipcRenderer.invoke('vv:info'),
    retry: () => ipcRenderer.invoke('vv:retry'),
    openSettings: () => ipcRenderer.invoke('vv:open-settings'),
    check: (server) => ipcRenderer.invoke('vv:check', String(server)),
    save: (server) => ipcRenderer.invoke('vv:save', String(server)),
    reset: () => ipcRenderer.invoke('vv:reset'),
    restartToUpdate: () => ipcRenderer.invoke('vv:restart-to-update'),
    close: () => ipcRenderer.invoke('vv:close'),
  });
}

// Printing bridge (contract C4) for the configured server's page only: the main process tells which origin
// that is (null for any other window) and checks the sender of every call again.
if (location.protocol === 'https:' || location.protocol === 'http:') {
  let origin = null;
  try { origin = ipcRenderer.sendSync('vvprint:origin'); } catch { origin = null; }
  if (origin && origin === location.origin && window === window.top) {
    contextBridge.exposeInMainWorld('vvPrint', {
      version: 1,
      listPrinters: () => ipcRenderer.invoke('vvprint:list'),
      getSettings: () => ipcRenderer.invoke('vvprint:get'),
      setSettings: (s) => ipcRenderer.invoke('vvprint:set', s && typeof s === 'object'
        ? { printer: s.printer, duplex: s.duplex, color: s.color } : {}),
      print: (job) => ipcRenderer.invoke('vvprint:print', job && typeof job === 'object' ? {
        url: job.url, title: job.title, copies: job.copies, pages: job.pages, duplex: job.duplex,
        color: job.color, printer: job.printer,
      } : null),
      testPage: () => ipcRenderer.invoke('vvprint:test'),
    });
  }
}
