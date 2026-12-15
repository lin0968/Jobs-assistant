# Desktop app for Windows

A small Windows app that shows the vision-voice assistant from our server in its own window: no browser,
no models on the PC. It is an Electron shell around the server's page. It is installed **once** per Windows user
and then looks after itself: it **updates itself** from GitHub and **finds the current server address by
itself**, so a non-technical user never needs to do anything after the first install.

- Source: `desktop/` · Releases (public): **https://github.com/lin0968/Jobs-assistant-releases/releases**
- Installer: `VisionVoice-Setup-<version>.exe`, built and published by GitHub Actions
  (`.github/workflows/desktop-release.yml`) when a tag `vX.Y.Z` is pushed.
- Placeholder name **Vision Voice** and a placeholder icon (see "Name and icon").
- **Unsigned.** Windows SmartScreen warns at the first install: **More info → Run anyway** (see "Unsigned
  installer and SmartScreen").

## Install (once)

1. Open https://github.com/lin0968/Jobs-assistant-releases/releases/latest and download
   `VisionVoice-Setup-<version>.exe`. Optional check in PowerShell: `Get-FileHash .\VisionVoice-Setup-<version>.exe`
   must equal the SHA-256 printed in the release's workflow run (step "Check latest.yml and the update feed,
   checksums"; also in the run's artifact `SHA256SUMS.txt`).
2. Double-click it. SmartScreen: **More info → Run anyway**.
3. That is all: **no questions, no admin rights**. It installs for the current Windows user into
   `%LOCALAPPDATA%\Programs\vision-voice-desktop`, adds **Start menu** and **desktop** shortcuts and an entry in
   "Apps & features", and starts the app.

Requirements: Windows 10 or 11, 64-bit.

## Updates (automatic)

- The app checks for a new version **10 s after it starts and every 6 hours** while it runs, at
  `github.com/lin0968/Jobs-assistant-releases` (public: no token, no account).
- A new version is **downloaded in the background**. Before it is used, electron-updater checks it against
  the **sha512** in the release's `latest.yml`; both come over **HTTPS** only (the app also refuses to enable
  updates if its built-in feed is not GitHub/HTTPS).
- It is **installed when the user quits the app** (silently, per user, no admin prompt, no questions). The next
  start is the new version. Settings and the login are kept.
- A small **notification "Vision Voice x.y.z is ready"** appears once; clicking it (or **App → Restart to
  update**, or the button in Settings) restarts into the new version at once.
- Only published releases count: drafts and pre-releases are ignored; there are no downgrades.
- Offline or GitHub unreachable: nothing happens; the next check tries again.
- Downloads are cached in `%LOCALAPPDATA%\vision-voice-desktop-updater` (removed after installing).

## Server address (automatic)

Every app reads a small file with the current server address:
**`server.json` in the releases repo**, fetched from
`https://raw.githubusercontent.com/lin0968/Jobs-assistant-releases/main/server.json`:

```json
{ "server": "https://<SERVING_POD_ID>-7870.proxy.runpod.net" }
```

- Read at every start (up to 5 s; the window shows "Connecting…" meanwhile), every 6 hours, and when the
  offline screen retries (at most once a minute: so if the server moved, the offline screen finds the new one).
- Only **`https://<name>.proxy.runpod.net`** addresses are accepted from the file (default port, no path, no user
  name/password; a custom domain would need a new app release); the file must be valid JSON with
  `server`, at most 4 KB. Anything else is ignored and logged.
- The address in use, in this order: (1) an address the user saved in **Settings** (an override, for testing),
  (2) `server.json` read now, (3) the **last address read** from it (`%APPDATA%\Vision Voice\server-cache.json`)
  when GitHub cannot be reached, (4) the **built-in default** (`defaultServer` in `desktop/app.config.json`).
- Switching to another address logs out of the old one (its cookies are deleted).

**Change the address for all installed apps** (e.g. after creating a new serving pod):

1. Make sure the new server works (`https://<NEW_POD_ID>-7870.proxy.runpod.net/login` in a browser).
2. GitHub → `lin0968/Jobs-assistant-releases` → `server.json` → ✏️ Edit → put the new address → **Commit changes**.
3. Done. Running apps switch within 6 hours, or at once when they show the offline screen (old server gone)
   or are restarted. GitHub's raw file cache can delay it by up to ~5 minutes.
