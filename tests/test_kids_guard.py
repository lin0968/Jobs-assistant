"""vv/kids/guard.py: the allow-list against EVERY route of the app, path tricks, the ASGI guard, the sentences."""
import asyncio
import re
from types import SimpleNamespace

import pytest
from conftest import PASSWORDS, login
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocketDisconnect

import vv.server as server
from vv.kids.guard import REFUSED as REFUSAL, KidsGuard, active, allowed_request, parse_kids_mode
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


# More ways to say it, one per "|". Enter sentences that contain a known name must also return it.
MORE_ENTER = """
start the kids mode|start kid mode|start child mode|start children mode|activate children's mode|enable kid mode for Leo|turn on child mode|
turn on the kids mode for Leo please|can you switch on kids mode|could you please enable kids mode for Emma|put the tablet in kids mode|
put this in kids mode|set it to kids mode|set kids mode on|switch over to kids mode|change to kids mode|go into kids mode|enter kids mode for Emma|
Emma wants to use kids mode|Emma wants to play, start kids mode|let Emma use kids mode|let's go to kids mode|hey, start kids mode|launch kids mode|
lock it in kids mode|please start the children's mode for my son Leo|I need kids mode|we need kids mode now|give me kids mode|begin kids mode|
start kids mode with Emma|start kids mode, Emma|start kids mode Emma|switch to Emma's kids mode|turn kids mode on for Emma|turn it to kids mode|
I'd like kids mode for Emma|can I have kids mode|can we have kids mode please|it's time for kids mode|make it kids mode|start kits mode|start kidsmode|
Please turn on kids mode.|switch the tablet to kids mode|put the iPad into kids mode for Leo|Emma's kids mode please|okay kids mode|
it's Emma's turn, start kids mode|Could we go to kids mode?|I want to start kids mode for Emma|kid mode on|children's mode on please|
Hey Jarvis, start kids mode|hey Nova start kids mode for Emma|Jarvis, turn on kids mode|
開兒童模式|啟動兒童模式|切到兒童模式|切換成兒童模式|換成兒童模式|轉成兒童模式|改成兒童模式|設定成兒童模式|調成兒童模式|幫我開兒童模式|請開兒童模式|
麻煩開兒童模式|請你幫我打開兒童模式|可不可以開兒童模式|能不能幫我切換到兒童模式|給安安開兒童模式|幫我女兒開兒童模式|幫我兒子開兒童模式|幫妹妹開兒童模式|
給小朋友用兒童模式|開兒童模式給安安用|進入安安的兒童模式|切換到安安的兒童模式|安安要玩，開兒童模式|安安要玩兒童模式|現在開兒童模式|我們來開兒童模式|
兒童模式開一下|兒童模式打開|把平板切換成兒童模式|把手機換成兒童模式|平板切到兒童模式|切換小朋友模式|小孩模式打開|兒童模式啟動|來開兒童模式吧|打開孩子模式|
開啟幼兒模式|切換到小孩子的模式|打開小孩用的模式|打開給小朋友用的模式|幫我把兒童模式打開|你可以開兒童模式嗎|請切換到兒童模式，謝謝|兒童模式，麻煩你|
幫我開一下兒童模式好不好|我要進入兒童模式|開啟 Emma 的兒童模式|幫 Leo 開兒童模式|啟用兒童模式|打開兒童專用模式|请打开儿童模式|帮安安开儿童模式|安安的兒童模式|
兒童模式給安安|把模式切換成兒童模式|幫小朋友開兒童模式|讓小孩用兒童模式|賈維斯，開啟兒童模式|嘿，小幫手，幫安安開兒童模式|Hey Jarvis，開啟兒童模式|
start kids mode, Emma wants to draw|My daughter wants to play, start kids mode|Start kids mode. Start kids mode.|start kids mode for my 5 year old|
turn on kids mode, my son wants to use the tablet|Turn on kids mode for Emma and Oliver|開兒童模式開兒童模式|開兒童模式，安安要畫畫|換安安用兒童模式|
小朋友要用，開兒童模式|我要讓安安玩兒童模式|安安要來畫畫了，幫我開兒童模式|幫我開兒童模式，妹妹要玩
"""
MORE_LEAVE = """
quit kids mode|disable kids mode|deactivate kids mode|switch off kids mode|kids mode off|back to normal mode|switch to normal mode|go back to the normal mode|
I want to get out of kids mode|we're finished with kids mode|we are done with kids mode|unlock kids mode|switch to adult mode|go to parent mode|grown-up mode|
leave child mode|exit children's mode|turn the kids mode off please|let me out of kids mode|take it out of kids mode|no more kids mode|cancel kids mode|
I'm done with kids mode|please turn off kids mode for Emma|can you turn off kids mode|could you please exit kids mode|I'd like to leave kids mode|
switch kids mode off|change back to normal mode|return to normal mode|exit from kids mode|let's leave kids mode|bring me back to normal mode|
Hey Jarvis, exit kids mode|取消兒童模式|停止兒童模式|關兒童模式|兒童模式關掉|兒童模式結束|幫我離開兒童模式|我要關掉兒童模式|我不要兒童模式了|不用兒童模式了|
回到一般模式|回一般模式|切回大人模式|換回大人模式|切換到大人模式|回到正常模式|恢復正常模式|跳出兒童模式|離開安安的兒童模式|從兒童模式出來|解鎖兒童模式|
不要再用兒童模式|停用兒童模式|幫我解除兒童模式|請幫我把兒童模式關掉|兒童模式可以關掉了|可以離開兒童模式了嗎|我要出去兒童模式|兒童模式關一下|幫安安離開兒童模式|
賈維斯，離開兒童模式|回去一般模式|I don't want kids mode anymore|This is mom, exit kids mode|I'm the parent, turn off kids mode|我是媽媽，離開兒童模式|
我是爸爸，請關掉兒童模式|I want to go back to normal mode|我要回到大人的模式|離開兒童模式離開兒童模式|Exit kids mode, exit kids mode!
"""
MORE_NEITHER = """
what does kids mode do|how does kids mode work|is there a kids mode|do you have a kids mode|when does kids mode end|kids mode is great|I like kids mode|
who turned on kids mode|did you turn off kids mode|is kids mode off|why can't I leave kids mode|how to exit kids mode|don't leave kids mode|
don't turn off kids mode|hey don't start kids mode|please do not start kids mode|I don't want to start kids mode|what's the PIN for kids mode|can I draw in kids mode|
I don't want kids mode|are we in kids mode|explain kids mode|how can I turn on kids mode|what happens in kids mode|play a song in kids mode|
draw a cat in kids mode|stop talking about kids mode|set a timer in kids mode|turn on airplane mode|start the model|what is normal mode|is normal mode better|
離開兒童模式要怎麼做|離開兒童模式需要密碼嗎|兒童模式可以聽音樂嗎|兒童模式可以畫畫嗎|兒童模式開著嗎|兒童模式有什麼功能|兒童模式是給誰用的|兒童模式安全嗎|
有沒有兒童模式|什麼時候要用兒童模式|不要離開兒童模式|不要關掉兒童模式|別關兒童模式|嘿不要開兒童模式|我不想開兒童模式|先不要開兒童模式|我不喜歡兒童模式|
誰開了兒童模式|為什麼開兒童模式|不用開兒童模式|為什麼不能離開兒童模式|現在是兒童模式嗎|可以開兒童模式了嗎|兒童模式的密碼是什麼|忘記兒童模式的密碼|
打開夜間模式|兒童模式很好玩|你知道兒童模式嗎|介紹一下兒童模式|什么是儿童模式|儿童模式怎么开|一般模式是什麼|兒童模式跟一般模式有什麼不同|可以在兒童模式畫畫嗎|
幫我畫兒童模式|離開兒童模式會怎樣|my daughter wants to draw|my son wants to know what kids mode is|小朋友想要知道兒童模式是什麼|換一個模式|
我是媽媽，什麼是兒童模式|安安要畫兒童模式|mode mode mode|模式模式
"""


