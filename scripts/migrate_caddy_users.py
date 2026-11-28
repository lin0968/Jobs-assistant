"""One-time migration: copy the login users (bcrypt hashes) of the vision site's basic_auth block in the
Caddyfile into the app's users file, so existing passwords keep working.

    .venv/bin/python scripts/migrate_caddy_users.py [--caddyfile /etc/caddy/Caddyfile]

Reads the Caddyfile (world-readable, no sudo). Only the basic_auth block inside the
vision.104-155-230-247.sslip.io site is used. Users already in the users file are kept unchanged.
Prints usernames only, never hashes. The users file is written with mode 0600.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.users_cli import load, save  # noqa: E402
from vv.auth import USERNAME_RE  # noqa: E402
from vv.config import CONFIG  # noqa: E402

SITE = "vision.104-155-230-247.sslip.io"
HASH_RE = re.compile(r"^\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}$")


def strip_comment(line: str) -> str:
    return re.sub(r"(^|\s)#.*$", "", line)


def vision_basic_auth_users(text: str) -> list[tuple[str, str]]:
    depth, in_site, in_auth, users, found = 0, False, False, [], 0
    for raw in text.splitlines():
        line = strip_comment(raw)
        toks = line.split()
        if depth == 0 and not in_site and (SITE in [t.rstrip(",") for t in toks] or f"https://{SITE}" in toks):
            in_site = True
        elif in_site and not in_auth and re.match(r"^\s*basic_auth(\s[^{]*)?\{\s*$", line):
            in_auth, auth_depth, found = True, depth + 1, found + 1
        elif in_auth and depth == auth_depth and toks and toks[0] != "}":
            if len(toks) >= 2:
                users.append((toks[0], toks[1]))
        d = line.count("{") - line.count("}")
        if in_auth and depth + d < auth_depth:
            in_auth = False
        depth += d
        if in_site and depth == 0 and d < 0:
            in_site = False
    if found != 1:
        raise SystemExit(f"error: expected exactly one basic_auth block in the {SITE} site, found {found}")
    return users


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--caddyfile", default="/etc/caddy/Caddyfile")
    a = ap.parse_args()
    path = Path(os.environ.get("VV_USERS_FILE", str(CONFIG.users_file)))
    users = vision_basic_auth_users(Path(a.caddyfile).read_text(encoding="utf-8"))
    data = load(path)
    added, kept = [], []
    for name, h in users:
        if not USERNAME_RE.match(name) or not HASH_RE.match(h):
            print("skipped an entry that is not '<letters/digits> <bcrypt hash>'", file=sys.stderr)
            continue
        if name in data["users"]:
            kept.append(name)
        else:
            data["users"][name] = {"hash": h}
            added.append(name)
    if added:
        save(path, data)
    if path.exists():
        os.chmod(path, 0o600)
    print(f"migrated: {', '.join(added) or '-'}; already present: {', '.join(kept) or '-'}; file: {path}")


if __name__ == "__main__":
    main()
