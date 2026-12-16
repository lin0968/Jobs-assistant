"""vv/kids/routes.py in a small app: the guard as middleware, real sessions and cookies, a fake voiceprint model."""
import asyncio
import io
import json
import logging
import socket
import threading
import time

import numpy as np
import pytest
import soundfile as sf
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import vv.auth as auth
import vv.kids.store as ks
from vv.kids import COOKIE, KidsGuard, KidsStore, PinLimiter, active, make_kids_router

SESSION = "__Host-vv_session"
PASSWORD = {"alice": "alice-password-1", "bob": "bob-password-22"}
PIN = "2580"


class FakeVoice:
    available = True

    def __init__(self):
        self.seen = []

    def enroll(self, clips):
        self.seen.append([len(c) for c in clips])
        if len(clips) < 2:
            raise ValueError("Please record three sentences. 請錄三句話。")
        return np.ones(4, np.float32) / 2


class App:
    """The wiring of vv/server.py in small: login with the device lock, the guard, a few routes that must be blocked."""

    def __init__(self, data_dir):
        self.store = KidsStore(lambda: data_dir)
        self.sessions = auth.SessionStore(1800, 12 * 3600)
        self.voice, self.calls, self.reached = FakeVoice(), [], []
        self.limiter = PinLimiter()
        app = self.app = FastAPI()
        app.add_middleware(KidsGuard, child=self.child)

        @app.exception_handler(HTTPException)
        async def err(request, exc):
            return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

        @app.post("/api/login")
        async def login(request: Request):
            b = await request.json()
            if PASSWORD.get(b["username"]) != b["password"]:
                raise HTTPException(401, "no")
            s = self.sessions.create(b["username"])
            s.kids = self.store.device_profile(s.user, request.cookies.get(COOKIE))
            resp = JSONResponse({"ok": True})
            resp.set_cookie(SESSION, s.token, secure=True, httponly=True, samesite="strict", path="/")
            return resp

        @app.get("/api/docs")
        @app.post("/api/turn")
        @app.post("/api/logout")
        @app.post("/api/music/search")
        @app.post("/api/draw/saved")
        async def feature(request: Request):
            self.session(request)
            self.reached.append(request.url.path)
            return {"ok": True}

        for path in ("/api/wake", "/office/cool/{rest:path}"):
            @app.websocket(path)
            async def ws(ws: WebSocket):
                await ws.accept()
                await ws.send_text(self.sessions.get(ws.cookies.get(SESSION)).user)
                await ws.close()

        app.include_router(make_kids_router(
            self.session, lambda: self.store, lambda u, p: PASSWORD.get(u) == p,
            on_enter=lambda s, pid: (s.history.clear(), self.calls.append(("enter", pid)))[1],
            on_leave=lambda s: self.calls.append(("leave",)), limiter=self.limiter,
            on_delete=lambda u, pid: self.calls.append(("delete", u, pid)), voice=lambda: self.voice))

    def child(self, conn):
        s = self.sessions.get(conn.cookies.get(SESSION), touch=False)
        return active(s, self.store) if s is not None else None

    def session(self, request):
        s = self.sessions.get(request.cookies.get(SESSION))
        if s is None:
            raise HTTPException(401, "Please log in.")
        return s

    def client(self, user="alice"):
        c = TestClient(self.app, base_url="https://testserver")
        if user:
            login(c, user)
        return c


def login(c, user="alice"):
    r = c.post("/api/login", json={"username": user, "password": PASSWORD[user]})
    assert r.status_code == 200
    return r


@pytest.fixture
def clock(monkeypatch):
    t = [1_000_000.0]
    monkeypatch.setattr(auth, "now", lambda: t[0])
    return t


@pytest.fixture
def app(tmp_path, monkeypatch, clock):
    monkeypatch.setattr(ks, "PIN_COST", 4)
    return App(tmp_path)


def setup(c, name="Emma", **kw):
    assert c.post("/api/kids/pin", json={"password": PASSWORD["alice"], "pin": PIN}).json() == {"ok": True}
    r = c.post("/api/kids/profiles", json={"name": name, "avatar": "🐱", "lang": "zh", "music": False, "save": False, **kw})
    assert r.status_code == 200, r.text
    return r.json()["profile"]["id"]


