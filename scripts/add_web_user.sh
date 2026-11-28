#!/usr/bin/env bash
# Manage the login users of the vision-voice site in Caddy (basic_auth of vision.104-155-230-247.sslip.io).
#
#   sudo bash scripts/add_web_user.sh                     add a user, or change an existing user's password
#   sudo bash scripts/add_web_user.sh --remove <username> remove a user (the last user cannot be removed)
#   bash scripts/add_web_user.sh --list                   list usernames (no sudo needed: the file is readable)
#
# Only the basic_auth block inside the vision site block is changed; other sites are never touched.
# The password is read hidden (twice), passed to `caddy hash-password` on stdin (never on a command line,
# never logged). Before any change the Caddyfile is backed up with a timestamp; after the change it is
# validated, and Caddy is reloaded only if it is valid. Otherwise the backup is restored automatically.
#
# Testing only (sudo resets the environment, so these cannot be injected through sudo):
#   CADDYFILE=<copy>  CADDY_RELOAD_CMD=true  CADDY_BIN=<caddy or a stub>
set -euo pipefail
umask 077

SITE="vision.104-155-230-247.sslip.io"
CADDYFILE="${CADDYFILE:-/etc/caddy/Caddyfile}"
CADDY_BIN="${CADDY_BIN:-caddy}"
CADDY_RELOAD_CMD="${CADDY_RELOAD_CMD:-systemctl reload caddy}"
MIN_PASSWORD=10

die() { echo "error: $*" >&2; exit 1; }

TMP=""
cleanup() { [[ -n "$TMP" && -f "$TMP" ]] && rm -f "$TMP"; return 0; }
trap cleanup EXIT

# Rewrite the Caddyfile on stdout. Inputs via environment (not argv): ACTION=list|set|remove, AUTH_USER, AUTH_HASH.
# Exit codes: 0 ok, 3 site or basic_auth block not found, 4 user not found (remove), 5 last user (remove).
# For "set", prints "added" or "updated" on fd 3 (the result file descriptor).
edit_caddyfile() {
  awk -v site="$SITE" '
    function braces(line,   s, o, c) {           # net brace count, ignoring comments
      s = line; sub(/(^|[ \t])#.*$/, "", s)
      o = gsub(/\{/, "{", s); c = gsub(/\}/, "}", s)
      return o - c
    }
    BEGIN { action = ENVIRON["ACTION"]; user = ENVIRON["AUTH_USER"]; hash = ENVIRON["AUTH_HASH"]
            depth = 0; in_site = 0; in_auth = 0; found_site = 0; found_auth = 0; found_user = 0; nusers = 0 }
    {
      line = $0; skip = 0
      if (depth == 0 && !in_site && line !~ /^[ \t]*#/) {
        tmp = line; sub(/^[ \t]+/, "", tmp)
        n = split(tmp, parts, /[ \t,]+/)
        for (i = 1; i <= n; i++) if (parts[i] == site || parts[i] == "https://" site) { in_site = 1; found_site++; site_depth = 0 }
      } else if (in_site && !in_auth && line ~ /^[ \t]*basic_auth([ \t][^{]*)?\{[ \t]*$/) {
        in_auth = 1; found_auth++; auth_depth = depth + 1
      } else if (in_auth && depth == auth_depth && line !~ /^[ \t]*\}/ && line !~ /^[ \t]*(#.*)?$/) {
        # an account line: "<user> <hash>"
        tmp = line; sub(/^[ \t]+/, "", tmp); split(tmp, f, /[ \t]+/)
        indent = line; sub(/[^ \t].*$/, "", indent)
        nusers++
        if (action == "list") print f[1]
        if (f[1] == user) {
          found_user = 1
          if (action == "set") { line = indent user " " hash }
          if (action == "remove") skip = 1
        }
      }
      d = braces(line)
      if (in_auth && depth + d < auth_depth) {     # closing brace of basic_auth
        if (action == "set" && !found_user) {
          if (indent == "") { tmp = line; sub(/[^ \t].*$/, "", tmp); indent = tmp "\t" }
          if (action != "list") print indent user " " hash
        }
        in_auth = 0
      }
      depth += d
      if (in_site && depth == 0 && d < 0) in_site = 0
      if (action != "list" && !skip) print line
    }
    END {
      if (found_site != 1 || found_auth != 1) exit 3
      if (action == "remove" && !found_user) exit 4
      if (action == "remove" && nusers <= 1) exit 5
      if (action == "set") print (found_user ? "updated" : "added") > "/dev/fd/3"
    }
  ' "$CADDYFILE"
}

valid_username() { [[ "$1" =~ ^[A-Za-z0-9]{1,32}$ ]]; }

need_root() {
  if [[ "$CADDYFILE" == "/etc/caddy/Caddyfile" && "$EUID" -ne 0 ]]; then
    die "run with sudo: sudo bash $0 $*"
  fi
}

validate_and_reload() {   # $1 = backup file
  if ! "$CADDY_BIN" validate --config "$CADDYFILE" --adapter caddyfile >/dev/null 2>&1; then
    cat "$1" > "$CADDYFILE"
    die "the new Caddyfile did not validate; the backup was restored and nothing changed"
  fi
  if ! $CADDY_RELOAD_CMD >/dev/null 2>&1; then
    cat "$1" > "$CADDYFILE"
    die "caddy reload failed; the backup was restored (Caddy keeps running the previous config)"
  fi
}

apply_change() {   # writes the edited file in place (keeps owner and mode); $1 = result-word file
  local backup rc
  [[ -f "$CADDYFILE" ]] || die "$CADDYFILE not found"
  backup="${CADDYFILE}.bak-$(date +%Y%m%d-%H%M%S)"
  [[ -e "$backup" ]] && backup="${backup}-$$"
  cp -a "$CADDYFILE" "$backup" || die "could not back up $CADDYFILE"
  TMP="$(mktemp "${TMPDIR:-/tmp}/vv-caddy.XXXXXX")"
  set +e
  edit_caddyfile > "$TMP" 3> "$1"
  rc=$?
  set -e
  case $rc in
    0) ;;
    3) rm -f "$backup"; die "site $SITE or its basic_auth block was not found exactly once in $CADDYFILE" ;;
    4) rm -f "$backup"; die "user ${AUTH_USER} does not exist" ;;
    5) rm -f "$backup"; die "cannot remove the last user (the site would have no login)" ;;
    *) rm -f "$backup"; die "could not edit $CADDYFILE" ;;
  esac
  cat "$TMP" > "$CADDYFILE"
  validate_and_reload "$backup"
}

