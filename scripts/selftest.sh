#!/usr/bin/env bash
# Selftest of a vision-voice install (RunPod or elsewhere). Does not touch the running app or the users file.
#
#   bash scripts/selftest.sh            all checks, including a real end-to-end run (~3 min; ~6 min the first
#                                       time while GPU kernels compile)
#   bash scripts/selftest.sh --quick    without the end-to-end run (no GPU work)
#
# Checks: GPU/CUDA, imports, model files, fast tests (pytest + shell tests), and end to end: a temporary instance
# on 127.0.0.1:7871 with a throwaway login, four real voice turns (國語, English, 台語, auto) over HTTP, logout,
# a real idle timeout, then a clean stop with the GPU memory released.
# The end-to-end part refuses to run while the app is running (port 7870 answers OR the supervisor lock in run/
# is held, e.g. while the app is still loading; two copies do not fit on the GPU), unless --allow-busy-gpu is
# given (with smaller memory settings in the environment). It runs on the same Python as the app
# (start_runpod.sh _python: the container-disk venv copy when enabled, not the slow network volume).
# The fast tests include the JavaScript unit tests (tests/js, node from PATH or Playwright's bundled node).
set -uo pipefail

APP="$(cd "$(dirname "$0")/.." && pwd)"
cd "$APP"
# shellcheck source=scripts/runpod_env.sh
source scripts/runpod_env.sh
QUICK=0; ALLOW_BUSY=0; BUSY_ONLY=0
for a in "$@"; do
  case "$a" in --quick) QUICK=1 ;; --allow-busy-gpu) ALLOW_BUSY=1 ;; --_busy) BUSY_ONLY=1 ;; *) echo "usage: $0 [--quick] [--allow-busy-gpu]" >&2; exit 2 ;; esac
done
# Node for the JS unit tests: node on PATH, else the one bundled with Playwright in the venv.
find_node() {
  command -v node 2>/dev/null && return 0
  local n; for n in "$APP"/.venv/lib/python3*/site-packages/playwright/driver/node; do [[ -x "$n" ]] && { echo "$n"; return 0; }; done
  return 1
}
# The live app: :7870 answers, or a supervisor holds run/supervisor.lock (also while the models still load).
app_busy() {
  curl -s -o /dev/null -m 2 http://127.0.0.1:7870/login && return 0
  local lock="${VV_RUN_DIR:-$APP/run}/supervisor.lock"
  [[ -f "$lock" ]] && ! flock -n "$lock" true 2>/dev/null
}

# testing: only report whether the end-to-end guard would refuse
if (( BUSY_ONLY )); then if app_busy; then echo busy; else echo free; fi; exit 0; fi

PY="$APP/.venv/bin/python"
results=()
pass() { results+=("ok    $1"); echo "  ok   $1"; }
fail() { results+=("FAIL  $1"); echo "  FAIL $1"; }
run_check() { local name="$1"; shift; if "$@" > "$TMP/out" 2>&1; then pass "$name"; else fail "$name"; tail -15 "$TMP/out" | sed 's/^/       /'; fi; }
TMP="$(mktemp -d)"; INST=""
cleanup() { [[ -n "$INST" ]] && kill -TERM "$INST" 2>/dev/null && wait "$INST" 2>/dev/null; rm -rf "$TMP"; }
trap cleanup EXIT

echo "== environment"
run_check "GPU visible (nvidia-smi)" nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader 2>/dev/null | sed 's/^/       /'
run_check "imports + CUDA in torch + cuBLAS 12 from the venv" "$PY" -c "
import sys; sys.path.insert(0, '.')
import torch, vllm, faster_whisper, sherpa_onnx, bcrypt, fastapi, opencc
from vv.asr import preload_cuda12_libs
assert torch.cuda.is_available(), 'CUDA not available in torch'
assert preload_cuda12_libs(), 'nvidia-cublas-cu12 not found in the venv'
print('torch', torch.__version__, 'vllm', vllm.__version__)"
run_check "model files present" "$PY" -c "
import sys; sys.path.insert(0, '.')
from scripts.download_models import REQUIRED, TTS, present
from vv.config import CONFIG
missing = [k for k, (p, f) in REQUIRED.items() if not present(p, f)]
missing += [n for n, (_, _, p) in TTS.items() if not (p / 'model.onnx').is_file()]
if not (CONFIG.taigi_path / 'model.bin').is_file(): missing.append('breeze-asr-26 (run scripts/convert_breeze.py)')
assert not missing, f'missing: {missing}'"

