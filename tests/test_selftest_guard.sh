#!/usr/bin/env bash
# Test the end-to-end guard of scripts/selftest.sh: a held supervisor lock (app still loading, port not yet
# answering) must count as "app running". Uses a temp run dir. Run: bash tests/test_selftest_guard.sh
set -uo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"; trap 'kill "$holder" 2>/dev/null; rm -rf "$T"' EXIT
pass=0; fail=0; holder=""
check() { if eval "$2"; then echo "  ok   $1"; pass=$((pass+1)); else echo "  FAIL $1"; fail=$((fail+1)); fi; }
if curl -s -o /dev/null -m 2 http://127.0.0.1:7870/login; then
  echo "  skip (an app answers on :7870 here, so the guard is busy anyway)"; exit 0
fi
export VV_RUN_DIR="$T/run"; mkdir -p "$VV_RUN_DIR"
check "no lock file: free" '[[ "$(bash "$SRC/scripts/selftest.sh" --_busy 2>/dev/null)" == free ]]'
touch "$VV_RUN_DIR/supervisor.lock"
check "lock file not held: free" '[[ "$(bash "$SRC/scripts/selftest.sh" --_busy 2>/dev/null)" == free ]]'
flock "$VV_RUN_DIR/supervisor.lock" sleep 30 & holder=$!
sleep 0.3
check "lock held by a supervisor: busy" '[[ "$(bash "$SRC/scripts/selftest.sh" --_busy 2>/dev/null)" == busy ]]'
echo; echo "passed $pass, failed $fail"
(( fail == 0 ))
