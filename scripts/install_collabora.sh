#!/usr/bin/env bash
# Install Collabora Online Development Edition (CODE, MPL-2.0) from Collabora's signed apt repository; no Docker.
# Idempotent: only refreshes our own scripts when the pinned version is installed. Packages are cached under /workspace, because the
# serving pod's container disk is reset on every start: later installs need no download.
#   scripts/install_collabora.sh          (as root)
#   scripts/install_collabora.sh cache    only complete the package cache (downloads what is missing, installs nothing)
# Start it with scripts/start_collabora.sh. The package does not start a public service: there is no systemd in the
# pod, and start_collabora.sh binds to 127.0.0.1 only.
set -euo pipefail
VERSION="${VV_COLLABORA_VERSION:-26.04.6}"
CACHE="${VV_COLLABORA_CACHE:-/workspace/.cache/collabora}/$VERSION"
REPO="https://pkgs.collaboraoffice.com/repos/CollaboraOnline/CODE-deb"
KEY_URL="https://pkgs.collaboraoffice.com/downloads/gpg/collaboraonline-release-keyring.gpg"
KEY_FPR="7EB1530818B7683284483B7BD8915E456E7C440E"      # signs the repository's InRelease
KEYRING=/usr/share/keyrings/collaboraonline-release-keyring.gpg
LIST=/etc/apt/sources.list.d/collaboraonline.sources
# zh-tw: interface language; Noto CJK: without it Chinese text shows as boxes; pyuno and script provider: voice editing
VOICE=(collaboraofficebasis-pyuno collaboraofficebasis-python-script-provider)
PKGS=(coolwsd code-brand collaboraofficebasis-zh-tw fonts-noto-cjk "${VOICE[@]}")
HERE="$(cd "$(dirname "$0")" && pwd)"
export DEBIAN_FRONTEND=noninteractive
# install_libreoffice.sh may be installing at the same time (pod start): wait for it instead of failing
LOCK=(-o DPkg::Lock::Timeout=240)

[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
installed() { dpkg-query -W -f='${Status} ${Version}' "$1" 2>/dev/null | grep -q "^install ok installed $2"; }

# Our voice editing scripts (scripts/collabora) replace the package's samples: macros are enabled for this folder only.
# Always refreshed, so an app update needs no reinstall; a running Collabora takes them at its next start.
install_scripts() {
  local dir=/opt/collaboraoffice/share/Scripts/python f
  [ -d "$HERE/collabora/pythonpath" ] && [ -d /opt/collaboraoffice/program ] || return 0
  install -d -o root -g root -m 0755 "$dir" "$dir/pythonpath"
  find "$dir" -type f ! -name 'vv_*.py' -delete          # samples, *.pyc
  find "$dir" -depth -type d -name __pycache__ -delete
  for f in "$HERE"/collabora/vv_*.py; do install -o root -g root -m 0644 "$f" "$dir/"; done
  for f in "$HERE"/collabora/pythonpath/vv_*.py; do install -o root -g root -m 0644 "$f" "$dir/pythonpath/"; done
  echo "voice editing scripts installed in $dir"
}

all=true
for p in "${PKGS[@]}"; do v="$VERSION"; [ "$p" = fonts-noto-cjk ] && v=""; installed "$p" "$v" || all=false; done
if $all && [ "${1:-}" != cache ]; then
  install_scripts
  echo "Collabora CODE $VERSION is already installed"; exit 0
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
if [ -f "$CACHE/SHA256SUMS" ] && (cd "$CACHE" && sha256sum --quiet -c SHA256SUMS); then
  echo "using the cached packages in $CACHE"
else
  use_repo
  mkdir -p "$tmp/debs/partial"
  apt-get "${LOCK[@]}" install -y -q --no-install-recommends --download-only -o Dir::Cache::archives="$tmp/debs" "${PKGS[@]}"
  rm -f "${CACHE:?}"/*.deb "${CACHE:?}/SHA256SUMS"
  cp "$tmp"/debs/*.deb "$CACHE/"
  (cd "$CACHE" && sha256sum ./*.deb > SHA256SUMS)
fi
# Packages missing in the cache: an older cache without the voice editing ones, or already on this pod's image but perhaps
# not on the next one. Exactly the version of the cached core package.
core="$(basename "$(ls "$CACHE"/collaboraofficebasis-core_*.deb 2>/dev/null | head -1)" .deb)"; core="${core#*_}"; core="${core%_*}"
complete=true
for p in fonts-noto-cjk "${VOICE[@]}"; do
  ls "$CACHE/${p}"_*.deb >/dev/null 2>&1 && continue
  want="$p"; [ "$p" = fonts-noto-cjk ] || [ -z "$core" ] || want="$p=$core"
  add_to_cache "$p" "$want" || { complete=false; echo "could not download $p: going on without it (voice editing needs pyuno and the script provider)" >&2; }
done
if [ "${1:-}" = cache ]; then $complete && echo "the package cache in $CACHE is complete"; exit; fi
# The cache holds the packages that were missing on the first pod; if another image lacks more, apt fetches them.
opts=(-y -q --no-install-recommends -o Dpkg::Options::=--force-confold)
# fonts first: the coolwsd package copies the system fonts into its chroot template while it is configured
fonts=("$CACHE"/fonts-noto-cjk_*.deb)
[ -e "${fonts[0]}" ] && { apt-get "${LOCK[@]}" install "${opts[@]}" "${fonts[0]}" || { apt-get "${LOCK[@]}" update -q; apt-get "${LOCK[@]}" install "${opts[@]}" "${fonts[0]}"; }; }
apt-get "${LOCK[@]}" install "${opts[@]}" "$CACHE"/*.deb || { apt-get "${LOCK[@]}" update -q; apt-get "${LOCK[@]}" install "${opts[@]}" "$CACHE"/*.deb; }
installed coolwsd "$VERSION" || { echo "install failed" >&2; exit 1; }
install_scripts
echo "installed Collabora CODE $VERSION"
