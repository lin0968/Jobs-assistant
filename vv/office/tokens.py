"""WOPI access tokens: random, in memory only, each for one user and one file. A token dies IDLE_S after its last
renewal (the open editor's WebSocket renews it) and MAX_S after it was issued."""
from __future__ import annotations

import secrets
import time
from dataclasses import dataclass

IDLE_S = 30 * 60
MAX_S = 12 * 3600


@dataclass
class Grant:
    user: str
    file_id: str
    origin: str      # page origin: the only origin the editor exchanges postMessages with
    expires: float
    hard_end: float


class TokenStore:
    def __init__(self, clock=time.time):
        self._clock = clock
        self._g: dict[str, Grant] = {}

    def issue(self, user: str, file_id: str, origin: str = "") -> tuple[str, Grant]:
        t = self._clock()
        self._g = {k: g for k, g in self._g.items() if g.expires > t}
        token, g = secrets.token_urlsafe(32), Grant(user, file_id, origin, t + IDLE_S, t + MAX_S)
        self._g[token] = g
        return token, g

    def check(self, token: str, file_id: str) -> Grant | None:
        g = self._g.get(token or "")
        return g if g and g.file_id == file_id and g.expires > self._clock() else None

    def renew(self, user: str, file_id: str) -> None:
        t = self._clock()
        for g in self._g.values():
            if g.user == user and g.file_id == file_id and g.expires > t:
                g.expires = min(t + IDLE_S, g.hard_end)
