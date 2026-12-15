#!/usr/bin/env bash
# Static checks of a Windows build, runnable on Linux:
#   bash desktop/scripts/verify_build.sh <win-unpacked dir> [<installer.exe> <latest.yml>]
# App folder: exe icon and version info, Electron fuses, app.asar contents (incl. electron-updater), the update
# feed (resources/app-update.yml: GitHub releases over HTTPS). With an installer (built by CI on Windows, or here
# with Wine): PE file, per-user manifest, and latest.yml's size and sha512 match the installer (what
# electron-updater verifies on the PCs). Needs the build folder's node_modules ($VV_DESKTOP_BUILD_DIR).
set -uo pipefail
DIR="$(realpath "$1")"; EXE_IN="${2:+$(realpath "$2")}"; LATEST="${3:+$(realpath "$3")}"
BUILD="${VV_DESKTOP_BUILD_DIR:-/root/.vv-desktop-build}"
HERE="$(cd "$(dirname "$0")" && pwd)"
export PATH="$(ls -d "$BUILD"/node-v*/bin | head -1):$PATH"
cd "$BUILD/app"
CFG_EXE="$(node -p "require('./app.config.json').executableName")"
CFG_NAME="$(node -p "require('./app.config.json').productName")"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
pass=0; fail=0
check() { if eval "$2"; then echo "  ok   $1"; pass=$((pass+1)); else echo "  FAIL $1"; fail=$((fail+1)); fi; }

echo "== $CFG_EXE.exe"
node - "$DIR/$CFG_EXE.exe" > "$T/res.txt" 2>&1 <<'EOF'
(async () => {
  const fs = require('fs');
  const ResEdit = await import('resedit');
  const PE = ResEdit.NtExecutable ? ResEdit : await import('pe-library');
  const exe = PE.NtExecutable.from(fs.readFileSync(process.argv[2]), { ignoreCert: true });
  const res = PE.NtExecutableResource.from(exe);
  const vi = ResEdit.Resource.VersionInfo.fromEntries(res.entries)[0];
  const lang = vi.getAllLanguagesForStringValues()[0];
  const icon = ResEdit.Resource.IconGroupEntry.fromEntries(res.entries)[0];
  const ico = ResEdit.Data.IconFile.from(fs.readFileSync('build/icon.ico'));
  console.log(JSON.stringify({ product: vi.getStringValues(lang).ProductName, desc: vi.getStringValues(lang).FileDescription,
    version: vi.getStringValues(lang).ProductVersion, icons: icon.icons.length, expectedIcons: ico.icons.length }));
})();
EOF
VERSION="$(node -p "require('./package.json').version")"
check "version info names the app ($CFG_NAME) and version $VERSION" 'grep -q "\"product\":\"$CFG_NAME\",\"desc\":\"$CFG_NAME\",\"version\":\"$VERSION\"" "$T/res.txt"'
check "exe icon replaced (same number of images as build/icon.ico)" 'node -e "const r=JSON.parse(require(\"fs\").readFileSync(\"$T/res.txt\",\"utf8\")); process.exit(r.icons===r.expectedIcons?0:1)"'
node node_modules/@electron/fuses/dist/bin.js read --app "$DIR/$CFG_EXE.exe" > "$T/fuses.txt" 2>&1
check "fuse RunAsNode disabled" 'grep -qi "RunAsNode is Disabled" "$T/fuses.txt"'
check "fuse EnableCookieEncryption enabled" 'grep -qi "EnableCookieEncryption is Enabled" "$T/fuses.txt"'
check "fuse EnableNodeCliInspectArguments disabled" 'grep -qi "EnableNodeCliInspectArguments is Disabled" "$T/fuses.txt"'
check "fuse EnableNodeOptionsEnvironmentVariable disabled" 'grep -qi "EnableNodeOptionsEnvironmentVariable is Disabled" "$T/fuses.txt"'
check "fuse OnlyLoadAppFromAsar enabled" 'grep -qi "OnlyLoadAppFromAsar is Enabled" "$T/fuses.txt"'

echo "== app.asar and update feed"
node node_modules/@electron/asar/bin/asar.mjs list "$DIR/resources/app.asar" > "$T/asar.txt" 2>/dev/null \
  || node node_modules/@electron/asar/bin/asar.js list "$DIR/resources/app.asar" > "$T/asar.txt"
check "contains main, policy, preload, settings, serverconfig, updater, local pages, app.config.json" \
  'for f in /src/main.js /src/policy.js /src/preload.js /src/settings.js /src/serverconfig.js /src/updater.js /src/pages/offline.html /src/pages/settings.html /src/print.js /src/print-render.html /src/print-render.js /src/print-render-preload.js /src/vendor/pdfjs/pdf.min.mjs /src/vendor/pdfjs/pdf.worker.min.mjs /src/vendor/pdfjs/LICENSE /src/vendor/pdfjs/cmaps/UniGB-UCS2-H.bcmap /app.config.json; do grep -qx "$f" "$T/asar.txt" || exit 1; done'
check "contains electron-updater (runtime dependency)" 'grep -qx "/node_modules/electron-updater/out/main.js" "$T/asar.txt"'
check "no tests, build scripts or dev tools inside" '! grep -qE "^/(test|scripts|installer)(/|$)|^/node_modules/(electron|electron-builder|playwright-core|resedit)(/|$)" "$T/asar.txt"'
# app-update.yml is written only by the NSIS target (not by "--win dir"); without it the app turns updates off.
if [[ -f "$DIR/resources/app-update.yml" || -n "$EXE_IN" ]]; then
  check "update feed: resources/app-update.yml is GitHub over https, the releases repo" \
    'node "$HERE/check_feed.js" "$DIR/resources/app-update.yml"'
else
  echo "  skip update feed check (app folder from \"--win dir\" has no app-update.yml; the NSIS build has it)"
fi

if [[ -n "$EXE_IN" ]]; then
  echo "== installer: $(basename "$EXE_IN")"
  check "is a Windows executable" '[[ "$(head -c2 "$EXE_IN")" == MZ ]]'
  check "size between 60 and 200 MB" 's=$(stat -c %s "$EXE_IN"); (( s > 60000000 && s < 200000000 ))'
  check "manifest: runs without admin rights (asInvoker)" 'grep -aq "level=\"asInvoker\"" "$EXE_IN" && ! grep -aq "requireAdministrator" "$EXE_IN"'
  check "latest.yml: version, file name, size and sha512 match the installer" \
    'node "$HERE/check_latest_yml.js" "$LATEST" "$EXE_IN" "$VERSION"'
fi

echo; echo "passed $pass, failed $fail"
[[ $fail -eq 0 ]]