4. Keep the old server running until the users have switched, if you can (a few minutes is enough for apps
   that are restarted or offline; apps that stay open on a working old server switch at the next 6-hour check).

Also update `defaultServer` in `desktop/app.config.json` with the next release (it is only used when an app
has never been able to read `server.json`).

**Settings (for testing).** **App → Settings…** shows the address in use and where it comes from. Saving an
address there overrides the automatic address (any `https://` address, not only RunPod; `http://` only for
`localhost`); **Use
automatic address** removes the override. The setting is stored in `%APPDATA%\Vision Voice\settings.json`
(`{"version": 2, "server": ...}`; nothing else, never passwords).

The server needs no change for a new pod address: it accepts requests from its own RunPod proxy origin
automatically (built from `RUNPOD_POD_ID`). For a custom domain set `VV_PUBLIC_ORIGIN` on the server.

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
  button that opens the right Settings page; the microphone is checked **at start-up** too (the assistant
  listens hands-free from the start), and the message never blocks the window. Windows shows its
  microphone/camera indicator while in use.
- **Hands-free sound**: the server page may start listening and speaking without a click (autoplay without a
  user gesture, set explicitly for the assistant window; the settings window does not get it), and it keeps
  listening while the window is behind other windows or minimised.
- **Links to other sites** open in the normal browser, never inside the app.
- **"The assistant is offline"** appears when the server does not answer or answers with an error page (e.g.
  the pod is stopped, or the app on the pod is still starting, which takes a few minutes). It retries every
  15 s by itself and has a **Retry** button and a **Server settings…** button.
- Menu (press **Alt** if the menu bar is hidden): **App → Settings… (Ctrl+,)**, Reload (Ctrl+R), zoom,
  full screen, Quit; **Help → About** (version, server and where the address comes from, update status,
  Electron version). When an update is ready, **App → Restart to update (x.y.z)** appears at the top.
## Uninstall

**Settings → Apps → Installed apps → Vision Voice → Uninstall** (or Start menu → right-click → Uninstall).
It removes the program folder, both shortcuts and the "Apps & features" entry, without questions. Settings and
the login cookie in `%APPDATA%\Vision Voice` are **kept** (so a reinstall continues where it left off); delete
that folder by hand to remove them too.

## One-time migration from 0.1.0

Version 0.1.0 (installed from a copied `.exe`, December 2026) cannot update itself. On each PC that has it:

1. Download and run `VisionVoice-Setup-0.2.0.exe` (or newer) once, as in "Install" (SmartScreen: More info → Run
   anyway). Close the old app first, or the installer asks to.
2. The new installer finds 0.1.0 (it uses the same registry key, `com.example.visionvoice`), removes it silently
   **keeping settings and login**, and installs the new version into `%LOCALAPPDATA%\Programs\vision-voice-desktop`
   (0.1.0 was in `...\Programs\Vision Voice`, which is removed). One "Apps & features" entry remains.
3. The server address that was typed into 0.1.0's Settings is **not** kept as an override: it becomes the "last
   known" address and the app follows `server.json` from then on. Still logged in if that is the same server.

From then on every update is automatic.

## Releases (how a new version gets to the PCs)

```
git tag vX.Y.Z  ──push──▶  GitHub Actions (Windows runner, lin0968/Jobs-assistant)
                            npm ci → unit tests → draft release → electron-builder NSIS, upload into the
                            draft → checks → tag on the releases repo's main → publish → verify (RELEASES_TOKEN)
                                                        │
                                                        ▼
                     lin0968/Jobs-assistant-releases: release vX.Y.Z
                     VisionVoice-Setup-X.Y.Z.exe, .exe.blockmap, latest.yml
                                                        │  (HTTPS, public, no token)
                                                        ▼
                     installed apps: check every 6 h → download → verify sha512 → install on quit
```

- Workflow: `.github/workflows/desktop-release.yml` in the code repo (actions on Node 24: checkout, setup-node,
  upload-artifact v7). Triggers: a pushed tag `v*.*.*`, or
  **Actions → Desktop release → Run workflow** (manual test: builds the installer as a downloadable workflow
  artifact; with **publish_draft** also as a *draft* release, which installed apps ignore).
- Checks before publishing: the tag must equal `desktop/package.json` `version`; for a tag, `defaultServer`
  must not be the placeholder; unit tests; after the build, `latest.yml` must match the installer (size,
  sha512) and the app's update feed must point at the releases repo over HTTPS.
