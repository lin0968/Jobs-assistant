"""Account endpoints of the settings panel (vv/account.py): /api/me, profile, password change, reports."""
from __future__ import annotations

import json
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import PASSWORDS, login
import vv.account as account
import vv.auth as auth
import vv.server as server

ROOT = Path(__file__).resolve().parent.parent
EVIL = {"Origin": "https://evil.example"}
NEW_PW = "brand-new-password-1"


@pytest.fixture(autouse=True)
def _no_data_dir_env(monkeypatch):
    monkeypatch.delenv("VV_DATA_DIR", raising=False)


def mode(p: Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


def other_client():
    return TestClient(server.app, base_url="https://testserver")


# ---------------------------------------------------------------- auth / CSRF

@pytest.mark.parametrize("method,path,body", [
    ("get", "/api/me", None),
    ("post", "/api/me/profile", {"display_name": "X"}),
    ("post", "/api/me/password", {"old": "a", "new": "b", "new2": "b"}),
    ("post", "/api/report", {"kind": "feedback", "text": "hi"}),
])
def test_requires_session(app_client, users_file, method, path, body):
    r = getattr(app_client, method)(path, **({"json": body} if body is not None else {}))
    assert r.status_code == 401 and "error" in r.json()
    assert not (users_file.parent / "profiles.json").exists()
    assert not (users_file.parent / "reports").exists()


@pytest.mark.parametrize("path,body", [
    ("/api/me/profile", {"display_name": "X"}),
    ("/api/me/password", {"old": PASSWORDS["alice"], "new": NEW_PW, "new2": NEW_PW}),
    ("/api/report", {"kind": "feedback", "text": "hi"}),
])
def test_cross_site_refused(app_client, users_file, path, body):
    login(app_client)
    before = users_file.read_bytes()
    r = app_client.post(path, json=body, headers=EVIL)
    assert r.status_code == 403
    assert users_file.read_bytes() == before
    assert not (users_file.parent / "profiles.json").exists()
    assert not (users_file.parent / "reports").exists()


def test_body_too_large(app_client):
    login(app_client)
    r = app_client.post("/api/report", content=b'{"kind": "feedback", "text": "' + b"a" * 70000 + b'"}',
                        headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_bad_json(app_client):
    login(app_client)
    assert app_client.post("/api/me/profile", content=b"not json").status_code == 400
    assert app_client.post("/api/me/profile", json=["x"]).status_code == 400
    assert app_client.post("/api/me/profile", json={"display_name": 5}).status_code == 400


# ---------------------------------------------------------------- display name

def test_display_name_set_get_clear(app_client, users_file):
    login(app_client)
    assert app_client.get("/api/me").json() == {"user": "alice", "display_name": ""}
    assert app_client.get("/api/health").json()["display_name"] == ""
    r = app_client.post("/api/me/profile", json={"display_name": "  Alice 王  "})
    assert r.status_code == 200 and r.json() == {"ok": True, "display_name": "Alice 王"}
    assert app_client.get("/api/me").json() == {"user": "alice", "display_name": "Alice 王"}
    assert app_client.get("/api/health").json()["display_name"] == "Alice 王"
    p = users_file.parent / "profiles.json"
    assert mode(p) == 0o600
    assert json.loads(p.read_text()) == {"version": 1, "users": {"alice": {"display_name": "Alice 王"}}}
    r = app_client.post("/api/me/profile", json={"display_name": ""})
    assert r.json() == {"ok": True, "display_name": ""}
    assert app_client.get("/api/me").json()["display_name"] == ""


@pytest.mark.parametrize("name", ["x" * 41, "bad\x00name", "line\nbreak", "tab\tname", "rtl‮override", "a\x7f"])
def test_display_name_invalid(app_client, users_file, name):
    login(app_client)
    r = app_client.post("/api/me/profile", json={"display_name": name})
    assert r.status_code == 400 and r.json()["error"]
    assert not (users_file.parent / "profiles.json").exists()


def test_display_name_40_ok(app_client):
    login(app_client)
    assert app_client.post("/api/me/profile", json={"display_name": "名" * 40}).status_code == 200


def test_display_name_isolation(app_client):
    login(app_client)
    app_client.post("/api/me/profile", json={"display_name": "Secret Alice"})
    bob = other_client()
    login(bob, "bob")
    assert bob.get("/api/me").json() == {"user": "bob", "display_name": ""}
    assert "Secret Alice" not in bob.get("/api/health").text
    # bob cannot target alice: the user always comes from the session
    bob.post("/api/me/profile", json={"display_name": "Bob", "user": "alice"})
    assert app_client.get("/api/me").json()["display_name"] == "Secret Alice"
    assert bob.get("/api/me").json()["display_name"] == "Bob"


def test_data_dir_env(app_client, tmp_path, monkeypatch):
    d = tmp_path / "elsewhere"
    monkeypatch.setenv("VV_DATA_DIR", str(d))
    login(app_client)
    app_client.post("/api/me/profile", json={"display_name": "A"})
    assert (d / "profiles.json").exists()


def test_concurrent_profile_writes(users_file):
    d = users_file.parent
    errors = []

    def worker(i):
        try:
            for j in range(10):
                account.set_display_name(f"user{i}", f"name {i}-{j}", d)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    ts = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errors
    data = json.loads((d / "profiles.json").read_text())
    assert data["users"] == {f"user{i}": {"display_name": f"name {i}-9"} for i in range(8)}
    assert mode(d / "profiles.json") == 0o600
    assert not list(d.glob(".profiles.*"))  # no temp files left


def test_concurrent_profile_requests(app_client, users_file):
    login(app_client)
    codes = []

    def worker(i):
        codes.append(app_client.post("/api/me/profile", json={"display_name": f"N{i}"}).status_code)

    ts = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert codes == [200] * 10
    data = json.loads((users_file.parent / "profiles.json").read_text())
    assert data["users"]["alice"]["display_name"].startswith("N")


# ---------------------------------------------------------------- password change

def pw_body(old=None, new=NEW_PW, new2=None):
    return {"old": PASSWORDS["alice"] if old is None else old, "new": new, "new2": new if new2 is None else new2}


def test_password_change(app_client, users_file):
    login(app_client)
    other = server.S.sessions.create("alice")
    bob = server.S.sessions.create("bob")
    r = app_client.post("/api/me/password", json=pw_body())
    assert r.status_code == 200 and r.json() == {"ok": True}
    # current session kept, the other alice session ended, bob untouched
    assert app_client.get("/api/me").status_code == 200
    assert server.S.sessions.get(other.token) is None
    assert server.S.sessions.get(bob.token) is not None
    # old password fails at login, new one works
    c = other_client()
    assert login(c, "alice").status_code == 401
    assert login(c, "alice", NEW_PW).status_code == 200
    # file: valid JSON, 0600, bcrypt cost 12, loadable, bob unchanged; backup 0600
    data = json.loads(users_file.read_text())
    assert data["users"]["alice"]["hash"].startswith("$2b$12$")
    assert mode(users_file) == 0o600
    assert auth.UserStore(users_file).names() == ["alice", "bob"]
    assert auth.UserStore(users_file).verify("bob", PASSWORDS["bob"])
    baks = list(users_file.parent.glob("users.json.bak-*"))
    assert len(baks) == 1 and mode(baks[0]) == 0o600
    assert "alice" in json.loads(baks[0].read_text())["users"]
    assert (users_file.parent / "users.json.lock").exists()


def test_password_wrong_old_then_rate_limited(app_client, users_file):
    login(app_client)
    before = users_file.read_bytes()
    for _ in range(2):  # the per-user delay (auth.RateLimiter) starts after the second failure
        r = app_client.post("/api/me/password", json=pw_body(old="wrong-password-x"))
        assert r.status_code == 403 and r.json()["error"]
    r = app_client.post("/api/me/password", json=pw_body())  # even the right one is blocked now
    assert r.status_code == 429 and "min" in r.json()["error"]
    assert users_file.read_bytes() == before
    # the same limiter key as the login
    assert login(other_client(), "alice").status_code == 429


@pytest.mark.parametrize("body,needle", [
    (pw_body(new="short-1"), "at least 10"),
    (pw_body(new="é" * 37), "72 bytes"),  # 37 characters, 74 bytes
    (pw_body(new2="something-else-1"), "do not match"),
    (pw_body(new=PASSWORDS["alice"]), "different"),
    ({"old": PASSWORDS["alice"], "new": 12345678901}, "Bad request"),
])
def test_password_rules(app_client, users_file, body, needle):
    login(app_client)
    before = users_file.read_bytes()
    r = app_client.post("/api/me/password", json=body)
    assert r.status_code == 400 and needle in r.json()["error"]
    assert users_file.read_bytes() == before
    assert not list(users_file.parent.glob("users.json.bak-*"))


def test_password_change_keeps_other_fields(app_client, users_file):
    data = json.loads(users_file.read_text())
    data["users"]["alice"]["note"] = "kept"
    users_file.write_text(json.dumps(data))
    login(app_client)
    assert app_client.post("/api/me/password", json=pw_body()).status_code == 200
    assert json.loads(users_file.read_text())["users"]["alice"]["note"] == "kept"


def test_users_cli_still_works_after_change(app_client, users_file):
    login(app_client)
    app_client.post("/api/me/password", json=pw_body())
    env = {"VV_USERS_FILE": str(users_file), "PATH": "/usr/bin:/bin"}
    r = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/users_cli.py"), "check", "alice"],
                       input=NEW_PW.encode(), capture_output=True, env=env)
    assert r.returncode == 0 and r.stdout.strip() == b"ok"


# ---------------------------------------------------------------- reports

def report(c, **kw):
    body = {"kind": "problem", "text": "The mic stopped.", "turns": [{"role": "user", "text": "hi"},
                                                                    {"role": "assistant", "text": "hello"}]}
    body.update(kw)
    return c.post("/api/report", json=body, headers={"User-Agent": "TestBrowser/1.0 " + "x" * 300})


def test_report_stored(app_client, users_file):
    login(app_client)
    r = report(app_client, page_lang="zh-TW")
    assert r.status_code == 200
    rid = r.json()["id"]
    assert r.json()["ok"] is True and "-alice-" in rid
    d = users_file.parent / "reports"
    files = list(d.glob("*.json"))
    assert [f.name for f in files] == [f"{rid}.json"]
    assert mode(files[0]) == 0o600
    rec = json.loads(files[0].read_text())
    assert set(rec) == {"id", "user", "kind", "text", "turns", "created_utc", "user_agent", "page_lang"}
    assert rec["user"] == "alice" and rec["kind"] == "problem" and rec["text"] == "The mic stopped."
    assert rec["turns"] == [{"role": "user", "text": "hi"}, {"role": "assistant", "text": "hello"}]
    assert len(rec["user_agent"]) == 200 and rec["page_lang"] == "zh-TW"
    assert rec["created_utc"].endswith("Z")


def test_report_without_turns(app_client, users_file):
    login(app_client)
    r = app_client.post("/api/report", json={"kind": "feedback", "text": "Nice"})
    assert r.status_code == 200
    rec = json.loads((users_file.parent / "reports" / f"{r.json()['id']}.json").read_text())
    assert rec["turns"] == [] and rec["page_lang"] == ""


@pytest.mark.parametrize("kw", [
    {"kind": "spam"},
    {"kind": None},
    {"text": ""},
    {"text": "   "},
    {"text": "x" * 4001},
    {"text": 5},
    {"turns": [{"role": "user", "text": "t"}] * 6},
    {"turns": [{"role": "system", "text": "t"}]},
    {"turns": [{"role": "user", "text": "x" * 2001}]},
    {"turns": "nope"},
])
def test_report_invalid(app_client, users_file, kw):
    login(app_client)
    r = report(app_client, **kw)
    assert r.status_code == 400 and r.json()["error"]
    assert not list((users_file.parent / "reports").glob("*.json")) if (users_file.parent / "reports").exists() else True


def test_report_limits_ok(app_client):
    login(app_client)
    assert report(app_client, text="x" * 4000, turns=[{"role": "user", "text": "y" * 2000}] * 5).status_code == 200


def test_report_rate_limit(app_client, users_file):
    login(app_client)
    for _ in range(20):
        assert report(app_client).status_code == 200
    r = report(app_client)
    assert r.status_code == 429 and r.json()["error"]
    assert len(list((users_file.parent / "reports").glob("*.json"))) == 20
    bob = other_client()
    login(bob, "bob")
    assert report(bob).status_code == 200  # per user


def test_report_rate_limit_window(app_client, clock):
    login(app_client)
    for _ in range(20):
        assert report(app_client).status_code == 200
    assert report(app_client).status_code == 429
    clock[0] += 3601
    login(app_client)  # the session may have expired with the clock jump
    assert report(app_client).status_code == 200


# ---------------------------------------------------------------- list_reports.py

def test_list_reports(app_client, users_file):
    login(app_client)
    report(app_client, text="first from alice")
    bob = other_client()
    login(bob, "bob")
    report(bob, text="second from bob", kind="feedback")
    env = {"VV_USERS_FILE": str(users_file), "PATH": "/usr/bin:/bin"}
    script = str(ROOT / "scripts/list_reports.py")
    before = sorted(p.name for p in (users_file.parent / "reports").iterdir())
    out = subprocess.run([sys.executable, script], capture_output=True, text=True, env=env, check=True).stdout
    assert "first from alice" in out and "second from bob" in out and "2 report(s)" in out
    out = subprocess.run([sys.executable, script, "--user", "bob", "--json"], capture_output=True, text=True,
                         env=env, check=True).stdout
    recs = json.loads(out)
    assert [r["text"] for r in recs] == ["second from bob"]
    out = subprocess.run([sys.executable, script, "--since", "2999-01-01"], capture_output=True, text=True,
                         env=env, check=True).stdout
    assert "no reports" in out
    assert sorted(p.name for p in (users_file.parent / "reports").iterdir()) == before  # read-only


def test_list_reports_newest_first(tmp_path, monkeypatch, capsys):
    sys.path.insert(0, str(ROOT / "scripts"))
    import list_reports
    d = tmp_path / "reports"
    d.mkdir()
    for i, ts in enumerate(["2026-12-01T00:00:00Z", "2026-12-03T00:00:00Z", "2026-12-02T00:00:00Z"]):
        (d / f"r{i}.json").write_text(json.dumps({"id": f"r{i}", "user": "alice", "kind": "feedback",
                                                  "text": f"t{i}", "created_utc": ts}))
    monkeypatch.setenv("VV_USERS_FILE", str(tmp_path / "users.json"))
    assert list_reports.main(["--json"]) == 0
    assert [r["id"] for r in json.loads(capsys.readouterr().out)] == ["r1", "r2", "r0"]
    assert list_reports.main(["--since", "2026-12-02"]) == 0
    out = capsys.readouterr().out
    assert "t1" in out and "t2" in out and "t0" not in out
