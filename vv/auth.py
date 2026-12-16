"""In-app login: users file (bcrypt hashes), in-memory sessions, and a failed-login rate limiter.

- Users live in a JSON file outside git (default data/users.json, mode 0600):
      {"version": 1, "users": {"<name>": {"hash": "$2a$14$..."}}}
  Hashes are standard bcrypt (the ones copied from Caddy's basic_auth work unchanged). The file is re-read
  when it changes, so adding/removing users needs no restart. Manage it with scripts/add_web_user.sh.
- Sessions are random 256-bit tokens kept only in memory (lost on restart), with an idle timeout and an
  absolute timeout. Each session also holds that user's text-only conversation history.
- Failed logins are limited per client IP (hard limit) and per username (exponential delay).
Nothing secret is logged: no passwords, hashes or tokens.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import re
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import bcrypt

log = logging.getLogger("vision-voice.auth")

USERNAME_RE = re.compile(r"^[A-Za-z0-9]{1,32}$")
_HASH_RE = re.compile(r"^\$2[aby]\$(\d{2})\$[./A-Za-z0-9]{53}$")


def now() -> float:  # replaced in tests to control the clock
    return time.time()


_OCTAL_ESC = re.compile(r"\\([0-7]{3})")


def _unescape_mount_field(field: str) -> str:
    """/proc/mounts writes space, tab, newline, '#' and backslash in a field as octal escapes (\\040, \\011,
    \\012, \\043, \\134); decode them."""
    return _OCTAL_ESC.sub(lambda m: chr(int(m.group(1), 8)), field)


def modes_ignored_by(path: Path, mounts_file: str = "/proc/mounts") -> str | None:
    """Name of the filesystem holding `path` if it is known to ignore chmod (the RunPod network volume is a
    MooseFS FUSE mount, "mfs#..."), else None."""
    try:
        target = str(Path(path).resolve())
        best = ("", "", "")
        with open(mounts_file, encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 3:
                    continue
                src, mnt, fstype = (_unescape_mount_field(p) for p in parts[:3])
                if (target == mnt or target.startswith(mnt.rstrip("/") + "/")) and len(mnt) >= len(best[1]):
                    best = (src, mnt, fstype)
    except OSError:
        return None
    src, mnt, fstype = best
    if fstype.startswith("fuse") and src.startswith("mfs#"):
        return f"the network volume {mnt} (MooseFS)"
    return None


class UserStore:
    """Reads the users file; re-reads it when its modification time or size changes."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._sig: tuple | None = None
        self._users: dict[str, bytes] = {}
        self._dummy = bcrypt.hashpw(b"dummy-password-for-timing", bcrypt.gensalt(12))
        self._fs_noted = False

    def _load(self) -> None:
        try:
            st = self.path.stat()
        except FileNotFoundError:
            self._users, self._sig = {}, None
            return
        sig = (st.st_mtime_ns, st.st_size, st.st_ino)
        if sig == self._sig:
            return
        if st.st_mode & 0o077:
            fs = modes_ignored_by(self.path)
            if fs is None:
                log.warning("users file %s is readable by group/others; run: chmod 600 %s", self.path, self.path)
            elif not self._fs_noted:
                self._fs_noted = True
                log.warning("users file %s is on %s, which ignores file modes (chmod has no effect); anyone "
                            "with a shell in this pod or access to the volume can read the hashes, see "
                            "docs/RUNPOD.md", self.path, fs)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            users = {}
            for name, rec in (data.get("users") or {}).items():
                h = str(rec.get("hash", ""))
                if USERNAME_RE.match(name) and _HASH_RE.match(h):
                    users[name] = h.encode()
                else:
                    log.warning("users file: skipping an invalid entry")
        except (OSError, ValueError, AttributeError):
            log.error("users file %s could not be read; keeping the previous users", self.path)
            return
        self._users, self._sig = users, sig
        # Unknown names are checked against a dummy hash with the highest cost in use, so a login attempt
        # takes the same time whether or not the user exists.
        cost = max([int(_HASH_RE.match(h.decode()).group(1)) for h in users.values()] or [12])
        if int(self._dummy[4:6]) != cost:
            self._dummy = bcrypt.hashpw(b"dummy-password-for-timing", bcrypt.gensalt(cost))

    def names(self) -> list[str]:
        with self._lock:
            self._load()
            return sorted(self._users)

    def verify(self, username: str, password: str) -> bool:
        """Constant work for unknown users; never raises on bad input."""
        with self._lock:
            self._load()
            h = self._users.get(username) if USERNAME_RE.match(username or "") else None
            dummy = self._dummy
        pw = (password or "").encode("utf-8")
        if len(pw) > 72:  # bcrypt limit (Caddy refuses such passwords too)
            pw = pw[:72]
            h = None
        try:
            ok = bcrypt.checkpw(pw, h or dummy)
        except ValueError:
            return False
        return ok and h is not None


@dataclass
class Session:
    token: str
    user: str
    created: float
    last_seen: float
    history: list = field(default_factory=list)
    kids: str | None = None  # Kids mode: id of the active child profile (vv/kids), None = normal mode
    kids_left: float = 0.0             # when a parent last left Kids mode: the child's voice does not switch it on again at once