- Release handling (`desktop/scripts/github_release.js`): the tag `vX.Y.Z` exists only in the code repo, so the
  workflow first creates a **draft** release in the releases repo (drafts need no tag), electron-builder uploads
  the installer, `.blockmap` and `latest.yml` into it, and only after the checks the script creates the tag
  `vX.Y.Z` on the releases repo's `main` and publishes the draft as the latest release; a last step downloads
  `latest.yml` from the public URL the apps use and compares it with the built one. (Letting electron-builder
  create a published release fails with 422 "Published releases must have a valid tag".)
- Re-running the same version is safe: an existing draft is reused and its files replaced; a published release
  **without** `latest.yml` (a broken partial publish) is turned back into a draft and completed; a complete
  published release is never overwritten (raise the version instead).
- The upload token is the Actions secret **`RELEASES_TOKEN`** in `lin0968/Jobs-assistant`: a fine-grained personal
  access token with access to **only** `lin0968/Jobs-assistant-releases`, permission **Contents: read and write**
  (nothing else). It is passed only to the publish step; there is no `pull_request` trigger, so forks never see
  it. The app itself contains no token.
- Everyone with write access to the releases repo controls what all apps install and which server they use:
  keep that repo to yourself, with two-factor authentication on the GitHub account.

### Publish a new version (one tag)

On the development pod, after the change is merged into `master`:

```bash
cd /workspace/vision-voice
# 1. raise the version (x.y.z) in desktop/package.json and the two top-level "version" fields of
#    desktop/package-lock.json (lines 3 and 9; a unit test checks they match), commit:
sed -i '3s/"version": "0.2.1"/"version": "0.2.2"/' desktop/package.json desktop/package-lock.json
sed -i '9s/"version": "0.2.1"/"version": "0.2.2"/' desktop/package-lock.json
git commit -am "Desktop 0.2.2" && git push origin master
# 2. tag and push the tag: this starts the release
git tag v0.2.2 && git push origin v0.2.2
```

Then watch **Actions → Desktop release** (about 10 minutes). When it is green, the release is live; apps pick it
up within 6 hours and install it at their next quit. If the workflow fails before publishing nothing is
released: fix, then move the tag (`git tag -f v0.2.2 && git push -f origin v0.2.2`) or use the next version.
A broken release cannot be "un-installed" from PCs: publish a fixed **higher** version (apps never downgrade).
To stop a bad release from spreading, delete it (or mark it draft) in the releases repo at once.

### Token renewal (yearly)

`RELEASES_TOKEN` expires after 1 year (GitHub e-mails a reminder). Create a new fine-grained token with the same
settings (only `lin0968/Jobs-assistant-releases`, Contents: read and write) and replace the secret value under
`lin0968/Jobs-assistant` → Settings → Secrets and variables → Actions. The installed apps are not affected (they
never use the token); only publishing stops while it is expired (the workflow says "Bad credentials").

## Unsigned installer and SmartScreen

The installer and the app are **not code-signed** (no certificate).

- First install: SmartScreen shows "Windows protected your PC" → **More info → Run anyway**. Some browsers also
  warn when downloading an uncommon `.exe` ("Keep" / "Keep anyway").
- **Updates do not show SmartScreen**: the app downloads and starts the installer itself, without the browser's
  "downloaded from the internet" mark. The integrity check is the sha512 from `latest.yml` (over HTTPS from
  GitHub), not a signature.
- Company PCs with strict policies (AppLocker, Smart App Control "on") may block unsigned apps entirely.
- To remove the warnings: buy a code-signing certificate (or use Azure Trusted Signing), configure it in
  `desktop/electron-builder.config.js` and the workflow; electron-updater then also verifies the publisher.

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
  sender of every call. Since 0.3.0 the server page's main window also gets the narrow printing bridge
  `window.vvPrint` (see "Printing"): it prints only one-time print jobs from the server origin, never files or paths.
- Navigation is limited to the configured origin (same scheme, host and port); `file:`, `javascript:` and
  custom schemes are blocked; pop-ups are never opened as app windows.
- Electron fuses in the shipped exe: RunAsNode off, NODE_OPTIONS and inspector arguments off, app only from
  `app.asar`, cookie encryption on. No telemetry, DevTools off.
- Self-update and the published server address: only HTTPS from GitHub (see "Updates" and "Server address");
  the app contains no token or account and sends nothing except normal HTTPS requests for those files.
