#!/usr/bin/env bash
# Run vision-voice in a RunPod pod (no systemd there): a small supervisor keeps one app instance running.
#
#   bash scripts/start_runpod.sh start     start in the background (returns at once; ~1.5 min until ready,
#                                          +~2.5 min after a pod start for the venv copy, see below)
#   bash scripts/start_runpod.sh stop      clean stop (SIGTERM, up to 30 s, then kill); frees the GPU
#   bash scripts/start_runpod.sh restart
#   bash scripts/start_runpod.sh status    supervisor/app state, readiness, GPU memory, public URL
#   bash scripts/start_runpod.sh logs      follow the log (Ctrl+C to leave)
#
# The app listens on 0.0.0.0:7870 with VV_TRUST_PROXY=1 (RunPod's HTTPS proxy). Logs: logs/app.log (rotated at
# each start, 5 kept). Restart on crash with growing pauses (10 s ... 5 min); gives up after 5 crashes within
# 10 minutes. Single instance: a lock file; a second "start" only reports that it is already running.
#
# Python: the app runs from a copy of .venv on the container disk (scripts/local_venv.py; made once per pod
# start, ~2 min, then reused), falling back to .venv on the network volume. VV_LOCAL_VENV=0 disables the copy.
#
# VV_OFFICE=1 (environment or runpod.env): before the app, install Collabora from the /workspace cache if needed and
# start it on 127.0.0.1:$VV_OFFICE_PORT (9980), log logs/collabora.log. If that fails, the reason is noted in the app
# log and the app starts without the office feature. A stop ends Collabora first, so open documents can be saved.
# Voice editing also needs Collabora's scripting interface (install_collabora.sh check): if that is missing, a note in the
# app log says why, and the editor runs without voice editing (as with VV_OFFICE_VOICE=0).
#
# Testing only: VV_OFFICE_INSTALL_CMD, VV_OFFICE_START_CMD, VV_OFFICE_VOICE_CHECK_CMD, VV_APP_CMD (command instead of the app), VV_PORT, VV_RESTART_BASE_S, VV_STOP_TIMEOUT_S,
# VV_RUN_DIR, VV_LOG_DIR.
set -uo pipefail

APP="$(cd "$(dirname "$0")/.." && pwd)"
cd "$APP"
# shellcheck source=scripts/runpod_env.sh
source scripts/runpod_env.sh
RUN="${VV_RUN_DIR:-$APP/run}"; LOGDIR="${VV_LOG_DIR:-$APP/logs}"; LOG="$LOGDIR/app.log"
PORT="${VV_PORT:-7870}"
BASE="${VV_RESTART_BASE_S:-10}"
STOP_TIMEOUT="${VV_STOP_TIMEOUT_S:-30}"
mkdir -p "$RUN" "$LOGDIR"

note() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) [supervisor] $*" >> "$LOG"; }
alive() { [[ -n "${1:-}" ]] && kill -0 "$1" 2>/dev/null; }
# Start time of a process (clock ticks since boot, /proc/PID/stat field 22): with the pid it identifies the
# process; a reused pid has another start time.
starttime() {
  local s; s="$(cat "/proc/$1/stat" 2>/dev/null)" || return 1
  s="${s##*) }"; set -- $s; echo "${20}"
}
cmdline() { tr '\0' ' ' < "/proc/$1/cmdline" 2>/dev/null; }
write_pid() { echo "$1 $(starttime "$1")" > "$2"; }
# The pid from a pid file, printed ONLY if that process is verifiably ours: same start time as recorded (files
# written by this version), or for a legacy file with only a pid: the supervisor's command line / the app's
# parent being our verified supervisor. A stale file whose pid now belongs to another process prints nothing,
# so nothing is ever killed or reported as running on an unverified pid.
pidof_file() {
  local f="$1" kind="$2" pid st sp
  [[ -f "$f" ]] || return 0
  read -r pid st < "$f" 2>/dev/null || true
  [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null || return 0
  if [[ -n "${st:-}" ]]; then
    [[ "$(starttime "$pid")" == "$st" ]] && echo "$pid"
    return 0
  fi
  case "$kind" in
    supervisor) [[ "$(cmdline "$pid")" == *start_runpod.sh*_supervise* ]] && echo "$pid" ;;
    app) sp="$(pidof_file "$RUN/supervisor.pid" supervisor)"
         [[ -n "$sp" && "$(awk '{print $4}' "/proc/$pid/stat" 2>/dev/null)" == "$sp" ]] && echo "$pid" ;;
  esac
  return 0
}
sup_pid() { pidof_file "$RUN/supervisor.pid" supervisor; }
app_pid_v() { pidof_file "$RUN/app.pid" app; }