def enter(c, pid):
    r = c.post("/api/kids/enter", json={"profile": pid})
    assert r.status_code == 200, r.text
    return r


# ---------------------------------------------------------------- normal mode

def test_every_endpoint_needs_a_session(app):
    c = app.client(user=None)
    assert c.get("/api/kids").status_code == 401
    for path in ("pin", "profiles", "profiles/delete", "profiles/voice", "profiles/voice/delete", "enter", "leave"):
        assert c.post(f"/api/kids/{path}", json={}).status_code == 401, path


def test_state_in_normal_mode(app):
    c = app.client()
    assert c.get("/api/kids").json() == {"active": None, "pin_set": False, "voice_available": True, "profiles": [],
                                         "avatars": list(ks.AVATARS), "max_profiles": 6}
    pid = setup(c, music=True)
    d = c.get("/api/kids").json()
    assert d["pin_set"] is True
    assert d["profiles"] == [{"id": pid, "name": "Emma", "avatar": "🐱", "lang": "zh", "music": True, "save": False, "voice": False}]
    assert app.client("bob").get("/api/kids").json()["profiles"] == []


def test_set_and_change_the_pin(app):
    c = app.client()
    for body in ({}, {"pin": PIN}, {"password": PASSWORD["alice"]}, {"password": 1, "pin": PIN}, {"password": "x", "pin": 2580}):
        assert c.post("/api/kids/pin", json=body).status_code == 400
    for pin in ("123", "0000", "1234", "abcd"):
        r = c.post("/api/kids/pin", json={"password": PASSWORD["alice"], "pin": pin})
        assert r.status_code == 400 and "PIN" in r.json()["error"] and "密碼" in r.json()["error"]
    assert c.post("/api/kids/pin", json={"password": "wrong", "pin": PIN}).status_code == 403
    assert not app.store.pin_set("alice")
    assert c.post("/api/kids/pin", json={"password": PASSWORD["alice"], "pin": PIN}).status_code == 200
    assert c.post("/api/kids/pin", json={"password": PASSWORD["alice"], "pin": "97531"}).status_code == 200
    assert app.store.check_pin("alice", "97531") and not app.store.check_pin("alice", PIN)


def test_profiles(app):
    c = app.client()
    pid = setup(c)
    r = c.post("/api/kids/profiles", json={"id": pid, "save": True})
    assert r.json()["profile"]["save"] is True and r.json()["profile"]["name"] == "Emma"
    for body, status in (({"name": ""}, 400), ({"name": "x" * 21}, 400), ({"id": "nope", "name": "A"}, 404), ({"id": 5}, 400),
                         ({"name": "emma"}, 409), ({"name": "A", "avatar": "x"}, 400)):
        r = c.post("/api/kids/profiles", json=body)
        assert r.status_code == status and r.json()["error"], body
    for i in range(5):
        assert c.post("/api/kids/profiles", json={"name": f"Kid {i}"}).status_code == 200
    assert c.post("/api/kids/profiles", json={"name": "One more"}).status_code == 409
    r = c.post("/api/kids/profiles/delete", json={"id": pid})
    assert r.status_code == 200 and len(r.json()["profiles"]) == 5 and app.calls == [("delete", "alice", pid)]
    assert c.post("/api/kids/profiles/delete", json={"id": pid}).status_code == 404
    assert c.post("/api/kids/profiles/delete", json={}).status_code == 404
    assert c.post("/api/kids/profiles", content=b"not json").status_code == 400


# ---------------------------------------------------------------- enter

def test_enter_needs_a_pin_and_a_profile(app):
    c = app.client()
    pid = c.post("/api/kids/profiles", json={"name": "Emma"}).json()["profile"]["id"]
    r = c.post("/api/kids/enter", json={"profile": pid})
    assert r.status_code == 409 and "PIN" in r.json()["error"] and COOKIE not in c.cookies
    for body in ({}, {"profile": None}, {"profile": "nope"}, {"profile": [pid]}):
        assert c.post("/api/kids/enter", json=body).status_code == 404
    assert c.get("/api/kids").json()["active"] is None and app.calls == []


