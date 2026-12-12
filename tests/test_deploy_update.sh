#!/usr/bin/env bash
# Test scripts/deploy_update.sh and scripts/pod_autostart.sh without GPU: a scratch "origin" (bare repo), a
# clone that plays the serving pod, and a dummy app (tiny HTTP server that answers with the deployed version).
# Cases: up to date; good update; failing tests -> rollback without restart; app that does not start ->
# rollback + restart of the previous version; package change -> not deployed; local changes -> refused;
# autostart starts the app, respects VV_AUTOSTART=0, and never fails. Port 17891. Run: bash tests/test_deploy_update.sh
set -uo pipefail
# Defence in depth: never inherit a deploy marker from an outer deploy_update.sh run (the deploy gate runs this
# very test), or the script under test could act on the live repo.
unset _VV_DEPLOY_COPY VV_DEPLOY_APP VV_DEPLOY_BRANCH
SRC="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"
SRC_HEAD="$(git -C "$SRC" rev-parse HEAD)"
export VV_RUN_DIR="$T/run" VV_LOG_DIR="$T/logs" VV_PORT=17891 VV_RESTART_BASE_S=1 VV_STOP_TIMEOUT_S=3 \
       VV_DEPLOY_READY_TIMEOUT_S=8 VV_DEPLOY_TEST_CMD='test ! -f fail_tests'
