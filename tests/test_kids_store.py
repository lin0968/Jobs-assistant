"""vv/kids/store.py: profiles, PIN, device locks, voiceprints, and what happens when the file is damaged."""
import json
import os

import pytest

import vv.kids.store as ks
from vv.kids.store import AVATARS, KidsError, KidsStore, pin_problem


@pytest.fixture(autouse=True)
def cheap_bcrypt(monkeypatch):
    monkeypatch.setattr(ks, "PIN_COST", 4)


@pytest.fixture
def store(tmp_path):
    return KidsStore(lambda: tmp_path)


def make(store, name="Emma", user="alice", **kw):
    return store.save_profile(user, {"name": name, **kw})


def raw(tmp_path, user="alice"):
    return json.loads((tmp_path / "kids" / f"{user}.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- profiles

def test_new_profile_has_no_permissions(store):
    p = make(store)
    assert p == {"id": p["id"], "name": "Emma", "avatar": AVATARS[0], "lang": "auto", "music": False, "save": False,
                 "voice": False}
    assert len(p["id"]) == 8 and int(p["id"], 16) >= 0
    assert store.profiles("alice") == [p] and store.profile("alice", p["id"]) == p
    assert store.profiles("bob") == [] and store.profile("bob", p["id"]) is None
    assert store.profile("alice", None) is None


def test_change_only_the_given_fields(store):
    p = make(store, avatar="🐱", lang="zh", music=True)
    q = store.save_profile("alice", {"id": p["id"], "save": True})
    assert q == {**p, "save": True}
    q = store.save_profile("alice", {"id": p["id"], "name": " 安安 ", "music": False})
    assert (q["name"], q["music"], q["save"], q["avatar"], q["lang"]) == ("安安", False, True, "🐱", "zh")


@pytest.mark.parametrize("fields", [
    {}, {"name": ""}, {"name": "   "}, {"name": 5}, {"name": "x" * 21}, {"name": "a\x00b"}, {"name": "a‮b"}, {"name": "​"},
    {"name": "A", "avatar": "💣"}, {"name": "A", "lang": "fr"}, {"name": "A", "music": "yes"}, {"name": "A", "save": 1},
])
def test_bad_profile_fields(store, fields):
    with pytest.raises(KidsError) as e:
        store.save_profile("alice", fields)
    assert e.value.status == 400 and store.profiles("alice") == []


def test_limits_and_unknown_profile(store):
    for i in range(6):
        make(store, f"Kid {i}")
    assert len({p["avatar"] for p in store.profiles("alice")}) == 6
    with pytest.raises(KidsError) as e:
        make(store, "Kid 7")
    assert e.value.status == 409
    with pytest.raises(KidsError) as e:
        store.save_profile("alice", {"id": "deadbeef", "name": "X"})
    assert e.value.status == 404
    with pytest.raises(KidsError) as e:
        store.save_profile("alice", {"id": store.profiles("alice")[0]["id"], "name": "kid 3"})
    assert e.value.status == 409


def test_returned_profiles_are_copies(store):
    p = make(store)
    store.profiles("alice")[0]["music"] = True
    assert store.profile("alice", p["id"])["music"] is False


@pytest.mark.parametrize("user", ["", "../x", "a/b", "alice\n", "a b", None])
def test_bad_user_names_never_become_a_path(store, user):
    with pytest.raises(ValueError):
        store.profiles(user)


# ---------------------------------------------------------------- PIN

@pytest.mark.parametrize("pin", ["", "123", "123456789", "12a4", "0000", "1111", "99999999", "1234", "4321", "23456", "87654321",
                                 "7890", "0987", "-1234", "12 34", "1234\n", "¹²³⁵x"])
def test_refused_pins(store, pin):
    with pytest.raises(KidsError):
        store.set_pin("alice", pin)
    assert not store.pin_set("alice")


def test_the_message_says_what_is_wrong():
    assert "4 to 8" in pin_problem("12") and "guess" in pin_problem("1234") and "guess" in pin_problem("5555")
    assert pin_problem("2580") is None and pin_problem("1235") is None and pin_problem("13579") is None


def test_pin(store, tmp_path):
    assert not store.pin_set("alice") and not store.check_pin("alice", "2580")
    store.set_pin("alice", "2580")
    assert store.pin_set("alice") and store.check_pin("alice", "2580")
    assert store.check_pin("alice", "２５８０")      # full-width digits from a Chinese keyboard
    for wrong in ("2581", "", "25800", "2580x", None, "-", "0" * 100, "\x00", 2580):
        assert not store.check_pin("alice", wrong)
    assert not store.check_pin("bob", "2580")
    store.set_pin("alice", "97531")
    assert store.check_pin("alice", "97531") and not store.check_pin("alice", "2580")
    assert raw(tmp_path)["pin"].startswith("$2b$") and "97531" not in json.dumps(raw(tmp_path))


def test_the_same_work_without_a_pin(store, monkeypatch):
    """No PIN, a wrong PIN and a malformed PIN each cost exactly one bcrypt check at the same cost."""
    costs = []
    real = ks.bcrypt.checkpw
    monkeypatch.setattr(ks.bcrypt, "checkpw", lambda pw, h: costs.append(h[:7]) or real(pw, h))
    store.check_pin("alice", "2580")
    store.set_pin("alice", "2580")
    for pin in ("2581", "2580", "abc", ""):
        store.check_pin("alice", pin)
    assert costs == [b"$2b$04$"] * 5


def test_the_real_cost_is_12():
    import importlib
    assert "PIN_COST = 12" in open(importlib.import_module("vv.kids.store").__file__, encoding="utf-8").read()


# ---------------------------------------------------------------- device locks

def test_device_lock(store, tmp_path):
    p = make(store)
    token = store.lock_device("alice", p["id"])
    assert len(token) >= 40 and token not in json.dumps(raw(tmp_path))
    assert store.device_profile("alice", token) == p["id"]
    assert store.device_profile("bob", token) is None
    for t in (None, "", "x", token + "x", token.upper()):
        assert store.device_profile("alice", t) is None
    store.unlock_device("alice", "other")
    assert store.device_profile("alice", token) == p["id"]
    store.unlock_device("alice", token)
    assert store.device_profile("alice", token) is None and raw(tmp_path)["devices"] == []


def test_at_most_20_devices_the_oldest_goes(store, tmp_path):
    p = make(store)
    tokens = [store.lock_device("alice", p["id"]) for _ in range(22)]
    assert len(raw(tmp_path)["devices"]) == 20
    assert [store.device_profile("alice", t) is None for t in tokens] == [True] * 2 + [False] * 20


def test_the_lock_survives_the_profile(store):
    p = make(store)
    token = store.lock_device("alice", p["id"])
    assert store.delete_profile("alice", p["id"]) and not store.delete_profile("alice", p["id"])
    assert store.profile("alice", p["id"]) is None
    assert store.device_profile("alice", token) == p["id"]


# ---------------------------------------------------------------- voiceprints

def test_voiceprints(store):
    p, q = make(store), make(store, "Leo")
    store.set_voice("alice", p["id"], [0.1, 0.2, 0.3])
    assert [x["voice"] for x in store.profiles("alice")] == [True, False]
    v = store.voices("alice")
    assert list(v) == [p["id"]] and v[p["id"]].dtype.name == "float32" and v[p["id"]].tolist() == pytest.approx([0.1, 0.2, 0.3])
    with pytest.raises(KidsError):
        store.set_voice("alice", "deadbeef", [1.0])
    store.delete_voice("alice", q["id"])
    store.delete_voice("alice", p["id"])
    assert store.voices("alice") == {} and store.profile("alice", p["id"])["voice"] is False
    store.set_voice("alice", p["id"], [1.0])
    store.delete_profile("alice", p["id"])
    assert store.voices("alice") == {}


# ---------------------------------------------------------------- the file

def test_file_mode_and_cache(store, tmp_path, monkeypatch):
    p = make(store)
    f = tmp_path / "kids" / "alice.json"
    assert f.stat().st_mode & 0o777 == 0o600
    store.profiles("alice")
    reads = []
    real = type(f).read_text
    monkeypatch.setattr(type(f), "read_text", lambda self, *a, **k: reads.append(self) or real(self, *a, **k))
    assert store.profile("alice", p["id"]) and not reads       # unchanged: not read again
    data = raw(tmp_path)
    data["profiles"][0]["music"] = True
    f.write_text(json.dumps(data), encoding="utf-8")
    os.utime(f, ns=(1, 1))
    assert store.profile("alice", p["id"])["music"] is True    # changed outside: read again


def test_a_damaged_file_keeps_devices_locked(store, tmp_path):
    p = make(store)
    token = store.lock_device("alice", p["id"])
    assert store.device_profile("alice", token) == p["id"]
    newer = KidsStore(tmp_path).lock_device("alice", p["id"])        # written by another process, never read here
    f = tmp_path / "kids" / "alice.json"
    f.write_text("{ not json", encoding="utf-8")
    assert store.device_profile("alice", token) == p["id"]           # the last good content
    assert store.device_profile("alice", newer) == ks.UNKNOWN and store.device_profile("alice", None) is None
    fresh = KidsStore(tmp_path)                                      # after a restart
    pid = fresh.device_profile("alice", token)
    assert pid == ks.UNKNOWN and fresh.profile("alice", pid) is None
    assert fresh.device_profile("alice", None) is None
    assert not fresh.check_pin("alice", "2580")
    make(fresh, "Leo")                                               # writing repairs it and keeps a copy
    assert [x["name"] for x in fresh.profiles("alice")] == ["Leo"]
    assert len(list((tmp_path / "kids").glob("alice.json.bak-*"))) == 1


@pytest.mark.parametrize("text", ["[]", "null", '{"profiles": [{"name": "x"}]}', '{"devices": [1]}', '{"profiles": 5}'])
def test_other_shapes_count_as_damaged(tmp_path, text):
    (tmp_path / "kids").mkdir()
    (tmp_path / "kids" / "alice.json").write_text(text, encoding="utf-8")
    s = KidsStore(tmp_path)
    assert s.profiles("alice") == [] and s.device_profile("alice", "t") == ks.UNKNOWN


def test_permissions_only_when_exactly_true(tmp_path):
    (tmp_path / "kids").mkdir()
    (tmp_path / "kids" / "alice.json").write_text(json.dumps({"profiles": [{"id": "a", "name": "A", "music": "true", "save": 1}]}),
                                                  encoding="utf-8")
    p = KidsStore(tmp_path).profile("alice", "a")
    assert p["music"] is False and p["save"] is False


def test_parallel_writers_lose_nothing(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    stores = [KidsStore(tmp_path) for _ in range(3)]
    p = make(stores[0])
    with ThreadPoolExecutor(8) as ex:
        tokens = list(ex.map(lambda i: stores[i % 3].lock_device("alice", p["id"]), range(15)))
    assert all(stores[0].device_profile("alice", t) == p["id"] for t in tokens)
