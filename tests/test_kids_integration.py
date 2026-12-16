"""Kids mode and the drawing pad in the real app (fake models): the gate on every route, the turn path, what the child can
never see or reach, the device lock, and the drawing commands in normal mode."""
from __future__ import annotations

import io
import json
import re

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from PIL import Image
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocketDisconnect

import vv.server as server
from conftest import PASSWORDS, login

PIN = "2580"
ORIGIN = {"origin": "https://testserver"}


def jpeg() -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 30, 30)).save(b, "JPEG")
    return b.getvalue()


def events(r) -> list[dict]:
    assert r.status_code == 200, r.text
    return [json.loads(x) for x in r.text.splitlines() if x.strip()]


def say(c, text, **form) -> list[dict]:
    return events(c.post("/api/turn", data={"text": text, **form}))


def by_type(evs, t):
    return next((e for e in evs if e["type"] == t), None)


def final(evs) -> str:
    return by_type(evs, "done")["text"]


def add_child(c, **kw) -> str:
    r = c.post("/api/kids/profiles", json={"name": "Emma", "avatar": c.get("/api/kids").json().get("avatars", ["🦊"])[0],
                                           "lang": "auto", "music": False, "save": False, **kw})
    assert r.status_code == 200, r.text
    return next(p["id"] for p in c.get("/api/kids").json()["profiles"] if p["name"] == kw.get("name", "Emma"))


@pytest.fixture
def client(app_client):
    return app_client


@pytest.fixture
def parent(client):
    login(client)
    r = client.post("/api/kids/pin", json={"password": PASSWORDS["alice"], "pin": PIN})
    assert r.status_code == 200, r.text
    return client


@pytest.fixture
def child(parent):
    pid = add_child(parent)
    assert parent.post("/api/kids/enter", json={"profile": pid}).status_code == 200
    parent.child_id = pid
    return parent


# ---------------------------------------------------------------- the gate

ALLOWED_GET = ["/", "/api/health", "/api/kids", "/api/draw/words", "/api/draw/doodle?word=cat", "/api/draw/saved", "/healthz", "/robots.txt",
               "/static/style.css", "/static/app.js", "/static/pad.js", "/static/pad_core.js", "/static/pad.css", "/static/kids.js"]


def fill(path: str) -> str:
    return re.sub(r"\{[^}]+\}", lambda m: "x/y" if ":path" in m.group(0) else "0123456789abcdef", path)


def test_every_other_route_is_refused(child):
    """Walks every HTTP route of the app: outside the short list nothing answers anything but 403."""
    open_ = {("GET", p.split("?")[0]) for p in ALLOWED_GET} | {
        ("GET", "/login"), ("GET", "/api/draw/saved/{id}"), ("GET", "/api/draw/saved/{id}/png"), ("GET", "/static/{name}"),
        ("GET", "/static/sections/{name}"), ("GET", "/static/vendor/{name}"), ("POST", "/api/login"), ("POST", "/api/turn"),
        ("POST", "/api/reset"), ("POST", "/api/kids/leave")}
    open_ = {(m, re.sub(r"\{[^}]+\}", "{}", p)) for m, p in open_}
    seen = 0
    for r in server.app.routes:
        if not isinstance(r, APIRoute):
            continue
        for m in r.methods - {"HEAD", "OPTIONS"}:
            if (m, re.sub(r"\{[^}]+\}", "{}", r.path)) in open_ or r.path.startswith("/internal/"):
                continue
            kw = {"json": {}} if m in ("POST", "PUT", "PATCH") else {}
            resp = child.request(m, fill(r.path), follow_redirects=False, **kw)
            assert resp.status_code == 403 and resp.json().get("kids") is True, (m, r.path, resp.status_code, resp.text[:200])
            seen += 1
    assert seen > 40, seen   # documents, printing, office, history, memory, account, reports, kids administration ...


def test_allowed_gets_answer(child):
    for p in ALLOWED_GET:
        assert child.get(p).status_code == 200, p