export VV_DEPLOY_KEY_FILE=/nonexistent/key; unset VV_DEPLOY_KEY_B64   # never touch the real ~/.ssh
export VV_BOOTSTRAP=0   # test the old autostart path (pod_bootstrap.sh has its own test)
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.invalid GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.invalid
W="$T/work"
trap 'bash "$W/scripts/start_runpod.sh" stop >/dev/null 2>&1; rm -rf "$T"' EXIT
pass=0; fail=0
ok()  { echo "  ok   $1"; pass=$((pass+1)); }
bad() { echo "  FAIL $1"; fail=$((fail+1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
served() { curl -s -m 2 "http://127.0.0.1:$VV_PORT/login"; }
q() { git -C "$1" "${@:2}" >/dev/null 2>&1; }

# --- origin with the real scripts and a dummy app
git init -q --bare -b master "$T/origin.git"
S="$T/seed"; git init -q -b master "$S"; mkdir -p "$S/scripts"
cp "$SRC"/scripts/{start_runpod.sh,runpod_env.sh,deploy_update.sh,pod_autostart.sh} "$S/scripts/"
echo "v1" > "$S/version"; echo "pinned==1" > "$S/requirements.lock.txt"
cat > "$S/app.py" <<'EOF'
import http.server, os, signal, sys
if os.path.exists("crash"):
    sys.exit(3)
body = open("version").read().strip().encode()
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/internal/smoke" and os.path.exists("smoke_fail"):
            self.send_response(503); self.end_headers(); self.wfile.write(b'{"ok": false}'); return
        self.send_response(200); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
http.server.HTTPServer(("127.0.0.1", int(os.environ["VV_PORT"])), H).serve_forever()
EOF
q "$S" add -A; q "$S" commit -m v1; q "$S" remote add origin "$T/origin.git"; q "$S" push origin master
git clone -q "$T/origin.git" "$W"
export VV_APP_CMD="$SRC/.venv/bin/python app.py"
push() { (cd "$S" && eval "$1" && git add -A && git commit -qm "$2" && git push -q origin master) >/dev/null 2>&1; }
D() { bash "$W/scripts/deploy_update.sh" "$@" > "$T/out" 2>&1; }

echo "== autostart"
bash "$W/scripts/pod_autostart.sh"; rc=$?
check "autostart exits 0" "[[ $rc == 0 ]]"
for _ in $(seq 1 50); do [[ "$(served)" == v1 ]] && break; sleep 0.1; done
check "autostart started the app (serves v1)" '[[ "$(served)" == v1 ]]'
check "autostart log written" 'grep -q "pod start" "$VV_LOG_DIR/autostart.log"'
bash "$W/scripts/pod_autostart.sh"
check "second autostart: still one app" 'grep -q "already running" "$VV_LOG_DIR/autostart.log"'
bash "$W/scripts/start_runpod.sh" stop >/dev/null
VV_AUTOSTART=0 bash "$W/scripts/pod_autostart.sh"; rc=$?
check "VV_AUTOSTART=0: exit 0, app not started" '[[ $rc == 0 ]] && sleep 1 && [[ -z "$(served)" ]]'
# Bootstrap handoff: with pod_bootstrap.sh present (a fake here) and VV_BOOTSTRAP unset, autostart hands over.
printf '#!/usr/bin/env bash\necho bootstrapped > "%s/boot_ran"\n' "$T" > "$W/scripts/pod_bootstrap.sh"
env -u VV_BOOTSTRAP bash "$W/scripts/pod_autostart.sh"; rc=$?
for _ in $(seq 1 30); do [[ -f "$T/boot_ran" ]] && break; sleep 0.1; done
check "pod_bootstrap.sh present: handed over, exit 0" '[[ $rc == 0 && -f "$T/boot_ran" ]] && grep -q "handed over to pod_bootstrap.sh" "$VV_LOG_DIR/autostart.log"'
rm -f "$W/scripts/pod_bootstrap.sh"
VV_APP_CMD= VV_AUTOSTART_WAIT_S=0 bash "$W/scripts/pod_autostart.sh"; rc=$?
check "no .venv: exit 0 with a hint" '[[ $rc == 0 ]] && grep -q "setup not finished" "$VV_LOG_DIR/autostart.log"'
VV_APP_CMD= VV_AUTOSTART_WAIT_S=2 VV_AUTOSTART_POLL_S=1 bash "$W/scripts/pod_autostart.sh"; rc=$?
check "no .venv: background wait started, script returns at once" '[[ $rc == 0 ]] && grep -q "waiting in the background" "$VV_LOG_DIR/autostart.log"'
for _ in $(seq 1 60); do grep -q "gave up after 2 s" "$VV_LOG_DIR/autostart.log" && break; sleep 0.1; done
check "background wait: gives up with a logged reason" 'grep -q "exit: gave up after 2 s" "$VV_LOG_DIR/autostart.log"'
check "every run logs its exit reason" '[[ $(grep -c "\[autostart\] pod start" "$VV_LOG_DIR/autostart.log") -le $(grep -c "\[autostart\] exit:" "$VV_LOG_DIR/autostart.log") ]]'
mkdir -p "$T/home"; printf 'KEYDATA' > "$T/keysrc"
HOME="$T/home" VV_AUTOSTART=0 VV_DEPLOY_KEY_FILE="$T/keysrc" bash "$W/scripts/pod_autostart.sh"
check "deploy key copied to ~/.ssh with mode 600" '[[ "$(cat "$T/home/.ssh/vv_deploy_key")" == KEYDATA && "$(stat -c %a "$T/home/.ssh/vv_deploy_key")" == 600 ]]'
HOME="$T/home" VV_AUTOSTART=0 VV_DEPLOY_KEY_B64="$(printf 'B64KEY' | base64)" bash "$W/scripts/pod_autostart.sh"
check "deploy key from VV_DEPLOY_KEY_B64, never logged" '[[ "$(cat "$T/home/.ssh/vv_deploy_key")" == B64KEY ]] && ! grep -q B64KEY "$VV_LOG_DIR/autostart.log"'
bash "$W/scripts/pod_autostart.sh"; for _ in $(seq 1 50); do [[ -n "$(served)" ]] && break; sleep 0.1; done

echo "== deploy_update"
D; check "up to date: exit 0" '[[ $? == 0 ]] && grep -q "already up to date" "$T/out"'

push 'echo v2 > version' v2
D --check; check "--check: lists the commit, changes nothing" 'grep -q " v2" "$T/out" && [[ "$(cat "$W/version")" == v1 ]]'
D; rc=$?
check "good update: exit 0, v2 served" '[[ $rc == 0 ]] && [[ "$(served)" == v2 ]]'
check "deploy.log: OK line" 'grep -q " OK " "$VV_LOG_DIR/deploy.log"'

pid_before="$(cat "$VV_RUN_DIR/app.pid")"; head_before="$(git -C "$W" rev-parse HEAD)"
push 'echo v3 > version; touch fail_tests' "v3 breaks tests"
D; rc=$?
check "failing tests: exit 1, back on the previous commit" '[[ $rc == 1 ]] && [[ "$(git -C "$W" rev-parse HEAD)" == "$head_before" ]]'
check "failing tests: app not restarted, still v2" '[[ "$(cat "$VV_RUN_DIR/app.pid")" == "$pid_before" && "$(served)" == v2 ]]'

push 'rm -f fail_tests; echo v4 > version; touch crash' "v4 does not start"
D; rc=$?
check "start fails: exit 1, rolled back" '[[ $rc == 1 ]] && [[ ! -f "$W/crash" ]] && grep -q "rolled back" "$T/out"'
check "start fails: previous version (v2) served again" '[[ "$(served)" == v2 ]]'
check "deploy.log: ROLLBACK lines" '[[ $(grep -c ROLLBACK "$VV_LOG_DIR/deploy.log") == 2 ]]'

push 'rm -f crash; echo v5 > version; echo pinned==2 > requirements.lock.txt' "v5 changes packages"
head_before="$(git -C "$W" rev-parse HEAD)"
D; rc=$?
check "package change: exit 3, not deployed, maintenance steps shown" \
  '[[ $rc == 3 ]] && [[ "$(git -C "$W" rev-parse HEAD)" == "$head_before" ]] && grep -q "Maintenance update" "$T/out"'

echo "local edit" >> "$W/version"
D; rc=$?
check "local changes: refused" '[[ $rc == 1 ]] && grep -q "local changes" "$T/out"'
git -C "$W" checkout -q -- version

push 'echo pinned==1 > requirements.lock.txt; echo v6 > version; touch smoke_fail' "v6 smoke fails"
D; rc=$?
check "smoke check fails: exit 1, rolled back to v2" '[[ $rc == 1 ]] && [[ "$(served)" == v2 ]] && grep -q "smoke check FAILED" "$T/out"'

echo "== environment leak (nested run)"
# An outer deploy whose test command runs deploy_update.sh in ANOTHER clone (as the deploy gate runs this test):
# the inner run must act on its own clone only, and markers in the environment must be ignored.
L="$T/live"; git clone -q "$T/origin.git" "$L"; git -C "$L" reset -q --hard "$(git -C "$W" rev-parse HEAD)"
live_head="$(git -C "$L" rev-parse HEAD)"; w_head="$(git -C "$W" rev-parse HEAD)"
_VV_DEPLOY_COPY="$T/nonexistent" VV_DEPLOY_APP="$L" bash "$W/scripts/deploy_update.sh" --check > "$T/out" 2>&1
check "leaked env markers ignored: live clone untouched" '[[ "$(git -C "$L" rev-parse HEAD)" == "$live_head" ]]'
N="$T/nested"; git clone -q "$T/origin.git" "$N"; git -C "$N" reset -q --hard "$live_head"
# inner: a real deploy of N whose tests fail (N rolls back, nothing restarted); outer: a real deploy of L whose
# test command is the inner run followed by a failure (L rolls back). With the old exported markers the inner
# run acted on L instead of N.
inner="cd '$N' && VV_DEPLOY_TEST_CMD=false VV_LOG_DIR='$T/logs2' bash scripts/deploy_update.sh"
(cd "$L" && VV_DEPLOY_TEST_CMD="$inner; false" VV_DEPLOY_APP="$N" VV_LOG_DIR="$T/logs3" bash scripts/deploy_update.sh) > "$T/out" 2>&1
check "nested run: inner deploy acted on its own clone" 'grep -q "ROLLBACK.*fast tests failed" "$T/logs2/deploy.log"'
check "nested run: live clone back where it was" '[[ "$(git -C "$L" rev-parse HEAD)" == "$live_head" ]]'
check "nested run: inner clone back where it was" '[[ "$(git -C "$N" rev-parse HEAD)" == "$live_head" ]]'
check "nested run: work clone did not move" '[[ "$(git -C "$W" rev-parse HEAD)" == "$w_head" ]]'
check "--app with a non-repo dir: refused" '! bash "$W/scripts/deploy_update.sh" --check --app "$T/run" >/dev/null 2>&1'
check "source repo HEAD did not move" '[[ "$(git -C "$SRC" rev-parse HEAD)" == "$SRC_HEAD" ]]'

echo; echo "passed $pass, failed $fail"
(( fail == 0 ))