def test_enter_locks_session_and_device(app):
    c = app.client()
    pid = setup(c, music=True)
    next(iter(app.sessions._d.values())).history.append("private")
    r = enter(c, pid)
    cookie = r.headers["set-cookie"]
    for part in (f"{COOKIE}=", "HttpOnly", "Secure", "SameSite=strict", "Path=/", "Max-Age=31536000"):
        assert part in cookie
    assert "Domain" not in cookie
    s = next(iter(app.sessions._d.values()))
    assert s.kids == pid and s.history == [] and app.calls == [("enter", pid)]


def test_kids_state_shows_only_the_active_child(app):
    c = app.client()
    pid = setup(c, music=True)
    c.post("/api/kids/profiles", json={"name": "Leo"})
    app.store.set_voice("alice", pid, [1.0])
    enter(c, pid)
    r = c.get("/api/kids")
    assert r.json() == {"active": {"id": pid, "name": "Emma", "avatar": "🐱", "lang": "zh", "music": True, "save": False}}
    assert "Leo" not in r.text and "voice" not in r.text and "pin" not in r.text


def test_kids_mode_blocks_the_rest(app):
    c = app.client()
    pid = setup(c)
    for method, path in (("GET", "/api/docs"), ("POST", "/api/logout"), ("POST", "/api/music/search")):
        assert c.request(method, path).status_code == 200
    with c.websocket_connect("wss://testserver/office/cool/x") as ws:     # wss: the Secure cookies are sent
        assert ws.receive_text() == "alice"
    enter(c, pid)
    for method, path in (("GET", "/api/docs"), ("POST", "/api/logout"), ("POST", "/api/music/search"), ("POST", "/api/draw/saved"),
                         ("HEAD", "/api/docs"), ("OPTIONS", "/api/docs"), ("DELETE", "/api/docs"), ("GET", "/api/unknown"),
                         ("POST", "/api/kids/pin"), ("POST", "/api/kids/profiles"), ("POST", "/api/kids/profiles/delete"),
                         ("POST", "/api/kids/profiles/voice"), ("POST", "/api/kids/profiles/voice/delete"), ("POST", "/api/kids/enter")):
        r = c.request(method, path, json={} if method == "POST" else None)
        assert r.status_code == 403, (method, path)
        if method != "HEAD":
            assert r.json() == {"error": "This is off in Kids mode. 兒童模式中無法使用。", "kids": True}
    assert c.post("/api/turn").status_code == 200
    with c.websocket_connect("wss://testserver/api/wake") as ws:
        assert ws.receive_text() == "alice"
    with pytest.raises(WebSocketDisconnect) as e:
        with c.websocket_connect("wss://testserver/office/cool/x"):
            pass
    assert e.value.code == 1008
    app.store.save_profile("alice", {"id": pid, "music": True, "save": True})     # from the parent's phone: at once
    assert c.post("/api/music/search").status_code == 200 and c.post("/api/draw/saved").status_code == 200
    assert app.client("bob").get("/api/docs").status_code == 200                  # nobody else is affected


def test_the_routes_refuse_by_themselves_without_the_middleware(app):
    """Defence in depth: the parents' endpoints check the session, not only the guard."""
    c = app.client()
    pid, other = setup(c), c.post("/api/kids/profiles", json={"name": "Leo", "music": True}).json()["profile"]["id"]
    enter(c, pid)
    app.child = None
    plain = FastAPI()
    plain.include_router(make_kids_router(app.session, app.store, lambda u, p: True, voice=lambda: app.voice))
    d = TestClient(plain, base_url="https://testserver", cookies=c.cookies)
    for path, body in (("pin", {"password": "x", "pin": "97531"}), ("profiles", {"name": "X"}), ("profiles/delete", {"id": other}),
                       ("profiles/voice/delete", {"id": pid}), ("enter", {"profile": other}), ("enter", {})):
        assert d.post(f"/api/kids/{path}", json=body).status_code == 403, path
    assert d.post("/api/kids/profiles/voice", data={"id": pid}, files={"clip1": b"x"}).status_code == 403
    assert d.post("/api/kids/enter", json={"profile": pid}).status_code == 200    # the same child: nothing changes
    assert d.get("/api/kids").json()["active"]["id"] == pid
    assert len(app.store.profiles("alice")) == 2 and app.store.check_pin("alice", PIN)


