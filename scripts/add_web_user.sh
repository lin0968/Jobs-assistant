#!/usr/bin/env bash
# Manage the login users of the vision-voice page (in-app login). NO sudo needed: the users file belongs to
# you (data/users.json, mode 0600, not in git). The running service re-reads the file automatically.
# Inside a RunPod pod you are root and that is expected: root is allowed when RUNPOD_POD_ID is set (sudo on the
# Google Cloud VM resets the environment, so it is still refused there). On the RunPod network volume the
# 0600 mode is not enforced (the filesystem ignores chmod), see docs/RUNPOD.md.
#
#   bash scripts/add_web_user.sh                      add a user, or change an existing user's password
#   bash scripts/add_web_user.sh --remove <username>  remove a user (the last user cannot be removed)
#   bash scripts/add_web_user.sh --list               list usernames
#   bash scripts/add_web_user.sh --check <username>   check a password (hidden) against the users file
#
# Passwords are read hidden (twice when setting), at least 10 characters, and passed to the hashing helper
# on stdin: never on a command line, never logged, never printed. Removing a user also ends that user's open
# sessions: the service checks the users file on every request.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
PY=".venv/bin/python"
CLI="scripts/users_cli.py"
MIN_PASSWORD=10

die() { echo "error: $*" >&2; exit 1; }
[[ "$EUID" -ne 0 || -n "${RUNPOD_POD_ID:-}" ]] || die "do not run this with sudo; run it as your own user"
[[ -x "$PY" ]] || die "$PY not found (run from the vision-voice project)"
valid_username() { [[ "$1" =~ ^[A-Za-z0-9]{1,32}$ ]]; }

case "${1:-}" in
  --list)
    "$PY" -I "$CLI" list
    ;;
  --remove)
    [[ $# -eq 2 ]] || die "usage: bash $0 --remove <username>"
    valid_username "$2" || die "username must be 1-32 letters or digits"
    "$PY" -I "$CLI" remove "$2" >/dev/null
    echo "user $2 removed"
    ;;
  --check)
    [[ $# -eq 2 ]] || die "usage: bash $0 --check <username>"
    valid_username "$2" || die "username must be 1-32 letters or digits"
    read -r -s -p "Password for $2: " pw; echo >&2
    if printf '%s' "$pw" | "$PY" -I "$CLI" check "$2" >/dev/null; then unset pw; echo "password OK"
    else rc=$?; unset pw; [[ $rc -eq 1 ]] && die "wrong password"; exit $rc; fi
    ;;
  "")
    read -r -p "Username (letters/digits): " name
    valid_username "$name" || die "username must be 1-32 letters or digits"
    read -r -s -p "Password (at least $MIN_PASSWORD characters): " pw1; echo >&2
    read -r -s -p "Password again: " pw2; echo >&2
    [[ "$pw1" == "$pw2" ]] || { unset pw1 pw2; die "the passwords do not match"; }
    unset pw2
    [[ ${#pw1} -ge $MIN_PASSWORD ]] || { unset pw1; die "the password must have at least $MIN_PASSWORD characters"; }
    # printf is a shell builtin: the password never appears in a process list; it reaches Python on stdin.
    result="$(printf '%s' "$pw1" | "$PY" -I "$CLI" set "$name")" || { unset pw1; exit 1; }
    unset pw1
    echo "user $name $result"
    ;;
  *)
    die "usage: bash $0 | --remove <username> | --list | --check <username>"
    ;;
esac