@pytest.mark.parametrize("path", ["/api/docs/", "//api/docs", "/api//docs", "/API/docs", "/api/draw/../docs", "/api/draw/saved/../../docs",
                                  "/api/%64ocs", "/static/../api/docs", "/api/docs?x=/api/draw/words", "/office/browser/x.js", "/api/draw/wordsx",
                                  "/api/kids/profiles", "/api/me", "/api/history/export", "/api/memory"])
def test_path_tricks_do_not_open_a_feature(child, path):
    r = child.get(path, follow_redirects=False)
    assert r.status_code in (403, 404), (path, r.status_code)
    if r.status_code == 404:
        assert "document" not in r.text.lower()


def test_websockets_only_wake(child):
    for r in server.app.routes:
        if isinstance(r, WebSocketRoute) and r.path != "/api/wake":
            with pytest.raises(WebSocketDisconnect):
                with child.websocket_connect(fill(r.path), headers=ORIGIN) as ws:
                    ws.receive_text()


def test_music_search_follows_the_parents_choice(parent):
    pid = add_child(parent, name="Max", music=True)
    parent.post("/api/kids/enter", json={"profile": pid})
    assert parent.post("/api/music/search", json={"query": "twinkle twinkle"}).status_code == 200
    parent.post("/api/kids/leave", json={"pin": PIN})
    pid = add_child(parent, name="Mia")
    parent.post("/api/kids/enter", json={"profile": pid})
    assert parent.post("/api/music/search", json={"query": "twinkle twinkle"}).status_code == 403


# ---------------------------------------------------------------- the page

def test_kids_page_has_no_adult_scripts(child):
    page = child.get("/").text
    body = re.search(r"<body[^>]*>", page).group(0)
    assert 'class="kids"' in body and "Emma" in body
    for x in ("docs.js", "documents.js", "panel.js", "history_tabs.js", "cloud_drive.js", "smart_butler.js"):
        assert f"/{x}" not in page, x
    assert all(f'src="/static/{x}"' in page for x in ("pad.js", "pad_core.js", "kids.js", "app.js"))


def test_name_is_escaped(parent):
    r = parent.post("/api/kids/profiles", json={"name": "\"><script>x", "avatar": parent.get("/api/kids").json().get("avatars", ["🦊"])[0],
                                                "lang": "auto", "music": False, "save": False})
    if r.status_code == 200:
        pid = parent.get("/api/kids").json()["profiles"][0]["id"]
        parent.post("/api/kids/enter", json={"profile": pid})
        assert "<script>x" not in parent.get("/").text


def test_normal_page_is_unchanged(parent):
    page = parent.get("/").text
    assert "<body>" in page and "panel.js" in page and "data-child" not in page


# ---------------------------------------------------------------- entering, leaving, the device lock

def test_needs_a_pin_first(client):
    login(client)
    pid = add_child(client)
    assert client.post("/api/kids/enter", json={"profile": pid}).status_code == 409
    assert client.get("/api/docs").status_code == 200


def test_leaving_needs_the_pin(child):
    assert child.post("/api/kids/leave", json={}).status_code in (400, 403)
    assert child.post("/api/kids/leave", json={"pin": "9999"}).status_code == 403
    assert child.get("/api/docs").status_code == 403
    assert child.post("/api/kids/leave", json={"pin": PIN}).status_code == 200
    assert child.get("/api/docs").status_code == 200


def test_a_child_cannot_change_the_rules(child):
    for path, body in (("/api/kids/pin", {"password": PASSWORDS["alice"], "pin": "2468"}),
                       ("/api/kids/profiles", {"id": child.child_id, "name": "Emma", "music": True, "save": True}),
                       ("/api/kids/profiles/delete", {"id": child.child_id}), ("/api/kids/enter", {"profile": child.child_id}),
                       ("/api/logout", {})):
        assert child.post(path, json=body).status_code == 403, path
    assert set(child.get("/api/kids").json()) == {"active"}