def _more(text):
    return [t.strip() for t in text.split("|") if t.strip()]


def test_more_ways_to_say_it():
    wrong = []
    for t in _more(MORE_ENTER):
        want = next((n for n in NAMES if n in t), None)
        if parse_kids_mode(t, NAMES) != ("enter", want):
            wrong.append((t, parse_kids_mode(t, NAMES)))
    wrong += [(t, parse_kids_mode(t, NAMES)) for t in _more(MORE_LEAVE) if parse_kids_mode(t, NAMES) != ("leave", None)]
    wrong += [(t, parse_kids_mode(t, NAMES)) for t in _more(MORE_NEITHER) if parse_kids_mode(t, NAMES) is not None]
    assert not wrong


def test_no_input_is_slow():
    import time
    parse_kids_mode("兒童模式"), parse_kids_mode("kids mode")
    worst = 0.0
    words = ("請 幫我 給我 我 你 要 想 好的 嘿 喂 安安 小朋友 兒童 幫安安 把 平板 開 打開 離開 關掉 兒童模式 的 一下 謝謝你 嗎 了 "
             "please hey can_you we_want_to for emma the kids it_is_emmas_turn switch turn on off to now mode kids_mode").split()
    for w in words:
        w = w.replace("_", " ") + (" " if w.isascii() else "")
        for end in ("模式", "兒童模式", "兒童模式x", "mode", "kids mode", "kids mode xy"):
            t0 = time.perf_counter()
            parse_kids_mode((w * 100)[:56 if not w.isascii() else 108] + end, [*NAMES, "a", "我"])
            worst = max(worst, time.perf_counter() - t0)
    assert worst < 0.25    # about 0.02 s on a free CPU


