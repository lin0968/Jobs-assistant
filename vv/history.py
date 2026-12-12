"""Per-user conversation history (opt-in, OFF by default, text only).

Layout under the data dir (vv.account.data_dir_for, VV_DATA_DIR in tests):
  history/<user>/settings.json      {"version": 1, "enabled": false, "retention_days": 30}
  history/<user>/<yyyymmdd>.jsonl   one line per message {ts_utc, conv_id, role, text, lang}
  history/<user>/.lock              fcntl lock file (all reads/writes of that user hold it)

Privacy rules (docs/HISTORY_MEMORY.md):
- Nothing is written unless the user switched history on.
- Text only: never audio or images. A turn that came with an image is stored as "[image] <text>".
- Retention 7 / 30 / 90 days (default 30); prune() deletes older day files.
- Per-user only: every function takes the logged-in user's name; there is no "list all users" helper.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import secrets
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

RETENTION_CHOICES = (7, 30, 90)
DEFAULT_RETENTION = 30
MAX_TEXT = 4000                 # characters per stored message
MAX_USER_BYTES = 5 * 1024 * 1024  # hard cap per user: the oldest day files are dropped first
IMAGE_MARK = "[image]"
CONTINUE_TURNS = 6              # turn pairs loaded by "continue" (CONFIG.history_turns)

_USER_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@-]{0,63}$")
_CONV_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_DAY_RE = re.compile(r"^(\d{8})\.jsonl$")


def valid_conv_id(conv_id: str) -> bool:
    return bool(_CONV_RE.match(conv_id or ""))


def new_conv_id() -> str:
    return time.strftime("%Y%m%d%H%M%S", time.gmtime()) + "-" + secrets.token_hex(4)


def session_conv_id(sess) -> str:
    """The conversation id of a login session (created lazily; cleared on New chat via reset_conv)."""
    cid = getattr(sess, "conv_id", None)
    if not cid:
        cid = new_conv_id()
        setattr(sess, "conv_id", cid)
    return cid


def reset_conv(sess) -> None:
    setattr(sess, "conv_id", None)


class HistoryStore:
    def __init__(self, data_dir: Path | str):
        self.root = Path(data_dir) / "history"

    # ------------------------------------------------------------ paths and locking
    def _dir(self, user: str) -> Path:
        if not _USER_RE.match(user or "") or ".." in user:
            raise ValueError("bad user name")
        return self.root / user

    @contextmanager
    def _locked(self, user: str) -> Iterator[Path]:
        d = self._dir(user)
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(d / ".lock", "a") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            try:
                yield d
            finally:
                fcntl.flock(lf, fcntl.LOCK_UN)

    def _days(self, d: Path) -> list[Path]:
        if not d.is_dir():
            return []
        return sorted(p for p in d.iterdir() if _DAY_RE.match(p.name))

    @staticmethod
    def _read(p: Path) -> list[dict]:
        out = []
        try:
            with open(p, encoding="utf-8") as f:
                for line in f:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        continue  # a torn line (crash mid-write) is skipped
        except FileNotFoundError:
            pass
        return out

    @staticmethod
    def _write_atomic(p: Path, rows: list[dict]) -> None:
        if not rows:
            p.unlink(missing_ok=True)
            return
        tmp = p.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)

    # ------------------------------------------------------------ settings
    def get_settings(self, user: str) -> dict:
        p = self._dir(user) / "settings.json"
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        days = data.get("retention_days")
        return {"enabled": data.get("enabled") is True,
                "retention_days": days if days in RETENTION_CHOICES else DEFAULT_RETENTION}

    def set_settings(self, user: str, enabled: bool | None = None, retention_days: int | None = None) -> dict:
        if retention_days is not None and retention_days not in RETENTION_CHOICES:
            raise ValueError("retention_days must be 7, 30 or 90")
        with self._locked(user) as d:
            cur = self.get_settings(user)
            if enabled is not None:
                cur["enabled"] = bool(enabled)
            if retention_days is not None:
                cur["retention_days"] = retention_days
            tmp = d / "settings.json.tmp"
            tmp.write_text(json.dumps({"version": 1, **cur}), encoding="utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, d / "settings.json")
        if retention_days is not None:
            self.prune(user)
        return cur

    def enabled(self, user: str) -> bool:
        try:
            return self.get_settings(user)["enabled"]
        except ValueError:
            return False

    # ------------------------------------------------------------ writing
    def append_turn(self, user: str, conv_id: str, user_text: str, reply: str, lang: str = "",
                    image: bool = False, now: float | None = None) -> bool:
        """Store one user/assistant pair if the user opted in. Returns True when written."""
        if not self.enabled(user) or not valid_conv_id(conv_id) or not user_text or not reply:
            return False
        t = time.time() if now is None else now
        u = user_text.strip()[:MAX_TEXT]
        if image:
            u = f"{IMAGE_MARK} {u}".strip()
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
        rows = [{"ts_utc": ts, "conv_id": conv_id, "role": "user", "text": u, "lang": lang or ""},
                {"ts_utc": ts, "conv_id": conv_id, "role": "assistant", "text": reply.strip()[:MAX_TEXT],
                 "lang": lang or ""}]
        with self._locked(user) as d:
            p = d / (time.strftime("%Y%m%d", time.gmtime(t)) + ".jsonl")
            fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
            self._cap(d)
        return True

    def _cap(self, d: Path) -> None:
        days = self._days(d)
        total = sum(p.stat().st_size for p in days)
        while days and total > MAX_USER_BYTES and len(days) > 1:
            p = days.pop(0)
            total -= p.stat().st_size
            p.unlink(missing_ok=True)

    # ------------------------------------------------------------ pruning
    def prune(self, user: str, now: float | None = None) -> int:
        """Delete day files older than the user's retention. Returns the number of files removed."""
        keep = self.get_settings(user)["retention_days"]
        t = time.time() if now is None else now
        cutoff = time.strftime("%Y%m%d", time.gmtime(t - keep * 86400))
        n = 0
        with self._locked(user) as d:
            for p in self._days(d):
                if _DAY_RE.match(p.name).group(1) < cutoff:
                    p.unlink(missing_ok=True)
                    n += 1
        return n

    def prune_all(self, now: float | None = None) -> int:
        """Maintenance loop: apply each user's retention. Never returns or prints any content."""
        if not self.root.is_dir():
            return 0
        n = 0
        for d in self.root.iterdir():
            if d.is_dir() and _USER_RE.match(d.name):
                n += self.prune(d.name, now)
        return n

    # ------------------------------------------------------------ reading (own user only)
    def _all(self, user: str) -> list[dict]:
        with self._locked(user) as d:
            rows = []
            for p in self._days(d):
                rows += self._read(p)
        return rows

    def list_conversations(self, user: str, limit: int = 50, before: str | None = None,
                           q: str | None = None) -> list[dict]:
        convs: dict[str, dict] = {}
        for r in self._all(user):
            c = convs.setdefault(r.get("conv_id", ""), {"id": r.get("conv_id", ""), "started_utc": r["ts_utc"],
                                                       "last_utc": r["ts_utc"], "first": "", "turns": 0,
                                                       "_text": []})
            c["last_utc"] = r["ts_utc"]
            if r.get("role") == "user":
                c["turns"] += 1
                if not c["first"]:
                    c["first"] = r.get("text", "")[:120]
            if q:
                c["_text"].append(r.get("text", ""))
        out = sorted(convs.values(), key=lambda c: c["last_utc"], reverse=True)
        if before:
            out = [c for c in out if c["last_utc"] < before]
        if q:
            ql = q.lower()
            out = [c for c in out if any(ql in t.lower() for t in c["_text"])]
        for c in out:
            del c["_text"]
        return out[:max(1, min(limit, 500))]

    def get_conversation(self, user: str, conv_id: str) -> list[dict]:
        if not valid_conv_id(conv_id):
            return []
        return [r for r in self._all(user) if r.get("conv_id") == conv_id]

    def last_turns(self, user: str, conv_id: str, pairs: int = CONTINUE_TURNS) -> list[tuple[str, str]]:
        """(role, text) of the last `pairs` user/assistant pairs, for "Continue this conversation"."""
        rows = self.get_conversation(user, conv_id)
        return [(r["role"], r["text"]) for r in rows[-2 * pairs:]] if pairs > 0 else []

    def export(self, user: str) -> list[dict]:
        return self._all(user)

    # ------------------------------------------------------------ deleting
    def delete_conversation(self, user: str, conv_id: str) -> int:
        if not valid_conv_id(conv_id):
            return 0
        n = 0
        with self._locked(user) as d:
            for p in self._days(d):
                rows = self._read(p)
                keep = [r for r in rows if r.get("conv_id") != conv_id]
                if len(keep) != len(rows):
                    n += len(rows) - len(keep)
                    self._write_atomic(p, keep)
        return n

    def delete_all(self, user: str) -> int:
        n = 0
        with self._locked(user) as d:
            for p in self._days(d):
                p.unlink(missing_ok=True)
                n += 1
        return n
