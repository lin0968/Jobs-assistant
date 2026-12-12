#!/usr/bin/env bash
# Autostart of vision-voice when a RunPod pod (re)starts. Called from the pod template's start command, BEFORE
# the image's own /start.sh (which starts sshd, nginx and the web terminal side and then keeps the container alive):
#
#   bash -c 'bash /workspace/vision-voice/scripts/pod_autostart.sh; exec /start.sh'
#
# It never fails and never blocks: it hands over to scripts/pod_bootstrap.sh (detached) when present, else
# (or with VV_BOOTSTRAP=0) it only launches the supervisor (scripts/start_runpod.sh start) in the
# background, so a broken setup can never stop SSH or the web terminal from coming up. It does nothing when
# VV_AUTOSTART=0 is set (pod environment variable or runpod.env). When the setup is not finished yet (no .venv,
# e.g. a volume still being prepared), a detached background poller waits for it (every VV_AUTOSTART_POLL_S,
# default 60 s, up to VV_AUTOSTART_WAIT_S, default 6 h; 0 = do not wait) and then starts the app.
# Every exit reason is logged, to /tmp/vv-autostart.log (always writable) and logs/autostart.log.
# Deploy key: VV_DEPLOY_KEY_B64 (a RunPod secret) or /workspace/.deploy/github_ro is copied to
# ~/.ssh/vv_deploy_key (mode 600) for deploy_update.sh's fetch; the key is never logged. See docs/SERVING_POD.md.
TMPLOG=/tmp/vv-autostart.log
APP="$(cd "$(dirname "$0")/.." 2>/dev/null && pwd)" || APP=""
LOGDIR="${VV_LOG_DIR:-${APP:+$APP/logs}}"
LOG=""
[[ -n "$LOGDIR" ]] && mkdir -p "$LOGDIR" 2>/dev/null && LOG="$LOGDIR/autostart.log"
log() {
  local line="$(date -u +%Y-%m-%dT%H:%M:%SZ) [autostart] $*"
  echo "$line" >> "$TMPLOG" 2>/dev/null
  [[ -n "$LOG" ]] && echo "$line" >> "$LOG" 2>/dev/null
  return 0
}
finish() { log "exit: $*"; exit 0; }

if [[ "${1:-}" != "_wait" ]]; then
  log "pod start (pod ${RUNPOD_POD_ID:-?}, app ${APP:-?})"
  [[ -n "$APP" && -f "$APP/scripts/start_runpod.sh" ]] || finish "repo not found next to this script"
  # Deploy key into ~/.ssh with mode 600 (ssh refuses a key whose mode a network volume cannot keep): from the
  # VV_DEPLOY_KEY_B64 secret, else a copy of $VV_DEPLOY_KEY_FILE (default /workspace/.deploy/github_ro).
  key_src="${VV_DEPLOY_KEY_FILE:-/workspace/.deploy/github_ro}"
  if [[ -n "${VV_DEPLOY_KEY_B64:-}" || -f "$key_src" ]]; then
    if ( umask 077; mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh" \
         && { if [[ -n "${VV_DEPLOY_KEY_B64:-}" ]]; then printf '%s' "$VV_DEPLOY_KEY_B64" | base64 -d 2>/dev/null
              else cat "$key_src"; fi; } > "$HOME/.ssh/vv_deploy_key.tmp" \
         && [[ -s "$HOME/.ssh/vv_deploy_key.tmp" ]] && chmod 600 "$HOME/.ssh/vv_deploy_key.tmp" \
         && mv -f "$HOME/.ssh/vv_deploy_key.tmp" "$HOME/.ssh/vv_deploy_key" ); then
      log "deploy key copied to ~/.ssh/vv_deploy_key (mode 600)"
    else
      rm -f "$HOME/.ssh/vv_deploy_key.tmp" 2>/dev/null; log "deploy key could not be decoded/copied to ~/.ssh"
    fi
  fi
fi

if [[ "${VV_AUTOSTART:-1}" == 0 ]] || grep -qsE '^[[:space:]]*VV_AUTOSTART=0' "$APP/runpod.env"; then
  finish "VV_AUTOSTART=0: not starting the app"
fi
ready() { [[ -n "${VV_APP_CMD:-}" || -x "$APP/.venv/bin/python" ]]; }
if [[ "${1:-}" != "_wait" && -f "$APP/scripts/pod_bootstrap.sh" && "${VV_BOOTSTRAP:-1}" != 0 ]]; then
  # Self-healing start (repair, start, wait for ready, maintenance loop); detached, so the pod start never waits.
  # The bootstrap also installs a missing .venv, so this comes before the ".venv missing" branch.
  setsid bash "$APP/scripts/pod_bootstrap.sh" >> "${LOG:-$TMPLOG}" 2>&1 < /dev/null &
  finish "handed over to pod_bootstrap.sh (pid $!; progress: run/bootstrap.json); VV_BOOTSTRAP=0 = old start"
fi
if ! ready; then
  if [[ "${1:-}" == "_wait" ]]; then
    wait_s="${VV_AUTOSTART_WAIT_S:-21600}"; poll="${VV_AUTOSTART_POLL_S:-60}"; t0=$(date +%s)
    while ! ready; do
      (( $(date +%s) - t0 >= wait_s )) && finish "gave up after ${wait_s} s: .venv still missing (run scripts/setup_serving_pod.sh)"
      sleep "$poll"
    done
    log "setup finished after $(( $(date +%s) - t0 )) s of waiting"
  else
    log "setup not finished (.venv missing): run  bash $APP/scripts/setup_serving_pod.sh"
    if (( ${VV_AUTOSTART_WAIT_S:-21600} > 0 )); then
      setsid bash "$0" _wait < /dev/null > /dev/null 2>&1 &
      finish "waiting in the background (pid $!) for the setup, up to ${VV_AUTOSTART_WAIT_S:-21600} s"
    fi
    finish "not waiting (VV_AUTOSTART_WAIT_S=0)"
  fi
fi
# The supervisor detaches itself (setsid); a timeout keeps this script from ever hanging the pod start.
out="$(timeout 60 bash "$APP/scripts/start_runpod.sh" start 2>&1)"; rc=$?
while IFS= read -r l; do log "  $l"; done <<< "$out"
finish "start_runpod.sh start returned $rc"