def test_lock_survives_a_new_login_and_a_restart(child, monkeypatch):
    child.cookies.delete(server.COOKIE)                      # the session is gone (expired, or the server was restarted)
    assert child.get("/api/kids").status_code == 401
    login(child)                                             # e.g. with the password the browser has saved
    assert child.get("/api/docs").status_code == 403
    assert 'class="kids"' in child.get("/").text
    assert child.post("/api/kids/leave", json={"pin": PIN}).status_code == 200
    child.post("/api/logout", json={})
    login(child)
    assert child.get("/api/docs").status_code == 200         # unlocked for good


def test_other_devices_of_the_parent_are_not_locked(child):
    with TestClient(server.app, base_url="https://testserver") as other:
        login(other)
        assert other.get("/api/docs").status_code == 200


def test_permission_changes_apply_at_once(child):
    with TestClient(server.app, base_url="https://testserver") as phone:
        login(phone)
        p = phone.get("/api/kids").json()["profiles"][0]
        assert child.post("/api/music/search", json={"query": "x"}).status_code == 403
        assert phone.post("/api/kids/profiles", json={**p, "music": True}).status_code == 200
        assert child.post("/api/music/search", json={"query": "twinkle"}).status_code == 200
        assert phone.post("/api/kids/profiles/delete", json={"id": p["id"]}).status_code == 200
        assert child.get("/api/docs").status_code == 403     # still locked, with no permissions left
        assert child.post("/api/music/search", json={"query": "twinkle"}).status_code == 403


# ---------------------------------------------------------------- turns in Kids mode

def test_draws_a_cat(child):
    ev = by_type(say(child, "draw a cat"), "draw")
    assert ev["op"] == "show" and ev["items"][0]["word"] == "cat" and ev["items"][0]["strokes"]
    assert by_type(say(child, "畫一隻狗"), "draw")["items"][0]["word"] == "dog"


def test_parents_conversation_and_memory_stay_private(parent):
    fake = server.S.assistant
    say(parent, "my secret is strawberry")
    parent.post("/api/memory/settings", json={"enabled": True})
    say(parent, "remember that the safe code is 4711")
    pid = add_child(parent)
    parent.post("/api/kids/enter", json={"profile": pid})
    seen = []

    async def complete(system, user, max_tokens=32):
        seen.append(system + user)
        return "Lions eat meat because they are strong hunters."
    fake.complete = complete
    n = len(fake.calls)
    evs = say(parent, "what do lions eat")
    assert "hunters" in final(evs)
    assert seen and not any("strawberry" in s or "4711" in s for s in seen)
    assert not any("text" in c for c in fake.calls[n:])      # never the normal chat path (Assistant.reply)
    parent.post("/api/kids/leave", json={"pin": PIN})
    fake.calls.clear()
    say(parent, "hello again")
    assert fake.calls[0]["history"] == 0                     # nor the child's conversation in the parent's


def test_image_is_ignored(child):
    evs = events(child.post("/api/turn", data={"text": "draw a cat"}, files={"image": ("x.jpg", jpeg(), "image/jpeg")}))
    assert by_type(evs, "draw")


@pytest.mark.parametrize("text", ["print my document", "open Writer", "what's the weather today", "what's my update", "read my emails",
                                  "search the internet for games", "open the settings", "add milk to my shopping list", "remember that I like cake",
                                  "打開文件", "列印文件", "打開 Writer", "今天天氣如何", "記住我喜歡蛋糕", "上網查一下恐龍", "打開設定", "set a timer for 5 minutes"])
def test_adult_features_get_a_fixed_line(child, text):
    evs = say(child, text)
    assert {e["type"] for e in evs} <= {"delta", "audio", "done"}, evs
    assert "grown-ups" in final(evs) or "大人" in final(evs), final(evs)


def test_music_is_off_unless_allowed(child):
    evs = say(child, "play some music by the Beatles")
    assert by_type(evs, "music") is None and "Music is off" in final(evs)
    assert "音樂" in final(say(child, "播放周杰倫的歌"))


