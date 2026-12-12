#!/usr/bin/env bash
# Maintenance loop of the serving pod (RunPod images have no cron). Started detached by scripts/pod_bootstrap.sh.
#
#   bash scripts/pod_maintenance.sh loop      run forever: one pass every hour (single instance, own lock)
#   bash scripts/pod_maintenance.sh once      one pass now: log size cap, daily history prune, daily backup if due
#   bash scripts/pod_maintenance.sh logcap    only the log size cap
#   bash scripts/pod_maintenance.sh backup    only the daily backup check
#   bash scripts/pod_maintenance.sh prune     only the daily history prune check
#
# Log size cap: every logs/*.log above 20 MB is copied to .1 and truncated (copy-truncate, so open writers keep
# working); .1-.4 shift up, 5 old files are kept. Daily backup: scripts/backup_data.sh once a day, at or after
# 19:00 UTC (03:00 Taipei); a missed day is caught up on the next pass. No auto-deploy yet.
# Log: logs/maintenance.log. Disable the loop with VV_MAINTENANCE=0 (environment or runpod.env).
# Overrides (tests): VV_APP_DIR, VV_LOG_DIR, VV_RUN_DIR, VV_BACKUP_DIR, VV_LOG_CAP_BYTES, VV_LOG_KEEP,
# VV_MAINT_INTERVAL_S, VV_MAINT_MAX_PASSES, VV_BACKUP_HOUR_UTC, VV_BACKUP_CMD, VV_PRUNE_CMD.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="${VV_APP_DIR:-$(dirname "$HERE")}"
LOGDIR="${VV_LOG_DIR:-$APP/logs}"; RUN="${VV_RUN_DIR:-$APP/run}"
BACKUPS="${VV_BACKUP_DIR:-/workspace/backups}"
CAP="${VV_LOG_CAP_BYTES:-20971520}"; KEEP="${VV_LOG_KEEP:-5}"
INTERVAL="${VV_MAINT_INTERVAL_S:-3600}"; MAXPASS="${VV_MAINT_MAX_PASSES:-0}"
BHOUR="${VV_BACKUP_HOUR_UTC:-19}"
BACKUP_CMD="${VV_BACKUP_CMD:-bash \"\$HERE/backup_data.sh\" --app \"\$APP\" --dest \"\$BACKUPS\"}"
mkdir -p "$LOGDIR" "$RUN"
MLOG="$LOGDIR/maintenance.log"
note() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) [maintenance] $*" >> "$MLOG"; }

cap_one() {  # copy-truncate $1 when it is above the cap; keep $KEEP old files
  local f="$1" i size
  size="$(stat -c %s "$f" 2>/dev/null || echo 0)"
  (( size > CAP )) || return 0
  rm -f "$f.$KEEP"
  for (( i = KEEP - 1; i >= 1; i-- )); do [[ -f "$f.$i" ]] && mv -f "$f.$i" "$f.$((i + 1))"; done
  cp -p "$f" "$f.1" && : > "$f"
  note "log cap: $(basename "$f") was $size bytes; rotated to .1 (keep $KEEP)"
}

logcap() {
  local f
  shopt -s nullglob
  for f in "$LOGDIR"/*.log; do cap_one "$f"; done
  shopt -u nullglob
}

backup_due() {  # due when today's archive is missing and it is at/after the backup hour
  local today hour
  today="$(date -u +%Y%m%d)"; hour="$(date -u +%-H)"
  [[ -f "$BACKUPS/vv-data-$today.tgz" ]] && return 1
  (( hour >= BHOUR ))
}

backup() {
  backup_due || return 0
  local out
  if out="$(eval "$BACKUP_CMD" 2>&1)"; then
    note "backup ok: $(tail -1 <<<"$out")"
    date -u +%Y-%m-%dT%H:%M:%SZ > "$RUN/last_backup"
  else
    note "BACKUP FAILED: $(tail -3 <<<"$out" | tr '\n' ' ')"
  fi
}

# Daily history prune (each user's retention, vv.history.HistoryStore.prune_all); prints/logs only a count.
# Errors are logged, never fatal. Once per UTC day (stamp: run/last_prune).
prune_default() {
  ( cd "$APP" && VV_USERS_FILE="${VV_USERS_FILE:-$APP/data/users.json}" "$APP/.venv/bin/python" -c \
      "from vv.account import data_dir_for; from vv.history import HistoryStore; import os; print(HistoryStore(data_dir_for(os.environ['VV_USERS_FILE'])).prune_all())" )
}
PRUNE_CMD="${VV_PRUNE_CMD:-prune_default}"
prune() {
  local today out
  today="$(date -u +%Y%m%d)"
  [[ "$(cat "$RUN/last_prune" 2>/dev/null)" == "$today" ]] && return 0
  if out="$(eval "$PRUNE_CMD" 2>&1)"; then
    note "history prune ok: $(tail -1 <<<"$out") day file(s) removed"
    echo "$today" > "$RUN/last_prune"
  else
    note "HISTORY PRUNE FAILED: $(tail -3 <<<"$out" | tr '\n' ' ')"
  fi
  return 0
}

once() { logcap; prune; backup; }

disabled() { [[ "${VV_MAINTENANCE:-1}" == 0 ]] || grep -qsE '^[[:space:]]*VV_MAINTENANCE=0' "$APP/runpod.env"; }

loop() {
  exec 7>"$RUN/maintenance.lock"
  if ! flock -n 7; then echo "maintenance loop already running"; exit 0; fi
  echo $$ > "$RUN/maintenance.pid"
  note "loop started (pid $$, every ${INTERVAL}s)"
  trap 'kill "$sp" 2>/dev/null; note "loop stopped (signal)"; exit 0' TERM INT
  local sp=""
  local n=0
  while true; do
    if disabled; then note "VV_MAINTENANCE=0: loop exits"; exit 0; fi
    once
    n=$((n + 1))
    if (( MAXPASS > 0 && n >= MAXPASS )); then note "loop done after $n passes"; exit 0; fi
    sleep "$INTERVAL" 7>&- & sp=$!; wait "$sp"
  done
}

case "${1:-}" in
  loop)   loop ;;
  once)   once ;;
  logcap) logcap ;;
  backup) backup ;;
  prune)  prune ;;
  *) echo "usage: bash $0 loop|once|logcap|backup|prune" >&2; exit 2 ;;
esac
