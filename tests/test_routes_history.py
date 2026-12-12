"""vv/routes_history.py on a minimal app: per-user only, settings, delete, continue, memory CRUD."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from vv.history import HistoryStore
from vv.routes_history import make_history_router


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("VV_USERS_FILE", str(tmp_path / "users.json"))
    sessions = {"ta": SimpleNamespace(user="alice", history=[]), "tb": SimpleNamespace(user="bob", history=[])}

    def get_session(request: Request):
        s = sessions.get(request.headers.get("x-test-token", ""))
        if s is None:
            raise HTTPException(401, "Please log in.")
        return s

    app = FastAPI()
    app.include_router(make_history_router(get_session, lambda: tmp_path))
    c = TestClient(app)
    c.headers.update({"x-test-token": "ta"})
    return SimpleNamespace(c=c, sessions=sessions, store=HistoryStore(tmp_path))


def test_requires_session(env):
    assert env.c.get("/api/history", headers={"x-test-token": "nope"}).status_code == 401
    assert env.c.get("/api/memory", headers={"x-test-token": ""}).status_code == 401


def test_history_settings_list_delete(env):
    r = env.c.get("/api/history").json()
    assert r == {"settings": {"enabled": False, "retention_days": 30}, "conversations": []}
    assert env.c.post("/api/history/settings", json={"retention_days": 14}).status_code == 400
    assert env.c.post("/api/history/settings", json={"enabled": "yes"}).status_code == 400
    assert env.c.post("/api/history/settings", json={"enabled": True, "retention_days": 90}).json() == \
        {"enabled": True, "retention_days": 90}
    env.store.append_turn("alice", "c1", "hello", "hi")
    env.store.set_settings("bob", enabled=True)
    env.store.append_turn("bob", "c2", "bob secret", "ok")
    convs = env.c.get("/api/history").json()["conversations"]
    assert [c["id"] for c in convs] == ["c1"]
    assert env.c.get("/api/history/c2").status_code == 404           # bob's conversation is invisible
    assert env.c.get("/api/history/c1").json()["messages"][0]["text"] == "hello"
    exp = env.c.get("/api/history/export")
    assert "attachment" in exp.headers["content-disposition"]
    assert all(m["conv_id"] == "c1" for m in exp.json()["messages"])
    assert env.c.delete("/api/history/c2").json()["deleted"] == 0
    assert env.store.get_conversation("bob", "c2")
    assert env.c.delete("/api/history/c1").json()["deleted"] == 2
    env.store.append_turn("alice", "c3", "x", "y")
    assert env.c.delete("/api/history").json()["ok"]
    assert env.c.get("/api/history").json()["conversations"] == []


def test_continue_loads_session_history(env):
    env.store.set_settings("alice", enabled=True)
    for i in range(8):
        env.store.append_turn("alice", "c1", f"q{i}", f"a{i}")
    assert env.c.post("/api/history/zzz/continue").status_code == 404
    assert env.c.post("/api/history/c1/continue").json() == {"ok": True, "turns": 12}
    s = env.sessions["ta"]
    assert s.conv_id == "c1" and s.history[0].text == "q2" and s.history[-1].role == "assistant"


def test_memory_routes(env):
    m = env.c.get("/api/memory").json()
    assert m["enabled"] is False and m["items"] == [] and m["max_items"] == 50
    assert env.c.post("/api/memory/settings", json={}).status_code == 400
    assert env.c.post("/api/memory/settings", json={"enabled": True}).json()["enabled"] is True
    assert env.c.post("/api/memory", json={"text": ""}).status_code == 400
    assert env.c.post("/api/memory", json={"text": "x" * 201}).status_code == 400
    it = env.c.post("/api/memory", json={"text": "likes tea"}).json()
    assert it["source"] == "manual"
    assert env.c.patch(f"/api/memory/{it['id']}", json={"text": "likes green tea"}).json()["text"] == "likes green tea"
    assert env.c.patch("/api/memory/abcdef123456", json={"text": "a"}).status_code == 404
    # bob cannot see or delete alice's items
    assert env.c.get("/api/memory", headers={"x-test-token": "tb"}).json()["items"] == []
    assert env.c.delete(f"/api/memory/{it['id']}", headers={"x-test-token": "tb"}).status_code == 404
    assert env.c.delete(f"/api/memory/{it['id']}").json() == {"ok": True}
    env.c.post("/api/memory", json={"text": "a1"})
    assert env.c.delete("/api/memory").json()["deleted"] == 1


def test_no_route_takes_a_user_name():
    app = FastAPI()
    app.include_router(make_history_router(lambda r: None, lambda: "/nonexistent"))
    for route in app.routes:
        path = getattr(route, "path", "")
        if path.startswith("/api/"):
            assert "user" not in path.lower()


def test_turn_hooks(tmp_path, caplog):
    from vv import routes_history as R
    from vv.memory import MemoryStore
    sess = SimpleNamespace(user="alice", history=[])
    assert R.record_turn(tmp_path, sess, "hi", "hello", "en", False) is False   # history off
    HistoryStore(tmp_path).set_settings("alice", enabled=True)
    assert R.record_turn(tmp_path, sess, "look", "a cup", "en", True) is True
    rows = HistoryStore(tmp_path).get_conversation("alice", sess.conv_id)
    assert rows[0]["text"] == "[image] look"
    R.reset_conv(sess)
    R.record_turn(tmp_path, sess, "again", "ok", "en", False)
    assert len(HistoryStore(tmp_path).list_conversations("alice")) == 2
    assert R.memory_command_reply(tmp_path, "alice", "what time is it") is None
    say, lang = R.memory_command_reply(tmp_path, "alice", "記住我喜歡茶")
    assert lang == "zh" and "記憶" in say                      # memory off: tells the user where to enable it
    MemoryStore(tmp_path).set_enabled("alice", True)
    assert R.memory_command_reply(tmp_path, "alice", "記住我喜歡茶")[0].startswith("好的")
    assert "我喜歡茶" in R.memory_prompt(tmp_path, "alice")
    assert R.memory_prompt(tmp_path, "../bad") == ""
    bad = SimpleNamespace(user="../bad", history=[])
    with caplog.at_level("WARNING"):
        assert R.record_turn(tmp_path, bad, "secret text", "r", "en", False) is False
    assert "secret text" not in caplog.text


def test_wake_metric_route(env, monkeypatch):
    from vv import metrics, routes_history
    t = [100.0]
    w = metrics.WakeCounters(clock=lambda: t[0])
    monkeypatch.setattr(routes_history, "WAKE", w)
    assert env.c.post("/api/metrics/wake", json={"event": "bogus"}).status_code == 400
    assert env.c.post("/api/metrics/wake", json={"event": "detection"}).json() == {"ok": True}
    t[0] += 1
    assert env.c.post("/api/metrics/wake", json={"event": "stop"}).json() == {"ok": True, "quick": True}
    assert env.c.post("/api/metrics/wake", json={"event": "stop"}).json()["quick"] is False
    assert w.snapshot()["quick_stops_1h"] == 1