app_cmd() {
  if [[ -n "${VV_APP_CMD:-}" ]]; then
    eval "exec $VV_APP_CMD"
  fi
  export VV_BIND="${VV_BIND:-0.0.0.0}" VV_PORT="$PORT" VV_TRUST_PROXY=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
  exec "$(app_python)" -m vv.server
}

# Python for the app: a copy of .venv on the container disk (fast start; made once per pod start by
# scripts/local_venv.py), or .venv on the network volume if the copy cannot be made. VV_LOCAL_VENV=0: always
# the volume.
app_python() {
  local py="$APP/.venv/bin/python" local_py
  if [[ "${VV_LOCAL_VENV:-1}" == 1 ]]; then
    if local_py="$("$py" -I "$APP/scripts/local_venv.py" ensure)" && [[ -x "$local_py" ]]; then
      echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) [supervisor] app python: $local_py (container disk)" >&2
      echo "$local_py"; return
    fi
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) [supervisor] local copy failed: running from the network volume (slow start)" >&2
  fi
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) [supervisor] app python: $py (network volume)" >&2
  echo "$py"
}

rotate_logs() {
  [[ -s "$LOG" ]] || return 0
  for i in 4 3 2 1; do [[ -f "$LOG.$i" ]] && mv -f "$LOG.$i" "$LOG.$((i + 1))"; done
  mv -f "$LOG" "$LOG.1"
}

# ---- office (Collabora), see docs/OFFICE.md. Never fatal: every failure ends in "starting without the office feature".
OFFICE_PORT="${VV_OFFICE_PORT:-9980}"
office_pid() { pidof_file "$RUN/collabora.pid" collabora; }
office_answers() { curl -sf -o /dev/null -m 2 "http://127.0.0.1:$OFFICE_PORT/office/hosting/discovery"; }
office_voice=""    # VV_OFFICE_VOICE for Collabora and the app; 0 = editor without voice editing
office_voice_check() {
  office_voice="${VV_OFFICE_VOICE:-1}"
  [[ "$office_voice" != 0 ]] || return 0
  local why
  why="$(timeout 30 bash -c "${VV_OFFICE_VOICE_CHECK_CMD:-bash scripts/install_collabora.sh check}" 2>&1 < /dev/null 9>&-)" && return 0
  office_voice=0
  note "office: voice editing is OFF, the editor itself works: $(tail -n 1 <<< "$why" | cut -c1-200)"
}
office_start() {   # 0 = Collabora is running and answers
  local pid log="$LOGDIR/collabora.log" job
  [[ "$OFFICE_PORT" =~ ^[0-9]+$ ]] || { note "office: bad VV_OFFICE_PORT"; return 1; }
  if [[ -n "$(office_pid)" ]]; then
    if office_answers; then [[ -n "$office_voice" ]] || office_voice_check; return 0; fi
    office_stop
  fi
  if (exec 3<>"/dev/tcp/127.0.0.1/$OFFICE_PORT") 2>/dev/null; then
    note "office: port $OFFICE_PORT is used by another process"; return 1; fi
  note "office: installing Collabora if needed"
  # own session and waited for in the background: a stop signal does not interrupt dpkg and is still handled at once
  setsid timeout 300 bash -c "${VV_OFFICE_INSTALL_CMD:-bash scripts/install_collabora.sh}" > "$log" 2>&1 < /dev/null 9>&- & job=$!
  wait "$job" || { (( stopping )) || note "office: install failed; see $log"; return 1; }
  office_voice_check
  VV_OFFICE_VOICE="$office_voice" VV_PORT="$PORT" setsid bash -c "exec ${VV_OFFICE_START_CMD:-bash scripts/start_collabora.sh $PORT $OFFICE_PORT}" >> "$log" 2>&1 < /dev/null 9>&- & pid=$!
  write_pid "$pid" "$RUN/collabora.pid"
  for _ in $(seq 1 60); do
    (( stopping )) && return 1
    alive "$pid" || break
    office_answers && { note "office: Collabora is running (pid $pid, port $OFFICE_PORT)"; return 0; }
    sleep 0.5 9>&-
  done
  note "office: Collabora did not start; see $log"
  office_stop
  return 1
}
office_stop() {    # SIGINT: Collabora saves the open documents through the app, then exits
  local pid; pid="$(office_pid)"
  if [[ -n "$pid" ]]; then
    kill -INT "$pid" 2>/dev/null
    for _ in $(seq 1 16); do alive "$pid" || break; sleep 0.5 9>&-; done
    kill -KILL -- "-$pid" 2>/dev/null
  fi
  rm -f "$RUN/collabora.pid"
}

