#!/usr/bin/env bash
# Install LibreOffice headless (Office -> PDF for the Documents library) on the container disk, which is reset on
# every pod start. Called in the background by scripts/start_runpod.sh start, and by scripts/setup_runpod.sh.
#
#   1. all packages installed already: nothing to do
#   2. install from the package cache on the volume (.cache/apt-libreoffice/<ubuntu>-<arch>/, sha256-checked):
#      no network needed
#   3. cache missing, damaged or not matching this image: apt-get update + download (~174 MB), install, and store
#      the downloaded packages as the new cache
#
# Safe to run again and in parallel (lock). Log: logs/libreoffice.log and stdout. Exit code: 0 installed or skipped,
# 1 failed (Office uploads are refused until the next try; everything else works). VV_SKIP_LIBREOFFICE=1 skips it.
# Overrides (tests): VV_LO_CACHE, VV_LO_LOCK, VV_LOG_DIR.
set -uo pipefail
APP="$(cd "$(dirname "$0")/.." && pwd)"
PKGS=(libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui fonts-noto-cjk)
LOGDIR="${VV_LOG_DIR:-$APP/logs}"
mkdir -p "$LOGDIR" 2>/dev/null
LOG="$LOGDIR/libreoffice.log"
[[ -w "$LOGDIR" ]] || LOG=/dev/null
log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) [libreoffice] $*" | tee -a "$LOG"; }

[[ "${VV_SKIP_LIBREOFFICE:-0}" == 1 ]] && { log "skipped (VV_SKIP_LIBREOFFICE=1)"; exit 0; }
command -v apt-get >/dev/null 2>&1 || { log "FAILED: apt-get not found"; exit 1; }

# Opened in a group, so a failing redirection is reported instead of ending the script silently.
{ exec 7>"${VV_LO_LOCK:-/tmp/vv-libreoffice.lock}"; } 2>/dev/null || { log "FAILED: cannot open the lock file"; exit 1; }
flock -w 900 7 || { log "FAILED: another install has held the lock for 15 min"; exit 1; }

installed() {
  local p
  for p in "${PKGS[@]}"; do
    [[ "$(dpkg-query -W -f='${db:Status-Status}' "$p" 2>/dev/null)" == installed ]] || return 1
  done
  command -v soffice >/dev/null 2>&1
}
if installed; then log "already installed"; exit 0; fi

t0=$(date +%s)
export DEBIAN_FRONTEND=noninteractive
TMP="$(mktemp -d /tmp/vv-libreoffice.XXXXXX)" || { log "FAILED: no temp folder"; exit 1; }
trap 'rm -rf "$TMP"' EXIT
REL="$( . /etc/os-release 2>/dev/null; echo "${VERSION_ID:-unknown}")-$(dpkg --print-architecture 2>/dev/null)"
CACHE="${VV_LO_CACHE:-$APP/.cache/apt-libreoffice}/$REL"
APT=(apt-get -y -q -o DPkg::Lock::Timeout=300 -o APT::Sandbox::User=root -o Acquire::Retries=3
     -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30)
# Package output goes to the log file only. 7>&-: apt's children must not keep the lock.
run() { "$@" >> "$LOG" 2>&1 < /dev/null 7>&-; }

# Local files only: no sources and no package lists, so apt cannot use the network here.
mkdir -p "$TMP/nolists/partial"
install_dir() {
  run "${APT[@]}" -o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=/dev/null \
    -o Dir::State::lists="$TMP/nolists" install --no-install-recommends "$1"/*.deb && installed
}

run dpkg --configure -a    # finish an install that was cut off

if [[ -s "$CACHE/SHA256SUMS" ]]; then
  # Copy first: the checked files are then exactly the installed ones (and the volume is slow).
  mkdir "$TMP/cached"
  if cp "$CACHE"/*.deb "$CACHE/SHA256SUMS" "$TMP/cached/" 2>> "$LOG" \
     && ( cd "$TMP/cached" && sha256sum -c --quiet --strict SHA256SUMS ) >> "$LOG" 2>&1; then
    log "installing from the cache ($CACHE, $(ls "$TMP/cached"/*.deb | wc -l) packages)"
    if install_dir "$TMP/cached"; then log "installed from the cache in $(( $(date +%s) - t0 )) s"; exit 0; fi
    log "the cache does not fit this image; downloading"
  else
    log "the cache is damaged; downloading"
  fi
else
  log "no package cache yet ($CACHE); downloading (~174 MB)"
fi

mkdir -p "$TMP/new/partial"
run "${APT[@]}" update || log "warning: apt-get update failed"
if ! run "${APT[@]}" -o Dir::Cache::archives="$TMP/new" install --no-install-recommends --download-only "${PKGS[@]}"; then
  log "FAILED: download failed after $(( $(date +%s) - t0 )) s; Office uploads are off until the next start (see $LOG)"; exit 1
fi
# Nothing downloaded: the packages are there but were not configured; a plain install finishes the job.
if ls "$TMP/new"/*.deb >/dev/null 2>&1; then install_dir "$TMP/new"; else run "${APT[@]}" install "${PKGS[@]}" && installed; fi
if ! installed; then
  log "FAILED: install failed after $(( $(date +%s) - t0 )) s; Office uploads are off until the next start (see $LOG)"; exit 1
fi
log "installed from the Ubuntu archive in $(( $(date +%s) - t0 )) s"

# Store the cache: a new folder first, then a rename, so a cut-off copy is never used.
if ls "$TMP/new"/*.deb >/dev/null 2>&1; then
  N="$CACHE.new"
  if rm -rf "$N" && mkdir -p "$N" && cp "$TMP/new"/*.deb "$N/" \
     && ( cd "$TMP/new" && sha256sum -- *.deb ) > "$N/SHA256SUMS" \
     && rm -rf "$CACHE" && mv "$N" "$CACHE"; then
    log "cache stored: $CACHE ($(du -sh "$CACHE" | cut -f1))"
  else
    rm -rf "$N"; log "warning: the cache could not be stored in $CACHE"
  fi 2>> "$LOG"
fi
exit 0