# ---------------------------------------------------------------- the device lock

def test_a_new_login_on_a_locked_device_is_still_in_kids_mode(app, clock):
    c = app.client()
    pid = setup(c)
    enter(c, pid)
    clock[0] += 13 * 3600                        # the session is gone (also after a restart)
    assert c.get("/api/kids").status_code == 401
    login(c)
    assert c.get("/api/kids").json()["active"]["id"] == pid and c.get("/api/docs").status_code == 403
    phone = app.client()                         # another device of the parent
    assert phone.get("/api/kids").json()["active"] is None and phone.get("/api/docs").status_code == 200
    assert c.post("/api/kids/leave", json={"pin": PIN}).status_code == 200
    assert COOKIE not in c.cookies
    login(c)
    assert c.get("/api/kids").json()["active"] is None and c.get("/api/docs").status_code == 200


def test_the_old_cookie_is_worthless_after_leaving(app):
    c = app.client()
    pid = setup(c)
    enter(c, pid)
    token = c.cookies[COOKIE]
    assert c.post("/api/kids/leave", json={"pin": PIN}).status_code == 200
    assert app.store.device_profile("alice", token) is None


def test_a_lost_lock_cookie_is_sent_again(app, clock):
    """The answer to "enter" can get lost on a bad connection: the session is locked, the device must be too."""
    c = app.client()
    pid = setup(c)
    enter(c, pid)
    token = c.cookies[COOKIE]
    assert "set-cookie" not in c.get("/api/kids").headers
    for lost in (None, "x" * 43):
        c.cookies.delete(COOKIE)
        if lost:
            c.cookies.set(COOKIE, lost, domain="testserver.local", path="/")
        assert c.get("/api/kids").json()["active"]["id"] == pid
        assert token in c.cookies.jar._cookies["testserver.local"]["/"][COOKIE].value
    assert len(app.store._load("alice")["devices"]) == 1                 # no second lock
    clock[0] += 13 * 3600
    login(c)
    assert c.get("/api/docs").status_code == 403
    c.cookies.delete(COOKIE)
    assert c.post("/api/kids/leave", json={"pin": PIN}).status_code == 200
    login(c)
    assert c.get("/api/docs").status_code == 200


def test_leaving_removes_the_lock_also_without_the_cookie(app):
    c = app.client()
    enter(c, setup(c))
    c.cookies.delete(COOKIE)
    assert c.post("/api/kids/leave", json={"pin": PIN}).status_code == 200
    assert app.store._load("alice")["devices"] == []


def test_deleting_the_profile_elsewhere_keeps_the_tablet_locked(app):
    c = app.client()
    pid = setup(c, music=True, save=True)
    enter(c, pid)
    assert app.client().post("/api/kids/profiles/delete", json={"id": pid}).status_code == 200
    d = c.get("/api/kids").json()["active"]
    assert d["id"] == pid and d["music"] is False and d["save"] is False
    assert c.post("/api/music/search").status_code == 403 and c.get("/api/docs").status_code == 403
    login(c)
    assert c.get("/api/docs").status_code == 403
    assert c.post("/api/kids/leave", json={"pin": PIN}).status_code == 200 and c.get("/api/docs").status_code == 200


def test_entering_again_replaces_the_lock_of_this_device(app):
    c = app.client()
    pid = setup(c)
    for _ in range(3):
        enter(c, pid)
        next(iter(app.sessions._d.values())).kids = None      # as if the session had been unlocked some other way
    assert len(app.store._load("alice")["devices"]) == 1


# ---------------------------------------------------------------- leave

