"""Per-user reminders and lists, stored as one small JSON file per user (<data dir>/lists/<user>.json, mode 0600,
file-locked for read-modify-write). Text only, written only when the user asks. Reminders here are a to-do list:
they are read out in the briefing; nothing fires on its own (timed alerts are timers, and only while a page is open).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..auth import USERNAME_RE
from ..userfile import atomic_write_json, locked

MAX_ITEMS = 100
MAX_CHARS = 120


class ListStore:
    def __init__(self, data_dir: Path | str):
        self.dir = Path(data_dir) / "lists"

    def _path(self, user: str) -> Path:
        if not re.fullmatch(USERNAME_RE, user or ""):
            raise ValueError("bad user name")
        return self.dir / f"{user}.json"

    def _load(self, p: Path) -> dict:
        try:
            data = json.loads(p.read_text("utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def items(self, user: str, name: str) -> list[str]:
        return list(self._load(self._path(user)).get(name, []))

    def add(self, user: str, name: str, item: str) -> list[str]:
        item = item.strip()[:MAX_CHARS]
        p = self._path(user)
        with locked(p):
            data = self._load(p)
            lst = data.setdefault(name, [])
            if item and item not in lst and len(lst) < MAX_ITEMS:
                lst.append(item)
            atomic_write_json(p, data)
            return list(lst)

    def remove(self, user: str, name: str, item: str) -> bool:
        p = self._path(user)
        with locked(p):
            data = self._load(p)
            lst = data.get(name, [])
            if item not in lst:
                return False
            lst.remove(item)
            atomic_write_json(p, data)
            return True

    def clear(self, user: str, name: str) -> int:
        p = self._path(user)
        with locked(p):
            data = self._load(p)
            n = len(data.pop(name, []))
            atomic_write_json(p, data)
            return n
