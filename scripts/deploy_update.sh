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
# Testing only: VV_DEPLOY_BRANCH (default master), VV_DEPLOY_TEST_CMD (default: bash scripts/selftest.sh --quick),
# VV_DEPLOY_READY_TIMEOUT_S (default 600), VV_PORT, VV_LOG_DIR (and the start_runpod.sh test variables).
set -uo pipefail

# Run from a temporary copy: "git reset" may rewrite this very file while bash is still reading it.
if [[ -z "${_VV_DEPLOY_COPY:-}" ]]; then
  APP="$(cd "$(dirname "$0")/.." && pwd)"
  tmp="$(mktemp)"; cp "$0" "$tmp"
  _VV_DEPLOY_COPY="$tmp" VV_DEPLOY_APP="$APP" exec bash "$tmp" "$@"
fi
trap 'rm -f "$_VV_DEPLOY_COPY"' EXIT
APP="$VV_DEPLOY_APP"
cd "$APP"
CHECK=0
for a in "$@"; do
  case "$a" in --check) CHECK=1 ;; *) echo "usage: $0 [--check]" >&2; exit 2 ;; esac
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
if wait_ready; then
  record "OK $(short "$PREV") -> $(short "$NEW")"
  echo "deployed $(short "$NEW")"; exit 0
fi

# ---------------------------------------------------------------- roll back
say "start FAILED: rolling back to $(short "$PREV")"
tail -30 "$LOGDIR/app.log" 2>/dev/null | sed 's/^/  | /'
git reset --quiet --hard "$PREV"
bash scripts/start_runpod.sh restart
if wait_ready; then
  record "ROLLBACK $(short "$NEW") -> $(short "$PREV"): start failed; previous version running"
  echo "rolled back: $(short "$PREV") is running again. Fix the problem and push a new commit."; exit 1
fi
record "ROLLBACK $(short "$NEW") -> $(short "$PREV"): start failed; previous version ALSO did not start"
echo "the previous version did not start either: bash scripts/start_runpod.sh logs" >&2
exit 2
