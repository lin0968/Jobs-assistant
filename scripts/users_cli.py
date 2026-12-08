"""Users file helper for scripts/add_web_user.sh (passwords arrive on stdin, never as arguments).

    users_cli.py set <name>      read password from stdin; add or update; prints "added" / "updated"
    users_cli.py remove <name>   prints "removed" (refuses to remove the last user)
    users_cli.py list            usernames, one per line
    users_cli.py check <name>    read password from stdin; prints "ok" / "wrong" (exit 0 / 1)

File: $VV_USERS_FILE or data/users.json. Writes are atomic (temp file + rename), mode 0600, and a
timestamped backup of the previous file is kept next to it (also 0600). Errors: one line on stderr, exit 2.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vv.auth import USERNAME_RE, UserStore  # noqa: E402
from vv.config import CONFIG  # noqa: E402
from vv.userfile import MIN_PASSWORD, NEW_HASH_COST, hash_password, locked, password_problem, save_users  # noqa: E402,F401


def fail(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(2)


def load(path: Path) -> dict:
    if not path.exists():
        return {"version": 1, "users": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data.setdefault("users", {})
        return data
    except (OSError, ValueError):
        fail(f"cannot read {path}")


def save(path: Path, data: dict) -> None:
    save_users(path, data)


def read_password() -> bytes:
    pw = sys.stdin.buffer.read()
    if pw.endswith(b"\n"):
        pw = pw[:-1]
    return pw


def main() -> None:
    path = Path(os.environ.get("VV_USERS_FILE", str(CONFIG.users_file)))
    if len(sys.argv) < 2:
        fail("usage: users_cli.py set|remove|check <name> | list")
    cmd, name = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "")
    if cmd in ("set", "remove", "check") and not USERNAME_RE.match(name):
        fail("username must be 1-32 letters or digits")
    if cmd == "list":
        for n in sorted(load(path)["users"]):
            print(n)
    elif cmd == "set":
        pw = read_password()
        problem = password_problem(pw)
        if problem:
            fail(problem)
        h = hash_password(pw)
        with locked(path):  # same lock as the in-app password change (vv/account.py)
            data = load(path)
            existed = name in data["users"]
            data["users"][name] = {"hash": h}
            save(path, data)
        print("updated" if existed else "added")
    elif cmd == "remove":
        with locked(path):
            data = load(path)
            if name not in data["users"]:
                fail(f"user {name} does not exist")
            if len(data["users"]) <= 1:
                fail("cannot remove the last user (nobody could log in)")
            del data["users"][name]
            save(path, data)
        print("removed")
    elif cmd == "check":
        pw = read_password().decode("utf-8", "replace")
        if name not in load(path)["users"]:
            fail(f"user {name} does not exist")
        ok = UserStore(path).verify(name, pw)  # same code path as the web login
        print("ok" if ok else "wrong")
        sys.exit(0 if ok else 1)
    else:
        fail(f"unknown command {cmd}")


if __name__ == "__main__":
    main()
