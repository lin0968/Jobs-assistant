# Desktop app for Windows

A small Windows app that shows the vision-voice assistant from our server in its own window: no browser,
no models on the PC. It is an Electron shell around the server's page, installed per user from a normal
setup `.exe` (Start menu and desktop icons, uninstaller in "Apps & features").

- Source: `desktop/` · Installer: `dist/VisionVoice-Setup-<version>.exe` (+ `.sha256`; not in git)
- Placeholder name **Vision Voice** and a placeholder icon (see "Name and icon").
- **Unsigned.** Windows SmartScreen warns on first start: click **More info → Run anyway**.

## Install

1. Copy `VisionVoice-Setup-0.1.0.exe` to the PC. Optional: check the file with PowerShell:
   `Get-FileHash .\VisionVoice-Setup-0.1.0.exe -Algorithm SHA256` must equal the `.sha256` file.
2. Double-click it. SmartScreen: **More info → Run anyway**.
3. The installer needs **no admin rights**: it installs for the current Windows user into
   `%LOCALAPPDATA%\Programs\Vision Voice` (you may pick another empty folder) and adds
   **Start menu** and **desktop** shortcuts. Tick "Start Vision Voice" on the last page.

Requirements: Windows 10 or 11, 64-bit. An update is installed the same way, over the old version; the
server address and the login are kept.

## Use

