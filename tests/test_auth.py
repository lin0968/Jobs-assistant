"""GPU-free tests of the in-app login (vv/auth.py + vv/server.py) with a fake Assistant and a fake clock.
Run: .venv/bin/python -m pytest -q tests/test_auth.py
"""
from __future__ import annotations

import shutil
import subprocess
import time

import bcrypt
import pytest

import vv.auth as auth
import vv.server as server
from conftest import PASSWORDS, login, wav_bytes, write_users

PROTECTED_GET = ["/api/health", "/static/app.js"]
PROTECTED_POST = ["/api/turn", "/api/reset"]


def test_login_page_and_redirect(app_client):
    c = app_client
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    r = c.get("/login")
    assert r.status_code == 200 and "loginForm" in r.text
    assert c.get("/static/style.css").status_code == 200 and c.get("/static/login.js").status_code == 200
    assert c.get("/static/index.html").status_code == 404  # only whitelisted static files


def test_protected_endpoints_without_session(app_client):
    c = app_client
    for path in PROTECTED_GET:
        assert c.get(path).status_code == 401, path
    for path in PROTECTED_POST:
        assert c.post(path, data={"text": "hi"}).status_code == 401, path
    r = c.post("/api/turn", files={"audio": ("a.wav", wav_bytes(), "audio/wav")})
    assert r.status_code == 401  # voice/audio path too
    c.cookies.set("__Host-vv_session", "forged-token-value", domain="testserver")
    assert c.get("/api/health").status_code == 401
    assert c.get("/", follow_redirects=False).status_code == 303


def test_login_ok_cookie_flags_and_logout(app_client):
    c = app_client
    r = login(c)
    assert r.status_code == 200 and r.json() == {"ok": True, "user": "alice"}
    sc = r.headers["set-cookie"].lower()
    assert sc.startswith("__host-vv_session=") and "domain=" not in sc  # __Host- rules: Secure, Path=/, no Domain
    assert "__host-vv_session=" in sc and "httponly" in sc and "secure" in sc and "samesite=strict" in sc and "path=/" in sc
    # Persistent for the absolute session limit (the desktop app keeps the login across restarts until then).
    assert "max-age=43200" in sc
    token = c.cookies.get("__Host-vv_session")
    assert len(token) >= 40
    assert c.get("/api/health").json()["user"] == "alice"
    assert c.get("/", follow_redirects=False).status_code == 200
    assert c.get("/login", follow_redirects=False).status_code == 303  # already logged in
    r = c.post("/api/logout")
    assert r.status_code == 200 and "max-age=0" in r.headers["set-cookie"].lower()
    c.cookies.set("__Host-vv_session", token, domain="testserver")  # replaying the old token must fail
    assert c.get("/api/health").status_code == 401


def test_wrong_password_and_unknown_user(app_client):
    c = app_client
    for user, pw in (("alice", "wrong-password"), ("nobody", "whatever-123"), ("bad name!", "x"), ("", "")):
        r = c.post("/api/login", json={"username": user, "password": pw})
        assert r.status_code == 401 and "Wrong username or password" in r.json()["error"]
        assert "__Host-vv_session" not in r.headers.get("set-cookie", "")
    assert c.post("/api/login", content=b"not json", headers={"content-type": "application/json"}).status_code == 400
    assert c.get("/api/health").status_code == 401


def test_unknown_user_takes_as_long_as_wrong_password(users_file):
    # Use real-cost hashes (12) so the timing comparison is meaningful.
    write_users(users_file, {"alice": bcrypt.hashpw(b"alice-password-1", bcrypt.gensalt(12)).decode()})
    store = auth.UserStore(users_file)
    store.names()

    def timed(user):
        t = time.perf_counter()
        assert not store.verify(user, "wrong-password")
        return time.perf_counter() - t

    known = min(timed("alice") for _ in range(3))
    unknown = min(timed("nobody") for _ in range(3))
    assert 0.5 < unknown / known < 2.0, (known, unknown)


