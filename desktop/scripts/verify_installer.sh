#!/usr/bin/env bash
# Static checks of the built Windows installer (it cannot be run on Linux without Wine):
# contents, per-user/no-admin manifest, uninstaller and shortcuts in the install script, exe icon and version
# info, Electron fuses, and what went into app.asar. Called by build.sh after the build; needs its build dir.
#   bash desktop/scripts/verify_installer.sh <installer.exe>
set -uo pipefail
EXE_IN="$(realpath "$1")"
BUILD="${VV_DESKTOP_BUILD_DIR:-/root/.vv-desktop-build}"
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
SEVENZ="$(ls "$REPO"/.cache/desktop/electron-builder/7zip@*/7zip-linux-x64-*/bin/7zz | head -1)"
export PATH="$(ls -d "$BUILD"/node-v*/bin | head -1):$PATH"
cd "$BUILD/app"
CFG_EXE="$(node -p "require('./app.config.json').executableName")"
CFG_NAME="$(node -p "require('./app.config.json').productName")"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
pass=0; fail=0
check() { if eval "$2"; then echo "  ok   $1"; pass=$((pass+1)); else echo "  FAIL $1"; fail=$((fail+1)); fi; }

echo "== installer: $(basename "$EXE_IN")"
check "is a PE32 Windows executable" '[[ "$(head -c2 "$EXE_IN")" == MZ ]]'
check "size between 60 and 200 MB" 's=$(stat -c %s "$EXE_IN"); (( s > 60000000 && s < 200000000 ))'
check "manifest: runs without admin rights (asInvoker)" 'grep -aq "level=\"asInvoker\"" "$EXE_IN" && ! grep -aq "requireAdministrator" "$EXE_IN"'
"$SEVENZ" x -y -o"$T/x" "$EXE_IN" >/dev/null 2>&1
check "extracts (NSIS)" '[[ -f "$T/x/$CFG_EXE.exe" ]]'
check "contains resources/app.asar and Electron/Chromium licences" '[[ -f "$T/x/resources/app.asar" && -f "$T/x/LICENSE.electron.txt" && -f "$T/x/LICENSES.chromium.html" ]]'
# 7-Zip does not decompile NSIS 3 scripts: check the compiled instructions in makensis' -V4 log instead.
NSI="$BUILD/dist/makensis.log"
check "compile log belongs to this installer" 'grep -q "Output: \"$EXE_IN\"" "$NSI" || grep -q "$(basename "$EXE_IN")" "$NSI"'
check "install script: per-user folder under %LOCALAPPDATA%\\Programs" 'grep -q "LOCALAPPDATA\\\\Programs" "$NSI"'
check "install script: writes the uninstaller" 'grep -q "WriteUninstaller" "$NSI"'
check "install script: Start menu and desktop shortcuts" 'grep -q "SMPROGRAMS" "$NSI" && grep -q "DESKTOP" "$NSI"'
check "install script: Apps & features entry in HKCU (not HKLM)" 'grep -q "WriteRegStr: HKCU\\\\Software\\\\Microsoft\\\\Windows\\\\CurrentVersion\\\\Uninstall" "$NSI" && ! grep -q "HKLM" "$NSI"'

echo "== $CFG_EXE.exe"
node - "$T/x/$CFG_EXE.exe" "$CFG_NAME" > "$T/res.txt" 2>&1 <<'EOF'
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
    icons: icon.icons.length, expectedIcons: ico.icons.length }));
})();
EOF
check "version info names the app ($CFG_NAME)" 'grep -q "\"product\":\"$CFG_NAME\",\"desc\":\"$CFG_NAME\"" "$T/res.txt"'
check "exe icon replaced (same number of images as build/icon.ico)" 'node -e "const r=JSON.parse(require(\"fs\").readFileSync(\"$T/res.txt\",\"utf8\")); process.exit(r.icons===r.expectedIcons?0:1)"'
node node_modules/@electron/fuses/dist/bin.js read --app "$T/x/$CFG_EXE.exe" > "$T/fuses.txt" 2>&1
check "fuse RunAsNode disabled" 'grep -qi "RunAsNode is Disabled" "$T/fuses.txt"'
check "fuse EnableCookieEncryption enabled" 'grep -qi "EnableCookieEncryption is Enabled" "$T/fuses.txt"'
check "fuse EnableNodeCliInspectArguments disabled" 'grep -qi "EnableNodeCliInspectArguments is Disabled" "$T/fuses.txt"'
check "fuse EnableNodeOptionsEnvironmentVariable disabled" 'grep -qi "EnableNodeOptionsEnvironmentVariable is Disabled" "$T/fuses.txt"'
check "fuse OnlyLoadAppFromAsar enabled" 'grep -qi "OnlyLoadAppFromAsar is Enabled" "$T/fuses.txt"'

echo "== app.asar"
node node_modules/@electron/asar/bin/asar.mjs list "$T/x/resources/app.asar" > "$T/asar.txt" 2>/dev/null \
  || node node_modules/@electron/asar/bin/asar.js list "$T/x/resources/app.asar" > "$T/asar.txt"
check "contains main, policy, preload, local pages, app.config.json" 'for f in /src/main.js /src/policy.js /src/preload.js /src/pages/offline.html /src/pages/settings.html /app.config.json; do grep -qx "$f" "$T/asar.txt" || exit 1; done'
check "no tests, build scripts or node_modules inside" '! grep -qE "^/(test|scripts|installer|node_modules)(/|$)" "$T/asar.txt"'

echo; echo "passed $pass, failed $fail"
[[ $fail -eq 0 ]]
