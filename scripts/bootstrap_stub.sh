#!/usr/bin/env bash
# Template start stub (docs/SERVING_TEMPLATE.md): runs before the image's /start.sh and repairs the chicken-and-egg
# case where /workspace/vision-voice is missing. Waits for /workspace, writes the deploy key from
# VV_DEPLOY_KEY_B64, clones VV_DEPLOY_BRANCH if the repo is missing, then hands over to scripts/pod_bootstrap.sh
# in the background (detached, so SSH always comes up). Never fails, never blocks. Log: /tmp/vv-autostart.log.
W="${VV_WORKSPACE:-/workspace}"; APP="${VV_APP_DIR:-$W/vision-voice}"; S="${VV_SSH_DIR:-/root/.ssh}"
L="${VV_BOOT_LOG:-/tmp/vv-autostart.log}"; R="${VV_REPO_URL:-git@github.com:lin0968/Jobs-assistant.git}"
log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) [stub] $*" >> "$L"; }
(
  t=0; max="${VV_MOUNT_WAIT_S:-21600}"; p="${VV_MOUNT_POLL_S:-30}"
  until [[ -d "$W" && -w "$W" ]] && { [[ "${VV_REQUIRE_MOUNT:-1}" == 0 ]] || mountpoint -q "$W"; }; do
    (( t >= max )) && { log "gave up: $W not mounted after ${t}s"; exit 0; }
    (( t % 600 == 0 )) && log "waiting for $W to be mounted (${t}s)"; sleep "$p"; t=$((t + p))
  done
  if [[ -n "${VV_DEPLOY_KEY_B64:-}" ]]; then
    mkdir -p "$S" && chmod 700 "$S" && (umask 077; base64 -d <<<"$VV_DEPLOY_KEY_B64" > "$S/github_ro") || log "bad VV_DEPLOY_KEY_B64"
    echo "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl" > "$S/known_hosts_github"
    export GIT_SSH_COMMAND="ssh -i $S/github_ro -o IdentitiesOnly=yes -o UserKnownHostsFile=$S/known_hosts_github -o StrictHostKeyChecking=yes"
  fi
  if [[ ! -d "$APP/.git" ]]; then
    log "repo missing: cloning ${VV_DEPLOY_BRANCH:-production} into $APP"
    git clone -q -b "${VV_DEPLOY_BRANCH:-production}" "$R" "$APP" >> "$L" 2>&1 || { log "clone FAILED"; exit 0; }
  fi
  [[ -f "$APP/scripts/pod_bootstrap.sh" ]] || { log "no scripts/pod_bootstrap.sh in $APP: nothing to run"; exit 0; }
  log "handing over to pod_bootstrap.sh"; setsid bash "$APP/scripts/pod_bootstrap.sh" >> "$L" 2>&1 < /dev/null &
) >> "$L" 2>&1 < /dev/null &
[[ "${VV_STUB_WAIT:-0}" == 1 ]] && wait
exit 0
