"""What a session in Kids mode may do, and the sentences that switch the mode on and off.

Deny by default: allowed_request() knows the few requests a child needs, everything else (also a route that is added
tomorrow) is refused. The path must be exactly one of the patterns: no trailing or double slash, dot segment, escape,
upper case or line break gets through, because such a path is not repaired but refused.
KidsGuard is the ASGI middleware that applies the list to HTTP and WebSocket requests alike.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any, Callable, Iterable

from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

from ..textnorm import to_simplified
from .store import KidsStore, Profile, locked_profile

log = logging.getLogger("vision-voice.kids")

REFUSED = "This is off in Kids mode. 兒童模式中無法使用。"

_FILE = r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)+"   # one path segment with an extension; the routes have their own lists of names
_ID = r"[A-Za-z0-9_-]{1,64}"
# (method, full path, permission of the child or None). docs/KIDS_MODE.md says how to add a route.
ALLOW: tuple[tuple[str, str, str | None], ...] = (
    ("GET", r"/", None),
    ("GET", r"/login", None),
    ("GET", r"/healthz", None),
    ("GET", r"/robots\.txt", None),
    ("GET", rf"/static/{_FILE}", None),                  # the page loads all of its scripts; they hold no personal data
    ("GET", r"/static/sections/[a-z0-9_]+\.js", None),   # loaded by index.html at start; the tiles are gone
    ("GET", rf"/static/vendor/{_FILE}", None),           # voice-activity detection
    ("GET", r"/api/health", None),
    ("GET", r"/api/kids", None),
    ("GET", r"/api/draw/words", None),
    ("GET", r"/api/draw/doodle", None),
    ("GET", r"/api/draw/saved", None),
    ("GET", rf"/api/draw/saved/{_ID}", None),
    ("GET", rf"/api/draw/saved/{_ID}/png", None),
    ("POST", r"/api/login", None),
    ("POST", r"/api/turn", None),
    ("POST", r"/api/reset", None),
    ("POST", r"/api/kids/leave", None),
    ("POST", r"/api/draw/saved", "save"),
    ("POST", r"/api/music/search", "music"),
    ("WEBSOCKET", r"/api/wake", None),
)
_ALLOW = tuple((method, re.compile(path, re.ASCII), need) for method, path, need in ALLOW)


def allowed_request(method: str, path: str, profile: dict | None) -> bool:
    """method: "GET", "POST", … or "WEBSOCKET"; path: scope["path"] (what the router matches), not request.url.path."""
    child = profile or {}
    return any(method == m and rx.fullmatch(path) is not None and (need is None or child.get(need) is True)
               for m, rx, need in _ALLOW)


def refusal() -> JSONResponse:
    return JSONResponse({"error": REFUSED, "kids": True}, status_code=403, headers={"Cache-Control": "no-store"})


def active(session: Any, store: KidsStore) -> Profile | None:
    """The child of a session in Kids mode with the permissions of this moment, None in normal mode. A deleted (or
    unreadable) profile leaves the session locked, without any permission."""
    pid = getattr(session, "kids", None)
    if pid is None:
        return None
    try:
        return store.profile(session.user, pid) or locked_profile(pid)
    except Exception:  # noqa: BLE001 - never open the lock because of a disk error
        log.exception("kids: profiles unavailable; the session stays locked")
        return locked_profile(pid)


class KidsGuard:
    """ASGI middleware. child(conn) -> active child or None. Refused: HTTP 403, or a WebSocket that is never accepted."""

    def __init__(self, app, child: Callable[[HTTPConnection], dict | None]):
        self.app, self.child = app, child

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            child = self.child(HTTPConnection(scope))
            ws = scope["type"] == "websocket"
            if child is not None and not allowed_request("WEBSOCKET" if ws else scope["method"], scope["path"], child):
                log.info("kids: request refused")
                if ws:
                    await receive()   # websocket.connect
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await refusal()(scope, receive, send)
                return
        await self.app(scope, receive, send)


# ---------------------------------------------------------------- "start kids mode for Emma" / 「幫安安開兒童模式」
# Whole sentences only. A known name is replaced by § before matching; Chinese is matched in simplified characters
# without spaces, so the patterns below (written in traditional characters) cover both spellings.

_T2S = str.maketrans("現馬點來請煩託幫們給兒寶專鎖為讓囉嘍謝嗎開啟個進換轉動變設調離關閉結脫終復長媽",
                     "现马点来请烦托帮们给儿宝专锁为让啰喽谢吗开启个进换转动变设调离关闭结脱终复长妈")

_EN_PRE = (r"(?:(?:hey|hi|hello|ok|okay|alright|now|so|and|well|please|just|go ahead and|(?:can|could|would|will) (?:you|we)(?: please)?|"
           r"id like (?:you )?to|(?:i|we) (?:would like|want|need)(?: you)? to|lets|let us|its time to|time to) )*")
_EN_KM = (r"(?:(?:the|a|my|our|§s?) ){0,2}(?:kids?|kidz|kiddies?|kiddos?|childs?|childrens?) ?(?:safe |friendly )?"
          r"(?:mode|mod|mood)")
_EN_TAIL = r"(?: (?:for|with) (?:\S+ ){0,3}?\S+?)??(?: (?:please|now|right now|right away|thanks|thank you|again|today|for me|ok|okay))*"
_EN_ENTER = [re.compile(_EN_PRE + p, re.ASCII) for p in (
    r"(?:start|begin|enter|open|launch|activate|enable|use|turn on|switch on|start up|open up|set up|"
    r"(?:switch|change|go|get|move)(?: (?:it|this|over|back))? (?:in)?to|(?:put|set)(?: (?:it|this|the \w+))? (?:on|in|into|to)) "
    + _EN_KM + _EN_TAIL,
    r"(?:turn|switch|put) " + _EN_KM + r" (?:back )?on" + _EN_TAIL,
    r"(?:(?:i|we) (?:want|need|would like) |id like )?" + _EN_KM + r"(?: on)?" + _EN_TAIL,
)]
_EN_LEAVE = [re.compile(r"(?:(?:can|could|may) i )?" + _EN_PRE + p, re.ASCII) for p in (
    r"(?:exit|leave|quit|stop|end|finish|close|disable|deactivate|cancel|unlock|escape|turn off|switch off|shut off|shut down|"
    r"(?:get|go|come|take (?:me|us|it)|get (?:me|us)) out of) " + _EN_KM + _EN_TAIL,
    r"(?:turn|switch|shut) " + _EN_KM + r" off" + _EN_TAIL,
    _EN_KM + r" off" + _EN_TAIL,
    r"(?:(?:switch|change|go|turn|get|return|come)(?: (?:it|this|me))? )?(?:back )?(?:to )?(?:the )?"
    r"(?:normal|regular|standard|adults?|parents?|grown ?ups?) mode" + _EN_TAIL,
)]

_ZH_PRE = (r"(?:嘿|嗨|喂|好的?|ok|okay|hey|hi|那|就|現在|馬上|立刻|直接|快點?|先|再|來|請你?|麻煩你?|拜託你?|幫忙|幫我們?|給我|"
           r"可不可以|可以|能不能|能|可否|我們?|你|要|想要?|把|please|plz)*")
_ZH_KM = (r"(?:§的?)?(?:kids?|kidz|childrens?|兒童|小朋友|小孩子?|孩子|幼兒|寶寶)的?(?:安全|專用|鎖定)?(?:模式|mode)")
_ZH_FOR = r"(?:(?:幫|給|替|為|讓)(?:我家?的?|我們家?的?)?(?:§|.{1,6}?)(?:妹妹|弟弟|姐姐|姊姊|哥哥)?)?"
_ZH_END = (r"(?:(?:給|幫)(?:§|.{1,6}?)(?:妹妹|弟弟|姐姐|姊姊|哥哥)?)?§?(?:用|玩)?"
           r"(?:吧|喔|哦|啊|啦|囉|嘍|嘛|一下|謝謝你?|感謝|拜託|好嗎|好不好|可以嗎|行嗎|please|now)*")
_ZH_ENTER = [p.translate(_T2S) for p in (
    _ZH_PRE + _ZH_FOR + _ZH_PRE + r"(?:§(?:要|想要?|可以)?)?"
    r"(?:開啟|打開|開始|開個|開|進入到?|進去|進到|進|切換到|切換成|切換為|切換|切到|切成|換到|換成|換|轉到|轉成|轉換到|轉換成|"
    r"啟動|啟用|使用|用|改成|改為|變成|設成|設為|設定成|設定為|調成|調到)(?:一下|個)?" + _ZH_KM + _ZH_END,
    _ZH_PRE + _ZH_FOR + _ZH_PRE + _ZH_KM + r"(?:打開|開啟|開起來|啟動|啟用|開)" + _ZH_END,
    _ZH_PRE + _ZH_KM + _ZH_END,
)]
_ZH_LEAVE = [p.translate(_T2S) for p in (
    _ZH_PRE + r"(?:離開|退出|關掉|關閉|關上|關|解除|結束|停止|停用|停掉|取消|跳出|脫離|終止|解鎖|解開|走出|不要|不用|不玩)了?"
    + _ZH_KM + r"了?" + _ZH_END,
    _ZH_PRE + _ZH_KM + r"(?:關掉|關閉|關起來|關上|關|解除|結束|停止|停掉|取消|解鎖|off)了?" + _ZH_END,
    _ZH_PRE + r"(?:切換回到?|切回|換回|回到|恢復成?|返回|轉回|變回|改回|調回|切換到|切換成|切到|換成|回)去?"
    r"(?:一般|正常|普通|大人|成人|家長|爸媽|原本|原來)的?模式去?" + _ZH_END,
)]
_ZH_ENTER_RX = [re.compile(p) for p in _ZH_ENTER]
_ZH_LEAVE_RX = [re.compile(p) for p in _ZH_LEAVE]
_HAS_CJK = re.compile(r"[㐀-鿿]")


def _plain(s: str, spaces: bool) -> str:
    """Lower case, no punctuation; English words separated by one space, Chinese without spaces."""
    s = unicodedata.normalize("NFKC", s).casefold().replace("’", "").replace("'", "").replace("§", "")
    return (" " if spaces else "").join(re.findall(r"[^\W_]+", s))


def _match(t: str, zh: bool) -> str | None:
    if zh:
        if t.endswith("吗") and not re.search("(?:好|行|可以)吗$", t):   # a question, unless it asks for it politely
            if not re.search("可以|能", t) or t.endswith("了吗"):
                return None
            t = t[:-1]
        enter, leave = _ZH_ENTER_RX, _ZH_LEAVE_RX
    else:
        enter, leave = _EN_ENTER, _EN_LEAVE
    if any(rx.fullmatch(t) for rx in leave):
        return "leave"
    return "enter" if any(rx.fullmatch(t) for rx in enter) else None


def parse_kids_mode(text: str, names: Iterable[str] = ()) -> tuple[str, str | None] | None:
    """("enter", name or None) | ("leave", None) | None. The name is one of `names`, as spelled there."""
    if not text or len(text) > 120 or not re.search(r"mod|mood|模式", unicodedata.normalize("NFKC", text), re.I):
        return None
    zh = _HAS_CJK.search(text) is not None
    t = _plain(to_simplified(text) if zh else text, spaces=not zh)
    for name in sorted(names, key=len, reverse=True):
        n = _plain(to_simplified(name), spaces=not zh)
        if not n:
            continue
        marked = t.replace(n, "§") if zh else re.sub(rf"\b{re.escape(n)}(?=s?\b)", "§", t)
        if marked != t and (kind := _match(marked, zh)):
            return (kind, name if kind == "enter" else None)
    kind = _match(t, zh)
    return (kind, None) if kind else None
