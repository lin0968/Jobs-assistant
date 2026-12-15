#!/usr/bin/env bash
# Install Collabora Online Development Edition (CODE, MPL-2.0) from Collabora's signed apt repository; no Docker.
# Idempotent: only refreshes our own scripts when the pinned version is installed. Packages are cached under /workspace, because the
# serving pod's container disk is reset on every start: later installs need no download.
#   scripts/install_collabora.sh          (as root)
#   scripts/install_collabora.sh cache    only complete the package cache (downloads what is missing, installs nothing)
#   scripts/install_collabora.sh check    is the scripting interface for voice editing there? exit 1 and the reason if not
# Start it with scripts/start_collabora.sh. The package does not start a public service: there is no systemd in the
# pod, and start_collabora.sh binds to 127.0.0.1 only.
set -euo pipefail
# Pinned: exactly these versions, also in apt itself (pin_versions), so no pod start ever upgrades them. Before changing them run
# tests/test_office_scripts_*.py and tests/test_office_voice_e2e.py: voice editing uses an API Collabora may remove.
VERSION=26.04.6                  # names the cache folder
OFFICE_VERSION=26.04.6-2         # code-brand, collaboraoffice*, collaboraofficebasis* (with pyuno and the script provider)
SERVER_VERSION=26.04.6.2-1       # coolwsd
CACHE="${VV_COLLABORA_CACHE:-/workspace/.cache/collabora}/$VERSION"
ETC="${VV_APT_ETC:-/etc/apt}"; OFFICE_DIR="${VV_COLLABORA_DIR:-/opt/collaboraoffice}"      # other values: testing only
BUNDLE="${VV_COLLABORA_BUNDLE:-/usr/share/coolwsd/browser/dist/bundle.js}"
REPO="https://pkgs.collaboraoffice.com/repos/CollaboraOnline/CODE-deb"
KEY_URL="https://pkgs.collaboraoffice.com/downloads/gpg/collaboraonline-release-keyring.gpg"
KEY_FPR="7EB1530818B7683284483B7BD8915E456E7C440E"      # signs the repository's InRelease
KEYRING=/usr/share/keyrings/collaboraonline-release-keyring.gpg
LIST="$ETC/sources.list.d/collaboraonline.sources"
# zh-tw: interface language; Noto CJK: without it Chinese text shows as boxes; pyuno and script provider: voice editing
VOICE=(collaboraofficebasis-pyuno collaboraofficebasis-python-script-provider)
PKGS=(coolwsd code-brand collaboraofficebasis-zh-tw fonts-noto-cjk "${VOICE[@]}")
HERE="$(cd "$(dirname "$0")" && pwd)"
export DEBIAN_FRONTEND=noninteractive
# install_libreoffice.sh may be installing at the same time (pod start): wait for it instead of failing
LOCK=(-o DPkg::Lock::Timeout=240)

pinned() { case "$1" in coolwsd) echo "$SERVER_VERSION" ;; code-brand|collaboraoffice*) echo "$OFFICE_VERSION" ;; esac; }   # "" = any version
installed() {        # in exactly the pinned version
  local v; v="$(dpkg-query -W -f='${Status} ${Version}' "$1" 2>/dev/null)" || return 1
  case "$v" in "install ok installed $(pinned "$1")") ;; "install ok installed "*) [ -z "$(pinned "$1")" ] ;; *) return 1 ;; esac
}
cached() { local v; v="$(pinned "$1")"; compgen -G "$CACHE/$1_${v:+${v}_}*.deb" > /dev/null; }

# Voice editing needs: the editor's CallPythonScript message, the Python script provider, the UNO API and our own scripts.
check_voice() {
  local py="$OFFICE_DIR/program" dir="$OFFICE_DIR/share/Scripts/python" out
  grep -qs CallPythonScript "$BUNDLE" || { echo "this Collabora version has no CallPythonScript message"; return 1; }
  [ -f "$py/services/scriptproviderforpython.rdb" ] || { echo "the Python script provider is not installed"; return 1; }
  [ -f "$dir/vv_office.py" ] || { echo "our editing scripts are not installed"; return 1; }
  out="$(cd "$py" && env -i PATH=/usr/bin:/bin HOME=/tmp timeout 20 ./python -B -c '
import sys
sys.path[:0] = [sys.argv[1] + "/pythonpath", sys.argv[1]]
import uno, pythonscript, vv_common, vv_writer, vv_calc, vv_impress, vv_office' "$dir" 2>&1)" \
    || { echo "the scripting API does not load: $(tail -n 1 <<< "$out")"; return 1; }
  echo "voice editing: the scripting interface is there"
}
if [ "${1:-}" = check ]; then check_voice; exit; fi

[ "$(id -u)" = 0 ] || [ -n "${VV_APT_ETC:-}" ] || { echo "run as root" >&2; exit 1; }
pin_versions() {     # 1001: this version even if it is a downgrade; -1: never another one
  mkdir -p "$ETC/preferences.d"
  cat > "$ETC/preferences.d/vision-voice-collabora" <<EOF
# written by vision-voice scripts/install_collabora.sh
Package: coolwsd
Pin: version $SERVER_VERSION
Pin-Priority: 1001

Package: code-brand collaboraoffice*
Pin: version $OFFICE_VERSION
Pin-Priority: 1001

Package: coolwsd code-brand collaboraoffice*
Pin: version *
Pin-Priority: -1
EOF
}
pin_versions

