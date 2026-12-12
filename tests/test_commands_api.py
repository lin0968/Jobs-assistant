"""Integration (dec12): the assistant-command hook in /api/turn (fake assistant, no network)."""
from __future__ import annotations

import json

from conftest import login


def events(resp) -> list[dict]:
    assert resp.status_code == 200, resp.text
    return [json.loads(l) for l in resp.text.splitlines() if l.strip()]


def test_timer_command_in_turn(app_client):
    c, fake = app_client, app_client.fake
    assert login(c).status_code == 200
    n = len(fake.calls)
    ev = events(c.post("/api/turn", data={"text": "set a timer for 5 minutes", "speak": "0"}))
    cmd = [e for e in ev if e["type"] == "command"]
    assert cmd and cmd[0]["action"]["type"] == "timer" and cmd[0]["action"]["seconds"] == 300, ev
    assert ev[-1]["type"] == "done" and "5 minutes" in ev[-1]["text"]
    assert all("say" in call for call in fake.calls[n:])  # a fixed spoken line, no LLM call


def test_plain_question_still_goes_to_the_llm(app_client):
    c, fake = app_client, app_client.fake
    assert login(c).status_code == 200
    ev = events(c.post("/api/turn", data={"text": "What is this?", "speak": "0"}))
    assert not [e for e in ev if e["type"] == "command"] and fake.calls
