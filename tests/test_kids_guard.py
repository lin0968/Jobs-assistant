"""vv/kids/guard.py: the allow-list against EVERY route of the app, path tricks, the ASGI guard, the sentences."""
import asyncio
import re
from types import SimpleNamespace

import pytest
from starlette.routing import Route, WebSocketRoute

import vv.server as server
from vv.kids.guard import _ZH_ENTER, _ZH_LEAVE, KidsGuard, active, allowed_request, parse_kids_mode
from vv.kids.store import KidsStore

NOTHING = {"id": "a", "music": False, "save": False}
ALL = {"id": "a", "music": True, "save": True}

# Every route needs a decision here: a new one fails test_every_route_has_a_verdict until it is added to one of the lists
# (docs/KIDS_MODE.md, "A new route"). Path parameters are written {}.
ALLOWED = """
GET /                       GET /login                  GET /healthz                GET /robots.txt
GET /static/{}              GET /static/sections/{}     GET /static/vendor/{}
GET /api/health             GET /api/kids               POST /api/kids/leave
GET /api/draw/words         GET /api/draw/doodle        GET /api/draw/saved         GET /api/draw/saved/{}
GET /api/draw/saved/{}/png
POST /api/login             POST /api/turn              POST /api/reset             WEBSOCKET /api/wake
"""
WITH_PERMISSION = {"POST /api/draw/saved": "save", "POST /api/music/search": "music"}
REFUSED = """
POST /api/logout            GET /api/me                 POST /api/me/profile        POST /api/me/password
POST /api/report            POST /api/metrics/wake      GET /internal/smoke         GET /static/vendor/pdfjs/{}
GET /api/history            GET /api/history/export     POST /api/history/settings  POST /api/history/{}/continue
GET /api/history/{}         DELETE /api/history/{}      DELETE /api/history
GET /api/memory             POST /api/memory/settings   POST /api/memory            PATCH /api/memory/{}
DELETE /api/memory/{}       DELETE /api/memory
GET /api/docs               POST /api/docs              DELETE /api/docs            DELETE /api/docs/pending
GET /api/docs/{}            PATCH /api/docs/{}          DELETE /api/docs/{}         GET /api/docs/print/{}
GET /api/docs/{}/pdf        GET /api/docs/{}/original   POST /api/docs/{}/print-job
POST /api/docs/{}/summary   POST /api/docs/{}/ask
GET /wopi/files/{}          GET /wopi/files/{}/contents POST /wopi/files/{}/contents
GET /api/office/saves/{}    GET /office/browser/{}      POST /office/browser/{}     WEBSOCKET /office/cool/{}
POST /api/office/result
POST /api/kids/pin          POST /api/kids/profiles     POST /api/kids/profiles/delete
POST /api/kids/profiles/voice                           POST /api/kids/profiles/voice/delete
POST /api/kids/enter        DELETE /api/draw/saved/{}
"""


def _list(text):
    return {" ".join(x) for x in re.findall(r"([A-Z]+) (/\S*)", text)}


def routes_of(app):
    for r in app.routes:
        assert isinstance(r, (Route, WebSocketRoute)), f"a {type(r).__name__} needs a decision: {r}"
        for m in ["WEBSOCKET"] if isinstance(r, WebSocketRoute) else sorted(r.methods):
            yield m, r.path


def verdict(method, path):
    example = re.sub(r"\{[^}]*:path\}", "dist/app.js", path)
    example = re.sub(r"\{(name)\}", "app.js", example)
    example = re.sub(r"\{[^}]*\}", "0123456789abcdef", example)
    a, b = allowed_request(method, example, NOTHING), allowed_request(method, example, ALL)
    if a == b:
        return a
    return next(k for k in ("music", "save") if allowed_request(method, example, {**NOTHING, k: True}))


def test_every_route_has_a_verdict():
    allowed, refused = _list(ALLOWED), _list(REFUSED)
    assert not allowed & refused and not (allowed | refused) & set(WITH_PERMISSION)
    seen = 0
    for method, path in routes_of(server.app):
        key = f"{method} {re.sub(r'{[^}]*}', '{}', path)}"
        want = True if key in allowed else False if key in refused else WITH_PERMISSION.get(key)
        assert want is not None, f"new route {key}: decide whether a child may use it (docs/KIDS_MODE.md)"
        assert verdict(method, path) == want, key
        seen += 1
    assert seen > 50


