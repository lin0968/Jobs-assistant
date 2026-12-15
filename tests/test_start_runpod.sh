#!/usr/bin/env bash
# Test scripts/start_runpod.sh with a dummy app (no GPU): start/status/single instance, restart after a crash,
# clean stop, forced kill when the app ignores SIGTERM, give-up after 5 quick crashes, log rotation.
# Uses temp run/log folders and port 17890. Run: bash tests/test_start_runpod.sh
set -uo pipefail
cd "$(dirname "$0")/.."
T="$(mktemp -d)"
export VV_RUN_DIR="$T/run" VV_LOG_DIR="$T/logs" VV_PORT=17890 VV_RESTART_BASE_S=1 VV_STOP_TIMEOUT_S=3
S=scripts/start_runpod.sh
trap 'bash $S stop >/dev/null 2>&1; rm -rf "$T"' EXIT
pass=0; fail=0
ok()   { echo "  ok   $1"; pass=$((pass+1)); }
bad()  { echo "  FAIL $1"; fail=$((fail+1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
apppid() { local p _; read -r p _ < "$VV_RUN_DIR/app.pid" 2>/dev/null; echo "${p:-}"; }
# Supervisors of THIS test only (identified by our temp VV_RUN_DIR): the live service may be running too.
nsup() { local n=0 p; for p in $(pgrep -f "start_runpod.sh _supervise"); do
  tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null | grep -qx "VV_RUN_DIR=$VV_RUN_DIR" && n=$((n+1)); done; echo $n; }
wait_ready() { for _ in $(seq 1 50); do curl -s -o /dev/null "http://127.0.0.1:$VV_PORT/login" && return 0; sleep 0.1; done; return 1; }

cat > "$T/dummy.py" <<'EOF'
import http.server, os, signal, sys, time
mode = sys.argv[1]
if mode == "crash":
    sys.exit(3)
if mode == "stubborn":
    signal.signal(signal.SIGTERM, lambda *a: None)  # ignores SIGTERM
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"login")
    def log_message(self, *a): pass
srv = http.server.HTTPServer(("127.0.0.1", int(os.environ["VV_PORT"])), H)
if mode == "normal":
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
print("dummy up", mode, flush=True)
srv.serve_forever()
EOF
PY="$PWD/.venv/bin/python"

echo "== start / status / single instance / stop"
export VV_APP_CMD="$PY $T/dummy.py normal"
out="$(bash $S start)";  check "start -> started" '[[ "$out" == started* ]]'
check "app answers on /login" 'wait_ready'
out="$(bash $S start)";  check "second start -> already running" '[[ "$out" == "already running"* ]]'
check "exactly one supervisor process" '[[ "$(nsup)" == 1 ]]'
out="$(bash $S status)"; check "status shows running + ready" '[[ "$out" == *"supervisor: running"* && "$out" == *"ready:      yes"* ]]'

echo "== restart after a crash"
p1="$(apppid)"; kill -KILL "$p1"
for _ in $(seq 1 50); do p2="$(apppid)"; [[ -n "$p2" && "$p2" != "$p1" ]] && break; sleep 0.1; done
check "app restarted with a new pid" '[[ -n "$p2" && "$p2" != "$p1" ]] && wait_ready'
check "crash and restart noted in the log" 'grep -q "exited unexpectedly (code 137); restarting in 1s" "$VV_LOG_DIR/app.log"'

echo "== clean stop"
p="$(apppid)"; out="$(bash $S stop)"
check "stop -> stopped, no processes left" '[[ "$out" == stopped ]] && ! kill -0 "$p" 2>/dev/null && [[ "$(nsup)" == 0 ]]'
check "port is free" '! curl -s -o /dev/null "http://127.0.0.1:$VV_PORT/login"'
out="$(bash $S stop)";   check "stop again -> not running" '[[ "$out" == "not running" ]]'
out="$(bash $S status)"; check "status -> not running" '[[ "$out" == *"supervisor: not running"* ]]'
check "status without bootstrap state: maintenance not running, backup never" '[[ "$out" == *"maintenance: not running"* && "$out" == *"last backup: never"* && "$out" != *"bootstrap:"* ]]'
echo '{"phase": "ready", "time": "t", "commit": "c", "pod": "", "message": "app answers"}' > "$VV_RUN_DIR/bootstrap.json"
echo 2026-12-12T19:00:00Z > "$VV_RUN_DIR/last_backup"; sleep 300 & mpid=$!; echo $mpid > "$VV_RUN_DIR/maintenance.pid"
out="$(bash $S status)"; kill $mpid 2>/dev/null; rm -f "$VV_RUN_DIR"/{bootstrap.json,last_backup,maintenance.pid}
check "status shows bootstrap phase, maintenance, last backup" '[[ "$out" == *"bootstrap:  ready app answers"* && "$out" == *"maintenance: running (pid $mpid)"* && "$out" == *"last backup: 2026-12-12T19:00:00Z"* ]]'

echo "== app ignores SIGTERM -> killed after the timeout"
export VV_APP_CMD="$PY $T/dummy.py stubborn"
bash $S start >/dev/null; wait_ready; p="$(apppid)"
t0=$(date +%s); out="$(bash $S stop)"; dt=$(( $(date +%s) - t0 ))
check "stubborn app killed, stop took ~${dt}s (timeout 3 s)" '[[ "$out" == stopped ]] && ! kill -0 "$p" 2>/dev/null && (( dt <= 10 ))'
check "forced kill noted in the log" 'grep -q "did not stop within 3s" "$VV_LOG_DIR/app.log"'

echo "== crash loop -> gives up after 5 crashes"
export VV_APP_CMD="$PY $T/dummy.py crash"
bash $S start >/dev/null
for _ in $(seq 1 300); do grep -q "giving up" "$VV_LOG_DIR/app.log" 2>/dev/null && break; sleep 0.1; done
check "gave up after 5 crashes (pauses 1+2+4+8 s)" 'grep -q "5 crashes within 10 minutes: giving up" "$VV_LOG_DIR/app.log"'
sleep 0.5
check "supervisor exited after giving up" '[[ "$(nsup)" == 0 ]]'

echo "== log rotation"
export VV_APP_CMD="$PY $T/dummy.py normal"
bash $S start >/dev/null; wait_ready; bash $S stop >/dev/null
check "previous logs rotated (app.log.1 ...)" '[[ -f "$VV_LOG_DIR/app.log.1" && -f "$VV_LOG_DIR/app.log.2" ]]'

echo "== stale pid files are never trusted"
mkdir -p "$VV_RUN_DIR"
sleep 300 & other=$!
echo "$other" > "$VV_RUN_DIR/supervisor.pid"; echo "$other" > "$VV_RUN_DIR/app.pid"
out="$(bash $S status)"; check "legacy pid of a foreign process: status not running" '[[ "$out" == *"supervisor: not running"* && "$out" == *"app:        not running"* ]]'
out="$(bash $S stop)";   check "stop does not kill the foreign process" '[[ "$out" == "not running" ]] && kill -0 "$other" 2>/dev/null'
echo "$other 12345" > "$VV_RUN_DIR/supervisor.pid"
out="$(bash $S start)"; wait_ready
check "pid with a wrong start time: start is not 'already running'" '[[ "$out" == started* ]] && [[ "$(nsup)" == 1 ]]'
check "pid files now carry a start time" '[[ "$(wc -w < "$VV_RUN_DIR/supervisor.pid")" == 2 && "$(wc -w < "$VV_RUN_DIR/app.pid")" == 2 ]]'
sp="$(cut -d" " -f1 "$VV_RUN_DIR/supervisor.pid")"; echo "$sp" > "$VV_RUN_DIR/supervisor.pid"
out="$(bash $S status)"; check "legacy pid file of our real supervisor: still recognised" '[[ "$out" == *"supervisor: running"* ]]'
rm -f "$VV_RUN_DIR/supervisor.pid"
out="$(bash $S start)"; check "pid file lost but lock held: already running, no second supervisor" '[[ "$out" == "already running"* && "$(nsup)" == 1 ]]'
for p in $(pgrep -f "start_runpod.sh _supervise"); do
  tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null | grep -qx "VV_RUN_DIR=$VV_RUN_DIR" && kill -TERM "$p"; done
for _ in $(seq 1 100); do [[ "$(nsup)" == 0 ]] && break; sleep 0.1; done
check "foreign process still alive at the end" 'kill -0 "$other" 2>/dev/null'
kill "$other" 2>/dev/null

echo "== office feature (VV_OFFICE=1) never blocks the app"
cat > "$T/office.py" <<'EOF'
import http.server, os, signal, sys
if os.environ["VV_PORT"] == sys.argv[1]: sys.exit("same port")
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
signal.signal(signal.SIGINT, lambda *a: (open(sys.argv[2], "w").write("saved"), os._exit(0)))
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
EOF
export VV_OFFICE=1 VV_OFFICE_PORT=17891
cpid() { cut -d" " -f1 "$VV_RUN_DIR/collabora.pid" 2>/dev/null; }
app_office() { grep -qx "VV_OFFICE=$1" "$T/app.env"; }
export VV_APP_CMD="bash $T/app.sh"; printf 'env > %s/app.env\nexec %s %s/dummy.py normal\n' "$T" "$PY" "$T" > "$T/app.sh"
VV_OFFICE_INSTALL_CMD=true VV_OFFICE_START_CMD="$PY $T/office.py 17891 $T/int" bash $S start >/dev/null; wait_ready
c="$(cpid)"; check "Collabora started first, app has VV_OFFICE=1" 'app_office 1 && kill -0 "$c"'
out="$(bash $S status)"; check "status shows the office feature" '[[ "$out" == *"office:     running (Collabora pid $c)"* ]]'
bash $S stop >/dev/null; check "stop ends Collabora with SIGINT" '[[ -f "$T/int" ]] && ! kill -0 "$c" 2>/dev/null && [[ ! -f "$VV_RUN_DIR/collabora.pid" ]]'
app_voice() { grep -qx "VV_OFFICE_VOICE=$1" "$T/app.env" && [[ "$(cat "$T/collabora.voice")" == "$1" ]]; }
voice_start() { VV_OFFICE_INSTALL_CMD=true VV_OFFICE_VOICE_CHECK_CMD="$1" \
  VV_OFFICE_START_CMD="sh -c 'echo \$VV_OFFICE_VOICE > $T/collabora.voice; exec $PY $T/office.py 17891 $T/int'" bash $S start >/dev/null; wait_ready; }
voice_start true; check "scripting interface there: voice editing on" 'app_office 1 && app_voice 1'; bash $S stop >/dev/null
voice_start "echo the script provider is not installed; exit 1"
check "scripting interface missing: noted, editor on, voice editing off" 'app_office 1 && app_voice 0 && grep -q "voice editing is OFF, the editor itself works: the script provider is not installed" "$VV_LOG_DIR/app.log"'
bash $S stop >/dev/null
VV_OFFICE_VOICE=0 voice_start "touch $T/checked"; check "VV_OFFICE_VOICE=0 stays off, without a check or note" 'app_office 1 && app_voice 0 && [[ ! -e "$T/checked" ]] && ! grep -q "voice editing is OFF" "$VV_LOG_DIR/app.log"'
bash $S stop >/dev/null
VV_OFFICE_INSTALL_CMD=false VV_OFFICE_START_CMD=false bash $S start >/dev/null; wait_ready
check "install fails: noted, app runs with VV_OFFICE=0" 'app_office 0 && grep -q "office: install failed" "$VV_LOG_DIR/app.log" && grep -q "starting the app without the office feature" "$VV_LOG_DIR/app.log"'
bash $S stop >/dev/null
VV_OFFICE_INSTALL_CMD=true VV_OFFICE_START_CMD=false bash $S start >/dev/null; wait_ready
check "start fails: noted, app runs with VV_OFFICE=0" 'app_office 0 && grep -q "office: Collabora did not start" "$VV_LOG_DIR/app.log"'
bash $S stop >/dev/null
"$PY" -m http.server 17891 --bind 127.0.0.1 >/dev/null 2>&1 & other=$!
for _ in $(seq 1 50); do curl -s -o /dev/null http://127.0.0.1:17891/ && break; sleep 0.1; done
VV_OFFICE_INSTALL_CMD=true VV_OFFICE_START_CMD=false bash $S start >/dev/null; wait_ready
check "port taken by another process: app runs, that process is left alone" 'app_office 0 && grep -q "used by another process" "$VV_LOG_DIR/app.log"'
bash $S stop >/dev/null; check "foreign process on the port survives the stop" 'kill -0 "$other"'; kill "$other"
VV_OFFICE_INSTALL_CMD="sleep 5" VV_OFFICE_START_CMD=false bash $S start >/dev/null; sleep 0.5; t0=$(date +%s); bash $S stop >/dev/null
check "stop during the install is quick" '(( $(date +%s) - t0 <= 3 )) && [[ "$(nsup)" == 0 ]]'

echo; echo "passed $pass, failed $fail"
[[ $fail -eq 0 ]]
