#!/usr/bin/env bash
# Build and test the Windows desktop app on Linux (e.g. the RunPod pod). Release installers are built and
# published by .github/workflows/desktop-release.yml on Windows (electron-builder's NSIS target needs Wine here).
#
#   bash desktop/scripts/build.sh            unit tests + Windows app folder + checks (the installer: CI, or Wine)
#   bash desktop/scripts/build.sh test       unit tests only
#   bash desktop/scripts/build.sh e2e        end-to-end tests (Linux Electron under Xvfb, fake server on 7871)
#   bash desktop/scripts/build.sh all        unit + e2e + installer
#
# Node.js (pinned, sha256-checked) and node_modules live in a build folder on the local disk
# ($VV_DESKTOP_BUILD_DIR, default /root/.vv-desktop-build): the network volume is slow with many small
# files. Downloads are cached in <repo>/.cache/desktop (one large file each), so a rebuild after a pod restart
# only re-extracts and re-links. The sources stay in <repo>/desktop and are copied over for each build.
set -euo pipefail

NODE_VERSION="26.13.1"
NODE_SHA256="5c063e46bab0fbc1c17cc445d7ff129cbdcd0471be6ed83b6ab864f8143bc864"   # node-v26.13.1-linux-x64.tar.xz

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
SRC="$REPO/desktop"
BUILD="${VV_DESKTOP_BUILD_DIR:-/root/.vv-desktop-build}"
CACHE="$REPO/.cache/desktop"
MODE="${1:-dist}"
mkdir -p "$BUILD" "$CACHE" "$REPO/dist"

log() { echo "== $*"; }

# ---------------------------------------------------------------- Node.js
NODE_DIR="$BUILD/node-v$NODE_VERSION"
if [[ ! -x "$NODE_DIR/bin/node" ]]; then
  tarball="$CACHE/node-v$NODE_VERSION-linux-x64.tar.xz"
  if [[ ! -f "$tarball" ]]; then
    log "downloading Node.js $NODE_VERSION"
    curl -fsSL -o "$tarball.part" "https://nodejs.org/dist/v$NODE_VERSION/node-v$NODE_VERSION-linux-x64.tar.xz"
    mv "$tarball.part" "$tarball"
  fi
  echo "$NODE_SHA256  $tarball" | sha256sum -c --quiet || { rm -f "$tarball"; echo "error: Node.js sha256 mismatch" >&2; exit 1; }
  mkdir -p "$NODE_DIR"
  tar -xJf "$tarball" -C "$NODE_DIR" --strip-components=1
fi
export PATH="$NODE_DIR/bin:$PATH"

# ---------------------------------------------------------------- sources and packages
log "copying sources to $BUILD/app"
mkdir -p "$BUILD/app"
rsync -a --delete --exclude node_modules --exclude dist "$SRC/" "$BUILD/app/"
cd "$BUILD/app"
export npm_config_cache="$CACHE/npm"
export ELECTRON_CACHE="$CACHE/electron" ELECTRON_BUILDER_CACHE="$CACHE/electron-builder"
export ELECTRON_SKIP_BINARY_DOWNLOAD=""   # the Linux Electron is needed for the e2e tests
if [[ -f package-lock.json ]]; then
  stamp="$(sha256sum package-lock.json | cut -c1-16)"
  if [[ "$(cat node_modules/.vv-lock 2>/dev/null)" != "$stamp" ]]; then
    log "npm ci"
    npm ci --no-audit --no-fund
    echo "$stamp" > node_modules/.vv-lock
  fi
else
  log "npm install (first time: creates package-lock.json)"
  npm install --no-audit --no-fund
  cp package-lock.json "$SRC/package-lock.json"
  sha256sum package-lock.json | cut -c1-16 > node_modules/.vv-lock
fi

run_unit() { log "unit tests"; npm test; }
run_e2e() {
  log "end-to-end tests (Xvfb)"
  VV_REPO="$REPO" xvfb-run -a -s "-screen 0 1280x1024x24" npm run e2e
}
run_dist() {
  # The installer itself (electron-builder's NSIS target, which self-update needs) is built by the GitHub
  # Actions workflow on Windows: on Linux that target needs Wine. Here: the Windows app folder (no Wine) and
  # its checks; with Wine installed, also the installer + latest.yml (not uploaded).
  rm -rf "$BUILD/dist"
  if command -v wine >/dev/null 2>&1; then
    log "Windows installer (electron-builder NSIS, with Wine; not published)"
    VV_DIST_DIR="$BUILD/dist" npm run dist
    local version exe
    version="$(node -p "require('./package.json').version")"
    exe="$BUILD/dist/$(node -p "require('./app.config.json').executableName")-Setup-$version.exe"
    cp -f "$exe" "$BUILD/dist/latest.yml" "$REPO/dist/"
    (cd "$REPO/dist" && sha256sum "$(basename "$exe")" > "$(basename "$exe").sha256")
    log "checks"
    bash "$SRC/scripts/verify_build.sh" "$BUILD/dist/win-unpacked" "$exe" "$BUILD/dist/latest.yml"
    log "installer: $REPO/dist/$(basename "$exe") (unsigned: SmartScreen warns once)"
  else
    log "Windows app folder (electron-builder, no Wine); installers are built by CI (docs/DESKTOP_APP.md)"
    VV_DIST_DIR="$BUILD/dist" npm run pack
    log "checks"
    bash "$SRC/scripts/verify_build.sh" "$BUILD/dist/win-unpacked"
  fi
}

case "$MODE" in
  test) run_unit ;;
  e2e)  run_e2e ;;
  dist) run_unit; run_dist ;;
  all)  run_unit; run_e2e; run_dist ;;
  *) echo "usage: bash $0 [dist|test|e2e|all]" >&2; exit 2 ;;
esac
