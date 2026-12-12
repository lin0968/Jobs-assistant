#!/usr/bin/env bash
# Update the serving pod to the latest commit on origin (read-only deploy key), test, restart; roll back to the
# previous commit if the tests fail or the app does not come up.
#
#   bash scripts/deploy_update.sh            update if origin has new commits
#   bash scripts/deploy_update.sh --check    only show what would be deployed
#
# Steps: fetch origin -> refuse local changes -> stop if packages/models change (maintenance, see below) ->
#        fast-forward -> fast tests (selftest --quick) -> restart -> wait until /login answers.
#   tests fail       -> back to the previous commit; the app was not touched
#   start fails      -> back to the previous commit, restart, wait again
# Every run adds one line to logs/deploy.log.
#
# Changes to requirements.lock.txt or the pinned models (vv/config.py revisions, scripts/download_models.py,
# scripts/convert_breeze.py) are not deployed here (a package install cannot be rolled back cleanly); the script
# prints the maintenance steps instead (docs/SERVING_POD.md "Maintenance update").
#
#   bash scripts/deploy_update.sh --app DIR  deploy another checkout (default: the repo this script is in)
#
# After the restart, a smoke check (GET http://127.0.0.1:$PORT/internal/smoke: a 4-token LLM generation and a
# 1-word TTS, loopback only) must answer 200, else the deploy is rolled back like a failed start. A rollback to
# a version without /internal/smoke (404) only waits for /login.
#
# Testing only: VV_DEPLOY_BRANCH (default master), VV_DEPLOY_TEST_CMD (default: bash scripts/selftest.sh --quick),
# VV_DEPLOY_READY_TIMEOUT_S (default 600), VV_PORT, VV_LOG_DIR (and the start_runpod.sh test variables).
set -uo pipefail

# Run from a temporary copy: "git reset" may rewrite this very file while bash is still reading it.
# The copy's path and the app directory are passed as ARGUMENTS (never exported variables): an exported marker
# leaked into the test command, so a nested deploy_update.sh run (tests/test_deploy_update.sh inside the deploy
# gate) acted on the live repo instead of its scratch clone.
unset _VV_DEPLOY_COPY VV_DEPLOY_APP
if [[ "${1:-}" != "--_from-copy" ]]; then
  SELF_APP="$(cd "$(dirname "$0")/.." && pwd)"
  APP="$SELF_APP"; EXPLICIT_APP=0; args=()
  while (( $# )); do
    case "$1" in
      --app) [[ -n "${2:-}" ]] || { echo "usage: $0 [--check] [--app DIR]" >&2; exit 2; }
             APP="$(cd "$2" && pwd)" || exit 2; EXPLICIT_APP=1; shift 2 ;;
      *) args+=("$1"); shift ;;
    esac
  done
  # Guard: without --app, only ever deploy the repo this script belongs to.
  if (( ! EXPLICIT_APP )) && [[ "$APP" != "$SELF_APP" ]]; then
    echo "error: app dir $APP is not this script's repo $SELF_APP (use --app DIR)" >&2; exit 2
  fi
  tmp="$(mktemp)"; cp "$0" "$tmp"
  exec bash "$tmp" --_from-copy "$tmp" "$APP" "${args[@]}"
fi
COPY="$2"; APP="$3"; shift 3
trap 'rm -f "$COPY"' EXIT
[[ -d "$APP/.git" || -f "$APP/.git" ]] || { echo "error: $APP is not a git work tree" >&2; exit 2; }
cd "$APP"
CHECK=0
for a in "$@"; do
  case "$a" in --check) CHECK=1 ;; *) echo "usage: $0 [--check] [--app DIR]" >&2; exit 2 ;; esac
done
BRANCH="${VV_DEPLOY_BRANCH:-master}"
TEST_CMD="${VV_DEPLOY_TEST_CMD:-bash scripts/selftest.sh --quick}"
READY_TIMEOUT="${VV_DEPLOY_READY_TIMEOUT_S:-600}"
PORT="${VV_PORT:-7870}"
LOGDIR="${VV_LOG_DIR:-$APP/logs}"; mkdir -p "$LOGDIR"
DLOG="$LOGDIR/deploy.log"

say() { echo "==> $*"; }
record() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" >> "$DLOG"; }
die() { echo "error: $*" >&2; record "ERROR $*"; exit 1; }
short() { git rev-parse --short "$1"; }
SMOKE_TIMEOUT="${VV_DEPLOY_SMOKE_TIMEOUT_S:-120}"

