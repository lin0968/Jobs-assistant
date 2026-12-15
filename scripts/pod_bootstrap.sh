#!/usr/bin/env bash
# Self-healing start of the serving pod (plan 01 §3.2). Called by scripts/bootstrap_stub.sh (template start
# command) or by scripts/pod_autostart.sh. All steps are idempotent:
#   1. single instance (flock)                5. models: download_models.py --check, download what is missing
#   2. wait for /workspace (up to 6 h)        6. data/users.json missing or empty: restore from the newest local backup
#   3. deploy key + pinned GitHub host keys   7. start the app (start_runpod.sh start), wait for /login (10 min)
#   4. clone VV_DEPLOY_BRANCH if the repo is  8. start the maintenance loop (scripts/pod_maintenance.sh loop)
#      missing; setup if .venv is missing or stale (marker vs requirements.lock.txt)
# Office feature (VV_OFFICE=1): installed and started by step 7, inside start_runpod.sh; a failure there is logged and
# does not stop the assistant.
# Progress: run/bootstrap.json {"phase": waiting_mount|repo|installing|models|users|starting|ready|error, ...}.
# Log: /tmp/vv-autostart.log and logs/autostart.log. Every exit path logs its reason (never exits silently).
# VV_AUTOSTART=0 (environment or runpod.env): repair steps run, the app and the loop are not started.
# Overrides (tests): VV_WORKSPACE, VV_APP_DIR, VV_SSH_DIR, VV_BACKUP_DIR, VV_RUN_DIR, VV_LOG_DIR, VV_BOOT_LOG,
# VV_BOOT_LOCK, VV_REPO_URL, VV_REQUIRE_MOUNT=0, VV_MOUNT_WAIT_S, VV_MOUNT_POLL_S, VV_READY_WAIT_S, VV_READY_URL,
# VV_SETUP_CMD, VV_MODELS_CHECK_CMD, VV_MODELS_FETCH_CMD, VV_START_CMD, VV_MAINT_CMD, VV_MAINTENANCE=0.
set -uo pipefail
W="${VV_WORKSPACE:-/workspace}"
APP="${VV_APP_DIR:-$W/vision-voice}"
SSHD="${VV_SSH_DIR:-/root/.ssh}"
BACKUPS="${VV_BACKUP_DIR:-$W/backups}"
BOOTLOG="${VV_BOOT_LOG:-/tmp/vv-autostart.log}"
LOCK="${VV_BOOT_LOCK:-/tmp/vv-autostart.lock}"
REPO="${VV_REPO_URL:-git@github.com:lin0968/Jobs-assistant.git}"
BRANCH="${VV_DEPLOY_BRANCH:-production}"
PHASE="init"

log() {
  local line; line="$(date -u +%Y-%m-%dT%H:%M:%SZ) [bootstrap] $*"
  echo "$line" >> "$BOOTLOG"
  [[ -d "$APP/.git" ]] && { mkdir -p "${VV_LOG_DIR:-$APP/logs}" 2>/dev/null && echo "$line" >> "${VV_LOG_DIR:-$APP/logs}/autostart.log"; }
  return 0
}
json_str() { local s="${1//\\/\\\\}"; s="${s//\"/\\\"}"; printf '"%s"' "${s//$'\n'/ }"; }
state() {  # state <phase> [message]
  PHASE="$1"; local msg="${2:-}" run="${VV_RUN_DIR:-$APP/run}" commit=""
  [[ -d "$APP/.git" ]] || return 0
  mkdir -p "$run" 2>/dev/null || return 0
  commit="$(git -C "$APP" rev-parse --short HEAD 2>/dev/null || true)"
  printf '{"phase": %s, "time": %s, "commit": %s, "pod": %s, "message": %s}\n' \
    "$(json_str "$PHASE")" "$(json_str "$(date -u +%Y-%m-%dT%H:%M:%SZ)")" "$(json_str "$commit")" \
    "$(json_str "${RUNPOD_POD_ID:-}")" "$(json_str "$msg")" > "$run/bootstrap.json.tmp" \
    && mv -f "$run/bootstrap.json.tmp" "$run/bootstrap.json"
  log "phase $PHASE${msg:+: $msg}"
}
fail() { state error "$*"; log "EXIT (error): $*"; exit 1; }
trap 'rc=$?; [[ $rc -ne 0 && "$PHASE" != error ]] && log "EXIT (code $rc) during phase $PHASE"' EXIT