case "${1:-}" in
  --list)
    [[ -r "$CADDYFILE" ]] || die "cannot read $CADDYFILE"
    set +e; ACTION=list edit_caddyfile; rc=$?; set -e
    [[ $rc -eq 0 ]] || die "site $SITE or its basic_auth block was not found exactly once in $CADDYFILE"
    ;;
  --remove)
    [[ $# -eq 2 ]] || die "usage: sudo bash $0 --remove <username>"
    valid_username "$2" || die "username must be 1-32 letters or digits"
    need_root "$@"
    result="$(mktemp)"; trap 'cleanup; rm -f "$result"' EXIT
    ACTION=remove AUTH_USER="$2" AUTH_HASH="" apply_change "$result"
    echo "user $2 removed"
    ;;
  "")
    need_root
    command -v "$CADDY_BIN" >/dev/null || die "caddy not found"
    read -r -p "Username (letters/digits): " name
    valid_username "$name" || die "username must be 1-32 letters or digits"
    read -r -s -p "Password (at least $MIN_PASSWORD characters): " pw1; echo >&2
    read -r -s -p "Password again: " pw2; echo >&2
    [[ "$pw1" == "$pw2" ]] || { unset pw1 pw2; die "the passwords do not match"; }
    unset pw2
    [[ ${#pw1} -ge $MIN_PASSWORD ]] || { unset pw1; die "the password must have at least $MIN_PASSWORD characters"; }
    # printf is a shell builtin: the password never appears in a process list; it goes to caddy on stdin.
    hash="$(printf '%s' "$pw1" | "$CADDY_BIN" hash-password 2>/dev/null)" || { unset pw1; die "caddy hash-password failed"; }
    unset pw1
    [[ "$hash" =~ ^\$2[aby]\$[0-9]{2}\$[./A-Za-z0-9]{53}$ ]] || die "caddy hash-password returned an unexpected hash"
    result="$(mktemp)"; trap 'cleanup; rm -f "$result"' EXIT
    ACTION=set AUTH_USER="$name" AUTH_HASH="$hash" apply_change "$result"
    unset hash
    echo "user $name $(cat "$result")"
    ;;
  *)
    die "usage: sudo bash $0 | sudo bash $0 --remove <username> | bash $0 --list"
    ;;
esac