def test_the_lists_hold_also_for_routes_that_are_not_mounted():
    for keys, want in ((_list(ALLOWED), True), (_list(REFUSED), False)):
        for key in keys:
            method, path = key.split(" ", 1)
            path = path.replace("/static/{}", "/static/{name}").replace("sections/{}", "sections/{name}").replace("vendor/{}", "vendor/{name}")
            assert verdict(method, path) == want, key
    for key, need in WITH_PERMISSION.items():
        assert verdict(*key.split(" ")) == need


def test_static_files_the_page_loads():
    for name in server.PUBLIC_STATIC | server.PRIVATE_STATIC:
        assert allowed_request("GET", f"/static/{name}", NOTHING), name
    for name in server.SECTION_STATIC:
        assert allowed_request("GET", f"/static/sections/{name}", NOTHING), name
    for name in server.VENDOR_STATIC:
        assert allowed_request("GET", f"/static/vendor/{name}", NOTHING), name
    html = (server.STATIC / "index.html").read_text(encoding="utf-8") + (server.STATIC / "login.html").read_text(encoding="utf-8")
    for url in re.findall(r'(?:src|href)="(/static/[^"]+)"', html):
        assert allowed_request("GET", url, NOTHING), url


TRICKS = [
    "", "//", "/.", "/..", "/login/", "/Login", "/LOGIN", "/api", "/api/", "/api/turn/", "//api/turn", "/api//turn", "/api/./turn",
    "/api/kids/../turn", "/api/turn/..", "/api/turn\n", "/api/turn\x00", "/api/turn ", " /api/turn", "/api/turn?x=1", "/api/turn#x",
    "/api/turn;x=1", "/api/turn%2f", "/api/%74urn", "/API/turn", "/api/Turn", "/api/turns", "/api/turn/extra", "api/turn", "/api\\turn",
    "/api/healthz", "/api/health/../docs", "/api/kids/", "/api/kids/leave/", "/api/kids/leave/../enter", "/api/kids/enter",
    "/static/", "/static", "/static/..", "/static/../api/docs", "/static/..%2fapi", "/static/.env", "/static/app.js/", "/static/app.js/x",
    "/static/a/../../api/docs", "/static/sections/", "/static/sections/../../api/docs", "/static/sections/x.css", "/static/vendor/pdfjs/pdf.min.mjs",
    "/static/app.js\n", "/static/app.js?/api/docs", "/static/APP.JS", "/static/../users.json", "/static/noextension", "/static/app..js",
    "/api/draw", "/api/draw/", "/api/draw/saved/", "/api/draw/saved/a/b", "/api/draw/saved/a.b", "/api/draw/saved/../../docs", "/api/draw/saved/a/png/",
    "/api/draw/saved/a/json", "/api/draw/saved/" + "a" * 65, "/api/draw/words/x", "/api/draw/saved/é", "/api/draw/saved/１", "/robots.txt/", "/robotsxtxt",
    "/office/browser/x", "/print/1", "/api/print", "/api/settings", "/favicon.ico", "http://x/api/turn", "*",
]


@pytest.mark.parametrize("path", TRICKS)
def test_path_tricks_are_refused(path):
    for method in ("GET", "POST", "WEBSOCKET"):
        assert not allowed_request(method, path, ALL), (method, path)


def test_only_exact_methods():
    for method in ("HEAD", "OPTIONS", "PUT", "PATCH", "DELETE", "TRACE", "CONNECT", "PROPFIND", "get", "post", "Get", "GET ", "", "websocket", "HTTP"):
        for path in ("/", "/login", "/api/turn", "/api/kids", "/api/kids/leave", "/api/draw/saved", "/api/draw/saved/a", "/api/wake", "/static/app.js"):
            assert not allowed_request(method, path, ALL), (method, path)
    assert not allowed_request("POST", "/", ALL) and not allowed_request("GET", "/api/turn", ALL)
    assert not allowed_request("GET", "/api/wake", ALL) and not allowed_request("WEBSOCKET", "/api/turn", ALL)


