"""Server clock (vv/clock.py) and the time context in the vision prompt (GPU-free: fake processor)."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import vv.clock as clock  # noqa: E402
from vv.config import CONFIG  # noqa: E402
from vv.llm import SYSTEM_PROMPT, Turn, VisionLLM  # noqa: E402

UTC = timezone.utc


class FakeProcessor:
    def __init__(self):
        self.calls: list[list[dict]] = []

    def apply_chat_template(self, msgs, tokenize=False, add_generation_prompt=True, **kw):
        self.calls.append(msgs)
        return "\n".join(f"<{m['role']}>" + " ".join(c.get("text", "<image>") for c in m["content"]) for m in msgs)


@pytest.fixture
def llm():
    m = VisionLLM(CONFIG)
    m._processor = FakeProcessor()
    return m


@pytest.fixture
def fixed_now(monkeypatch):
    t = [datetime(2026, 12, 8, 1, 15, tzinfo=UTC)]  # 09:15 in Taipei
    monkeypatch.setattr(clock, "_now", lambda: t[0])
    return t


def test_timezone_offset_is_plus_8():
    t = clock.now_taipei(lambda: datetime(2026, 7, 1, 0, 0, tzinfo=UTC))
    assert t.utcoffset() == timedelta(hours=8)
    t = clock.now_taipei(lambda: datetime(2026, 1, 1, 0, 0, tzinfo=UTC))  # no DST in Taiwan
    assert t.utcoffset() == timedelta(hours=8)


def test_contract_example(fixed_now):
    assert clock.time_context() == (
        " Current date and time in Taiwan (Asia/Taipei, UTC+8): Tuesday, 8 December 2026, 09:15 "
        "(2026年12月8日 星期二 上午9:15). Use this when asked about the date, day of the week or time.")


def test_utc_evening_is_next_day_in_taipei():
    # 2026-12-31 20:30 UTC = 2027-01-01 04:30 Taipei (Friday)
    ctx = clock.time_context(datetime(2026, 12, 31, 20, 30, tzinfo=UTC))
    assert "Friday, 1 January 2027, 04:30" in ctx
    assert "2027年1月1日 星期五 上午4:30" in ctx


def test_naive_clock_is_utc():
    assert clock.now_taipei(lambda: datetime(2026, 12, 8, 16, 0)).day == 9


@pytest.mark.parametrize("utc,en,zh", [
    (datetime(2026, 12, 6, 4, 5, tzinfo=UTC), "Sunday, 6 December 2026, 12:05", "2026年12月6日 星期日 下午12:05"),
    (datetime(2026, 12, 7, 15, 59, tzinfo=UTC), "Monday, 7 December 2026, 23:59", "2026年12月7日 星期一 下午11:59"),
    (datetime(2026, 12, 7, 16, 0, tzinfo=UTC), "Tuesday, 8 December 2026, 00:00", "2026年12月8日 星期二 上午12:00"),
    (datetime(2026, 12, 12, 2, 0, tzinfo=UTC), "Saturday, 12 December 2026, 10:00", "2026年12月12日 星期六 上午10:00"),
])
def test_weekdays_and_halves(utc, en, zh):
    ctx = clock.time_context(utc)
    assert en in ctx and zh in ctx


def test_fixed_offset_fallback_matches():
    fixed = timezone(timedelta(hours=8))
    utc = datetime(2026, 3, 1, 18, 0, tzinfo=UTC)
    assert utc.astimezone(clock.TZ).replace(tzinfo=None) == utc.astimezone(fixed).replace(tzinfo=None)


def test_build_prompt_has_time_context_every_call(llm, fixed_now):
    llm.build_prompt("hello", [], False, "en")
    fixed_now[0] = datetime(2026, 12, 8, 2, 40, tzinfo=UTC)  # 10:40 Taipei
    llm.build_prompt("hello again", [Turn("user", "hello"), Turn("assistant", "hi")], True, "zh")
    first, second = llm._processor.calls
    sys1, sys2 = first[0]["content"][0]["text"], second[0]["content"][0]["text"]
    assert sys1.startswith(SYSTEM_PROMPT) and "09:15" in sys1 and "上午9:15" in sys1
    assert "10:40" in sys2 and "上午10:40" in sys2 and "09:15" not in sys2
    assert second[0]["role"] == "system" and first[-1]["content"][-1]["text"] == "hello"


def test_text_prompt_unchanged(llm, fixed_now):
    llm.build_text_prompt("classify", "play a song")
    assert llm._processor.calls[0][0]["content"][0]["text"] == "classify"


@pytest.mark.parametrize("question", ["what time is it", "今天幾號", "星期幾", "What day is it today?"])
def test_time_questions_reach_prompt_with_correct_date(llm, monkeypatch, question):
    # 2026-12-09 17:45 UTC = Thursday 10 December 2026, 01:45 in Taipei
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 9, 17, 45, tzinfo=UTC))
    prompt = llm.build_prompt(question, [], False, None)
    assert question in prompt
    assert "Thursday, 10 December 2026, 01:45" in prompt
    assert "2026年12月10日 星期四 上午1:45" in prompt
    # the system message (with the time) comes before the question
    assert prompt.index("Thursday") < prompt.index(question)