supervise() {
  exec 9>"$RUN/supervisor.lock"
  flock -n 9 || exit 0                     # another supervisor holds the lock
  write_pid $$ "$RUN/supervisor.pid"
  rotate_logs
  note "supervisor started (pid $$, port $PORT)"
  stopping=0; app_pid=""
  trap 'stopping=1; office_stop; alive "$app_pid" && kill -TERM "$app_pid"' TERM INT HUP
  crashes=()
  while :; do
    office=0
    if [[ "${VV_OFFICE:-0}" == 1 ]]; then
      if office_start; then office=1; elif (( ! stopping )); then note "office: starting the app without the office feature"; fi
    fi
    if (( stopping )); then note "stopped before the app was started"; break; fi
    note "starting app"
    # 9>&-: children must not inherit the lock, or a leftover would block the next supervisor
    VV_OFFICE="$office" VV_OFFICE_VOICE="${office_voice:-${VV_OFFICE_VOICE:-1}}" VV_OFFICE_PORT="$OFFICE_PORT" VV_PORT="$PORT" setsid bash "$APP/scripts/start_runpod.sh" _app >> "$LOG" 2>&1 9>&- &
    app_pid=$!
    write_pid "$app_pid" "$RUN/app.pid"
    while :; do
      wait "$app_pid"; rc=$?
      alive "$app_pid" || break            # really exited (else: wait was interrupted by a signal)
      if (( stopping )); then
        for _ in $(seq 1 $((STOP_TIMEOUT * 2))); do alive "$app_pid" || break; sleep 0.5; done
        if alive "$app_pid"; then
          note "app did not stop within ${STOP_TIMEOUT}s; killing its process group"
          kill -KILL -- "-$app_pid" 2>/dev/null
        fi
        wait "$app_pid" 2>/dev/null; rc=$?
        break
      fi
    done
    kill -KILL -- "-$app_pid" 2>/dev/null   # leftovers of the group (e.g. a vLLM engine process)
    rm -f "$RUN/app.pid"
    if (( stopping )); then note "app stopped (exit $rc)"; break; fi
    now=$(date +%s); kept=()
    for t in "${crashes[@]}" "$now"; do (( now - t <= 600 )) && kept+=("$t"); done
    crashes=("${kept[@]}")
    if (( ${#crashes[@]} >= 5 )); then
      note "app exited (code $rc); 5 crashes within 10 minutes: giving up. Check this log, then: start_runpod.sh start"
      break
    fi
    pause=$(( BASE * (1 << (${#crashes[@]} - 1)) )); (( pause > 300 )) && pause=300
    note "app exited unexpectedly (code $rc); restarting in ${pause}s"
    sleep "$pause" 9>&- & wait $!
    if (( stopping )); then note "stopped during the restart pause"; break; fi
  done
  office_stop
  rm -f "$RUN/supervisor.pid"
  note "supervisor exited"
}

# Running = a verified supervisor pid, or (pid file lost) the supervisor lock is held.
lock_held() { [[ -f "$RUN/supervisor.lock" ]] && ! flock -n "$RUN/supervisor.lock" true 2>/dev/null; }
is_running() { [[ -n "$(sup_pid)" ]] || lock_held; }

# LibreOffice for Office uploads: the container disk is reset on every pod start, so each start checks for it and
# reinstalls it from the cache on the volume. Detached and time-limited: the app never waits for it and starts even
# if it fails (log: logs/libreoffice.log). VV_LO_INSTALL_CMD: testing only.
install_libreoffice() {
  [[ -n "${VV_APP_CMD:-}" && -z "${VV_LO_INSTALL_CMD:-}" ]] && return 0
  local cmd="${VV_LO_INSTALL_CMD:-bash $APP/scripts/install_libreoffice.sh}"
  setsid timeout -k 60 1800 bash -c "$cmd" < /dev/null > /dev/null 2>&1 8>&- 9>&- &
  return 0
}

cmd_start() {
  if is_running; then echo "already running (supervisor pid $(sup_pid || true))"; return 0; fi
  [[ -n "${VV_APP_CMD:-}" || -x "$APP/.venv/bin/python" ]] || { echo "error: .venv missing: run scripts/setup_runpod.sh" >&2; exit 1; }
  [[ -n "${VV_APP_CMD:-}" || -s "$APP/data/users.json" ]] || echo "warning: no users yet: bash scripts/add_web_user.sh"
  install_libreoffice
  setsid bash "$0" _supervise < /dev/null > /dev/null 2>&1 &
  for _ in $(seq 1 50); do is_running && break; sleep 0.1; done
  if is_running; then
    echo "started (supervisor pid $(sup_pid)); log: $LOG"
    echo "ready in ~1.5 min (+~2.5 min after a pod start: venv copy); check with: bash scripts/start_runpod.sh status"
  else
    echo "error: the supervisor did not start; see $LOG" >&2; exit 1
  fi
}

cmd_stop() {
  local sp ap
  sp="$(sup_pid)"; ap="$(app_pid_v)"
  if ! alive "$sp" && ! alive "$ap"; then
    lock_held && { echo "error: the supervisor lock is held but no verified supervisor pid; not killing anything (check: ps -ef | grep start_runpod)" >&2; return 1; }
    echo "not running"; rm -f "$RUN/supervisor.pid" "$RUN/app.pid"; return 0; fi
  alive "$sp" && kill -TERM "$sp"
  alive "$sp" || { alive "$ap" && kill -TERM "$ap"; }   # app without supervisor (should not happen)
  for _ in $(seq 1 $(( (STOP_TIMEOUT + 10) * 2 ))); do
    alive "$sp" || alive "$ap" || break; sleep 0.5
  done
  if alive "$ap"; then kill -KILL -- "-$ap" 2>/dev/null; kill -KILL "$ap" 2>/dev/null; fi
  if alive "$sp"; then kill -KILL "$sp" 2>/dev/null; fi
  office_stop
  rm -f "$RUN/supervisor.pid" "$RUN/app.pid"
  echo "stopped"
}

cmd_status() {
  local sp ap code
  sp="$(sup_pid)"; ap="$(app_pid_v)"
  if alive "$sp"; then echo "supervisor: running (pid $sp)"; else echo "supervisor: not running"; fi
  if alive "$ap"; then echo "app:        running (pid $ap, since $(ps -o lstart= -p "$ap" 2>/dev/null | xargs))"
  else echo "app:        not running"; fi
  [[ -x "$APP/.venv/bin/python" ]] && echo "local venv: $("$APP/.venv/bin/python" -I "$APP/scripts/local_venv.py" status 2>/dev/null)"
  code="$(curl -s -o /dev/null -m 3 -w '%{http_code}' "http://127.0.0.1:$PORT/login" || true)"
  case "$code" in
    200) echo "ready:      yes (http://127.0.0.1:$PORT/login answers)" ;;
    000) echo "ready:      no (port $PORT not answering yet; copying the venv and/or loading the models)" ;;
    *)   echo "ready:      no (HTTP $code)" ;;
  esac
  if [[ "${VV_OFFICE:-0}" == 1 ]]; then
    if [[ -n "$(office_pid)" ]] && office_answers; then echo "office:     running (Collabora pid $(office_pid))"; else echo "office:     not running; see $LOGDIR/collabora.log"; fi
  fi
  command -v nvidia-smi >/dev/null && echo "GPU:        $(nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader | head -1)"
  [[ -n "${RUNPOD_POD_ID:-}" ]] && echo "public URL: https://${RUNPOD_POD_ID}-${PORT}.proxy.runpod.net/"
  [[ -f "$RUN/bootstrap.json" ]] && echo "bootstrap:  $(sed -n 's/.*"phase": "\([a-z_]*\)".*"message": "\(.*\)"}/\1 \2/p' "$RUN/bootstrap.json")"
  local mp; mp="$(cat "$RUN/maintenance.pid" 2>/dev/null)"
  if [[ -n "$mp" ]] && kill -0 "$mp" 2>/dev/null; then echo "maintenance: running (pid $mp)"; else echo "maintenance: not running"; fi
  echo "last backup: $(cat "$RUN/last_backup" 2>/dev/null || echo never)"
  echo "log:        $LOG"
  if [[ -f "$LOG" ]]; then echo "last supervisor note: $(grep '\[supervisor\]' "$LOG" | tail -1)"; fi
}

case "${1:-}" in
  start)      cmd_start ;;
  stop)       cmd_stop ;;
  restart)    cmd_stop; cmd_start ;;
  status)     cmd_status ;;
  logs)       touch "$LOG"; tail -n 100 -F "$LOG" ;;
  _supervise) supervise ;;
  _app)       app_cmd ;;
  _python)    app_python ;;                # testing: which python the app would use
  *) echo "usage: bash $0 start|stop|restart|status|logs" >&2; exit 2 ;;
esac
