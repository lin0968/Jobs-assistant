#!/usr/bin/env bash
# Test scripts/bootstrap_stub.sh and scripts/pod_bootstrap.sh with fakes (no GPU, no network, temp dirs only):
# empty /workspace (clone + setup + models), idempotent second run, stale venv, missing models, missing users file
# restored from the newest local backup, no backup -> loud warning, late mount, mount timeout, lock, setup failure,
# app not ready, VV_AUTOSTART=0, deploy key + pinned host keys, the stub end to end.
# Uses port 7875 (S3 range). Run: bash tests/test_pod_bootstrap.sh
set -uo pipefail
cd "$(dirname "$0")/.."
SRC="$PWD"; PY="$SRC/.venv/bin/python"
T="$(mktemp -d)"
PORT=7875
cleanup() { [[ -f "$T/srv.pid" ]] && kill "$(cat "$T/srv.pid")" 2>/dev/null; rm -rf "$T"; }
trap cleanup EXIT
pass=0; fail=0
ok()   { echo "  ok   $1"; pass=$((pass+1)); }
bad()  { echo "  FAIL $1"; fail=$((fail+1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
phase() { sed -n 's/.*"phase": "\([a-z_]*\)".*/\1/p' "$APPD/run/bootstrap.json" 2>/dev/null; }
calls() { grep -c "^$1$" "$T/calls" 2>/dev/null; }

# Origin repo with a production branch holding the scripts under test.
mkdir -p "$T/src/scripts" "$T/src/deploy"
cp scripts/pod_bootstrap.sh scripts/bootstrap_stub.sh scripts/backup_data.sh "$T/src/scripts/"
cp deploy/github_known_hosts "$T/src/deploy/"; echo "fastapi==1.0" > "$T/src/requirements.lock.txt"
git -C "$T/src" init -q -b production && git -C "$T/src" add -A \
  && git -C "$T/src" -c user.name=t -c user.email=t@t commit -qm init && git clone -q --bare "$T/src" "$T/origin.git"

cat > "$T/server.py" <<'EOF2'
import http.server, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"login")
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
EOF2
cat > "$T/fake_setup.sh" <<EOF2
echo setup >> "$T/calls"
mkdir -p .venv/bin && printf '#!/bin/sh\n' > .venv/bin/python && chmod +x .venv/bin/python
echo "cu129 \$(sha256sum requirements.lock.txt | cut -c1-16)" > .venv/.vv-installed
EOF2
cat > "$T/fake_start.sh" <<EOF2
echo start >> "$T/calls"
if [[ -f "$T/srv.pid" ]] && kill -0 "\$(cat "$T/srv.pid")" 2>/dev/null; then echo "already running"; exit 0; fi
setsid "$PY" "$T/server.py" $PORT >/dev/null 2>&1 < /dev/null & echo \$! > "$T/srv.pid"; echo started
EOF2

base_env() {
  export VV_WORKSPACE="$1" VV_APP_DIR="$1/vision-voice" VV_BACKUP_DIR="$1/backups" VV_SSH_DIR="$T/ssh" \
    VV_BOOT_LOG="$T/boot.log" VV_BOOT_LOCK="$T/boot.lock" VV_REPO_URL="$T/origin.git" VV_REQUIRE_MOUNT=0 \
    VV_MOUNT_POLL_S=1 VV_MOUNT_WAIT_S=20 VV_READY_WAIT_S=20 VV_READY_URL="http://127.0.0.1:$PORT/login" \
    VV_SETUP_CMD="bash $T/fake_setup.sh" VV_MODELS_CHECK_CMD="echo check >> $T/calls; test -f models/ok" \
    VV_MODELS_FETCH_CMD="echo fetch >> $T/calls; mkdir -p models && touch models/ok" \
    VV_START_CMD="bash $T/fake_start.sh" VV_MAINT_CMD="echo maint >> $T/calls" \
    VV_USERS_FILE="$1/vision-voice/data/users.json" VV_DEPLOY_BRANCH=production
  unset VV_AUTOSTART VV_DEPLOY_KEY_B64 VV_RUN_DIR VV_LOG_DIR
  APPD="$1/vision-voice"
}
BOOT="$SRC/scripts/pod_bootstrap.sh"

echo "== empty /workspace: clone, setup, models, start, ready"
base_env "$T/ws"; mkdir -p "$T/ws"
export VV_DEPLOY_KEY_B64="$(printf 'FAKE-PRIVATE-KEY\n' | base64 -w0)"
bash "$BOOT"; rc=$?
check "exit 0" '[[ $rc == 0 ]]'
check "repo cloned on branch production" '[[ "$(git -C "$APPD" rev-parse --abbrev-ref HEAD)" == production ]]'
check "setup ran once, models fetched once" '[[ "$(calls setup)" == 1 && "$(calls fetch)" == 1 ]]'
check "phase ready with commit" '[[ "$(phase)" == ready ]] && grep -q "\"commit\": \"[0-9a-f]\{7,\}\"" "$APPD/run/bootstrap.json"'
check "maintenance loop launched" 'for _ in 1 2 3 4 5 6 7 8 9 10; do [[ "$(calls maint)" == 1 ]] && break; sleep 0.2; done; [[ "$(calls maint)" == 1 ]]'
check "no users: loud warning" 'grep -q "WARNING: data/users.json missing and no local backup" "$T/boot.log"'
check "deploy key written 0600" '[[ "$(cat "$T/ssh/github_ro")" == FAKE-PRIVATE-KEY && "$(stat -c %a "$T/ssh/github_ro")" == 600 ]]'
check "pinned known_hosts (3 keys, no comments)" '[[ "$(wc -l < "$T/ssh/known_hosts_github")" == 3 ]] && ! grep -q "^#" "$T/ssh/known_hosts_github"'
check "git core.sshCommand pins the host keys" 'git -C "$APPD" config core.sshCommand | grep -q "StrictHostKeyChecking=yes"'
check "logs/autostart.log written too" 'grep -q "phase ready" "$APPD/logs/autostart.log"'
check "bootstrap.json is valid JSON" '"$PY" -c "import json,sys; json.load(open(sys.argv[1]))" "$APPD/run/bootstrap.json"'

echo "== second run is idempotent"
bash "$BOOT"; rc=$?
check "no new setup or download" '[[ $rc == 0 && "$(calls setup)" == 1 && "$(calls fetch)" == 1 && "$(phase)" == ready ]]'

echo "== stale venv and missing models"
echo "cu129 0000000000000000" > "$APPD/.venv/.vv-installed"; rm -rf "$APPD/models"
bash "$BOOT"
check "stale marker -> setup again" '[[ "$(calls setup)" == 2 ]]'
check "missing models -> fetch again" '[[ "$(calls fetch)" == 2 && "$(phase)" == ready ]]'

echo "== users.json restored from the newest local backup"
mkdir -p "$APPD/data"; echo '{"old": 1}' > "$APPD/data/users.json"
VV_BACKUP_STAMP=20261201 bash "$SRC/scripts/backup_data.sh" --app "$APPD" --dest "$VV_BACKUP_DIR" >/dev/null
echo '{"new": 2}' > "$APPD/data/users.json"
VV_BACKUP_STAMP=20261202 bash "$SRC/scripts/backup_data.sh" --app "$APPD" --dest "$VV_BACKUP_DIR" >/dev/null
: > "$APPD/data/users.json"
bash "$BOOT"
check "empty users.json restored from the newest" 'grep -q new "$APPD/data/users.json" && [[ "$(stat -c %a "$APPD/data/users.json")" == 600 ]]'
check "RESTORED logged" 'grep -q "RESTORED users.json from vv-data-20261202.tgz" "$T/boot.log"'
echo '{"live": 3}' > "$APPD/data/users.json"; bash "$BOOT"
check "existing users.json left alone" 'grep -q live "$APPD/data/users.json"'

echo "== lock: a second bootstrap does nothing"
( flock 9; sleep 3 ) 9>"$T/boot.lock" & lk=$!; sleep 0.3
n0="$(calls start)"; bash "$BOOT"; rc=$?
check "exit 0, logged, nothing started" '[[ $rc == 0 && "$(calls start)" == "$n0" ]] && grep -q "another bootstrap is running" "$T/boot.log"'
wait $lk

echo "== VV_AUTOSTART=0"
VV_AUTOSTART=0 bash "$BOOT"; rc=$?
check "repaired, not started" '[[ $rc == 0 && "$(phase)" == stopped ]]'

echo "== setup failure"
echo "cu129 stale" > "$APPD/.venv/.vv-installed"
VV_SETUP_CMD="echo broken >&2; false" bash "$BOOT"; rc=$?
check "exit 1, phase error, reason logged" '[[ $rc == 1 && "$(phase)" == error ]] && grep -q "setup failed" "$T/boot.log"'
bash "$BOOT" >/dev/null
check "default setup command is setup_serving_pod.sh --skip-selftest" \
  'grep -q "VV_SETUP_CMD:-bash scripts/setup_serving_pod.sh --skip-selftest" "$SRC/scripts/pod_bootstrap.sh"'

echo "== app never ready"
kill "$(cat "$T/srv.pid")"; rm -f "$T/srv.pid"; sleep 0.3
VV_START_CMD="echo started" VV_READY_WAIT_S=2 bash "$BOOT"; rc=$?
check "exit 1, phase error (not ready)" '[[ $rc == 1 && "$(phase)" == error ]] && grep -q "app not ready after" "$T/boot.log"'

echo "== late mount and mount timeout"
base_env "$T/ws2"
( sleep 2; mkdir -p "$T/ws2" ) &
bash "$BOOT"; rc=$?
check "late mount: waits, then completes" '[[ $rc == 0 && "$(phase)" == ready ]] && grep -q "is available after" "$T/boot.log"'
base_env "$T/never"; VV_MOUNT_WAIT_S=2 bash "$BOOT"; rc=$?
check "mount timeout: exit 1 with reason" '[[ $rc == 1 ]] && grep -q "not mounted and writable after" "$T/boot.log"'

echo "== bad deploy key"
base_env "$T/ws2"; VV_DEPLOY_KEY_B64='%%%not-base64%%%' bash "$BOOT"; rc=$?
check "warning logged, still ready" '[[ $rc == 0 && "$(phase)" == ready ]] && grep -q "not valid base64" "$T/boot.log"'

echo "== stub end to end on an empty /workspace"
base_env "$T/ws3"; mkdir -p "$T/ws3"; export VV_STUB_WAIT=1
bash "$SRC/scripts/bootstrap_stub.sh"; rc=$?
for _ in $(seq 1 100); do [[ "$(phase)" == ready ]] && break; sleep 0.1; done
check "stub exits 0, clones, bootstrap reaches ready" '[[ $rc == 0 && -d "$APPD/.git" && "$(phase)" == ready ]]'
check "stub logged the hand-over" 'grep -q "\[stub\] handing over to pod_bootstrap.sh" "$T/boot.log"'
base_env "$T/never2"; VV_MOUNT_WAIT_S=1 VV_STUB_WAIT=1 bash "$SRC/scripts/bootstrap_stub.sh"; rc=$?
check "stub never fails (mount timeout -> exit 0, logged)" '[[ $rc == 0 ]] && grep -q "\[stub\] gave up" "$T/boot.log"'

echo "passed $pass, failed $fail"
[[ $fail == 0 ]]
