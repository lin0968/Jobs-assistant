#!/usr/bin/env bash
# Test scripts/install_collabora.sh with fake apt/dpkg/curl/gpg tools and folders (nothing is installed, no network): exactly the
# pinned versions are requested, installed and kept; a newer one is replaced; the voice editing check names what is missing.
# Run: bash tests/test_install_collabora.sh
set -uo pipefail
cd "$(dirname "$0")/.."
S=scripts/install_collabora.sh; PY="$(command -v python3)"; T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export FAKE="$T/fake" VV_COLLABORA_CACHE="$T/cache" VV_APT_ETC="$T/etc" VV_COLLABORA_DIR="$T/office" VV_COLLABORA_BUNDLE="$T/bundle.js"
export NEWEST=99.1.1-1                       # what the repository offers as newest
OFFICE="$(sed -n 's/^OFFICE_VERSION=\([^ ]*\).*/\1/p' $S)"; SERVER="$(sed -n 's/^SERVER_VERSION=\([^ ]*\).*/\1/p' $S)"
pass=0; fail=0
check() { if eval "$2"; then echo "  ok   $1"; pass=$((pass+1)); else echo "  FAIL $1"; fail=$((fail+1)); fi; }
mkdir -p "$T/bin" "$FAKE" "$T/etc/sources.list.d"
# $FAKE/db: "package version" lines = installed. $FAKE/offline: downloads fail.
cat > "$T/bin/apt-get" <<'EOF2'
#!/usr/bin/env bash
echo "$*" >> "$FAKE/calls"
out=""; for a in "$@"; do [[ "$a" == Dir::Cache::archives=* ]] && out="${a#*=}"; done
get() { local n="${1%%=*}" v="$NEWEST"; [[ "$1" == *=* ]] && v="${1#*=}"; echo "$n $v" > "$2/${n}_${v}_amd64.deb"; }
case " $* " in
  *" update "*) [[ ! -e "$FAKE/offline" ]] ;;
  *" download "*) [[ -e "$FAKE/offline" ]] && exit 100; get "${@: -1}" . ;;
  *" --download-only "*) [[ -e "$FAKE/offline" ]] && exit 100
    for p in "$@" "collaboraofficebasis-core=$CORE" cpio; do [[ "$p" =~ ^(coolwsd|code-brand|collabora|fonts|cpio) ]] && get "$p" "$out"; done; true ;;
  *".deb "*) for f in "$@"; do [[ "$f" == *.deb ]] || continue
      read -r n v < "$f"; sed -i "/^$n /d" "$FAKE/db"; echo "$n $v" >> "$FAKE/db"; done ;;
esac
EOF2
cat > "$T/bin/dpkg-query" <<'EOF2'
#!/usr/bin/env bash
v="$(sed -n "s/^${@: -1} //p" "$FAKE/db")"; [[ -n "$v" ]] && echo "install ok installed $v"
EOF2
printf '#!/usr/bin/env bash\necho fpr:::::::::7EB1530818B7683284483B7BD8915E456E7C440E:\n' > "$T/bin/gpg"
printf '#!/usr/bin/env bash\ntouch "${@: -1}"\n' > "$T/bin/curl"
printf '#!/usr/bin/env bash\nexit 0\n' > "$T/bin/install"      # the real one needs root
chmod +x "$T/bin"/*; export PATH="$T/bin:$PATH" CORE="$OFFICE"
new_pod() { rm -f "$FAKE"/*; : > "$FAKE/db"; : > "$FAKE/calls"; }
run() { out="$(bash $S "$@" 2>&1)"; rc=$?; }
has() { grep -qxF "$1 $2" "$FAKE/db"; }
all_pinned() { has coolwsd "$SERVER" && has code-brand "$OFFICE" && has collaboraofficebasis-core "$OFFICE" \
  && has collaboraofficebasis-pyuno "$OFFICE" && has collaboraofficebasis-python-script-provider "$OFFICE"; }

echo "== pinned versions"
check "both versions are exact" '[[ "$OFFICE" == *-* && "$SERVER" == *-* ]]'
new_pod; run
check "first start, newer version in the repository: the pinned one is installed" '[[ $rc == 0 ]] && all_pinned && ! grep -q "^co.* $NEWEST" "$FAKE/db"'
check "apt itself is pinned too" 'grep -q "version $OFFICE" "$T/etc/preferences.d/vision-voice-collabora" && grep -q "^Pin-Priority: -1" "$T/etc/preferences.d/vision-voice-collabora"'
: > "$FAKE/calls"; run
check "second run: nothing to do, apt not called" '[[ $rc == 0 && "$out" == *"already installed"* && ! -s "$FAKE/calls" ]]'
new_pod; touch "$FAKE/offline"; run
check "next pod start without network: the pinned version from the cache" '[[ $rc == 0 ]] && all_pinned'
new_pod; echo "coolwsd $NEWEST" > "$FAKE/db"; echo "cpio 999" >> "$FAKE/db"; run
check "a newer installed version goes back to the pinned one, other packages stay" '[[ $rc == 0 ]] && all_pinned && has cpio 999'
new_pod; c="$(ls -d "$T"/cache/*/)"; rm "$c"/collaboraofficebasis-pyuno_*; echo "collaboraofficebasis-pyuno $NEWEST" > "$c/collaboraofficebasis-pyuno_${NEWEST}_amd64.deb"
(cd "$c" && sha256sum ./*.deb > SHA256SUMS); run
check "another version in the cache is replaced by the pinned one" '[[ $rc == 0 ]] && all_pinned && (cd "$c" && sha256sum -c --quiet SHA256SUMS)'
new_pod; (cd "$c" && rm coolwsd_* && echo "coolwsd $NEWEST" > "coolwsd_${NEWEST}_amd64.deb" && sha256sum ./*.deb > SHA256SUMS); touch "$FAKE/offline"; run
check "only another version in the cache and no network: fails, installs nothing" '[[ $rc != 0 && ! -s "$FAKE/db" ]]'
new_pod; run
check "network back: cache and installation are right again" '[[ $rc == 0 ]] && all_pinned'

echo "== voice editing check"
P="$T/office/program"; D="$T/office/share/Scripts/python"; mkdir -p "$P/services" "$D/pythonpath"
missing() { out="$(bash $S check 2>&1)"; [[ $? == 1 && "$out" == *"$1"* ]]; }
echo nothing > "$T/bundle.js"; check "editor without the script message" 'missing CallPythonScript'
echo "x CallPythonScript x" > "$T/bundle.js"; check "script provider missing" 'missing "script provider"'
touch "$P/services/scriptproviderforpython.rdb"; check "our scripts missing" 'missing "editing scripts"'
touch "$D/vv_office.py"; for m in common writer calc impress; do touch "$D/pythonpath/vv_$m.py"; done
printf '#!/bin/sh\nexec "%s" "$@"\n' "$PY" > "$P/python"; chmod +x "$P/python"
check "scripting API missing: the reason is named" 'missing "does not load: ModuleNotFoundError: No module named"'
touch "$D/pythonpath/uno.py" "$D/pythonpath/pythonscript.py"
check "everything there" 'bash $S check > /dev/null'

echo; echo "passed $pass, failed $fail"
[[ $fail -eq 0 ]]
