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