echo "== fast tests"
run_check "pytest (auth, proxy, profiles, server smoke)" "$PY" -m pytest -q tests/
run_check "users file / migration / Caddy scripts" bash tests/test_add_web_user.sh
run_check "supervisor (start_runpod.sh)" bash tests/test_start_runpod.sh
run_check "LibreOffice install at pod start" bash tests/test_install_libreoffice.sh
run_check "Collabora pinned versions / voice check" bash tests/test_install_collabora.sh
run_check "pod bootstrap / stub" bash tests/test_pod_bootstrap.sh
run_check "maintenance loop" bash tests/test_pod_maintenance.sh
run_check "backup / restore" bash tests/test_backup_restore.sh
run_check "deploy_update.sh / pod_autostart.sh" bash tests/test_deploy_update.sh
run_check "runpod.env loader (allow-list)" bash tests/test_runpod_env.sh
run_check "selftest end-to-end guard" bash tests/test_selftest_guard.sh
if [[ -d tests/js ]]; then
  if NODE="$(find_node)"; then run_check "JS unit tests (node --test tests/js)" "$NODE" --test tests/js/
  else fail "JS unit tests: no node found (PATH or the venv's Playwright driver)"; fi
fi
run_check "Caddy retirement script (skipped without caddy)" bash tests/test_gcloud_remove_vision_block.sh

if (( ! QUICK )); then
  echo "== end to end (temporary instance on 127.0.0.1:7871)"
  if (( ! ALLOW_BUSY )) && app_busy; then
    fail "end to end: the app is running (port 7870 or supervisor lock); stop it first (start_runpod.sh stop) or use --quick"
  else
    PY="$(bash scripts/start_runpod.sh _python 2>/dev/null)"; [[ -x "$PY" ]] || PY="$APP/.venv/bin/python"
    echo "       python: $PY"
    user="selftest"; pw="st-$(head -c 12 /dev/urandom | base64 | tr -dc 'A-Za-z0-9')"
    printf '%s' "$pw" | VV_USERS_FILE="$TMP/users.json" "$PY" -I scripts/users_cli.py set "$user" >/dev/null
    gpu0="$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)"
    VV_USERS_FILE="$TMP/users.json" VV_BIND=127.0.0.1 VV_PORT=7871 VV_TRUST_PROXY=0 VV_SESSION_IDLE_S=20 \
      HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 "$PY" -m vv.server > "$TMP/instance.log" 2>&1 &
    INST=$!
    t0=$(date +%s); ready=0
    while (( $(date +%s) - t0 < 900 )); do
      curl -s -o /dev/null -m 2 http://127.0.0.1:7871/login && { ready=1; break; }
      kill -0 "$INST" 2>/dev/null || break
      sleep 3
    done
    if (( ready )); then
      pass "instance ready after $(( $(date +%s) - t0 )) s"
      gpu1="$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)"
      VV_TEST_URL=http://127.0.0.1:7871 VV_TEST_USER="$user" VV_TEST_PASSWORD="$pw" VV_TEST_IDLE_S=20 \
        run_check "voice turns 國語/English/台語/auto, protected endpoints, logout, idle timeout" \
        "$PY" -m pytest -q -s tests/test_voice_http.py
      grep -E "^\s+\[|reply=|audio " "$TMP/out" | sed 's/^/       /'
      echo "       GPU memory used by the instance: ~$(( (gpu1 - gpu0) / 1024 )) GiB ($gpu0 -> $gpu1 MiB)"
      if grep -qE "$pw|vv_session=" "$TMP/instance.log"; then fail "no password or token in the log"; else pass "no password or token in the log"; fi
      kill -TERM "$INST"; t1=$(date +%s)
      wait "$INST" 2>/dev/null; INST=""
      sleep 1
      gpu2="$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)"
      if (( gpu2 - gpu0 < 300 )); then pass "clean stop in $(( $(date +%s) - t1 )) s, GPU memory released"
      else fail "GPU memory not released after stop ($gpu0 -> $gpu2 MiB)"; fi
    else
      fail "instance did not become ready (see below)"
      tail -30 "$TMP/instance.log" | sed 's/^/       /'
    fi
  fi
fi

echo; echo "== selftest summary"
printf '%s\n' "${results[@]}"
if printf '%s\n' "${results[@]}" | grep -q '^FAIL'; then echo "SELFTEST FAILED"; exit 1; fi
echo "SELFTEST PASSED"