# Our voice editing scripts (scripts/collabora) replace the package's samples: macros are enabled for this folder only.
# Always refreshed, so an app update needs no reinstall; a running Collabora takes them at its next start.
install_scripts() {
  local dir="$OFFICE_DIR/share/Scripts/python" f
  [ -d "$HERE/collabora/pythonpath" ] && [ -d "$OFFICE_DIR/program" ] || return 0
  install -d -o root -g root -m 0755 "$dir" "$dir/pythonpath"
  find "$dir" -type f ! -name 'vv_*.py' -delete          # samples, *.pyc
  find "$dir" -depth -type d -name __pycache__ -delete
  for f in "$HERE"/collabora/vv_*.py; do install -o root -g root -m 0644 "$f" "$dir/"; done
  for f in "$HERE"/collabora/pythonpath/vv_*.py; do install -o root -g root -m 0644 "$f" "$dir/pythonpath/"; done
  echo "voice editing scripts installed in $dir"
}

all=true
for p in "${PKGS[@]}"; do installed "$p" || all=false; done
if $all && [ "${1:-}" != cache ]; then
  install_scripts
  echo "Collabora CODE $OFFICE_VERSION is already installed"; exit 0
fi

# The signed repository, only needed when something must be downloaded. && chains: also called where set -e is off.
tmp=""; repo_ready=false
use_repo() {
  $repo_ready && return 0
  [ -n "$tmp" ] || { tmp="$(mktemp -d)" && trap 'rm -rf "$tmp"' EXIT; }
  curl -fsSL --retry 3 "$KEY_URL" -o "$tmp/key.gpg" || return 1
  gpg --homedir "$tmp" --show-keys --with-colons --with-subkey-fingerprint "$tmp/key.gpg" 2>/dev/null | grep -q "^fpr:.*:$KEY_FPR:" \
    || { echo "unexpected signing key, stopping" >&2; exit 1; }
  install -m 0644 "$tmp/key.gpg" "$KEYRING" \
    && printf 'Types: deb\nURIs: %s\nSuites: ./\nSigned-By: %s\n' "$REPO" "$KEYRING" > "$LIST" \
    && apt-get "${LOCK[@]}" update -q && repo_ready=true
}
add_to_cache() {           # $1 = package, $2 = package[=version]; apt checks the file against the signed index
  use_repo && rm -rf "${tmp:?}/add" && mkdir -p "$tmp/add" && (cd "$tmp/add" && apt-get download -q "$2") \
    && cp "$tmp"/add/*.deb "$CACHE/" && (cd "$CACHE" && sha256sum ./"$1"_*.deb >> SHA256SUMS)
}

mkdir -p "$CACHE"
if [ -f "$CACHE/SHA256SUMS" ] && (cd "$CACHE" && sha256sum --quiet -c SHA256SUMS) && cached coolwsd && cached collaboraofficebasis-core; then
  echo "using the cached packages in $CACHE"
else
  use_repo
  mkdir -p "$tmp/debs/partial"
  want=(); for p in "${PKGS[@]}"; do v="$(pinned "$p")"; want+=("$p${v:+=$v}"); done
  apt-get "${LOCK[@]}" install -y -q --no-install-recommends --download-only -o Dir::Cache::archives="$tmp/debs" "${want[@]}"
  rm -f "${CACHE:?}"/*.deb "${CACHE:?}/SHA256SUMS"
  cp "$tmp"/debs/*.deb "$CACHE/"
  (cd "$CACHE" && sha256sum ./*.deb > SHA256SUMS)
fi
# Packages missing in the cache: an older cache without the voice editing ones, or already on this pod's image but perhaps
# not on the next one.
complete=true
for p in fonts-noto-cjk "${VOICE[@]}"; do
  cached "$p" && continue
  v="$(pinned "$p")"
  rm -f "${CACHE:?}/${p:?}"_*.deb; sed -i "\\#/${p}_#d" "$CACHE/SHA256SUMS"      # another version
  add_to_cache "$p" "$p${v:+=$v}" || { complete=false; echo "could not download $p: going on without it (voice editing needs pyuno and the script provider)" >&2; }
done
if [ "${1:-}" = cache ]; then $complete && echo "the package cache in $CACHE is complete"; exit; fi
# The cache holds the packages that were missing on the first pod; if another image lacks more, apt fetches them.
opts=(-y -q --no-install-recommends --allow-downgrades -o Dpkg::Options::=--force-confold)
# fonts first: the coolwsd package copies the system fonts into its chroot template while it is configured
fonts=("$CACHE"/fonts-noto-cjk_*.deb)
[ -e "${fonts[0]}" ] && { apt-get "${LOCK[@]}" install "${opts[@]}" "${fonts[0]}" || { apt-get "${LOCK[@]}" update -q; apt-get "${LOCK[@]}" install "${opts[@]}" "${fonts[0]}"; }; }
debs=()               # ours in the pinned version; others (Ubuntu's, such as cpio) only if the image lacks them
for f in "$CACHE"/*.deb; do p="$(basename "$f")"; p="${p%%_*}"; [ -z "$(pinned "$p")" ] && installed "$p" || debs+=("$f"); done
apt-get "${LOCK[@]}" install "${opts[@]}" "${debs[@]}" || { apt-get "${LOCK[@]}" update -q; apt-get "${LOCK[@]}" install "${opts[@]}" "${debs[@]}"; }
for p in coolwsd code-brand collaboraofficebasis-core; do installed "$p" || { echo "install failed: $p $(pinned "$p") is not installed" >&2; exit 1; }; done
install_scripts
echo "installed Collabora CODE $OFFICE_VERSION"
