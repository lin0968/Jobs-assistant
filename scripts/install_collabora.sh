#!/usr/bin/env bash
# Install Collabora Online Development Edition (CODE, MPL-2.0) from Collabora's signed apt repository; no Docker.
# Idempotent: does nothing when the pinned version is installed. Packages are cached under /workspace, because the
# serving pod's container disk is reset on every start: later installs need no download.
#   scripts/install_collabora.sh          (as root)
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
# zh-tw: interface language; Noto CJK: without it Chinese text shows as boxes
PKGS=(coolwsd code-brand collaboraofficebasis-zh-tw fonts-noto-cjk)
export DEBIAN_FRONTEND=noninteractive
# install_libreoffice.sh may be installing at the same time (pod start): wait for it instead of failing
LOCK=(-o DPkg::Lock::Timeout=240)

[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
installed() { dpkg-query -W -f='${Status} ${Version}' "$1" 2>/dev/null | grep -q "^install ok installed $2"; }
if installed coolwsd "$VERSION" && installed collaboraofficebasis-zh-tw "$VERSION" && installed fonts-noto-cjk ""; then
  echo "Collabora CODE $VERSION is already installed"; exit 0
fi

mkdir -p "$CACHE"
if [ -f "$CACHE/SHA256SUMS" ] && (cd "$CACHE" && sha256sum --quiet -c SHA256SUMS); then
  echo "using the cached packages in $CACHE"
else
  tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
  curl -fsSL --retry 3 "$KEY_URL" -o "$tmp/key.gpg"
  gpg --homedir "$tmp" --show-keys --with-colons --with-subkey-fingerprint "$tmp/key.gpg" 2>/dev/null | grep -q "^fpr:.*:$KEY_FPR:" \
    || { echo "unexpected signing key, stopping" >&2; exit 1; }
  install -m 0644 "$tmp/key.gpg" "$KEYRING"
  printf 'Types: deb\nURIs: %s\nSuites: ./\nSigned-By: %s\n' "$REPO" "$KEYRING" > "$LIST"
  apt-get "${LOCK[@]}" update -q
  mkdir -p "$tmp/debs/partial"
  apt-get "${LOCK[@]}" install -y -q --no-install-recommends --download-only -o Dir::Cache::archives="$tmp/debs" "${PKGS[@]}"
  rm -f "$CACHE"/*.deb "$CACHE/SHA256SUMS"
  cp "$tmp"/debs/*.deb "$CACHE/"
  # already on this pod's image, perhaps not on the next one
  ls "$CACHE"/fonts-noto-cjk_*.deb >/dev/null 2>&1 || (cd "$tmp" && apt-get download -q fonts-noto-cjk && cp fonts-noto-cjk_*.deb "$CACHE/")
  (cd "$CACHE" && sha256sum ./*.deb > SHA256SUMS)
fi
# The cache holds the packages that were missing on the first pod; if another image lacks more, apt fetches them.
opts=(-y -q --no-install-recommends -o Dpkg::Options::=--force-confold)
# fonts first: the coolwsd package copies the system fonts into its chroot template while it is configured
fonts=("$CACHE"/fonts-noto-cjk_*.deb)
[ -e "${fonts[0]}" ] && { apt-get "${LOCK[@]}" install "${opts[@]}" "${fonts[0]}" || { apt-get "${LOCK[@]}" update -q; apt-get "${LOCK[@]}" install "${opts[@]}" "${fonts[0]}"; }; }
apt-get "${LOCK[@]}" install "${opts[@]}" "$CACHE"/*.deb || { apt-get "${LOCK[@]}" update -q; apt-get "${LOCK[@]}" install "${opts[@]}" "$CACHE"/*.deb; }
installed coolwsd "$VERSION" || { echo "install failed" >&2; exit 1; }
echo "installed Collabora CODE $VERSION"
