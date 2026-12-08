"""Server clock in Taiwan time, for the system prompt (the model has no clock of its own).

The time always comes from the server (never the browser) and is always Asia/Taipei. Taiwan has no
daylight saving time, so if the tz database is missing a fixed UTC+8 zone is used instead.
Tests replace the module-level `_now` hook (or pass `clock=` / `now=`).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Asia/Taipei")
except Exception:  # noqa: BLE001  (ZoneInfoNotFoundError, or no tz database at all)
    TZ = timezone(timedelta(hours=8), "Asia/Taipei")

WEEKDAYS_EN = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS_EN = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
             "October", "November", "December")
WEEKDAYS_ZH = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")


def _system_now() -> datetime:
    return datetime.now(timezone.utc)


_now: Callable[[], datetime] = _system_now  # replaced in tests


def now_taipei(clock: Callable[[], datetime] | None = None) -> datetime:
    """Current time in Asia/Taipei. `clock` returns an aware datetime (naive values are taken as UTC)."""
    t = (clock or _now)()
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(TZ)


def format_zh(t: datetime) -> str:
    """e.g. 2026年12月8日 星期二 上午9:15 (12-hour, 上午 before noon, 下午 from noon; 12:05 -> 下午12:05)."""
    half = "上午" if t.hour < 12 else "下午"
    h12 = t.hour % 12 or 12
    return f"{t.year}年{t.month}月{t.day}日 {WEEKDAYS_ZH[t.weekday()]} {half}{h12}:{t.minute:02d}"


def format_en(t: datetime) -> str:
    """e.g. Tuesday, 8 December 2026, 09:15 (24-hour)."""
    return f"{WEEKDAYS_EN[t.weekday()]}, {t.day} {MONTHS_EN[t.month - 1]} {t.year}, {t.hour:02d}:{t.minute:02d}"


def time_context(now: datetime | None = None) -> str:
    """One sentence for the system prompt (starts with a space so it can be appended)."""
    t = now_taipei(lambda: now) if now is not None else now_taipei()
    return (f" Current date and time in Taiwan (Asia/Taipei, UTC+8): {format_en(t)} ({format_zh(t)}). "
            "Use this when asked about the date, day of the week or time.")
