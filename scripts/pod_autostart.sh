#!/usr/bin/env bash
# Autostart of vision-voice when a RunPod pod (re)starts. Called from the pod template's start command, BEFORE
# the image's own /start.sh (which starts sshd, nginx and the web terminal side and then keeps the container alive):
#
#   bash -c 'bash /workspace/vision-voice/scripts/pod_autostart.sh; exec /start.sh'
#
# It never fails and never blocks: it only launches the supervisor (scripts/start_runpod.sh start) in the
# background, so a broken setup can never stop SSH or the web terminal from coming up. It does nothing when the
# setup is not finished yet (no .venv), or when VV_AUTOSTART=0 is set (pod environment variable or runpod.env).
# Log: logs/autostart.log. See docs/SERVING_POD.md.
APP="$(cd "$(dirname "$0")/.." 2>/dev/null && pwd)" || exit 0
LOGDIR="${VV_LOG_DIR:-$APP/logs}"
mkdir -p "$LOGDIR" 2>/dev/null || exit 0
LOG="$LOGDIR/autostart.log"
{
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) [autostart] pod start (pod ${RUNPOD_POD_ID:-?})"
  if [[ "${VV_AUTOSTART:-1}" == 0 ]] || grep -qsE '^[[:space:]]*VV_AUTOSTART=0' "$APP/runpod.env"; then
    echo "  VV_AUTOSTART=0: not starting the app"
  elif [[ -z "${VV_APP_CMD:-}" && ! -x "$APP/.venv/bin/python" ]]; then
    echo "  setup not finished (.venv missing): run  bash $APP/scripts/setup_serving_pod.sh"
  else
    # The supervisor detaches itself (setsid); a timeout keeps this script from ever hanging the pod start.
    timeout 60 bash "$APP/scripts/start_runpod.sh" start 2>&1 | sed 's/^/  /'
  fi
} >> "$LOG" 2>&1
exit 0
