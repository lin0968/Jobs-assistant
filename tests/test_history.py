"""vv/history.py: opt-in storage, text only, retention, delete, continue, locking."""
from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import pytest

from vv import history as H

DAY = 86400


@pytest.fixture
def store(tmp_path):
    return H.HistoryStore(tmp_path)


def test_off_by_default_writes_nothing(store, tmp_path):
    assert store.get_settings("alice") == {"enabled": False, "retention_days": 30}
    assert store.append_turn("alice", "c1", "hi", "hello") is False
    assert not list((tmp_path / "history").rglob("*.jsonl"))


def test_append_list_get_and_image_marker(store, tmp_path):
    store.set_settings("alice", enabled=True)
    assert store.append_turn("alice", "c1", "what is this", "a cup", "en", image=True)
    assert store.append_turn("alice", "c1", "and now", "a pen", "en")
    assert store.append_turn("alice", "c2", "你好", "你好！", "zh")
    convs = store.list_conversations("alice")
    assert {c["id"] for c in convs} == {"c1", "c2"}
    c1 = next(c for c in convs if c["id"] == "c1")
    assert c1["turns"] == 2 and c1["first"] == "[image] what is this"
    rows = store.get_conversation("alice", "c1")
    assert [r["role"] for r in rows] == ["user", "assistant", "user", "assistant"]
    assert set(rows[0]) == {"ts_utc", "conv_id", "role", "text", "lang"}
    files = list((tmp_path / "history" / "alice").glob("*.jsonl"))
    assert files and all(f.stat().st_mode & 0o777 == 0o600 for f in files)
    assert store.list_conversations("alice", q="pen")[0]["id"] == "c1"
    assert store.list_conversations("alice", q="nothing-like-this") == []


def test_per_user_isolation(store):
    store.set_settings("alice", enabled=True)
    store.set_settings("bob", enabled=True)
    store.append_turn("alice", "c1", "secret a", "ok")
    store.append_turn("bob", "c9", "secret b", "ok")
    assert [c["id"] for c in store.list_conversations("bob")] == ["c9"]
    assert store.get_conversation("bob", "c1") == []
    assert store.delete_conversation("bob", "c1") == 0
    assert store.get_conversation("alice", "c1")


@pytest.mark.parametrize("bad", ["../x", "", ".hidden", "a/b", "x" * 80])
def test_bad_user_names_rejected(store, bad):
    with pytest.raises(ValueError):
        store.get_settings(bad)


def test_bad_conv_ids_ignored(store):
    store.set_settings("alice", enabled=True)
    assert store.append_turn("alice", "../etc", "a", "b") is False
    assert store.get_conversation("alice", "../etc") == []


def test_settings_validation_and_persistence(store):
    with pytest.raises(ValueError):
        store.set_settings("alice", retention_days=14)
    assert store.set_settings("alice", enabled=True, retention_days=7) == {"enabled": True, "retention_days": 7}
    assert H.HistoryStore(store.root.parent).get_settings("alice")["retention_days"] == 7


def test_retention_pruning(store):
    store.set_settings("alice", enabled=True, retention_days=7)
    now = time.time()
    store.append_turn("alice", "old", "old q", "old a", now=now - 10 * DAY)
    store.append_turn("alice", "new", "new q", "new a", now=now - 1 * DAY)
    assert store.prune("alice", now=now) == 1
    assert [c["id"] for c in store.list_conversations("alice")] == ["new"]
    store.set_settings("bob", enabled=True)  # default 30 days
    store.append_turn("bob", "b", "q", "a", now=now - 20 * DAY)
    assert store.prune_all(now=now) == 0
    assert store.prune_all(now=now + 15 * DAY) == 2  # alice's "new" (7 d) and bob's (30 d)


def test_delete_one_and_all(store):
    store.set_settings("alice", enabled=True)
    for cid in ("a", "b"):
        store.append_turn("alice", cid, "q " + cid, "r")
    assert store.delete_conversation("alice", "a") == 2
    assert [c["id"] for c in store.list_conversations("alice")] == ["b"]
    assert store.delete_all("alice") == 1
    assert store.list_conversations("alice") == []


def test_last_turns_for_continue(store):
    store.set_settings("alice", enabled=True)
    for i in range(10):
        store.append_turn("alice", "c", f"q{i}", f"a{i}")
    turns = store.last_turns("alice", "c", 3)
    assert turns == [("user", "q7"), ("assistant", "a7"), ("user", "q8"), ("assistant", "a8"),
                     ("user", "q9"), ("assistant", "a9")]


def test_torn_line_is_skipped(store, tmp_path):
    store.set_settings("alice", enabled=True)
    store.append_turn("alice", "c", "q", "a")
    f = next((tmp_path / "history" / "alice").glob("*.jsonl"))
    with open(f, "a") as fh:
        fh.write('{"broken": ')
    assert len(store.get_conversation("alice", "c")) == 2


def test_concurrent_appends_do_not_lose_lines(store):
    store.set_settings("alice", enabled=True)

    def work(k):
        for i in range(20):
            store.append_turn("alice", f"c{k}", f"q{i}", f"a{i}")

    ts = [threading.Thread(target=work, args=(k,)) for k in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sum(c["turns"] for c in store.list_conversations("alice", limit=500)) == 100
    for row in store.export("alice"):
        json.dumps(row)


def test_size_cap_drops_oldest_day(store, monkeypatch):
    monkeypatch.setattr(H, "MAX_USER_BYTES", 2000)
    store.set_settings("alice", enabled=True)
    now = time.time()
    store.append_turn("alice", "old", "x" * 900, "y" * 900, now=now - 2 * DAY)
    store.append_turn("alice", "new", "x" * 900, "y" * 900, now=now)
    assert [c["id"] for c in store.list_conversations("alice")] == ["new"]


def test_session_conv_id_helpers():
    s = SimpleNamespace()
    cid = H.session_conv_id(s)
    assert H.valid_conv_id(cid) and H.session_conv_id(s) == cid
    H.reset_conv(s)
    assert H.session_conv_id(s) != cid