# ---------------------------------------------------------------- the real server, once Kids mode is wired into it

@pytest.mark.skipif(not hasattr(server.S, "kids"), reason="Kids mode is not wired into vv/server.py in this branch")
def test_every_route_of_the_real_server_with_a_locked_session(app_client):
    """A real request to every route: what the lists refuse gets the refusal of the guard, the rest reaches its route."""
    c = app_client
    login(c)
    assert c.post("/api/kids/pin", json={"password": PASSWORDS["alice"], "pin": "2580"}).status_code == 200
    pid = c.post("/api/kids/profiles", json={"name": "Emma"}).json()["profile"]["id"]
    assert c.post("/api/kids/enter", json={"profile": pid}).status_code == 200
    refused = 0
    for method, path in routes_of(server.app):
        key = f"{method} {re.sub(r'{[^}]*}', '{}', path)}"
        url = re.sub(r"\{[^}]*\}", "0123456789abcdef", re.sub(r"\{name\}", "app.js", re.sub(r"\{[^}]*:path\}", "dist/app.js", path)))
        blocked = key not in _list(ALLOWED)
        if method == "WEBSOCKET":
            try:
                with c.websocket_connect(f"wss://testserver{url}", headers={"origin": "https://testserver"}):
                    assert not blocked, key
            except WebSocketDisconnect as e:
                assert blocked and e.code == 1008, key
            continue
        r = c.request(method, url, follow_redirects=False, **({"json": {}} if method == "POST" else {}))
        if blocked:
            refused += 1
            assert r.status_code == 403 and r.json() == {"error": REFUSAL, "kids": True}, key
            assert r.headers["content-security-policy"] and r.headers["cache-control"] == "no-store", key
        else:
            assert r.status_code != 403, (key, r.status_code)
    assert refused > 40 and c.get("/api/kids").json()["active"]["id"] == pid
    login(c)                                                           # a new login on this device
    assert c.get("/api/kids").json()["active"]["id"] == pid and c.get("/api/me").status_code == 403
    assert c.post("/api/kids/leave", json={"pin": "2580"}).status_code == 200
    assert c.get("/api/me").status_code == 200 and c.get("/api/kids").json()["active"] is None