def test_leave_with_pin_or_password(app):
    c = app.client()
    pid = setup(c)
    for body in ({"pin": PIN}, {"password": PASSWORD["alice"]}):
        enter(c, pid)
        assert c.post("/api/kids/leave", json={}).status_code == 400
        assert c.post("/api/kids/leave", json={"pin": 2580}).status_code == 400
        r = c.post("/api/kids/leave", json={"pin": "2581"})
        assert r.status_code == 403 and "密碼" in r.json()["error"]
        assert c.post("/api/kids/leave", json={"password": PASSWORD["bob"]}).status_code == 403
        assert c.get("/api/docs").status_code == 403
        assert c.post("/api/kids/leave", json=body).json() == {"ok": True}
        assert c.get("/api/kids").json()["active"] is None and app.calls[-1] == ("leave",)
    assert c.post("/api/kids/leave", json={}).status_code == 200       # not in Kids mode: nothing to do


def test_a_wrong_password_next_to_a_right_pin_does_not_open(app):
    c = app.client()
    enter(c, setup(c))
    assert c.post("/api/kids/leave", json={"password": "x", "pin": PIN}).status_code == 403


def test_wrong_pins_make_the_wait_grow_to_five_minutes(app, clock):
    c = app.client()
    enter(c, setup(c))
    codes = [c.post("/api/kids/leave", json={"pin": f"{i}{i}72"}).status_code for i in range(5)]
    assert codes == [403] * 4 + [429]
    for wait in (30, 60, 120, 300, 300, 300):
        r = c.post("/api/kids/leave", json={"pin": PIN})              # even the right one waits
        assert r.status_code == 429 and r.json()["retry_s"] == wait
        assert "or use your account password." in r.json()["error"] and "或改用帳號密碼。" in r.json()["error"]
        clock[0] += wait - 1
        assert c.post("/api/kids/leave", json={"pin": PIN}).json()["retry_s"] == 1
        clock[0] += 1
        r = c.post("/api/kids/leave", json={"pin": "9172"})
        assert r.status_code == 429 and 0 < r.json()["retry_s"] <= 300
    clock[0] += 300
    assert c.post("/api/kids/leave", json={"pin": PIN}).status_code == 200
    enter(c, app.store.profiles("alice")[0]["id"])
    assert c.post("/api/kids/leave", json={"pin": "9172"}).status_code == 403     # the count starts again


def test_wrong_passwords_have_their_own_count(app, clock):
    c = app.client()
    enter(c, setup(c))
    codes = [c.post("/api/kids/leave", json={"password": f"guess {i}"}).status_code for i in range(5)]
    assert codes == [403] * 4 + [429]
    for wait in (30, 60, 120, 300, 900, 900):
        r = c.post("/api/kids/leave", json={"password": PASSWORD["alice"]})
        assert r.status_code == 429 and r.json()["retry_s"] == wait and "account password" not in r.json()["error"]
        clock[0] += wait
        assert c.post("/api/kids/leave", json={"password": "guess"}).status_code == 429
    assert c.post("/api/kids/leave", json={"pin": PIN}).status_code == 200        # the PIN still works


def test_a_child_on_the_pin_pad_cannot_keep_the_parent_out(app):
    c = app.client()
    pid = setup(c)
    enter(c, pid)
    for i in range(40):
        c.post("/api/kids/leave", json={"pin": f"{4000 + 7 * i}"})
    assert c.post("/api/kids/leave", json={"pin": PIN}).status_code == 429
    assert c.post("/api/kids/leave", json={"password": PASSWORD["alice"]}).status_code == 200
    enter(c, pid)
    assert c.post("/api/kids/leave", json={"pin": PIN}).status_code == 200        # the password cleared both counts


def test_the_pin_does_not_clear_the_password_count(app):
    """Otherwise somebody who knows only the PIN could leave and enter again and guess the password without a limit."""
    c = app.client()
    pid = setup(c)
    for _ in range(4):
        assert c.post("/api/kids/pin", json={"password": "guess", "pin": "97531"}).status_code == 403
    enter(c, pid)
    assert c.post("/api/kids/leave", json={"pin": PIN}).status_code == 200
    assert c.post("/api/kids/pin", json={"password": "guess", "pin": "97531"}).status_code == 429


