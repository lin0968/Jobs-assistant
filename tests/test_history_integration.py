"""History/memory wired into vv/server.py (docs/handoff/data-history.patch). Skipped until the patch is applied."""
from __future__ import annotations

import json
import logging

import pytest

import vv.server as server
from conftest import Event, login, wav_bytes  # noqa: F401
from vv.history import HistoryStore
from vv.memory import MemoryStore

pytestmark = pytest.mark.skipif(not hasattr(server, "make_history_router"),
                                reason="data-history server patch not applied yet")


def _turn(c, **data):
    r = c.post("/api/turn", data={"speak": "0", **data})
    assert r.status_code == 200, r.text
    return [json.loads(x) for x in r.text.splitlines() if x]


def test_history_off_by_default_then_stored(app_client, users_file):
    c = app_client
    assert login(c).status_code == 200
    _turn(c, text="hello there")
    assert HistoryStore(users_file.parent).list_conversations("alice") == []
    assert c.post("/api/history/settings", json={"enabled": True}).status_code == 200
    _turn(c, text="second turn")
    convs = c.get("/api/history").json()["conversations"]
    assert len(convs) == 1 and convs[0]["first"] == "second turn"
    c.post("/api/reset")
    _turn(c, text="new chat")
    assert len(c.get("/api/history").json()["conversations"]) == 2
    # bob sees nothing of alice's
    c.post("/api/logout")
    login(c, "bob")
    assert c.get("/api/history").json()["conversations"] == []


def test_memory_command_and_prompt_injection(app_client, users_file, monkeypatch):
    c = app_client
    login(c)
    seen = {}

    async def reply(text, image, history, speak=True, t0=None, language=None, memory=""):
        seen["memory"] = memory
        yield Event("done", text="ok", timings={"first_token_s": 0.1, "total_s": 0.2})

    monkeypatch.setattr(c.fake, "reply", reply)
    c.post("/api/memory/settings", json={"enabled": True})
    ev = _turn(c, text="remember that I like jazz")
    assert ev[-1]["type"] == "done" and ev[-1]["text"] == "OK, I'll remember: I like jazz"
    assert MemoryStore(users_file.parent).get("alice")["items"][0]["text"] == "I like jazz"
    _turn(c, text="how are you")
    assert "I like jazz" in seen["memory"]


def test_turn_log_has_content_free_metrics(app_client, caplog):
    c = app_client
    login(c)
    with caplog.at_level(logging.INFO, logger="vision-voice"):
        r = c.post("/api/turn", data={"speak": "0"}, files={"audio": ("a.webm", wav_bytes(), "audio/webm")},
                   headers={"user-agent": "Mozilla/5.0 (iPhone) Mobile"})
        assert r.status_code == 200
    line = next(m for m in caplog.messages if m.startswith("turn:"))
    assert "asr_s=0.01" in line and "audio_fmt=wav" in line and "client=mobile" in line and "music=0" in line
    assert "hello" not in line    # no transcript text in the log
