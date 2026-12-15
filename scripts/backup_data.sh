#!/usr/bin/env bash
# Local backup of the serving pod's state: tar of data/ (users, profiles, reports, clips, history, memory, lists, docs;
# *.lock and *.tmp skipped) and runpod.env into a backups folder, keeping the newest 14 (keep it under 90 days:
# archives hold chat history). No encryption and no off-site copy yet (see docs/SERVING_TEMPLATE.md).
#
#   bash scripts/backup_data.sh [--app DIR] [--dest DIR] [--keep N]
#
# Defaults: --app = this repo, --dest = $VV_BACKUP_DIR or /workspace/backups, --keep = $VV_BACKUP_KEEP or 14.
# Archive name: vv-data-YYYYMMDD.tgz (UTC; a second run on the same day replaces that day's archive).
# Testing only: VV_BACKUP_STAMP overrides the YYYYMMDD part. Prints the archive path on success.
set -euo pipefail
APP="${VV_APP_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
DEST="${VV_BACKUP_DIR:-/workspace/backups}"
KEEP="${VV_BACKUP_KEEP:-14}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --app) APP="$2"; shift 2 ;;
    --dest) DEST="$2"; shift 2 ;;
    --keep) KEEP="$2"; shift 2 ;;
    *) echo "usage: bash $0 [--app DIR] [--dest DIR] [--keep N]" >&2; exit 2 ;;
  esac
done
[[ "$KEEP" =~ ^[1-9][0-9]*$ ]] || { echo "error: --keep must be a positive number" >&2; exit 2; }
items=()
[[ -d "$APP/data" ]] && items+=(data)
[[ -f "$APP/runpod.env" ]] && items+=(runpod.env)
[[ ${#items[@]} -gt 0 ]] || { echo "error: nothing to back up in $APP (no data/ and no runpod.env)" >&2; exit 1; }
umask 077
mkdir -p "$DEST"; chmod 700 "$DEST"
STAMP="${VV_BACKUP_STAMP:-$(date -u +%Y%m%d)}"
OUT="$DEST/vv-data-$STAMP.tgz"
TMP="$(mktemp "$DEST/.vv-data-$STAMP.XXXXXX")"
trap 'rm -f "$TMP"' EXIT
# data/ includes history/, memory/, lists/ and docs/; lock and temp files are skipped.
tar -czf "$TMP" --exclude="*.lock" --exclude="*.tmp" -C "$APP" "${items[@]}"
tar -tzf "$TMP" >/dev/null   # readable archive or fail
chmod 600 "$TMP"; mv -f "$TMP" "$OUT"; trap - EXIT
# Retention: newest $KEEP archives (names sort by date).
mapfile -t all < <(ls -1 "$DEST" | grep -E '^vv-data-[0-9]{8}\.tgz$' | sort -r)
for f in "${all[@]:$KEEP}"; do rm -f "$DEST/$f"; done
echo "$OUT"