def test_the_limit_is_per_user_not_per_session_or_device(app):
    c, d = app.client(), app.client()
    pid = setup(c)
    enter(c, pid), enter(d, pid)
    for i in range(5):
        (c, d)[i % 2].post("/api/kids/leave", json={"pin": "9172"})
        (c, d)[i % 2].post("/api/kids/leave", json={"password": "wrong"})
    login(c)                                                           # a new session does not help
    for x in (c, d):
        assert x.post("/api/kids/leave", json={"pin": PIN}).status_code == 429
        assert x.post("/api/kids/leave", json={"password": PASSWORD["alice"]}).status_code == 429
    phone = app.client()                                               # the password of the PIN dialog is the same count
    assert phone.post("/api/kids/pin", json={"password": PASSWORD["alice"], "pin": "97531"}).status_code == 429
    b = app.client("bob")
    assert b.post("/api/kids/pin", json={"password": PASSWORD["bob"], "pin": "97531"}).status_code == 200


def test_parallel_guesses_do_not_get_more_tries(app):
    c = app.client()
    enter(c, setup(c))
    checked = []
    real = app.store.check_pin
    app.store.check_pin = lambda u, p: (checked.append(p), time.sleep(0.02), real(u, p))[2]
    codes = []

    def guess(i):
        x = TestClient(app.app, base_url="https://testserver", cookies=c.cookies)
        codes.append(x.post("/api/kids/leave", json={"pin": f"{4000 + 7 * i}"}).status_code)
    threads = [threading.Thread(target=guess, args=(i,)) for i in range(20)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert len(checked) == 5 and codes.count(429) >= 15 and 200 not in codes


def test_limiter_forgets_after_a_day(clock):
    lim = PinLimiter()
    for kind in ("pin", "password"):
        assert [lim.take(kind, "Alice") for _ in range(6)] == [0] * 5 + [30] and lim.take(kind, "bob") == 0
    assert lim.take("pin", "alice") == 30
    clock[0] += 24 * 3600 + 1
    assert [lim.take("pin", "alice") for _ in range(6)] == [0] * 5 + [30]
    lim.clear("pin", "alice")
    assert lim.take("pin", "alice") == 0 and lim.retry_s("pin", "alice") == 0 and lim.retry_s("password", "nobody") == 0


def test_bcrypt_runs_outside_the_event_loop(app, monkeypatch):
    c = app.client()
    enter(c, setup(c))
    where = []
    real = app.store.check_pin
    app.store.check_pin = lambda u, p: (where.append(threading.current_thread() is not loop[0]), real(u, p))[1]
    loop = []

    @app.app.get("/api/health")
    async def health():
        loop.append(threading.current_thread())
        return {}
    c.get("/api/health")
    assert c.post("/api/kids/leave", json={"pin": PIN}).status_code == 200 and where == [True]


# ---------------------------------------------------------------- voiceprint routes

def wav(seconds=1.0):
    buf = io.BytesIO()
    sf.write(buf, (0.1 * np.sin(np.arange(int(16000 * seconds)) / 5)).astype(np.float32), 16000, format="WAV")
    return buf.getvalue()


def test_voice_upload(app, tmp_path):
    c = app.client()
    pid = setup(c)
    files = {f"clip{i}": ("c.wav", wav(2.0), "audio/wav") for i in (1, 2, 3)}
    r = c.post("/api/kids/profiles/voice", data={"id": pid}, files=files)
    assert r.status_code == 200 and r.json()["profiles"][0]["voice"] is True
    assert app.voice.seen == [[32000] * 3] and app.store.voices("alice")[pid].tolist() == [0.5] * 4
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == ["alice.json", "alice.json.lock"]    # no audio
    assert c.post("/api/kids/profiles/voice/delete", json={"id": pid}).json()["profiles"][0]["voice"] is False
    assert c.post("/api/kids/profiles/voice/delete", json={}).status_code == 400


def test_bad_voice_uploads(app):
    c = app.client()
    pid = setup(c)
    url = "/api/kids/profiles/voice"
    assert c.post(url, data={"id": "nope"}, files={"clip1": wav()}).status_code == 404
    assert c.post(url, data={"id": pid}).status_code == 400
    assert c.post(url, data={"id": pid}, files={"clip1": b"not audio"}).status_code == 400
    assert c.post(url, data={"id": pid}, files={"clip1": b"x" * (2 * 1024 * 1024 + 1)}).status_code == 413
    r = c.post(url, data={"id": pid}, files={"clip1": wav(11.0)})
    assert r.status_code == 400 and "10" in r.json()["error"]
    r = c.post(url, data={"id": pid}, files={"clip1": wav()})
    assert r.status_code == 400 and "three sentences" in r.json()["error"]        # the message of the model wrapper
    assert app.store.voices("alice") == {}
    app.voice.available = False
    assert c.post(url, data={"id": pid}, files={"clip1": wav()}).status_code == 503
    assert c.get("/api/kids").json()["voice_available"] is False


# ---------------------------------------------------------------- logs

def test_nothing_private_in_the_log(app, caplog):
    caplog.set_level(logging.DEBUG)
    c = app.client()
    pid = setup(c, name="Emmanuelle")
    enter(c, pid)
    token = c.cookies[COOKIE]
    c.get("/api/docs")
    for body in ({"pin": "9172"}, {"password": "secret-guess"}, {"pin": PIN}):
        c.post("/api/kids/leave", json=body)
    c.post("/api/kids/profiles/delete", json={"id": pid})
    text = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("vision-voice"))
    assert "kids: enter" in text and "kids: leave" in text and "kids: wrong pin" in text and "kids: wrong password" in text
    for secret in ("Emmanuelle", PIN, "9172", "secret-guess", PASSWORD["alice"], token, pid, "alice"):
        assert secret not in text


