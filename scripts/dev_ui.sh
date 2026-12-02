#!/usr/bin/env bash
# Scratch UI instance for UI v2 work: the real app with slow FAKE models (tests/ui_fake_server.py) on port 7871,
# with its own run/ and logs/ in this worktree and a temp users file. Never the live service (port 7870).
#   bash scripts/dev_ui.sh start|stop|status
# Login: user "tester", password from $VV_TEST_PASSWORD (default: a test-only value, printed by "start").
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
PY="${VV_PY:-/workspace/vision-voice/.venv/bin/python}"   # the main checkout's venv, used read-only
PORT="${VV_DEV_PORT:-7871}"
[[ "$PORT" == "7870" ]] && { echo "refusing to use the live port 7870" >&2; exit 1; }
RUN="$HERE/run"; LOGS="$HERE/logs"; PIDF="$RUN/dev_ui.pid"
mkdir -p "$RUN" "$LOGS"
export VV_TEST_PASSWORD="${VV_TEST_PASSWORD:-ui-dev-test-only-1}" PYTHONDONTWRITEBYTECODE=1
case "${1:-status}" in
  start)
    if [[ -f "$PIDF" ]] && kill -0 "$(cat "$PIDF")" 2>/dev/null; then echo "already running (pid $(cat "$PIDF"))"; exit 0; fi
    users="$(mktemp -d)/users.json"
    cd "$HERE" && nohup "$PY" -I tests/ui_fake_server.py "$PORT" "$users" >"$LOGS/dev_ui.log" 2>&1 &
    echo $! >"$PIDF"
    for _ in $(seq 50); do curl -fsS -o /dev/null "http://127.0.0.1:$PORT/login" 2>/dev/null && break; sleep 0.2; done
    echo "running on http://127.0.0.1:$PORT (pid $(cat "$PIDF")); login tester / \$VV_TEST_PASSWORD"
    ;;
  stop)
    if [[ -f "$PIDF" ]]; then kill "$(cat "$PIDF")" 2>/dev/null || true; rm -f "$PIDF"; fi
    echo "stopped" ;;
  status)
    if [[ -f "$PIDF" ]] && kill -0 "$(cat "$PIDF")" 2>/dev/null; then echo "running (pid $(cat "$PIDF"))"; else echo "stopped"; fi ;;
  *) echo "usage: $0 start|stop|status" >&2; exit 2 ;;
esac