# 1. single instance
exec 8>"$LOCK" || { echo "$(date -u) [bootstrap] cannot open lock $LOCK" >> "$BOOTLOG"; exit 1; }
if ! flock -n 8; then log "EXIT: another bootstrap is running (lock $LOCK)"; exit 0; fi
log "start (pod ${RUNPOD_POD_ID:-?}, branch $BRANCH)"

# 2. wait for the volume
t=0; max="${VV_MOUNT_WAIT_S:-21600}"; poll="${VV_MOUNT_POLL_S:-30}"
mounted() { [[ -d "$W" && -w "$W" ]] && { [[ "${VV_REQUIRE_MOUNT:-1}" == 0 ]] || mountpoint -q "$W"; }; }
until mounted; do
  (( t >= max )) && { log "EXIT (error): $W not mounted and writable after ${t}s"; exit 1; }
  (( t % 600 == 0 )) && log "waiting for $W to be mounted and writable (${t}s so far)"
  sleep "$poll"; t=$((t + poll))
done
(( t > 0 )) && log "$W is available after ${t}s"

# 3. deploy key and pinned host keys
if [[ -n "${VV_DEPLOY_KEY_B64:-}" ]]; then
  mkdir -p "$SSHD" && chmod 700 "$SSHD"
  if ( umask 077; base64 -d <<<"$VV_DEPLOY_KEY_B64" > "$SSHD/github_ro.tmp" ) 2>/dev/null && [[ -s "$SSHD/github_ro.tmp" ]]; then
    mv -f "$SSHD/github_ro.tmp" "$SSHD/github_ro"; chmod 600 "$SSHD/github_ro"
  else
    rm -f "$SSHD/github_ro.tmp"; log "warning: VV_DEPLOY_KEY_B64 is not valid base64; deploy key not written"
  fi
  KH_SRC="$APP/deploy/github_known_hosts"
  if [[ -f "$KH_SRC" ]]; then grep -v '^#' "$KH_SRC" | grep . > "$SSHD/known_hosts_github"
  else echo "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl" > "$SSHD/known_hosts_github"; fi
  SSHCMD="ssh -i $SSHD/github_ro -o IdentitiesOnly=yes -o UserKnownHostsFile=$SSHD/known_hosts_github -o StrictHostKeyChecking=yes"
  export GIT_SSH_COMMAND="$SSHCMD"
fi

# 4a. repo
if [[ ! -d "$APP/.git" ]]; then
  log "repo missing: cloning $BRANCH"
  git clone -q -b "$BRANCH" "$REPO" "$APP" >> "$BOOTLOG" 2>&1 || { log "EXIT (error): git clone of $BRANCH failed"; exit 1; }
fi
state repo "checkout $(git -C "$APP" rev-parse --abbrev-ref HEAD 2>/dev/null)"
if [[ -n "${SSHCMD:-}" ]]; then
  # The repo's pinned list (all three key types) replaces the ed25519-only fallback used for a first clone.
  [[ -f "$APP/deploy/github_known_hosts" ]] && grep -v '^#' "$APP/deploy/github_known_hosts" | grep . > "$SSHD/known_hosts_github"
  git -C "$APP" config core.sshCommand "$SSHCMD"
fi

