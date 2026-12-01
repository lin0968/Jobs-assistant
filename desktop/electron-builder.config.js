'use strict';
// Packages the Windows app folder (win-unpacked). The installer around it is made by makensis from
// installer/installer.nsi (scripts/build.sh): electron-builder's own NSIS target needs Wine on Linux to
// extract the uninstaller. Name, ID and publisher come from app.config.json; the icon from build/icon.ico.
const cfg = require('./app.config.json');

module.exports = {
  appId: cfg.appId,
  productName: cfg.productName,
  executableName: cfg.executableName,
  copyright: `© ${cfg.publisher}`,
  directories: { output: process.env.VV_DIST_DIR || 'dist', buildResources: 'build' },
  files: ['src/**', 'app.config.json', 'package.json'],
  asar: true,
  electronLanguages: ['en-US', 'zh-TW', 'zh-CN'],
  // Hardening switches compiled into the exe (@electron/fuses; no Wine needed).
  electronFuses: {
    runAsNode: false,                          // the exe cannot be used as a plain Node.js
    enableCookieEncryption: true,              // cookies on disk encrypted with Windows DPAPI
    enableNodeOptionsEnvironmentVariable: false,
    enableNodeCliInspectArguments: false,
    onlyLoadAppFromAsar: true,
    loadBrowserProcessSpecificV8Snapshot: false,
  },
  win: {
    target: [{ target: 'dir', arch: ['x64'] }],
    icon: 'build/icon.ico',
    // rcedit would need Wine on Linux; scripts/after-pack.js sets icon and version info with resedit instead.
    signAndEditExecutable: false,
  },
  afterPack: 'scripts/after-pack.js',
};