def test_permissions():
    for child, music, save in ((None, False, False), ({}, False, False), (NOTHING, False, False), (ALL, True, True),
                               ({"music": "yes", "save": 1}, False, False)):
        assert allowed_request("POST", "/api/music/search", child) is music
        assert allowed_request("POST", "/api/draw/saved", child) is save
        assert allowed_request("GET", "/api/draw/saved", child) and allowed_request("POST", "/api/turn", child)


# ---------------------------------------------------------------- active(), the ASGI guard

def test_active(tmp_path):
    store = KidsStore(tmp_path)
    p = store.save_profile("alice", {"name": "Emma", "music": True, "save": True})
    s = SimpleNamespace(user="alice")
    assert active(s, store) is None            # a session without the field
    s.kids = None
    assert active(s, store) is None
    s.kids = p["id"]
    assert active(s, store) == p
    store.save_profile("alice", {"id": p["id"], "music": False})
    assert active(s, store)["music"] is False   # live
    store.delete_profile("alice", p["id"])
    gone = active(s, store)
    assert gone["id"] == p["id"] and not gone["music"] and not gone["save"] and gone["name"] == ""
    s.kids = ""                                 # whatever is not None is locked
    assert active(s, store) is not None
    broken = SimpleNamespace(profile=lambda *a: 1 / 0)
    assert active(SimpleNamespace(user="alice", kids="x"), broken)["music"] is False


def _run(child, typ, method, path):
    """(reached the app?, messages sent)"""
    reached, sent = [], []

    async def app(scope, receive, send):
        reached.append(scope["path"])

    async def receive():
        return {"type": "websocket.connect"}

    async def send(m):
        sent.append(m)
    scope = {"type": typ, "path": path, "raw_path": path.encode("utf-8", "replace"), "headers": [], "query_string": b"",
             **({"method": method} if typ == "http" else {})}
    asyncio.run(KidsGuard(app, lambda conn: child)(scope, receive, send))
    return bool(reached), sent


def test_the_guard_refuses_http_and_websockets():
    assert _run(None, "http", "GET", "/api/docs")[0] and _run(None, "websocket", "", "/office/cool/x")[0]   # normal mode
    assert _run(NOTHING, "http", "POST", "/api/turn") == (True, []) and _run(NOTHING, "websocket", "", "/api/wake") == (True, [])
    ok, sent = _run(NOTHING, "http", "GET", "/api/docs")
    assert not ok and sent[0]["status"] == 403 and b'"kids":true' in sent[1]["body"] and "兒童模式".encode() in sent[1]["body"]
    ok, sent = _run(NOTHING, "websocket", "", "/office/cool/x")
    assert not ok and sent == [{"type": "websocket.close", "code": 1008}]    # never accepted
    for path in TRICKS:
        assert not _run(ALL, "http", "GET", path)[0] and not _run(ALL, "websocket", "", path)[0]
    assert _run(NOTHING, "lifespan", "", "")[0]


# ---------------------------------------------------------------- sentences

