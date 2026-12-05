'use strict';
// Builds the Windows installer with electron-builder's NSIS target (what electron-updater needs) and, with
// "--publish always" (CI only), uploads it with latest.yml to the public releases repo. Name, ID, publisher and
// the releases repo come from app.config.json; the icon from build/icon.ico. On Linux the NSIS target needs
// Wine, so installers are built by the GitHub Actions workflow on Windows (.github/workflows/desktop-release.yml).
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
  // Hardening switches compiled into the exe (@electron/fuses).
  electronFuses: {
    runAsNode: false,                          // the exe cannot be used as a plain Node.js
    enableCookieEncryption: true,              // cookies on disk encrypted with Windows DPAPI
    enableNodeOptionsEnvironmentVariable: false,
    enableNodeCliInspectArguments: false,
    onlyLoadAppFromAsar: true,
    loadBrowserProcessSpecificV8Snapshot: false,
  },
  win: {
    target: [{ target: 'nsis', arch: ['x64'] }],
    icon: 'build/icon.ico',
    // Unsigned: no code signing and no rcedit step; scripts/after-pack.js sets icon and version info (resedit).
    signAndEditExecutable: false,
  },
  nsis: {
    // One click, per user, no admin rights, no questions: installs to %LOCALAPPDATA%\Programs\<package name>.
    oneClick: true,
    perMachine: false,
    allowElevation: false,
    runAfterFinish: true,
    createDesktopShortcut: 'always',
    createStartMenuShortcut: true,
    shortcutName: cfg.productName,
    uninstallDisplayName: cfg.productName,
    // Settings and login (%APPDATA%\<productName>) survive updates and uninstalls.
    deleteAppDataOnUninstall: false,
    // GUID = the appId: the registry keys are then the same as those of the 0.1.0 installer
    // (HKCU ...\Uninstall\<appId> and HKCU Software\<appId>), so this installer finds 0.1.0 and runs its
    // uninstaller silently (keeps settings and login) before installing: one-time migration without manual steps.
    guid: cfg.appId,
    installerIcon: 'build/icon.ico',
    uninstallerIcon: 'build/icon.ico',
    artifactName: `${cfg.executableName}-Setup-\${version}.\${ext}`,
  },
  // Writes resources/app-update.yml (the updater's feed: GitHub releases over HTTPS, public repo, no token in
  // the app). Uploading ("--publish always", CI only, GH_TOKEN) always goes into a DRAFT release, which
  // scripts/github_release.js creates before and publishes after the checks (with the tag in the releases repo).
  publish: [{
    provider: 'github',
    owner: cfg.releases.owner,
    repo: cfg.releases.repo,
    releaseType: 'draft',
  }],
  afterPack: 'scripts/after-pack.js',
};
