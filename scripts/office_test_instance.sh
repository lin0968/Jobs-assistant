#!/usr/bin/env bash
# Test instance of this branch with real models on :7870 (stop the other instance first: one port, one GPU).
#   scripts/office_test_instance.sh <users.json to copy for the logins>      Ctrl-C stops the app and Collabora
# VV_LOCAL_VENV=1: run from the copy of .venv on the container disk if there is one (much faster start). It is only used,
# never made or refreshed here (scripts/local_venv.py does that for the live app, which shares it).
set -euo pipefail
APP="$(cd "$(dirname "$0")/.." && pwd)"; cd "$APP"
USERS="$APP/run/office-test/data/users.json"
(exec 3<>/dev/tcp/127.0.0.1/7870) 2>/dev/null && { echo "port 7870 is in use; stop that instance first" >&2; exit 1; }
[ -n "${1:-}" ] && install -D -m 0600 "$1" "$USERS"
[ -f "$USERS" ] || { echo "usage: $0 <users.json>" >&2; exit 2; }
PY=.venv/bin/python; LOCAL="${VV_LOCAL_DIR:-/root/.vv-local}/venv/bin/python"
if [ "${VV_LOCAL_VENV:-0}" = 1 ]; then
  if [ -x "$LOCAL" ]; then PY="$LOCAL"; else echo "no local venv copy at $LOCAL, using $PY" >&2; fi
fi
[ -x "$PY" ] || { echo "no Python at $PY" >&2; exit 1; }
echo "app python: $PY"
scripts/install_collabora.sh
scripts/install_collabora.sh check || { echo "voice editing is OFF, the editor itself works" >&2; export VV_OFFICE_VOICE=0; }
setsid scripts/start_collabora.sh 7870 9980 > /tmp/vv-collabora-9980.log 2>&1 &
pid=$!; trap 'kill -INT -- -$pid 2>/dev/null || true' EXIT
VV_OFFICE=1 VV_OFFICE_PORT=9980 VV_USERS_FILE="$USERS" VV_PORT=7870 VV_BIND=0.0.0.0 VV_TRUST_PROXY=1 \
  VV_MODELS_DIR="${VV_MODELS_DIR:-/workspace/vision-voice/models}" HF_HOME="${HF_HOME:-/workspace/vision-voice/.cache/huggingface}" \
  VV_LLM_KV_CACHE_BYTES="${VV_LLM_KV_CACHE_BYTES:-1073741824}" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  "$PY" -m vv.server