- **Login / logout**: the server's own login page and its 登出 button. The app stores **no passwords** (it has
  no password manager). After login the server's session cookie is kept on disk (encrypted with Windows
  DPAPI), so restarting the app or the PC keeps you logged in while the server's limits allow it: **30 minutes
  without use** and **12 hours at most**, and a server restart (sessions are kept in the server's memory).
  After that the login page appears again.
- **Microphone and camera** are allowed **only for the configured server**; every other permission
  (notifications, location, screen capture, USB, …) is refused. Windows has no per-app "Allow?" pop-up for
  desktop apps: access is controlled in **Settings → Privacy & security → Microphone / Camera** with
  **"Let desktop apps access your microphone/camera"**. If that switch is off, the app says so and offers a
  button that opens the right Settings page. Windows shows its microphone/camera indicator while in use.
- **Links to other sites** open in the normal browser, never inside the app.
- **"The assistant is offline"** appears when the server does not answer or answers with an error page (e.g.
  the pod is stopped, or the app on the pod is still starting, which takes a few minutes). It retries every
  15 s by itself and has a **Retry** button and a **Server settings…** button.
- Menu (press **Alt** if the menu bar is hidden): **App → Settings… (Ctrl+,)**, Reload (Ctrl+R), zoom,
  full screen, Quit; **Help → About** (version, server, Electron version).

## Change the server address

The pod address changes when a new pod is made. **App → Settings…** (or **Server settings…** on the offline
screen), enter the new address, **Save**.

- Format: `https://<POD_ID>-7870.proxy.runpod.net` (a bare host name is completed with `https://`). Only
  `https://` is accepted (`http://` only for `localhost`, for development); no path, no user name/password.
- Changing the server logs you out of the previous one (its cookies are deleted).
- **Use default** restores the built-in address. The setting is stored in
  `%APPDATA%\Vision Voice\settings.json` (only the address, nothing else).
- To change the **built-in default** for new installations: edit `defaultServer` in
  `desktop/app.config.json` and rebuild.

The server needs no change for a new pod address: it accepts requests from its own RunPod proxy origin
automatically (built from `RUNPOD_POD_ID`). For a custom domain set `VV_PUBLIC_ORIGIN` on the server.

## Uninstall

**Settings → Apps → Installed apps → Vision Voice → Uninstall** (or Start menu → right-click → Uninstall). It
removes the program folder, both shortcuts and the "Apps & features" entry, and then asks whether to also
remove your settings and login data (`%APPDATA%\Vision Voice`; default: keep). A silent uninstall
(`"Uninstall Vision Voice.exe" /S`) keeps them.

## How it works with the server (security)

- The window loads the server page **directly** (top-level, not in a frame: the server forbids framing with
  `X-Frame-Options: DENY` / `frame-ancestors 'none'`). So for the server the app is simply a Chromium browser
  on its own origin:
  - **Origin check (CSRF)**: the page's POSTs carry `Origin: https://<POD_ID>-7870.proxy.runpod.net`, which the
    server accepts as its own origin; other origins (other pods, other ports, other sites) stay refused.
  - **Session cookie** (`HttpOnly; Secure; SameSite=Strict; Max-Age=43200`): stored and sent like in a browser
    (same-site, top-level), kept across app restarts until it expires.
  - **No server change was needed**, and none was made to the server's security. Verified by the end-to-end
    tests against the real FastAPI app (`Origin` logged as the server's own, POST answered 200; cookie flags,
    12 h lifetime) and by the server's Origin tests (`tests/test_proxy.py`).
- The server page runs **sandboxed** with context isolation, without Node.js and without any app API; the
  small app API (settings, retry) exists only on the app's own local pages, and the main process checks the
  sender of every call.
- Navigation is limited to the configured origin (same scheme, host and port); `file:`, `javascript:` and
  custom schemes are blocked; pop-ups are never opened as app windows.
- Electron fuses in the shipped exe: RunAsNode off, NODE_OPTIONS and inspector arguments off, app only from
  `app.asar`, cookie encryption on. No auto-update, no telemetry, DevTools off.

## Versions and licences

| Component | Version | Licence | Where |
|---|---|---|---|
| **Electron** (pinned, exact) | **45.3.3** (released 2026-11-16; Chromium and Node.js inside) | **MIT**; Chromium and its parts under BSD-3-Clause and other open-source licences, listed in `LICENSES.chromium.html` | shipped (`LICENSE.electron.txt` and `LICENSES.chromium.html` are installed next to the exe) |
| electron-builder | 26.18.0 | MIT | build only |
| NSIS (makensis, from electron-builder's cache) | 3.0.4.1 | zlib/libpng licence (+ bzip2 / CPL parts) | build only; its installer stub is in the setup exe |
| resedit | 3.1.0 | MIT | build only (exe icon and version info) |
| Node.js | 26.13.1 LTS | MIT | build only |
| playwright-core | 1.65.1 | Apache-2.0 | tests only |

All npm packages are pinned exactly in `desktop/package.json` and `desktop/package-lock.json`. Electron is
updated by changing the version there, running the build (which updates the lock file) and the tests.

## Name and icon (placeholders)

- Name, app ID, exe name, publisher, default server: **`desktop/app.config.json`** (one place).
- Icon: replace **`desktop/build/icon.ico`** (multi-size 16–256 px; used for the exe, shortcuts, installer
  and uninstaller) and **`desktop/build/icon.png`** (512 px). `desktop/scripts/make_placeholder_icon.py` only
  draws the placeholder.
- Changing `productName` changes the install folder and the profile folder (`%APPDATA%\<productName>`):
  users of the old name then start with the default server and must log in again.

## Build (route A: on the RunPod pod, Linux, no Wine)

```bash
cd /workspace/vision-voice
bash desktop/scripts/build.sh          # unit tests + installer -> dist/ (+ installer checks)
bash desktop/scripts/build.sh e2e      # end-to-end tests (needs xvfb + Electron's libraries, see below)
bash desktop/scripts/build.sh all      # everything
```

- The script downloads Node.js 26.13.1 (sha256-checked) and the npm packages, builds in
  `/root/.vv-desktop-build` on the container disk (the network volume is slow with many small files) and
  keeps the downloads in `.cache/desktop` on the volume (~0.5 GB). After a pod restart a rebuild takes ~2 min.
- Steps: electron-builder packs the Windows app folder (`win-unpacked`, Electron 45.3.3 for Windows), sets the
  fuses, `desktop/scripts/after-pack.js` sets the exe's icon and version info (resedit), then **makensis**
  builds the installer from `desktop/installer/installer.nsi`; `desktop/scripts/verify_installer.sh` checks
  the result. electron-builder's own NSIS target was not used because on Linux it needs Wine (it runs the
  installer to extract the uninstaller); our script lets the installer write its uninstaller on the PC.
- The output: `dist/VisionVoice-Setup-<version>.exe` and `.sha256`. Size ~105 MB.
- E2E prerequisites (installed once per pod start, container disk):
  `apt-get install -y --no-install-recommends xvfb xauth libnss3 libatk1.0-0t64 libatk-bridge2.0-0t64
  libcups2t64 libdrm2 libgtk-3-0t64 libgbm1 libasound2t64 libxkbcommon0 libxcomposite1 libxdamage1
  libxrandr2 libxss1 libxtst6 libpango-1.0-0 libcairo2 libsecret-1-0 libnotify4 fonts-noto-cjk`
- Electron binary for the e2e tests: `npm ci` does not fetch it reliably, and `node_modules/electron/install.js`
  downloads the Linux zip (~119 MB) to **`/root/.cache/electron`** (it ignores `ELECTRON_CACHE`). That folder is
  on the container disk, so after a pod restart either copy the saved zip back (kept in the repo's git-ignored
  `.cache/desktop/electron/`):
  `mkdir -p /root/.cache/electron && cp -r <repo>/.cache/desktop/electron/. /root/.cache/electron/`,
  or let `node node_modules/electron/install.js` (run in the build folder's `app/`) download it again.
- A second checkout (e.g. a worktree) must use its own build folder (`VV_DESKTOP_BUILD_DIR=/root/.vv-desktop-build-v3`)
  so it does not overwrite another session's build.

### Route B: on a Windows PC (alternative)

Install Node.js 26 LTS and NSIS 3 (nsis.sourceforge.io), then in PowerShell, in a copy of `desktop\`:

```powershell
npm ci
npm test
npm run pack                                     # -> dist\win-unpacked
& "C:\Program Files (x86)\NSIS\makensis.exe" -INPUTCHARSET UTF8 `
  "-DPRODUCT_NAME=Vision Voice" "-DAPP_ID=com.example.visionvoice" "-DEXE_NAME=VisionVoice" `
  "-DVERSION=0.1.0" "-DPUBLISHER=Vision Voice (placeholder)" "-DSRC_DIR=$PWD\dist\win-unpacked" `
  "-DICON=$PWD\build\icon.ico" "-DOUT_FILE=$PWD\dist\VisionVoice-Setup-0.1.0.exe" installer\installer.nsi
npm start                                        # run the app unpackaged (development)
```

(The values must match `app.config.json` and `package.json`.)

## Tests

| Test | What | Command |
|---|---|---|
| Unit (9) | address validation, navigation/permission decisions, offline detection, settings file | `bash desktop/scripts/build.sh test` |
| End-to-end (5) | real app (Linux Electron, Xvfb) against the real FastAPI app with fake models (`tests/desktop_fake_server.py`, ports 7871–7874, temp users files; never the live service): login, cookie flags and 12 h lifetime, still logged in after an app restart, logout, Origin sent and accepted; offline screen, retry, 502 page; external links → browser; camera/mic granted only to the server (fake devices), refused for another origin, notifications/geolocation denied; settings validation, server change clears the old cookies; server page has no app/Node API | `bash desktop/scripts/build.sh e2e` |
| Installer (19) | PE file, `asInvoker` manifest (no admin), contents and licences, per-user folder, uninstaller, shortcuts, HKCU entry, exe icon and version info, fuses, `app.asar` contents | runs after every build |
| Server | cookie attributes incl. `Max-Age=43200`; Origin rules for RunPod | `.venv/bin/python -m pytest -q tests/test_auth.py tests/test_proxy.py` |

The end-to-end tests run Chromium with `--no-sandbox` because the pod runs everything as root; the app's own
web-content sandbox is still on. The tests run the unpackaged app (Playwright needs the inspector, which the
fuses switch off in the shipped exe).

### Tested on real Windows

**2026-12-01, installer 0.1.0** (sha256 `4f93a029…6440d2`), against the live server on the RunPod pod
(`https://mwfah3s79bjfuo-7870.proxy.runpod.net`), tested by the user: **install, login, voice with camera,
logout: all work.**

Not yet checked on Windows (from the list below): still logged in after closing and reopening the app, the
warning when Windows blocks the microphone, external links, the settings screen, uninstall.

### Manual check on Windows (not possible on the pod)

1. Install: no admin prompt; Start menu + desktop icon with the app icon; app starts.
2. Log in; close and reopen the app: still logged in. 登出 → login page.
3. Talk / camera: works; switch off "Let desktop apps access your microphone" → the app's warning with the
   button to Windows settings appears; switch it on again.
4. A link to another site opens in the default browser.
5. Settings: wrong address (`http://example.org`) refused; a dead address → offline screen with retry.
6. Uninstall from "Apps & features": program folder and shortcuts gone; answer the data question.

## Limitations

- Unsigned (SmartScreen warning; a code-signing certificate would remove it).
- No auto-update: install a new version over the old one.
- Windows 64-bit only (the same code runs on macOS/Linux with `npm start`, but no installers are built).