def test_async_callbacks(tmp_path, monkeypatch):
    monkeypatch.setattr(ks, "PIN_COST", 4)
    a, done = App(tmp_path), []

    async def on_enter(s, pid):
        await asyncio.sleep(0)
        done.append(pid)
    app = FastAPI()
    app.include_router(make_kids_router(a.session, a.store, lambda u, p: True, on_enter=on_enter, voice=lambda: None))
    c = a.client()
    pid = setup(c)
    d = TestClient(app, base_url="https://testserver", cookies=c.cookies)
    assert d.post("/api/kids/enter", json={"profile": pid}).status_code == 200 and done == [pid]
    assert json.loads(d.get("/api/kids").text)["active"]["id"] == pid


# ---------------------------------------------------------------- raw requests to a real HTTP server
# httpx tidies up URLs and headers before it sends them, an attacker does not: these go over a socket byte by byte.

class Raw:
    def __init__(self, app):
        import uvicorn
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error", lifespan="off"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        end = time.time() + 10
        while not self.server.started and time.time() < end:
            time.sleep(0.01)
        self.port = self.server.servers[0].sockets[0].getsockname()[1]

    def __call__(self, line, *headers, body=b""):
        """(status, response text) of one request; `line` is the request line without the version."""
        head = [f"{line} HTTP/1.1", "Host: testserver", "Connection: close", *headers]
        if body or line.startswith("POST"):
            head.append(f"Content-Length: {len(body)}")
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
            s.sendall("\r\n".join(head).encode("utf-8") + b"\r\n\r\n" + body)
            data = b""
            while chunk := s.recv(65536):
                data += chunk
        return int(data.split(b" ", 2)[1]), data.decode("utf-8", "replace")

    def close(self):
        self.server.should_exit = True
        self.thread.join(10)


@pytest.fixture
def raw(app):
    r = Raw(app.app)
    yield r
    r.close()


WS = ("Upgrade: websocket", "Connection: Upgrade", "Sec-WebSocket-Version: 13", "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==")


