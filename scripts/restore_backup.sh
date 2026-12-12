#!/usr/bin/env bash
# Restore a local backup made by scripts/backup_data.sh (vv-data-YYYYMMDD.tgz) into the app folder.
#
#   bash scripts/restore_backup.sh <vv-data-YYYYMMDD.tgz | latest> [--force] [--app DIR] [--dest DIR]
#
# "latest" picks the newest archive in --dest ($VV_BACKUP_DIR or /workspace/backups).
# Without --force it only lists the archive and refuses if data/ or runpod.env already exist. With --force the
# current data/ and runpod.env are first moved aside to *.before-restore-<UTC time> (nothing is deleted).
# Stop the app first (bash scripts/start_runpod.sh stop) and start it again afterwards.
# Only archives that contain nothing but data/... and runpod.env are accepted.
set -euo pipefail
APP="${VV_APP_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
DEST="${VV_BACKUP_DIR:-/workspace/backups}"
FORCE=0; FILE=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --force) FORCE=1; shift ;;
    --app) APP="$2"; shift 2 ;;
    --dest) DEST="$2"; shift 2 ;;
    -*) echo "usage: bash $0 <file.tgz|latest> [--force] [--app DIR] [--dest DIR]" >&2; exit 2 ;;
    *) FILE="$1"; shift ;;
  esac
done
[[ -n "$FILE" ]] || { echo "usage: bash $0 <file.tgz|latest> [--force] [--app DIR] [--dest DIR]" >&2; exit 2; }
if [[ "$FILE" == latest ]]; then
  newest="$(ls -1 "$DEST" 2>/dev/null | grep -E '^vv-data-[0-9]{8}\.tgz$' | sort -r | head -1 || true)"
  [[ -n "$newest" ]] || { echo "error: no backup in $DEST" >&2; exit 1; }
  FILE="$DEST/$newest"
fi
[[ -f "$FILE" ]] || { echo "error: $FILE not found" >&2; exit 1; }
members="$(tar -tzf "$FILE")" || { echo "error: $FILE is not a readable .tgz" >&2; exit 1; }
bad="$(grep -vE '^(data(/.*)?|runpod\.env)$' <<<"$members" | head -3 || true)"
if [[ -n "$bad" ]] || grep -qE '(^|/)\.\.(/|$)' <<<"$members"; then
  echo "error: unexpected entries in $FILE (only data/ and runpod.env allowed): ${bad:-path with ..}" >&2; exit 1
fi
echo "archive: $FILE"
echo "$members" | sed 's/^/  /'
existing=()
[[ -e "$APP/data" ]] && grep -qE '^data(/|$)' <<<"$members" && existing+=(data)
[[ -e "$APP/runpod.env" ]] && grep -qx 'runpod.env' <<<"$members" && existing+=(runpod.env)
if [[ ${#existing[@]} -gt 0 && $FORCE != 1 ]]; then
  echo "refusing: ${existing[*]} already exist in $APP; add --force (they are kept as *.before-restore-<time>)" >&2
  exit 3
fi
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
for e in "${existing[@]}"; do mv "$APP/$e" "$APP/$e.before-restore-$STAMP"; echo "moved aside: $e -> $e.before-restore-$STAMP"; done
umask 077
tar -xzf "$FILE" -C "$APP" --no-same-owner --no-same-permissions
[[ -f "$APP/data/users.json" ]] && chmod 600 "$APP/data/users.json"
[[ -f "$APP/runpod.env" ]] && chmod 600 "$APP/runpod.env"
echo "restored into $APP"
