#!/usr/bin/env bash
# Test scripts/pod_maintenance.sh in temp folders only: log size cap (copy-truncate, keep 5), daily backup due /
# not due / failure logged, daily history prune (once a day, failure not fatal), loop single instance, VV_MAINTENANCE=0. Run: bash tests/test_pod_maintenance.sh
set -uo pipefail
cd "$(dirname "$0")/.."
T="$(mktemp -d)"; trap 'kill $lp 2>/dev/null; rm -rf "$T"' EXIT
export VV_APP_DIR="$T/app" VV_LOG_DIR="$T/logs" VV_RUN_DIR="$T/run" VV_BACKUP_DIR="$T/backups" \
  VV_USERS_FILE="$T/app/data/users.json" VV_LOG_CAP_BYTES=1000 VV_LOG_KEEP=5
pass=0; fail=0
ok()   { echo "  ok   $1"; pass=$((pass+1)); }
bad()  { echo "  FAIL $1"; fail=$((fail+1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
M=scripts/pod_maintenance.sh
mkdir -p "$T/app/data" "$T/logs"; echo '{"a":1}' > "$T/app/data/users.json"

echo "== log size cap"
head -c 500 /dev/zero > "$T/logs/small.log"
for i in 1 2 3 4 5 6 7; do
  yes "line $i" | head -c 2000 > "$T/logs/app.log"; VV_BACKUP_HOUR_UTC=99 bash $M logcap
done
check "big log truncated" '[[ ! -s "$T/logs/app.log" ]]'
check "keeps exactly 5 old files" '[[ -f "$T/logs/app.log.5" && ! -f "$T/logs/app.log.6" && "$(ls "$T/logs" | grep -c "^app.log\.")" == 5 ]]'
check ".1 is the newest copy" 'grep -q "line 7" "$T/logs/app.log.1" && grep -q "line 3" "$T/logs/app.log.5"'
check "small log untouched" '[[ "$(stat -c %s "$T/logs/small.log")" == 500 && ! -f "$T/logs/small.log.1" ]]'
check "rotation noted" 'grep -q "log cap: app.log" "$T/logs/maintenance.log"'
# copy-truncate keeps an open writer working
exec 5>>"$T/logs/w.log"; yes x | head -c 3000 >&5; bash $M logcap; echo after >&5; exec 5>&-
check "open writer keeps writing after truncate" 'grep -q after "$T/logs/w.log" && [[ -f "$T/logs/w.log.1" ]]'

echo "== daily backup"
VV_BACKUP_HOUR_UTC=99 bash $M backup
check "not due before the backup hour" '[[ ! -d "$T/backups" || -z "$(ls "$T/backups")" ]]'
VV_BACKUP_HOUR_UTC=0 bash $M backup
today="$(date -u +%Y%m%d)"
check "due after the hour: archive made" '[[ -f "$T/backups/vv-data-$today.tgz" && -f "$T/run/last_backup" ]]'
check "backup noted" 'grep -q "backup ok" "$T/logs/maintenance.log"'
touch -d "2000-01-01" "$T/backups/vv-data-$today.tgz"
VV_BACKUP_HOUR_UTC=0 bash $M backup
check "already done today: not repeated" '[[ "$(stat -c %Y "$T/backups/vv-data-$today.tgz")" -lt 1000000000 ]]'
rm -f "$T/backups"/*
VV_BACKUP_HOUR_UTC=0 VV_BACKUP_CMD="echo boom >&2; false" bash $M backup
check "failure logged loudly" 'grep -q "BACKUP FAILED: boom" "$T/logs/maintenance.log"'

echo "== daily history prune"
SRC="$PWD"
if [[ -x "$SRC/.venv/bin/python" ]]; then
  ln -s "$SRC/.venv" "$T/app/.venv"; ln -s "$SRC/vv" "$T/app/vv"
  mkdir -p "$T/app/data/history/alice"
  echo '{"version": 1, "enabled": true, "retention_days": 30}' > "$T/app/data/history/alice/settings.json"
  echo '{"secret":"x"}' > "$T/app/data/history/alice/20200101.jsonl"
  echo '{"secret":"y"}' > "$T/app/data/history/alice/$(date -u +%Y%m%d).jsonl"
  bash $M prune
  check "old day file pruned, today's kept" '[[ ! -f "$T/app/data/history/alice/20200101.jsonl" && -f "$T/app/data/history/alice/$(date -u +%Y%m%d).jsonl" ]]'
  check "prune logged as a count, no content" 'grep -q "history prune ok: 1 day file" "$T/logs/maintenance.log" && ! grep -q secret "$T/logs/maintenance.log"'
  check "prune stamp written" '[[ "$(cat "$T/run/last_prune")" == "$(date -u +%Y%m%d)" ]]'
  VV_PRUNE_CMD="echo ran >> $T/prune_calls" bash $M prune
  check "prune runs once per day" '[[ ! -f "$T/prune_calls" ]]'
  rm -f "$T/app/.venv" "$T/app/vv"
else
  echo "  skip real prune (no .venv)"
fi
rm -f "$T/run/last_prune"
VV_PRUNE_CMD="echo kaputt >&2; false" bash $M prune; rc=$?
check "prune failure logged, not fatal" '[[ $rc == 0 ]] && grep -q "HISTORY PRUNE FAILED: kaputt" "$T/logs/maintenance.log" && [[ ! -f "$T/run/last_prune" ]]'

echo "== loop"
VV_BACKUP_HOUR_UTC=0 VV_MAINT_INTERVAL_S=0 VV_MAINT_MAX_PASSES=2 bash $M loop
check "loop runs the given passes and makes the backup" 'grep -q "loop done after 2 passes" "$T/logs/maintenance.log" && [[ -f "$T/backups/vv-data-$today.tgz" ]]'
VV_MAINT_INTERVAL_S=30 bash $M loop & lp=$!
for _ in $(seq 1 30); do [[ -f "$T/run/maintenance.pid" ]] && grep -qs "every 30s" "$T/logs/maintenance.log" && break; sleep 0.1; done
out="$(bash $M loop)"
check "second loop refused (single instance)" '[[ "$out" == *"already running"* ]]'
kill $lp; wait $lp 2>/dev/null
check "loop stops on SIGTERM" 'grep -q "loop stopped" "$T/logs/maintenance.log"'
VV_MAINTENANCE=0 bash $M loop
check "VV_MAINTENANCE=0 -> loop exits" 'grep -q "VV_MAINTENANCE=0: loop exits" "$T/logs/maintenance.log"'
out="$(bash $M nonsense 2>&1)"; rc=$?
check "unknown command -> usage, exit 2" '[[ $rc == 2 && "$out" == *usage* ]]'

echo "passed $pass, failed $fail"
[[ $fail == 0 ]]