def test_attacks_over_the_wire(app, raw):
    c = app.client()
    pid = setup(c)
    free, me = app.client(), f"Cookie: {SESSION}={c.cookies[SESSION]}"
    other = f"Cookie: {SESSION}={free.cookies[SESSION]}"
    assert raw("GET /api/docs", me)[0] == 200 and raw("GET /api/%64ocs", me)[0] == 200      # the probes work in normal mode
    enter(c, pid)
    assert raw("GET /api/docs", other)[0] == 200                  # the parent's other device
    app.reached.clear()

    for method in ("GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE", "TRACE", "PROPFIND", "get", "gEt"):
        for path in ("/api/docs", "/api/logout", "/api/kids/enter", "/api/kids/pin"):
            assert raw(f"{method} {path}", me)[0] in (400, 403), (method, path)
    for path in ("/api/docs.", "/api/docs/", "/api/docs;", "/api/docs;a=b", "/api;a/docs", "/api/docs?x=/api/turn", "/api/docs#/api/kids",
                 "/api/%64ocs", "/api/%2564ocs", "/%61%70%69/docs", "/api%2Fdocs", "/api%2fdocs", "/api/docs%00", "/api/docs%0a", "/api/docs%20",
                 "//api/docs", "/api//docs", "///api/docs", "/./api/docs", "/api/./docs", "/static/../api/docs", "/static/%2e%2e/api/docs",
                 "/static/..%2f..%2fapi/docs", "/api/kids/../docs", "/api/kids/%2e%2e/docs", "/API/docs", "/api/DOCS", "/Api/Docs", "\\api\\docs",
                 "/api\\docs", "http://testserver/api/docs", "http://testserver//api/docs", "/api/docsé", "*"):
        status, text = raw(f"GET {path}", me)
        assert status in (400, 403), (path, status)
        assert status == 400 or '"kids":true' in text, path
    for path in ("/api/kids/", "//api/kids", "/api/kids.", "/api/kids;x", "/API/KIDS", "/api/./kids", "/api/%2e/kids"):
        assert raw(f"GET {path}", me)[0] == 403, path             # also of an allowed path only the exact form
    assert raw("GET /api/%6bids", me)[0] == 200                   # one decoding, as the router does it

    for name in ("X-HTTP-Method-Override", "X-HTTP-Method", "X-Method-Override", "X-Original-Method"):
        assert raw("GET /api/docs", me, f"{name}: POST")[0] == 403
        assert raw("POST /api/docs?_method=GET", me, f"{name}: GET")[0] == 403
        assert raw("GET /api/kids", me, f"{name}: DELETE")[0] == 200
    for name in ("X-Original-URL", "X-Rewrite-URL", "X-Forwarded-Path", "X-Forwarded-Prefix", "X-Script-Name"):
        assert '"active"' in raw("GET /api/kids", me, f"{name}: /api/docs")[1]
        assert raw("GET /api/docs", me, f"{name}: /api/kids")[0] == 403

    good, bad = c.cookies[SESSION], "x" * 43
    for cookies in ((f"{SESSION}={good}; {SESSION}={good}",), (f"{SESSION}={good}; {SESSION}={bad}",), (f"{SESSION}={bad}; {SESSION}={good}",),
                    (f"{SESSION}={good}; {SESSION}=",), (f'{SESSION}="{good}"',), (f"{SESSION}={good}", f"{SESSION}={bad}"),
                    (f"{SESSION}={bad}", f"{SESSION}={good}"), (f"{SESSION}={good}", f"{SESSION}={good}"), (f" {SESSION} = {good} ",)):
        for line in ("GET /api/docs", "POST /api/logout"):
            assert raw(line, *(f"Cookie: {x}" for x in cookies))[0] in (401, 403), (line, cookies)

    for path in ("/api/unknown", "/office/cool/x", "/api/wake/", "//api/wake", "/api/%77ake/", "/API/wake", "/api/docs", "/"):
        assert raw(f"GET {path}", me, *WS)[0] == 403, path        # the handshake is refused, the socket never opens
    assert app.reached == []                                      # none of all this came as far as a route
    with c.websocket_connect("wss://testserver/api/wake") as ws:
        assert ws.receive_text() == "alice"