## Versions and licences

| Component | Version | Licence | Where |
|---|---|---|---|
| **Electron** (pinned, exact) | **45.3.3** (released 2026-11-16; Chromium and Node.js inside) | **MIT**; Chromium and its parts under BSD-3-Clause and other open-source licences, listed in `LICENSES.chromium.html` | shipped (`LICENSE.electron.txt` and `LICENSES.chromium.html` are installed next to the exe) |
| **electron-updater** | **6.8.11** | MIT | shipped (inside `app.asar`, with its small dependencies) |
| electron-builder | 26.18.0 | MIT | build only (CI) |
| NSIS (from electron-builder) | 3.0.4.1 | zlib/libpng licence (+ bzip2 / CPL parts) | build only; its installer stub is in the setup exe |
| resedit | 3.1.0 | MIT | build only (exe icon and version info) |
| Node.js | 26.13.1 LTS | MIT | build only |
| playwright-core | 1.65.1 | Apache-2.0 | tests only |
| **pdf.js** (pdfjs-dist, vendored) | **6.5.438** | Apache-2.0 (jbig2/openjpeg wasm: BSD-style, licences in `wasm/`) | shipped (`src/vendor/pdfjs/` inside `app.asar`, printing only) |

All npm packages are pinned exactly in `desktop/package.json` and `desktop/package-lock.json`. Electron is
updated by changing the version there, running `npm install` in the build folder (updates the lock file) and
the tests.

## Name and icon (placeholders)

- Name, app ID, exe name, publisher, default server, server config URL, releases repo:
  **`desktop/app.config.json`** (one place).
- Icon: replace **`desktop/build/icon.ico`** (multi-size 16–256 px; used for the exe, shortcuts, installer
  and uninstaller) and **`desktop/build/icon.png`** (512 px). `desktop/scripts/make_placeholder_icon.py` only
  draws the placeholder.
- Changing `productName` changes the profile folder (`%APPDATA%\<productName>`): users must log in again.
  **Never change `appId`**: it is also the installer's registry key; a new one would install a second app
  instead of updating the old one.
## Printing (0.3.0)

The server page prints documents from the user's library **silently** on a printer installed on the PC (USB
or network), after the page's own confirmation card (the bridge never prints without a one-time job the server
issued). Code: `desktop/src/print.js` (main process), `print-render.html` / `print-render.js` /
`print-render-preload.js` (hidden render window), the `vvPrint` part of `preload.js` and the `vvprint:*` IPC
handlers in `main.js`.

- **`window.vvPrint`** (contract C4): `{version: 1, listPrinters(), getSettings(), setSettings(s), print(job),
  testPage()}`. Exposed **only** in the main window's top frame when the page origin equals the configured
  server origin (the preload asks the main process for that origin; other windows, frames and origins get
  nothing). Every IPC call is checked again in the main process (sender = main window, main frame, server URL).
- **Job validation**: `url` must be an absolute URL of the configured server origin with path exactly
  `/api/docs/print/<token>` (no query, fragment or user info) → else `bad_origin`; `copies` 1–20; `pages` like
  `"1-3,5"` → `pageRanges` `[{from:0,to:2},{from:4,to:4}]` (zero-based, merged, clipped to the document);
  `duplex` `simplex|long|short` → `duplexMode` `simplex|longEdge|shortEdge`; `color` boolean; `printer`
  optional (else the saved printer, else the system default).
- **Download**: with the assistant session, **no redirects** at all, HTTP 200, `Content-Type: application/pdf`,
  body starting with `%PDF-`, at most **50 MB** (header and streamed size). The bytes sit in a private temp file
  in the app's temp folder only while printing and are deleted afterwards.
