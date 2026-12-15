#!/usr/bin/env bash
# Start Collabora Online for one app instance, on 127.0.0.1 only (the browser reaches it through the app's
# /office/ proxy, behind the login). Runs in the foreground; Ctrl-C stops it.
#   scripts/start_collabora.sh [APP_PORT] [COLLABORA_PORT]      default 7870 9980
# Start the app with VV_OFFICE=1 and VV_OFFICE_PORT=<COLLABORA_PORT>. Only http://127.0.0.1:APP_PORT is trusted as document host.
set -euo pipefail
APP_PORT="${1:-7870}"; PORT="${2:-9980}"
[[ "$APP_PORT" =~ ^[0-9]+$ && "$PORT" =~ ^[0-9]+$ ]] || { echo "ports must be numbers" >&2; exit 2; }
command -v coolwsd >/dev/null || { echo "run scripts/install_collabora.sh first" >&2; exit 1; }
WORK="/tmp/vv-collabora-$PORT"          # per instance: jails and cache on the container disk
install -d -o cool -g cool -m 0750 "$WORK" "$WORK/jails" "$WORK/cache"
# Voice editing runs our installed scripts (scripts/collabora) inside the editor: that needs macros enabled, with security
# level 3 = only scripts from the installation, never macros inside a document. VV_OFFICE_VOICE=0 turns all of it off.
# The legacy-API notice hidden here would be about our own installed scripts. It is also the only warning that this API may be
# removed: after a Collabora upgrade, run tests/test_office_scripts_*.py again.
voice=(--o:security.enable_macros_execution=true --o:security.macro_security_level=3 --o:hide_legacy_script_warning=true)
[ "${VV_OFFICE_VOICE:-1}" = 0 ] && voice=(--o:security.enable_macros_execution=false)
opts=(
  --o:sys_template_path=/opt/cool/systemplate --o:child_root_path="$WORK/jails" --o:cache_files.path="$WORK/cache"
  --o:file_server_root_path=/usr/share/coolwsd
  --o:net.listen=loopback --o:net.proto=IPv4 --o:net.service_root=/office
  --o:ssl.enable=false --o:ssl.termination="${VV_OFFICE_TLS:-true}"     # the page is https (RunPod proxy)
  --o:storage.wopi.alias_groups[@mode]=groups
  --o:storage.wopi.alias_groups.group[0].host="http://127.0.0.1:$APP_PORT" --o:storage.wopi.alias_groups.group[0].host[@allow]=true
  --o:storage.wopi.max_file_size=52428800
  --o:admin_console.enable=false "${voice[@]}"
  --o:home_mode.enable=true --o:allow_update_popup=false --o:fetch_update_check=0
  --o:num_prespawn_children=1 --o:per_document.max_concurrency=2
  --o:logging.level=warning --o:zotero.enable=false
)
cd "$WORK"
exec setpriv --reuid=cool --regid=cool --init-groups env -i PATH=/usr/bin:/bin HOME="$WORK" LANG=C.UTF-8 \
  coolwsd --port="$PORT" "${opts[@]}"