NAMES = ["Emma", "安安", "Leo", "Mary Ann", "樂樂", "Will"]
ENTER = {
    "start kids mode": None, "Start kids mode.": None, "turn on kids mode for Emma please": "Emma", "switch to kid mode": None,
    "open children's mode": None, "open children’s mode": None, "Kids mode, please!": None, "kids mode": None, "Kids mode on": None,
    "Can you turn kids mode on for Leo?": "Leo", "Start Emma's kids mode": "Emma", "kids mode for LEO": "Leo",
    "Please start Kids' Mode for my daughter Emma.": "Emma", "Put it in kids mode": None, "Let's start kids mode for Mary Ann": "Mary Ann",
    "start kids mode for mary-ann": "Mary Ann", "OK, start kids mode": None, "I'd like to start kids mode": None, "go to kids mode": None,
    "switch into kids mode now": None, "Will you start kids mode?": None, "start kids mode for Will": "Will", "start kids mode for Oliver": None,
    "開啟兒童模式": None, "打開小朋友模式": None, "幫安安開兒童模式": "安安", "進入小孩模式": None, "請幫我開啟安安的兒童模式。": "安安",
    "可以幫我打開兒童模式嗎？": None, "把兒童模式打開": None, "切換到兒童模式": None, "幫 Emma 開 Kids mode": "Emma", "我要用兒童模式": None,
    "給樂樂用兒童模式": "樂樂", "帮乐乐打开儿童模式": "樂樂", "打开儿童模式": None, "开启儿童模式": None, "进入小朋友模式": None,
    "開兒童模式給安安": "安安", "麻煩幫安安開一下兒童模式好嗎": "安安", "兒童模式": None, "幫小明開兒童模式": None, "安安要用兒童模式": "安安",
    "讓安安用兒童模式": "安安", "開始兒童模式吧": None, "啟動兒童模式,謝謝": None,
}
LEAVE = [
    "exit kids mode", "leave kids mode", "turn off kids mode", "Turn kids mode off", "stop kid's mode", "end kids mode", "close kids mode",
    "leave the kids mode now please", "I want to leave kids mode", "Can I leave kids mode?", "get out of kids mode", "Switch back to normal mode",
    "離開兒童模式", "關掉兒童模式", "解除兒童模式", "退出儿童模式", "关闭儿童模式。", "离开小朋友模式", "把兒童模式關掉", "請關閉兒童模式",
    "我要離開兒童模式", "可以關掉兒童模式嗎", "切換回一般模式", "不要兒童模式了", "結束小孩模式",
]
NEITHER = [
    "", "what is kids mode", "is kids mode on?", "how do I start kids mode?", "don't start kids mode", "never turn on kids mode",
    "tell me about kids mode", "kids mode is on", "why is kids mode on", "Emma likes kids mode", "should I turn on kids mode?",
    "start kids mode and draw a cat", "what can you do in kids mode", "the kids are in a good mood", "kids are in a bad mood",
    "turn on dark mode", "what does the mode button do", "modern art", "draw a cat", "start the car",
    "什麼是兒童模式", "兒童模式是什麼", "兒童模式怎麼開", "怎麼開啟兒童模式", "不要開兒童模式", "兒童模式開了嗎", "開兒童模式了嗎", "有開兒童模式嗎",
    "兒童模式嗎", "兒童模式好用嗎", "兒童模式裡可以做什麼", "我的手機有兒童模式", "開啟省電模式", "幫我畫一隻貓", "怎麼離開兒童模式",
    "kids mode " * 20,
]


def test_enter_sentences():
    assert {t: parse_kids_mode(t, NAMES) for t in ENTER} == {t: ("enter", n) for t, n in ENTER.items()}


def test_leave_sentences():
    assert {t: parse_kids_mode(t, NAMES) for t in LEAVE} == {t: ("leave", None) for t in LEAVE}


def test_other_sentences():
    assert {t: parse_kids_mode(t, NAMES) for t in NEITHER} == {t: None for t in NEITHER}


def test_without_names_and_with_odd_names():
    assert parse_kids_mode("start kids mode for Emma") == ("enter", None)
    for odd in ("", "§", "(", "mode", "kids", "兒童", "模式", "."):
        assert parse_kids_mode("start kids mode", [odd]) == ("enter", None)
        assert parse_kids_mode("開啟兒童模式", [odd]) == ("enter", None)
    assert parse_kids_mode("start kids mode for Ann", ["Joanna", "Ann"]) == ("enter", "Ann")
    assert parse_kids_mode("start kids mode for Joanna", ["Joanna", "Ann"]) == ("enter", "Joanna")


def test_the_chinese_patterns_are_in_simplified_characters():
    from vv.textnorm import to_simplified
    for p in _ZH_ENTER + _ZH_LEAVE:
        assert to_simplified(p) == p


def test_long_input_is_fast():
    import time
    t0 = time.perf_counter()
    for t in ("please " * 16 + "mode", "start kids mode for " + "a " * 49, "幫我" * 50 + "兒童模式", "可以" * 50 + "模式", "給" * 100 + "兒童模式嗎"):
        parse_kids_mode(t, NAMES)
    assert time.perf_counter() - t0 < 1.0
