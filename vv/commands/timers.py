"""Per-user timer and stopwatch state, kept in memory only (one timer and one stopwatch per user).

The page runs the visible countdown and plays the alert (static/commands.js); the server keeps the same state so
"how much time is left?" is answered by code. Nothing fires when no page is open.
"""
from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass
class Timer:
    seconds: int
    started: float          # monotonic time of the last (re)start
    left_at_start: float    # seconds left when last (re)started
    paused: bool = False

    def left(self, now: float) -> float:
        return self.left_at_start if self.paused else max(0.0, self.left_at_start - (now - self.started))


@dataclass
class Stopwatch:
    started: float | None = None
    elapsed: float = 0.0

    def value(self, now: float) -> float:
        return self.elapsed + (now - self.started if self.started is not None else 0.0)


class TimerBook:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.timers: dict[str, Timer] = {}
        self.stopwatches: dict[str, Stopwatch] = {}

    def timer(self, user: str) -> Timer | None:
        t = self.timers.get(user)
        if t is not None and t.left(self.clock()) <= 0:
            del self.timers[user]   # finished (the page already rang)
            return None
        return t

    def start(self, user: str, seconds: int) -> Timer:
        t = Timer(seconds, self.clock(), float(seconds))
        self.timers[user] = t
        return t

    def add(self, user: str, seconds: int) -> Timer:
        t = self.timer(user)
        if t is None:
            return self.start(user, seconds)
        now = self.clock()
        t.left_at_start, t.started = t.left(now) + seconds, now
        return t

    def pause(self, user: str) -> Timer | None:
        t = self.timer(user)
        if t is not None and not t.paused:
            t.left_at_start, t.paused = t.left(self.clock()), True
        return t

    def resume(self, user: str) -> Timer | None:
        t = self.timer(user)
        if t is not None and t.paused:
            t.started, t.paused = self.clock(), False
        return t

    def cancel(self, user: str) -> bool:
        return self.timers.pop(user, None) is not None

    def sw_start(self, user: str) -> Stopwatch:
        sw = self.stopwatches.setdefault(user, Stopwatch())
        if sw.started is None:
            sw.started = self.clock()
        return sw

    def sw_stop(self, user: str) -> float | None:
        sw = self.stopwatches.get(user)
        if sw is None:
            return None
        if sw.started is not None:
            sw.elapsed, sw.started = sw.value(self.clock()), None
        return sw.elapsed

    def sw_reset(self, user: str) -> None:
        self.stopwatches.pop(user, None)