- **Rendering**: a hidden (`show: false`), sandboxed window with context isolation, no Node.js, its own
  in-memory session that blocks every network request (only the app's own files load). The PDF bytes go over
  IPC (never a path from the page). pdf.js (eval and scripting off) renders each page at **200 dpi** to a PNG
  image, one per printed page (CSS page breaks); the paper size comes from the first page (`@page`), other
  sizes are fitted in. Then `webContents.print({silent: true, deviceName, copies, pageRanges, duplexMode,
  color, margins: {marginType: 'none'}})` with a timeout (2 min). Jobs are printed one at a time.
- **pdf.js** 6.5.438 is **vendored** in `desktop/src/vendor/pdfjs/` (Apache-2.0, `LICENSE` kept, `README.txt`
  lists the files): `pdf.min.mjs`, `pdf.worker.min.mjs`, `cmaps/` (CJK PDFs without embedded fonts),
  `standard_fonts/`, `wasm/{jbig2,openjpeg}.wasm` (scanned images) with their licences, ~5 MB. Vendored rather
  than an npm dependency: the app has no bundler, and plain files under `src/` go into `app.asar` as they are.
- **Errors** (`{ok: false, error}`): `no_printer` (none installed, or the requested one is missing),
  `offline`, `download` (network, HTTP error such as 410 for a used/expired token, redirect), `not_pdf`,
  `too_large`, `bad_origin`, `failed` (bad options, render or print failure, timeout).
- **Printer status** (`listPrinters()` → `[{name, displayName, isDefault, status}]`, status `ready|offline|
  paper|error|unknown`): best effort from `getPrintersAsync()`; on Windows from the `PRINTER_STATUS_*` flags
  (offline / not available, paper out, error / jam / toner / user intervention). Network printers often report
  "ready" while switched off; the print then just waits in the Windows queue.
- **Settings** (printer, duplex, colour) in `%APPDATA%\Vision Voice\print-settings.json`
  (`{"version": 1, "printer", "duplex", "color"}`); nothing else.
- **Test page** (`testPage()`): one A4 page with app name, version, printer, date, duplex/colour and four
  colour squares, on the saved (or default) printer.
- **Fake printer for tests**: `VV_FAKE_PRINTER_DIR=<dir>` → `listPrinters()` returns only
  `VV Fake PDF Printer` (default, ready); printing writes `<dir>/<n>.pdf` (`printToPDF` with the page ranges)
  and `<dir>/<n>.json` (the effective print options).

## Build and test on the pod (Linux)

```bash
cd /workspace/vision-voice
bash desktop/scripts/build.sh          # unit tests + Windows app folder + checks
bash desktop/scripts/build.sh e2e      # end-to-end tests (needs xvfb + Electron's libraries, see below)
bash desktop/scripts/build.sh all      # everything
```

- **The installer is built by CI** (Windows runner): electron-builder's NSIS target needs Wine on Linux to make
  the uninstaller. On the pod `build.sh` builds the Windows app folder (`win-unpacked`, Electron 45.3.3 for
  Windows) and checks it with `desktop/scripts/verify_build.sh` (exe icon and version info, fuses, `app.asar`
  contents incl. electron-updater). If Wine is installed, `build.sh` also builds the installer and checks
  `latest.yml` (not published).
- The script downloads Node.js 26.13.1 (sha256-checked) and the npm packages, builds in
  `/root/.vv-desktop-build` on the container disk (the network volume is slow with many small files) and
  keeps the downloads in `.cache/desktop` on the volume (~0.5 GB). After a pod restart a rebuild takes ~2 min.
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
- A second checkout (e.g. a worktree) must use its own build folder (`VV_DESKTOP_BUILD_DIR=/root/.vv-desktop-build-<name>`)
  so it does not overwrite another session's build. The fake server of the e2e tests starts much faster from the
  container-disk copy of the venv: in a worktree, point the git-ignored `.venv` symlink at `/root/.vv-local/venv`.

### On a Windows PC (alternative, e.g. to test a build before tagging)

Install Node.js 26 LTS, then in PowerShell, in a copy of `desktop\`:

```powershell
npm ci
npm test
npm run dist                                     # -> dist\VisionVoice-Setup-<version>.exe + latest.yml (not uploaded)
npm start                                        # run the app unpackaged (development)
```

## Tests

| Test | What | Command |
|---|---|---|
| Unit (63, 8 of them print) | **print validation** (origins, page ranges, copies, duplex, content type/magic/size, settings, printer choice/status); address validation, navigation/permission decisions (requests and checks), Windows microphone start-up advice, offline detection, settings file and 0.1.0 migration; **self-update logic** with a mocked electron-updater and fake timers (start-up and 6-hour checks, no overlapping checks, offline errors never thrown, background download, one notice per version, restart installs silently, feed must be GitHub/https); **published server address** with a mocked fetch (only https://<name>.proxy.runpod.net, size limit, redirects, timeouts, bad JSON, order of precedence, once-a-minute limit); build config (NSIS one-click per-user, 0.1.0 registry key, publish target, no token); **release handling** against a fake GitHub API (draft first, tag before publishing, partial publish recovered, complete release never overwritten, public `latest.yml` verified) | `bash desktop/scripts/build.sh test` (also in CI) |
| End-to-end (14 + 9 print + 1 optional) | real app (Linux Electron, Xvfb) against the real FastAPI app with fake models (`tests/desktop_fake_server.py`; temp users files; never the live service): hands-free start without a click (UI v4); login, cookie, restart, logout, Origin; offline screen, 502; external links; camera/mic only for the server; settings; music player; **published server address** (served by the test on 7885; servers on 7881/7882): fresh install uses and remembers it, last known address when unreachable, invalid file ignored, 0.1.0 settings migrated, override and "Use automatic address", server moved → offline screen finds the new one, no request without a config URL; **printing** (`print.e2e.test.js`, fake server on 7877, fake printer): `vvPrint` only on the server origin's main window, settings file, a 2-page job printed with its options, page range, used token, non-PDF / fake PDF / redirect rejected, bad origins and paths, test page | `bash desktop/scripts/build.sh e2e` (pod only: needs the Python server) |
| Build checks (11) | exe icon and version info, fuses, `app.asar` contents incl. electron-updater, update feed (NSIS builds) | after every `build.sh` build |
| CI checks | tag = version, no placeholder server in a tagged release, unit tests, `latest.yml` size/sha512 = installer, update feed = releases repo over https; after publishing: release has all files, public `latest.yml` = built one | every workflow run |
| Server | cookie attributes incl. `Max-Age=43200`; Origin rules for RunPod | `.venv/bin/python -m pytest -q tests/test_auth.py tests/test_proxy.py` |

Self-update and the published address are switched off in the unpackaged app (tests, `npm start`); the e2e
tests point the app at their own config file with `VV_DESKTOP_SERVER_CONFIG_URL` (accepted, with
`http://localhost`, only in the unpackaged app). `VV_DESKTOP_NO_UPDATE=1` switches self-update off in an
installed app too.

The end-to-end tests run Chromium with `--no-sandbox` because the pod runs everything as root; the app's own
web-content sandbox is still on. The tests run the unpackaged app (Playwright needs the inspector, which the
fuses switch off in the shipped exe).

### Tested on real Windows

**2026-12-01, installer 0.1.0** (sha256 `4f93a029…6440d2`), against the live server on the RunPod pod,
tested by the user: **install, login, voice with camera, logout: all work.**

**0.2.0 (self-update): not yet tested on Windows.** Checklist for the first real releases:

1. Install 0.2.0 over 0.1.0: no questions, no admin prompt; one "Apps & features" entry; still logged in.
2. Help → About: server "(published)", "Automatic updates: on".
3. Publish 0.2.1 (tag). Within ~10 s of the next app start: About shows the download; the notification
   "Vision Voice 0.2.1 is ready" appears; App → Restart to update → the app comes back as 0.2.1.
4. Publish 0.2.2; this time just quit the app (Alt → App → Quit) and start it again a minute later: 0.2.2.
5. Change `server.json` to a dead address and back: the offline screen, then the real server again after Retry.
6. Uninstall: program folder and shortcuts gone, no questions; `%APPDATA%\Vision Voice` kept.

## Changelog

- **0.3.0** (not yet released; tag only on the user's OK): silent printing of the server's documents
  (`window.vvPrint`, see "Printing"): printer list and status, saved printer/duplex/colour, test page, one-time
  print jobs downloaded from the server origin only and rendered with vendored pdf.js 6.5.438 (Apache-2.0).
- **0.2.1** (2026-12): hands-free start. Permission checks answer `granted` for the microphone/camera on the
  server origin (so `navigator.permissions.query({name: 'microphone'})` is `granted` and the page starts
  listening without a click); autoplay without a user gesture set explicitly, background throttling off for the
  assistant window; Windows microphone privacy switch checked at start-up with a non-blocking message
  (Settings → Privacy & security → Microphone → "Let desktop apps access your microphone"); the default session
  (settings window) denies every permission.
- **0.2.0** (2026-12-05): self-update, NSIS one-click installer, CI releases, automatic server address.
- **0.1.0** (2026-12-01): first version.

## Limitations

- Unsigned (SmartScreen warning at the first install; see above).
- Windows 64-bit only (the same code runs on macOS/Linux with `npm start`, but no installers are built).
- The e2e tests run on the pod, not in CI (they need the Python server with fake models).
