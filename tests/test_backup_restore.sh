#!/usr/bin/env bash
# Test scripts/backup_data.sh and scripts/restore_backup.sh in temp folders only (never the real data/,
# runpod.env or /workspace/backups): archive contents and modes, retention 14, round trip, --force needed,
# old state moved aside, "latest", rejection of archives with foreign paths. Run: bash tests/test_backup_restore.sh
set -uo pipefail
cd "$(dirname "$0")/.."
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export VV_APP_DIR="$T/app" VV_BACKUP_DIR="$T/backups" VV_USERS_FILE="$T/app/data/users.json"
pass=0; fail=0
ok()   { echo "  ok   $1"; pass=$((pass+1)); }
bad()  { echo "  FAIL $1"; fail=$((fail+1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
B=scripts/backup_data.sh; R=scripts/restore_backup.sh
mkdir -p "$T/app/data/reports"
echo '{"alice": "hash-a"}' > "$T/app/data/users.json"; echo '{"r":1}' > "$T/app/data/reports/r1.json"
mkdir -p "$T/app/data/history/u1" "$T/app/data/memory" "$T/app/data/lists"
echo '{"t":1}' > "$T/app/data/history/u1/c1.json"; echo '{}' > "$T/app/data/memory/u1.json"
echo '[]' > "$T/app/data/lists/u1.json"; : > "$T/app/data/history/u1/.c1.lock"; : > "$T/app/data/memory/u1.json.tmp"
echo 'VV_PROFILE=small' > "$T/app/runpod.env"

echo "== backup"
out="$(VV_BACKUP_STAMP=20261201 bash $B)"; rc=$?
check "backup succeeds and prints the archive" '[[ $rc == 0 && "$out" == "$T/backups/vv-data-20261201.tgz" ]]'
check "archive has data/ and runpod.env" 'tar -tzf "$out" | grep -qx data/users.json && tar -tzf "$out" | grep -qx runpod.env && tar -tzf "$out" | grep -qx data/reports/r1.json'
check "archive has history/, memory/, lists/" 'tar -tzf "$out" | grep -qx data/history/u1/c1.json && tar -tzf "$out" | grep -qx data/memory/u1.json && tar -tzf "$out" | grep -qx data/lists/u1.json'
check "archive skips *.lock and *.tmp" '! tar -tzf "$out" | grep -qE "\.(lock|tmp)$"'
check "archive mode 600, folder 700" '[[ "$(stat -c %a "$out")" == 600 && "$(stat -c %a "$T/backups")" == 700 ]]'
check "no temp files left" '[[ -z "$(ls -A "$T/backups" | grep "^\.")" ]]'
for d in $(seq -w 2 20); do VV_BACKUP_STAMP=202612$d bash $B >/dev/null; done
n="$(ls "$T/backups" | wc -l)"
check "retention keeps 14 (got $n)" '[[ $n == 14 ]]'
check "oldest removed, newest kept" '[[ ! -f "$T/backups/vv-data-20261206.tgz" && -f "$T/backups/vv-data-20261207.tgz" && -f "$T/backups/vv-data-20261220.tgz" ]]'
out="$(bash $B --keep 3 --dest "$T/b3" --app "$T/app")"
check "--dest/--keep arguments work" '[[ -f "$out" && "$out" == "$T/b3/"* ]]'
out="$(bash $B --app "$T/empty" --dest "$T/b4" 2>&1)"; rc=$?
check "nothing to back up -> error" '[[ $rc == 1 && "$out" == *"nothing to back up"* ]]'

echo "== restore"
echo '{"alice": "CHANGED"}' > "$T/app/data/users.json"
out="$(bash $R latest 2>&1)"; rc=$?
check "restore without --force refuses (exit 3)" '[[ $rc == 3 && "$out" == *refusing* ]]'
check "nothing changed after the refusal" 'grep -q CHANGED "$T/app/data/users.json"'
out="$(bash $R latest --force 2>&1)"; rc=$?
check "restore --force succeeds" '[[ $rc == 0 && "$out" == *"restored into"* ]]'
check "round trip: users.json and runpod.env back" 'grep -q hash-a "$T/app/data/users.json" && grep -q VV_PROFILE=small "$T/app/runpod.env" && [[ -f "$T/app/data/reports/r1.json" ]]'
check "round trip: history/ memory/ lists/ back" '[[ -f "$T/app/data/history/u1/c1.json" && -f "$T/app/data/memory/u1.json" && -f "$T/app/data/lists/u1.json" ]]'
check "users.json mode 600" '[[ "$(stat -c %a "$T/app/data/users.json")" == 600 ]]'
check "old state moved aside, not deleted" 'ls "$T/app" | grep -q "^data.before-restore-" && grep -rqs CHANGED "$T/app"/data.before-restore-*/users.json'
rm -rf "$T/fresh"; mkdir -p "$T/fresh"
out="$(bash $R "$T/backups/vv-data-20261220.tgz" --app "$T/fresh" 2>&1)"; rc=$?
check "restore into an empty folder needs no --force" '[[ $rc == 0 && -f "$T/fresh/data/users.json" ]]'
out="$(bash $R latest --dest "$T/none" 2>&1)"; rc=$?
check "latest with no backups -> error" '[[ $rc == 1 && "$out" == *"no backup"* ]]'
mkdir -p "$T/evil/etc"; echo x > "$T/evil/etc/passwd"; tar -czf "$T/evil.tgz" -C "$T/evil" etc
out="$(bash $R "$T/evil.tgz" --force --app "$T/fresh" 2>&1)"; rc=$?
check "archive with foreign paths rejected" '[[ $rc == 1 && "$out" == *"unexpected entries"* && ! -e "$T/fresh/etc" ]]'
echo "x" > "$T/notgz.tgz"
out="$(bash $R "$T/notgz.tgz" --app "$T/fresh" 2>&1)"; rc=$?
check "unreadable archive rejected" '[[ $rc == 1 ]]'

echo "passed $pass, failed $fail"
[[ $fail == 0 ]]