# 4b. Python environment via setup_serving_pod.sh (runpod.env defaults + setup_runpod.sh, which writes the marker: "<variant> <sha256(requirements.lock.txt)[:16]>")
want="$(sha256sum "$APP/requirements.lock.txt" 2>/dev/null | cut -c1-16)"
have="$(awk '{print $2}' "$APP/.venv/.vv-installed" 2>/dev/null)"
if [[ ! -x "$APP/.venv/bin/python" || -z "$have" || "$have" != "$want" ]]; then
  state installing "venv missing or stale (have '${have:-none}', want '$want'); about 20-40 min"
  ( cd "$APP" && eval "${VV_SETUP_CMD:-bash scripts/setup_serving_pod.sh --skip-selftest}" ) >> "$BOOTLOG" 2>&1 \
    || fail "setup failed; see $BOOTLOG"
fi
PY="$APP/.venv/bin/python"

# 5. models
state models "checking"
if ! ( cd "$APP" && eval "${VV_MODELS_CHECK_CMD:-$PY scripts/download_models.py --check}" ) >> "$BOOTLOG" 2>&1; then
  state models "missing files: downloading (up to ~9.4 GB)"
  ( cd "$APP" && eval "${VV_MODELS_FETCH_CMD:-$PY scripts/download_models.py}" ) >> "$BOOTLOG" 2>&1 \
    || fail "model download failed; see $BOOTLOG"
fi

# 6. users
U="$APP/data/users.json"
if [[ ! -s "$U" ]]; then
  newest="$(ls -1 "$BACKUPS" 2>/dev/null | grep -E '^vv-data-[0-9]{8}\.tgz$' | sort -r | head -1 || true)"
  if [[ -n "$newest" ]] && tar -tzf "$BACKUPS/$newest" 2>/dev/null | grep -qx 'data/users.json'; then
    mkdir -p "$APP/data"; chmod 700 "$APP/data"
    ( umask 077; tar -xzOf "$BACKUPS/$newest" data/users.json > "$U.tmp" ) && [[ -s "$U.tmp" ]] \
      && mv -f "$U.tmp" "$U" && chmod 600 "$U" \
      && state users "RESTORED users.json from $newest" \
      || { rm -f "$U.tmp"; log "WARNING: restore of users.json from $newest failed"; }
  else
    state users "WARNING: data/users.json missing and no local backup in $BACKUPS: nobody can log in; run scripts/add_web_user.sh or scripts/restore_backup.sh"
  fi
fi

# 7. start
if [[ "${VV_AUTOSTART:-1}" == 0 ]] || grep -qsE '^[[:space:]]*VV_AUTOSTART=0' "$APP/runpod.env"; then
  state stopped "VV_AUTOSTART=0: repaired, app not started"; log "EXIT: done (autostart off)"; exit 0
fi
state starting
out="$(cd "$APP" && timeout 120 bash -c "${VV_START_CMD:-bash scripts/start_runpod.sh start}" 2>&1 8>&-)" \
  || fail "start failed: $(tail -2 <<<"$out" | tr '\n' ' ')"
log "start: $(tail -1 <<<"$out")"
URL="${VV_READY_URL:-http://127.0.0.1:${VV_PORT:-7870}/login}"
t=0; maxr="${VV_READY_WAIT_S:-600}"
until [[ "$(curl -s -o /dev/null -m 3 -w '%{http_code}' "$URL" 2>/dev/null)" == 200 ]]; do
  (( t >= maxr )) && fail "app not ready after ${t}s ($URL); see logs/app.log"
  sleep 2; t=$((t + 2))
done
state ready "ready after ${t}s"

# 8. maintenance loop
if [[ "${VV_MAINTENANCE:-1}" != 0 ]]; then
  setsid bash -c "${VV_MAINT_CMD:-bash $APP/scripts/pod_maintenance.sh loop}" >> "$BOOTLOG" 2>&1 < /dev/null 8>&- &
  log "maintenance loop launched"
fi
log "EXIT: done"
exit 0
