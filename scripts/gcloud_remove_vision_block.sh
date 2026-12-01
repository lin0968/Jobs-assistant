#!/usr/bin/env bash
# Retire the Google Cloud copy: remove the whole vision.104-155-230-247.sslip.io site block from Caddy.
#
#   sudo bash scripts/gcloud_remove_vision_block.sh
#
# Removes the site block and the comment lines directly above it (the ones appended with it from
# deploy/Caddyfile.vision.snippet), nothing else. Backs up /etc/caddy/Caddyfile with a timestamp, runs
# `caddy validate`, reloads Caddy only if valid, and restores the backup automatically otherwise. The other
# sites (grade9 page, localchat) are never touched. Stop vision-voice first (systemctl stop vision-voice).
# Prints one line: "vision site removed from Caddy (backup: ...)", "already removed", or a plain error.
#
# Testing only (sudo resets the environment): CADDYFILE=<copy> CADDY_RELOAD_CMD=true CADDY_BIN=<stub>
set -euo pipefail
umask 077

SITE="vision.104-155-230-247.sslip.io"
CADDYFILE="${CADDYFILE:-/etc/caddy/Caddyfile}"
CADDY_BIN="${CADDY_BIN:-caddy}"
CADDY_RELOAD_CMD="${CADDY_RELOAD_CMD:-systemctl reload caddy}"

die() { echo "error: $*" >&2; exit 1; }
TMP=""; trap '[[ -n "$TMP" ]] && rm -f "$TMP"' EXIT
if [[ "$CADDYFILE" == "/etc/caddy/Caddyfile" && "$EUID" -ne 0 ]]; then die "run with sudo: sudo bash $0"; fi
[[ -f "$CADDYFILE" ]] || die "$CADDYFILE not found"

# awk: buffer comment/blank lines at depth 0; drop the buffered comments that directly precede the vision site
# line, then skip the site block. Exit 3 = site found more than once, 4 = not found.
remove_site() {
  awk -v site="$SITE" '
    function braces(line,   s, o, c) { s = line; sub(/(^|[ \t])#.*$/, "", s); o = gsub(/\{/, "{", s); c = gsub(/\}/, "}", s); return o - c }
    function flush() { for (i = 1; i <= n; i++) print buf[i]; n = 0 }
    BEGIN { depth = 0; skipping = 0; found = 0; n = 0 }
    {
      line = $0
      if (skipping) { depth += braces(line); if (depth == 0) skipping = 0; next }
      if (depth == 0 && line ~ /^[ \t]*#/) { buf[++n] = line; next }          # comment: decide later
      if (depth == 0 && line ~ /^[ \t]*$/) { flush(); buf[++n] = line; next }  # blank line ends a comment group
      if (depth == 0) {
        tmp = line; sub(/^[ \t]+/, "", tmp); k = split(tmp, parts, /[ \t,]+/); is_site = 0
        for (i = 1; i <= k; i++) if (parts[i] == site || parts[i] == "https://" site) is_site = 1
        if (is_site) {
          found++
          while (n > 0 && buf[n] ~ /^[ \t]*#/) n--                         # drop its comment lines
          flush()
          depth += braces(line); if (depth > 0) skipping = 1
          next
        }
      }
      flush(); print line; depth += braces(line)
    }
    END { flush(); if (found > 1) exit 3; if (found == 0) exit 4 }
  ' "$CADDYFILE"
}

TMP="$(mktemp "${TMPDIR:-/tmp}/vv-caddy.XXXXXX")"
set +e; remove_site > "$TMP"; rc=$?; set -e
case $rc in
  0) ;;
  3) die "site $SITE found more than once in $CADDYFILE; edit it by hand" ;;
  4) echo "vision site already removed from Caddy (nothing changed)"; exit 0 ;;
  *) die "could not edit $CADDYFILE" ;;
esac
# Remove trailing blank lines left at the end of the file.
sed -i -e :a -e '/^\n*$/{$d;N;ba' -e '}' "$TMP"

backup="${CADDYFILE}.bak-$(date +%Y%m%d-%H%M%S)"
[[ -e "$backup" ]] && backup="${backup}-$$"
cp -a "$CADDYFILE" "$backup" || die "could not back up $CADDYFILE"
cat "$TMP" > "$CADDYFILE"
if ! "$CADDY_BIN" validate --config "$CADDYFILE" --adapter caddyfile >/dev/null 2>&1; then
  cat "$backup" > "$CADDYFILE"
  die "the new Caddyfile did not validate; the backup was restored and nothing changed"
fi
if ! $CADDY_RELOAD_CMD >/dev/null 2>&1; then
  cat "$backup" > "$CADDYFILE"
  die "caddy reload failed; the backup was restored (Caddy keeps running the previous config)"
fi
echo "vision site removed from Caddy (backup: $backup)"