# 0 = smoke check passed; 1 = failed. A 404 (older version without the endpoint) counts as passed only if
# allow404=1 (used after a rollback).
smoke() {
  local allow404="${1:-0}" code
  code="$(curl -s -o "$LOGDIR/deploy_smoke.json" -m "$SMOKE_TIMEOUT" -w '%{http_code}' "http://127.0.0.1:$PORT/internal/smoke")"
  if [[ "$code" == 200 ]]; then echo "smoke check passed: $(head -c 200 "$LOGDIR/deploy_smoke.json")"; return 0; fi
  if [[ "$code" == 404 ]] && (( allow404 )); then echo "smoke check: endpoint not in this version (skipped)"; return 0; fi
  echo "smoke check FAILED (HTTP $code): $(head -c 200 "$LOGDIR/deploy_smoke.json" 2>/dev/null)"; return 1
}

wait_ready() {
  local t0 st; t0=$(date +%s)
  sleep 3
  while (( $(date +%s) - t0 < READY_TIMEOUT )); do
    if [[ "$(curl -s -o /dev/null -m 3 -w '%{http_code}' "http://127.0.0.1:$PORT/login")" == 200 ]]; then
      echo "ready after $(( $(date +%s) - t0 )) s"; return 0
    fi
    # (capture first: "status | grep -q" fails under pipefail when grep stops reading early)
    st="$(bash scripts/start_runpod.sh status 2>/dev/null)"
    [[ "$st" == *"supervisor: running"* ]] || { echo "the supervisor stopped"; return 1; }
    sleep 3
  done
  echo "not ready within ${READY_TIMEOUT} s"; return 1
}

# ---------------------------------------------------------------- fetch
say "fetch origin/$BRANCH"
git fetch --quiet origin "$BRANCH" || die "git fetch failed (deploy key? network?)"
PREV="$(git rev-parse HEAD)"; NEW="$(git rev-parse FETCH_HEAD)"
if [[ "$PREV" == "$NEW" ]]; then echo "already up to date ($(short HEAD))"; exit 0; fi
git merge-base --is-ancestor "$PREV" "$NEW" || die "origin/$BRANCH is not a fast-forward of $(short "$PREV"); fix by hand"
echo "new commits $(short "$PREV")..$(short "$NEW"):"
git log --oneline "$PREV..$NEW" | sed 's/^/  /'
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || die "local changes in the work tree; commit nothing here, run: git status"

# ---------------------------------------------------------------- packages / models changed?
heavy="$(git diff --name-only "$PREV" "$NEW" -- requirements.lock.txt scripts/download_models.py scripts/convert_breeze.py)"
if git diff "$PREV" "$NEW" -- vv/config.py | grep -qE '^[-+][^-+].*_(repo|revision)\b'; then heavy+=$'\n'"vv/config.py (model pins)"; fi
heavy="$(echo "$heavy" | sed '/^$/d')"
if [[ -n "$heavy" ]]; then
  echo "packages or models change:"; echo "$heavy" | sed 's/^/  /'
  cat <<EOF
Not deployed automatically. Maintenance update (app offline ~5-15 min):
  bash scripts/start_runpod.sh stop
  git merge --ff-only $(short "$NEW")
  bash scripts/setup_serving_pod.sh        # installs, downloads, runs the full selftest
  bash scripts/start_runpod.sh start
EOF
  record "SKIPPED $(short "$PREV")..$(short "$NEW"): packages/models change (maintenance update needed)"
  exit 3
fi
if (( CHECK )); then echo "(--check: nothing changed)"; exit 0; fi

# ---------------------------------------------------------------- fast-forward + fast tests
say "update to $(short "$NEW")"
git merge --quiet --ff-only "$NEW" || die "fast-forward failed"
say "fast tests: $TEST_CMD"
if ! bash -c "$TEST_CMD" > "$LOGDIR/deploy_tests.log" 2>&1; then
  tail -25 "$LOGDIR/deploy_tests.log"
  git reset --quiet --hard "$PREV"
  echo "tests FAILED: back on $(short "$PREV"); the app was not restarted (full output: $LOGDIR/deploy_tests.log)"
  record "ROLLBACK $(short "$NEW") -> $(short "$PREV"): fast tests failed"
  exit 1
fi
echo "tests passed"

# ---------------------------------------------------------------- restart
say "restart the app"
bash scripts/start_runpod.sh restart
if wait_ready && smoke 0; then
  record "OK $(short "$PREV") -> $(short "$NEW")"
  echo "deployed $(short "$NEW")"; exit 0
fi

# ---------------------------------------------------------------- roll back
say "start or smoke check FAILED: rolling back to $(short "$PREV")"
tail -30 "$LOGDIR/app.log" 2>/dev/null | sed 's/^/  | /'
git reset --quiet --hard "$PREV"
bash scripts/start_runpod.sh restart
if wait_ready && smoke 1; then
  record "ROLLBACK $(short "$NEW") -> $(short "$PREV"): start or smoke check failed; previous version running"
  echo "rolled back: $(short "$PREV") is running again. Fix the problem and push a new commit."; exit 1
fi
record "ROLLBACK $(short "$NEW") -> $(short "$PREV"): start failed; previous version ALSO did not start"
echo "the previous version did not start either: bash scripts/start_runpod.sh logs" >&2
exit 2