def test_rate_limit(app_client, clock):
    c = app_client
    for _ in range(5):
        assert c.post("/api/login", json={"username": "alice", "password": "wrong-pass"}).status_code == 401
        clock[0] += 61  # past the per-user delay (at most 60 s), so only the per-IP limit is tested
    r = c.post("/api/login", json={"username": "alice", "password": PASSWORDS["alice"]})
    assert r.status_code == 429 and "Too many attempts" in r.json()["error"]  # even the right password
    # another username from the same IP is limited too (per-IP key)
    assert c.post("/api/login", json={"username": "bob", "password": PASSWORDS["bob"]}).status_code == 429
    clock[0] += 15 * 60 + 1
    assert login(c).status_code == 200


def test_rate_limit_per_username_across_ips(users_file, clock):
    lim = auth.RateLimiter(5, 900)
    for i in range(5):
        lim.fail(f"ip:10.0.0.{i}", "user:alice")
    assert lim.blocked("ip:10.0.0.99", "user:alice") > 0
    assert lim.blocked("ip:10.0.0.99", "user:bob") == 0


def test_idle_timeout(app_client, clock):
    c = app_client
    assert login(c).status_code == 200
    clock[0] += 29 * 60
    assert c.get("/api/health").status_code == 200  # activity refreshes the idle timer
    clock[0] += 29 * 60
    assert c.get("/api/health").status_code == 200
    clock[0] += 30 * 60 + 1
    assert c.get("/api/health").status_code == 401
    assert c.get("/", follow_redirects=False).headers["location"] == "/login"


def test_absolute_timeout(app_client, clock):
    c = app_client
    assert login(c).status_code == 200
    for _ in range(12 * 3):  # active every 20 minutes up to exactly 12 hours: still valid
        clock[0] += 20 * 60
        assert c.get("/api/health").status_code == 200
    clock[0] += 60  # 12 h + 1 min, although the session was used a minute ago
    assert c.get("/api/health").status_code == 401