class SessionStore:
    def __init__(self, idle_s: int, max_s: int, max_sessions: int = 1000):
        self.idle_s, self.max_s, self.max_sessions = idle_s, max_s, max_sessions
        self._d: dict[str, Session] = {}
        self._lock = threading.Lock()

    def _expired(self, s: Session, t: float) -> bool:
        return t - s.last_seen > self.idle_s or t - s.created > self.max_s

    def create(self, user: str) -> Session:
        t = now()
        with self._lock:
            for k in [k for k, s in self._d.items() if self._expired(s, t)]:
                del self._d[k]
            while len(self._d) >= self.max_sessions:  # drop the least recently used
                del self._d[min(self._d, key=lambda k: self._d[k].last_seen)]
            s = Session(secrets.token_urlsafe(32), user, t, t)
            self._d[s.token] = s
            return s

    def get(self, token: str | None, touch: bool = True) -> Session | None:
        if not token:
            return None
        t = now()
        with self._lock:
            s = self._d.get(token)
            if s is None:
                return None
            if self._expired(s, t):
                del self._d[token]
                return None
            if touch:
                s.last_seen = t
            return s

    def delete(self, token: str | None) -> None:
        with self._lock:
            self._d.pop(token or "", None)

    def delete_user(self, user: str, keep: str | None = None) -> int:
        """End all sessions of `user` except the token `keep` (e.g. the current one after a password change).
        Returns how many were ended."""
        with self._lock:
            gone = [k for k, s in self._d.items() if s.user == user and k != keep]
            for k in gone:
                del self._d[k]
            return len(gone)

    def __len__(self) -> int:
        return len(self._d)


class RateLimiter:
    """Failed-login limiter (security review M1).

    - Client keys ("ip:...") are hard-limited: at most `limit` failures within `window_s`; after that the key
      is blocked until the oldest failure leaves the window.
    - Account keys ("user:...") get an exponential delay instead of a hard lock, so nobody can lock a known
      account for 15 minutes: after n failures within the window (n >= 2) the next try must wait
      min(BACKOFF_CAP_S, 2 ** (n - 2)) seconds after the last failure (1, 2, 4, 8 ... 60 s). The first
      failure is free (one typo).
    """

    BACKOFF_CAP_S = 60.0
    BACKOFF_FREE = 1  # failures before the delay starts

    def __init__(self, limit: int = 5, window_s: int = 15 * 60):
        self.limit, self.window_s = limit, window_s
        self._f: dict[str, deque] = {}
        self._lock = threading.Lock()

    @classmethod
    def backoff_s(cls, failures: int) -> float:
        """Delay after `failures` failures of one account (0 while still free)."""
        n = failures - cls.BACKOFF_FREE
        if n <= 0:
            return 0.0
        return min(cls.BACKOFF_CAP_S, 2.0 ** min(n - 1, 16))

    def _prune(self, key: str, t: float) -> deque:
        q = self._f.get(key)
        if q is None:
            return deque()
        while q and t - q[0] > self.window_s:
            q.popleft()
        if not q:
            del self._f[key]
        return q

    def blocked(self, *keys: str) -> float:
        """Seconds until allowed again (0 if allowed)."""
        t = now()
        with self._lock:
            wait = 0.0
            for k in keys:
                q = self._prune(k, t)
                if not q:
                    continue
                if k.startswith("user:"):
                    wait = max(wait, self.backoff_s(len(q)) - (t - q[-1]))
                elif len(q) >= self.limit:
                    wait = max(wait, self.window_s - (t - q[0]))
            return wait

    def fail(self, *keys: str) -> None:
        t = now()
        with self._lock:
            for k in keys:
                self._prune(k, t)
                self._f.setdefault(k, deque()).append(t)
            if len(self._f) > 10000:  # bound memory
                for k in list(self._f)[:5000]:
                    del self._f[k]

    def clear(self, *keys: str) -> None:
        with self._lock:
            for k in keys:
                self._f.pop(k, None)


def client_address(direct: str, headers, trust_proxy: bool) -> str:
    """Client IP for the login rate limit (security review M1).

    - Without trust_proxy: the direct peer (uvicorn already applies X-Forwarded-For only for connections
      from 127.0.0.1, i.e. Caddy on the VM; see server.main()).
    - With trust_proxy (VV_TRUST_PROXY=1, RunPod): CF-Connecting-IP when it holds a public address. The
      RunPod proxy sits behind Cloudflare, and Cloudflare overwrites any client-supplied CF-Connecting-IP
      with the address that connected to its edge, so the value is the real client. Otherwise (header
      missing or not public) the right-most public X-Forwarded-For entry: entries further left can be set
      by the client itself. Without either, the direct peer.
    - Forging: a client can only forge CF-Connecting-IP if it reaches the app without passing Cloudflare
      (the pod's public TCP port mapping, if 7870 were exposed that way); docs/handoff/sec-ci.md describes the
      check. Even then the per-username delay still applies.
    """
    if not trust_proxy:
        return direct
    cf = headers.get("cf-connecting-ip", "").strip()
    if cf:
        try:
            ip = ipaddress.ip_address(cf)
            if ip.is_global:
                return str(ip)
        except ValueError:
            pass
    for part in reversed(headers.get("x-forwarded-for", "").split(",")):
        try:
            ip = ipaddress.ip_address(part.strip())
        except ValueError:
            continue
        if ip.is_global:
            return str(ip)
    return direct