def test_clock_and_sums_are_computed(child):
    assert "84" in final(say(child, "what's 12 times 7"))
    assert by_type(say(child, "現在幾點"), "command")["kind"] == "world_clock"


def test_asking_to_leave_opens_the_pin_pad(child):
    evs = say(child, "exit kids mode")
    assert by_type(evs, "kids")["op"] == "pin" and child.get("/api/docs").status_code == 403


def test_no_history_is_stored(parent):
    parent.post("/api/history/settings", json={"enabled": True, "retention_days": 30})
    pid = add_child(parent)
    parent.post("/api/kids/enter", json={"profile": pid})
    say(parent, "why is the sky blue")
    parent.post("/api/kids/leave", json={"pin": PIN})
    assert parent.get("/api/history").json()["conversations"] == []


# ---------------------------------------------------------------- saving

def doc(**kw):
    b = io.BytesIO()
    Image.new("RGB", (60, 40), (255, 255, 255)).save(b, "PNG")
    import base64
    return {"title": "cat", "word": "cat", "doc": {"v": 1, "ops": []}, "png": base64.b64encode(b.getvalue()).decode(), **kw}


def test_saving_needs_the_parents_permission(parent):
    pid = add_child(parent)
    parent.post("/api/kids/enter", json={"profile": pid})
    pad = json.dumps({"open": True, "word": "cat", "words": ["cat"], "dirty": True})
    assert parent.post("/api/draw/saved", json=doc()).status_code == 403
    assert by_type(say(parent, "save my drawing", pad=pad), "draw")["op"] == "none"
    parent.post("/api/kids/leave", json={"pin": PIN})
    p = parent.get("/api/kids").json()["profiles"][0]
    parent.post("/api/kids/profiles", json={**p, "save": True})
    parent.post("/api/kids/enter", json={"profile": pid})
    assert by_type(say(parent, "save my drawing", pad=pad), "draw")["op"] == "save"
    r = parent.post("/api/draw/saved", json=doc())
    assert r.status_code == 200, r.text
    items = parent.get("/api/draw/saved").json()["items"]
    assert [i["id"] for i in items] == [r.json()["id"]]
    assert parent.get(f"/api/draw/saved/{r.json()['id']}/png").headers["content-type"] == "image/png"
    assert parent.delete(f"/api/draw/saved/{r.json()['id']}").status_code == 403
    parent.post("/api/kids/leave", json={"pin": PIN})
    assert parent.get("/api/draw/saved").json()["items"] == []                                  # the parent's own list
    assert len(parent.get(f"/api/draw/saved?child={pid}").json()["items"]) == 1


# ---------------------------------------------------------------- normal mode

def test_drawing_works_in_normal_mode_too(parent):
    assert by_type(say(parent, "draw a cat"), "draw")["op"] == "show"
    assert by_type(say(parent, "what does a cat eat"), "draw") is None
    evs = say(parent, "the red one", pad=json.dumps({"open": True, "word": "cat", "words": ["cat"], "tool": "fill"}))
    assert by_type(evs, "draw")["op"] == "color"


def test_starting_kids_mode_by_voice(client):
    login(client)
    assert by_type(say(client, "start kids mode"), "kids")["op"] == "setup"
    client.post("/api/kids/pin", json={"password": PASSWORDS["alice"], "pin": PIN})
    pid = add_child(client)
    ev = by_type(say(client, "start kids mode"), "kids")
    assert ev == {"type": "kids", "op": "enter", "profile": pid}
    add_child(client, name="Max")
    assert by_type(say(client, "start kids mode"), "kids")["op"] == "none"
    assert by_type(say(client, "start kids mode for Emma"), "kids")["profile"] == pid


def test_bad_pad_field_is_harmless(parent):
    for bad in ("", "{", "[]", "1", json.dumps({"open": "yes"}), "x" * 5000):
        assert by_type(say(parent, "hello", pad=bad), "done")