def test_cross_site_post_refused(app_client):
    c = app_client
    login(c)
    r = c.post("/api/reset", headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    assert c.post("/api/reset", headers={"origin": "https://testserver"}).status_code == 200
    assert c.post("/api/login", json={"username": "alice", "password": PASSWORDS["alice"]},
                  headers={"origin": "https://evil.example"}).status_code == 403


def test_users_file_reload_and_removed_user_logged_out(app_client, users_file):
    c = app_client
    assert login(c, "bob").status_code == 200
    # add carol, remove bob: no restart needed
    write_users(users_file, {"alice": bcrypt.hashpw(b"alice-password-1", bcrypt.gensalt(4)).decode(),
                             "carol": bcrypt.hashpw(b"carol-password-3", bcrypt.gensalt(4)).decode()})
    assert c.get("/api/health").status_code == 401  # bob's open session ended
    assert login(c, "bob").status_code == 401
    assert c.post("/api/login", json={"username": "carol", "password": "carol-password-3"}).status_code == 200


def test_history_ends_with_logout(app_client):
    c = app_client
    login(c)
    c.post("/api/turn", data={"text": "hello", "speak": "0"})
    c.post("/api/turn", data={"text": "again", "speak": "0"})
    assert c.fake.calls[-1]["history"] == 2
    c.post("/api/logout")
    login(c)
    c.post("/api/turn", data={"text": "new", "speak": "0"})
    assert c.fake.calls[-1]["history"] == 0


@pytest.mark.skipif(shutil.which("caddy") is None, reason="caddy not installed (e.g. on RunPod)")
def test_caddy_format_hash_works(users_file):
    """Hashes made by `caddy hash-password` (what the Caddyfile holds) verify in the app."""
    h = subprocess.run(["caddy", "hash-password"], input=b"caddy-made-pass-1", capture_output=True,
                       check=True).stdout.decode().strip()
    assert h.startswith("$2a$14$")
    write_users(users_file, {"jobs": h})
    store = auth.UserStore(users_file)
    assert store.verify("jobs", "caddy-made-pass-1")
    assert not store.verify("jobs", "caddy-made-pass-2")


@pytest.mark.parametrize("bad", ['{"users": {"x y": {"hash": "$2a$04$abc"}}}', "not json", ""])
def test_bad_users_file_is_safe(users_file, bad):
    users_file.write_text(bad)
    store = auth.UserStore(users_file)
    assert store.names() == []
    assert not store.verify("x", "anything-at-all")


def test_modes_ignored_by_detects_the_runpod_volume(tmp_path):
    mounts = tmp_path / "mounts"
    mounts.write_text("overlay / overlay rw 0 0\n"
                      "mfs#euro.runpod.net:9421 /workspace fuse rw,nosuid 0 0\n"
                      "sshfs#u@h:/x /mnt/ssh fuse.sshfs rw 0 0\n")
    f = auth.modes_ignored_by
    assert "MooseFS" in f("/workspace/vision-voice/data/users.json", str(mounts))
    assert f("/workspace", str(mounts)) is not None
    assert f("/workspacex/users.json", str(mounts)) is None  # prefix, not a sub-path
    assert f("/tmp/users.json", str(mounts)) is None
    assert f("/mnt/ssh/users.json", str(mounts)) is None  # other FUSE filesystems honour chmod
    assert f("/x", str(tmp_path / "missing")) is None


def test_mode_warning_on_ignoring_fs_logged_once(tmp_path, monkeypatch, caplog):
    p = tmp_path / "users.json"
    write_users(p, {"alice": bcrypt.hashpw(b"pw", bcrypt.gensalt(4)).decode()})
    p.chmod(0o666)
    monkeypatch.setattr(auth, "modes_ignored_by", lambda path: "the network volume /x (MooseFS)")
    s = auth.UserStore(p)
    with caplog.at_level("WARNING", logger="vision-voice.auth"):
        s.names()
        p.write_text(p.read_text() + " ")  # changed file -> reloaded
        s.names()
    msgs = [r.getMessage() for r in caplog.records]
    assert sum("ignores file modes" in m for m in msgs) == 1 and not any("run: chmod" in m for m in msgs)


def test_modes_ignored_by_decodes_octal_escapes(tmp_path):
    # /proc/mounts escapes '#' as \043 and space as \040 (real RunPod network volume line)
    mounts = tmp_path / "mounts"
    mounts.write_text("overlay / overlay rw 0 0\n"
                      "mfs\\043euro.runpod.net:9421 /workspace fuse rw,nosuid 0 0\n"
                      "tmpfs /mnt/my\\040disk tmpfs rw 0 0\n")
    f = auth.modes_ignored_by
    assert "MooseFS" in f("/workspace/vision-voice/data/users.json", str(mounts))
    assert f("/mnt/my disk/users.json", str(mounts)) is None
    assert auth._unescape_mount_field("a\\040b\\011c\\012d\\134e\\043") == "a b\tc\nd\\e#"


def test_user_backoff_is_exponential_not_a_lock(users_file, clock):
    lim = auth.RateLimiter(5, 900)
    assert [lim.backoff_s(n) for n in range(0, 10)] == [0, 0, 1, 2, 4, 8, 16, 32, 60, 60]
    key = "user:alice"
    lim.fail(key)
    assert lim.blocked(key) == 0  # one typo is free
    lim.fail(key)
    assert lim.blocked(key) == pytest.approx(1.0)
    clock[0] += 1.01
    assert lim.blocked(key) == 0
    for _ in range(20):  # many failures from many IPs: the account waits at most 60 s, never 15 min
        lim.fail(key)
    assert lim.blocked(key) == pytest.approx(60.0)
    clock[0] += 60.01
    assert lim.blocked(key) == 0
    clock[0] += 901  # failures leave the window: back to free
    lim.fail(key)
    assert lim.blocked(key) == 0


def test_login_backoff_then_success_from_other_ip(app_client, clock):
    c = app_client
    lim = server.S.limiter
    for i in range(8):  # failures spread over IPs (so no per-IP limit applies)
        lim.fail(f"ip:10.9.0.{i}", "user:alice")
    r = c.post("/api/login", json={"username": "alice", "password": PASSWORDS["alice"]})
    assert r.status_code == 429
    clock[0] += 61
    assert login(c).status_code == 200
