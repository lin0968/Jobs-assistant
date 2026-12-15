#!/usr/bin/env bash
# Test scripts/install_libreoffice.sh and its call from start_runpod.sh with fake apt-get/dpkg tools (nothing is
# installed, no network): download + cache, cache install without a download, damaged cache, failures, skip, and the
# app starting at once while the install hangs or fails. Port 17891. Run: bash tests/test_install_libreoffice.sh
set -uo pipefail
cd "$(dirname "$0")/.."
SRC="$PWD"; PY="$SRC/.venv/bin/python"; T="$(mktemp -d)"
export VV_LO_CACHE="$T/cache" VV_LO_LOCK="$T/lock" VV_LOG_DIR="$T/logs" VV_RUN_DIR="$T/run" VV_PORT=17891 FAKE="$T/fake"
unset VV_SKIP_LIBREOFFICE
trap 'bash scripts/start_runpod.sh stop >/dev/null 2>&1; rm -rf "$T"' EXIT
pass=0; fail=0
check() { if eval "$2"; then echo "  ok   $1"; pass=$((pass+1)); else echo "  FAIL $1"; fail=$((fail+1)); fi; }
mkdir -p "$T/bin" "$FAKE"
# State: $FAKE/installed. $FAKE/offline: downloads fail. $FAKE/broken: local installs fail.
cat > "$T/bin/apt-get" <<'EOF2'
#!/usr/bin/env bash
echo "$*" >> "$FAKE/calls"
case " $* " in
  *" update "*) [[ ! -e "$FAKE/offline" ]] ;;
  *" --download-only "*) [[ -e "$FAKE/offline" ]] && exit 100
    for a in "$@"; do [[ "$a" == Dir::Cache::archives=* ]] && d="${a#*=}"; done
    echo one > "$d/a_1.deb"; echo two > "$d/b_1.deb" ;;
  *".deb "*) [[ -e "$FAKE/broken" ]] && exit 100; touch "$FAKE/installed" ;;
esac
EOF2
cat > "$T/bin/dpkg-query" <<'EOF2'
#!/usr/bin/env bash
[[ -e "$FAKE/installed" ]] && echo installed
EOF2
printf '#!/usr/bin/env bash\n[[ "$1" == --print-architecture ]] && echo amd64\nexit 0\n' > "$T/bin/dpkg"
printf '#!/usr/bin/env bash\n' > "$T/bin/soffice"
chmod +x "$T/bin"/*
export PATH="$T/bin:$PATH"
new_pod() { rm -f "$FAKE"/*; }
run() { out="$(bash scripts/install_libreoffice.sh 2>&1)"; rc=$?; }
downloads() { grep -c -- --download-only "$FAKE/calls" 2>/dev/null; }

echo "== installer"
new_pod; run
check "first pod start: downloaded, installed, cache stored" '[[ $rc == 0 && "$(downloads)" == 1 && "$out" == *"cache stored"* ]] && (cd "$T"/cache/*/ && sha256sum -c --quiet SHA256SUMS)'
: > "$FAKE/calls"; run
check "second run: nothing to do, apt not called" '[[ $rc == 0 && "$out" == *"already installed"* && ! -s "$FAKE/calls" ]]'
new_pod; touch "$FAKE/offline"; run
check "next pod start without network: installed from the cache" '[[ $rc == 0 && "$out" == *"installed from the cache"* && "$(downloads)" == 0 ]]'
new_pod; echo x >> "$(ls "$T"/cache/*/a_1.deb)"; touch "$FAKE/offline"; run
check "damaged cache is never installed; offline -> exit 1" '[[ $rc == 1 && "$out" == *"cache is damaged"* && "$out" == *FAILED* && ! -e "$FAKE/installed" ]]'
new_pod; run
check "network back: downloaded, cache repaired" '[[ $rc == 0 ]] && (cd "$T"/cache/*/ && sha256sum -c --quiet SHA256SUMS)'
new_pod; touch "$FAKE/broken"; run
check "install failure -> exit 1, logged" '[[ $rc == 1 ]] && grep -q "FAILED: install failed" "$T/logs/libreoffice.log"'
new_pod; VV_SKIP_LIBREOFFICE=1 run
check "VV_SKIP_LIBREOFFICE=1 -> skipped" '[[ $rc == 0 && "$out" == *skipped* && ! -e "$FAKE/calls" ]]'
check "no temp folders left" '! ls -d /tmp/vv-libreoffice.*/ 2>/dev/null | grep -q .'

echo "== start_runpod.sh"
cat > "$T/app.py" <<'EOF2'
import http.server, os
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers()
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", int(os.environ["VV_PORT"])), H).serve_forever()
EOF2
export VV_APP_CMD="$PY $T/app.py"
up() { for _ in $(seq 1 100); do curl -s -o /dev/null "http://127.0.0.1:$VV_PORT/" && return 0; sleep 0.1; done; return 1; }
for c in "touch $T/ran; exit 1" "touch $T/ran; exec sleep 20"; do
  rm -f "$T/ran"; t0=$(date +%s)
  VV_LO_INSTALL_CMD="$c" bash scripts/start_runpod.sh start > /dev/null; rc=$?
  check "app starts at once with the installer: ${c#*; }" '[[ $rc == 0 ]] && up && [[ -e "$T/ran" ]] && (( $(date +%s) - t0 < 15 ))'
  bash scripts/start_runpod.sh stop > /dev/null
done
check "test apps (VV_APP_CMD) never trigger a real install" '(VV_LO_INSTALL_CMD= bash scripts/start_runpod.sh start >/dev/null; sleep 1; ! pgrep -f "$SRC/scripts/install_libreoffice.sh" >/dev/null)'
echo "passed $pass, failed $fail"; (( fail == 0 ))
