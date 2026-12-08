"""Shared helpers for writing the users file (scripts/users_cli.py and the in-app password change in
vv/account.py): password rules, bcrypt hashing, an exclusive lock and an atomic write with a backup.

- Lock: fcntl.flock on "<users_file>.lock" (a separate file, so the atomic rename does not drop the lock).
- Write: temp file + fsync + rename, mode 0600; the previous file is kept as "<name>.bak-<yyyymmdd-HHMMSS>" (0600).
Nothing here logs or prints passwords or hashes.
"""
from __future__ import annotations

import fcntl
import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import bcrypt

NEW_HASH_COST = 12  # ~0.3 s per login check; hashes migrated from Caddy keep their cost (14)
MIN_PASSWORD = 10   # characters (scripts/add_web_user.sh)
MAX_PASSWORD_BYTES = 72  # bcrypt limit


def password_problem(pw: bytes) -> str | None:
    """English reason why `pw` (UTF-8 bytes) is not acceptable as a new password, or None."""
    if len(pw.decode("utf-8", "replace")) < MIN_PASSWORD:
        return f"the password must have at least {MIN_PASSWORD} characters"
    if len(pw) > MAX_PASSWORD_BYTES:
        return f"the password must be at most {MAX_PASSWORD_BYTES} bytes (bcrypt limit)"
    return None


def hash_password(pw: bytes) -> str:
    return bcrypt.hashpw(pw, bcrypt.gensalt(NEW_HASH_COST)).decode()


@contextmanager
def locked(path: Path) -> Iterator[None]:
    """Exclusive lock for read-modify-write of `path` (blocks until free)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(f"{path}.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def atomic_write_json(path: Path, data: dict, backup: bool = False, prefix: str = ".tmp.") -> None:
    """Write `data` as JSON to `path` atomically (mode 0600); with backup=True keep a timestamped copy of
    the previous file next to it (also 0600)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.exists():
        bak = path.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        if bak.exists():
            bak = bak.with_name(f"{bak.name}-{os.getpid()}")
        n = 0
        while bak.exists():  # several writes in the same second from one process
            n += 1
            bak = bak.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}-{n}")
        fd = os.open(bak, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(path.read_bytes())
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=prefix, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def save_users(path: Path, data: dict) -> None:
    """Atomic users-file write with a timestamped backup (the users_cli.py behaviour)."""
    atomic_write_json(path, data, backup=True, prefix=".users.")


def load_users(path: Path) -> dict:
    """Parsed users file ({"version": 1, "users": {}} when missing). Raises OSError/ValueError if unreadable."""
    path = Path(path)
    if not path.exists():
        return {"version": 1, "users": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("users file is not a JSON object")
    data.setdefault("users", {})
    return data
