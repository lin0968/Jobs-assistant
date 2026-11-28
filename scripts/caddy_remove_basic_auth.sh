#!/usr/bin/env bash
# Remove Caddy's basic_auth from the vision site after the in-app login is live.
#
#   sudo bash scripts/caddy_remove_basic_auth.sh
#
# Safety:
# - Refuses to run unless the app on 127.0.0.1:7870 already answers "/" with a redirect to /login
#   (i.e. the in-app login is active), so the site is never left without a login.
# - Backs up /etc/caddy/Caddyfile with a timestamp, deletes ONLY the basic_auth { ... } block inside the
#   vision.104-155-230-247.sslip.io site, runs `caddy validate`, reloads Caddy only if valid, and restores
#   the backup automatically otherwise. Other sites are never touched.
# Prints one line: "basic_auth removed from <site>" (or "already removed"), or a plain error.
#
# Testing only (sudo resets the environment): CADDYFILE=<copy> CADDY_RELOAD_CMD=true CADDY_BIN=<stub> APP_URL=<url>
set -euo pipefail
umask 077

SITE="vision.104-155-230-247.sslip.io"
CADDYFILE="${CADDYFILE:-/etc/caddy/Caddyfile}"
CADDY_BIN="${CADDY_BIN:-caddy}"
CADDY_RELOAD_CMD="${CADDY_RELOAD_CMD:-systemctl reload caddy}"
APP_URL="${APP_URL:-http://127.0.0.1:7870}"

die() { echo "error: $*" >&2; exit 1; }
TMP=""; trap '[[ -n "$TMP" ]] && rm -f "$TMP"' EXIT

if [[ "$CADDYFILE" == "/etc/caddy/Caddyfile" && "$EUID" -ne 0 ]]; then
  die "run with sudo: sudo bash $0"
fi
[[ -f "$CADDYFILE" ]] || die "$CADDYFILE not found"

# 1. The in-app login must be active: "/" without a session redirects to /login.
read -r code location < <(curl -s -o /dev/null -m 10 -w '%{http_code} %{redirect_url}\n' "$APP_URL/" || echo "000 -")
if [[ "$code" != "303" || "$location" != */login ]]; then
  die "the in-app login is not active at $APP_URL (got HTTP $code); restart vision-voice with the new version first"
fi

# 2. Remove the basic_auth block of the vision site (awk prints the new file; exit 3 = site not found
#    exactly once, exit 4 = no basic_auth block in the site).
remove_block() {
  awk -v site="$SITE" '
    function braces(line,   s, o, c) { s = line; sub(/(^|[ \t])#.*$/, "", s); o = gsub(/\{/, "{", s); c = gsub(/\}/, "}", s); return o - c }
    BEGIN { depth = 0; in_site = 0; skipping = 0; found_site = 0; found_auth = 0 }
    {
      line = $0
      if (depth == 0 && !in_site && line !~ /^[ \t]*#/) {
        tmp = line; sub(/^[ \t]+/, "", tmp); n = split(tmp, parts, /[ \t,]+/)
        for (i = 1; i <= n; i++) if (parts[i] == site || parts[i] == "https://" site) { in_site = 1; found_site++ }
      } else if (in_site && !skipping && line ~ /^[ \t]*basic_auth([ \t][^{]*)?\{[ \t]*$/) {
        skipping = 1; found_auth++; auth_depth = depth + 1
      }
      d = braces(line)
      if (!skipping) print line
      depth += d
      if (skipping && depth < auth_depth) skipping = 0     # closing brace of basic_auth (also skipped)
      if (in_site && depth == 0 && d < 0) in_site = 0
    }
    END { if (found_site != 1) exit 3; if (found_auth == 0) exit 4 }
  ' "$CADDYFILE"
}

TMP="$(mktemp "${TMPDIR:-/tmp}/vv-caddy.XXXXXX")"
set +e; remove_block > "$TMP"; rc=$?; set -e
case $rc in
  0) ;;
  3) die "site $SITE not found exactly once in $CADDYFILE" ;;
  4) echo "basic_auth already removed from $SITE (nothing changed)"; exit 0 ;;
  *) die "could not edit $CADDYFILE" ;;
esac

backup="${CADDYFILE}.bak-$(date +%Y%m%d-%H%M%S)"
[[ -e "$backup" ]] && backup="${backup}-$$"
cp -a "$CADDYFILE" "$backup" || die "could not back up $CADDYFILE"
cat "$TMP" > "$CADDYFILE"

# 3. Validate; reload only if valid; otherwise restore.
if ! "$CADDY_BIN" validate --config "$CADDYFILE" --adapter caddyfile >/dev/null 2>&1; then
  cat "$backup" > "$CADDYFILE"
  die "the new Caddyfile did not validate; the backup was restored and nothing changed"
fi
if ! $CADDY_RELOAD_CMD >/dev/null 2>&1; then
  cat "$backup" > "$CADDYFILE"
  die "caddy reload failed; the backup was restored (Caddy keeps running the previous config)"
fi
echo "basic_auth removed from $SITE (backup: $backup)"
