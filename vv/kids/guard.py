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
from functools import lru_cache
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
                log.debug("kids: request refused")
                if ws:
                    await receive()   # websocket.connect
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await refusal()(scope, receive, send)
                return
        await self.app(scope, receive, send)


# ---------------------------------------------------------------- "start kids mode for Emma" / 「幫安安開兒童模式」
# Whole sentences only, so that talking ABOUT Kids mode never switches it. A known name is replaced by § first. Chinese is
# matched without spaces in simplified characters (the patterns are converted too), which covers both spellings.
# The words of a polite beginning are written so that only one of them fits at a time: no exponential backtracking.

_EN_NOT = r"(?!(?:do|dont|not|never|no|why|how|what|who|when|where|is|are|was|did|does|should|if)\b)"
_EN_PLAY = r"(?:§|(?:my|the|our) \w+|i|we|mum|mom|mommy|mummy|dad|daddy) (?:wants?|would like|needs?) to (?:play|draw|paint|use (?:it|this|the \w+))"   # "Emma wants to draw"
_EN_PRE = (rf"(?:(?:hey|hi|hello|ok|okay) {_EN_NOT}\S+ )?(?:(?:hey|hi|hello|ok|okay|alright|jarvis|now|so|and|well|please|just|go ahead and|"
           r"(?:can|could|would|will) (?:you|we)|id like (?:you )?to|(?:i|we) (?:would like|want|need)(?: you)? to|lets|let us|time to|"
           r"its time to|(?:(?:its|it is) )?(?:§s?|my) turn|(?:all|im|i am|were|we are) (?:all )?(?:done|finished)|thats enough(?: for (?:today|now))?|"
           rf"times up|time is up|{_EN_PLAY}) )*")
_EN_KM = (r"(?:(?:the|a|my|our|§s?) ){0,2}(?:kids?|kits|kidz|kiddies?|kiddos?|childs?|childrens?) ?(?:safe |friendly )?"
          r"(?:mode|mod|mood)")
_EN_TAIL = (rf"(?: (?:for |with |as )?§| (?:for|with) (?:\S+ ){{0,3}}?\S+?)??(?: {_EN_PLAY})?"
            r"(?: (?:please|now|right now|right away|thanks|thank you|again|today|for me|ok|okay|jarvis))*")
_EN_IT = r"(?: (?:it|this|that|everything|(?:the|my|our|this) \w+))?"
_EN_ENTER = tuple(_EN_PRE + p for p in (
    r"(?:start|begin|enter|open|launch|activate|enable|use|run|do|set|turn on|switch on|start up|open up|set up|"
    rf"(?:switch|change|go|get|move|turn|put|set|lock){_EN_IT}(?: over| back)? (?:to|into|in|on)) " + _EN_KM + _EN_TAIL,
    r"(?:turn|switch|put|set) " + _EN_KM + r" (?:back )?on" + _EN_TAIL,
    r"(?:(?:i|we) (?:want|need|would like) |id like |(?:can|could|may) (?:i|we) have |give (?:me|us|§) |(?:its )?time for |make (?:it|this) |"
    r"§ (?:wants|needs|would like) )?" + _EN_KM + r"(?: on)?" + _EN_TAIL,
    r"(?:let § (?:use|have|play(?: in)?)|§ (?:wants|would like|needs) to (?:use|have|start|play(?: in| with)?|go (?:in)?to)) " + _EN_KM + _EN_TAIL,
))
_EN_LEAVE = tuple(r"(?:(?:(?:this is|its|im|i am) (?:\w+ )?(?:mum|mom|mommy|mummy|mama|dad|daddy|papa|parent|grown ?up|adult) )?"
                  r"(?:(?:can|could|may) i )?)" + _EN_PRE + p for p in (
    r"(?:exit|leave|quit|stop|end|finish|close|disable|deactivate|cancel|unlock|escape|remove|stop using|turn off|switch off|shut off|"
    r"shut down|exit from|no more|(?:(?:get|go|come|let|take|bring)(?: me| us| it| this)?) out of|"
    r"(?:im|i am|were|we are) (?:done|finished|through) with) " + _EN_KM + _EN_TAIL,
    r"(?:turn|switch|shut) " + _EN_KM + r" off" + _EN_TAIL,
    _EN_KM + r" off" + _EN_TAIL,
    r"(?:i|we) dont (?:want|need) " + _EN_KM + r" (?:any ?more|any longer)",
    rf"(?:(?:switch|change|go|turn|get|return|come|bring|take|put|set)(?: me| us|{_EN_IT}) )?(?:back )?(?:(?:in)?to |in )?(?:the )?"
    r"(?:normal|regular|standard|adults?|parents?|grown ?ups?) mode" + _EN_TAIL,
))

_ZH_PRE = (r"(?:嘿|嗨|喂|哈囉|賈維斯|好|好的|ok|okay|hey|hi|jarvis|那|就|現在|馬上|立刻|直接|快|快點|先|再|來|請|麻煩|拜託|幫忙|幫我|幫我們|"
           r"給我|可不可以|可以|能不能|能|可否|我|我們|你|要|想|please)*")
_ZH_CHILD = r"(?:小朋友|小孩|小孩子|孩子|兒童|幼兒|寶寶|小寶貝)(?:們)?"
_ZH_KM = (rf"(?:§的?)?(?:(?:kids?|kidz|childrens?|{_ZH_CHILD})(?:安全|專用|鎖定)?的?|(?:給|讓)?{_ZH_CHILD}(?:專用|使用|用|玩)的?)(?:模式|mode)")
_ZH_SOME = r"(?:(?!不|別|什麼|怎|誰|哪|離|退|關|解).)"            # a character of a name that is not in the list
_ZH_WHO = rf"(?:§|{_ZH_SOME}{{1,6}}?)(?:妹妹|弟弟|姐姐|姊姊|哥哥)?"
_ZH_THING = r"(?:平板電腦|平板|手機|電腦|模式|畫面|螢幕|ipad|它)"
_ZH_PLAY = rf"(?:§|{_ZH_CHILD}|妹妹|弟弟|姐姐|哥哥|女兒|兒子)(?:要|想|想要)(?:來)?(?:玩|用|畫畫|畫圖)(?:了|平板|手機)?"   # 「安安要畫畫」
_ZH_START = (rf"(?:(?:嘿|嗨|喂|哈囉){_ZH_SOME}{{1,5}}?)?{_ZH_PRE}(?:{_ZH_PLAY}{_ZH_PRE})?"                        # 「嘿，小幫手」
             rf"(?:{_ZH_THING}(?:給|讓){_ZH_WHO}(?:用|玩)了?{_ZH_PRE})?"                                           # 「平板給安安用，」
             rf"(?:(?:幫|給|替|為|讓|換){_ZH_WHO}{_ZH_PRE})?"                                                     # 「幫安安」
             rf"(?:(?:(?:把|將)(?:這台|這個)?{_ZH_THING}?|(?:這台|這個)?{_ZH_THING}){_ZH_PRE})?")                    # 「把平板」
_ZH_END = (rf"(?:(?:給|幫){_ZH_WHO})?§?(?:用|玩)?(?:{_ZH_PLAY})?"
           r"(?:吧|喔|哦|啊|啦|囉|嘍|嘛|一下|謝謝|謝謝你|感謝|拜託|麻煩|麻煩你|好嗎|好不好|可以嗎|行嗎|please|now)*")
_ZH_ENTER = tuple(p + _ZH_END for p in (
    _ZH_START +
    r"(?:§(?:要|想|想要|可以)?)?(?:開啟|打開|開始|開個|開|進入|進入到|進去|進到|進|切換到|切換成|切換為|切換|切到|切成|切|換到|換成|換|轉到|"
    r"轉成|轉換到|轉換成|啟動|啟用|使用|用|玩|改成|改為|變成|設成|設為|設定成|設定為|調成|調到|鎖定|鎖在|鎖成)(?:一下|個)?" + _ZH_KM,
    _ZH_START + _ZH_KM + r"(?:打開|開啟|開起來|啟動|啟用|開)",
    _ZH_PRE + r"(?:(?:幫|給|讓)§)?" + _ZH_KM,
))
_ZH_DONE = (r"(?:(?:ok|好|我|我們|我是|換|那)?(?:媽媽|爸爸|媽咪|爸比|大人|家長)?(?:要用平板|要用手機|要用|用|了|好了|夠了|可以了|畫完|玩完|用完|畫好|時間到|"
            r"不玩|不畫|不用|結束)?了?)")                                                                        # 「我是媽媽，」「畫完了，」
_ZH_LEAVE = tuple(_ZH_DONE + _ZH_START + p + _ZH_END for p in (
    r"(?:離開|退出|關掉|關閉|關上|關|解除|結束|停止|停用|停掉|取消|跳出|脫離|終止|解鎖|解開|走出|出去|不要|不用|不玩|不要再用|不要用|不再用)"
    r"(?:一下|了)?" + _ZH_KM + r"了?",
    _ZH_KM + _ZH_PRE + r"(?:關掉|關閉|關起來|關上|關|解除|結束|停止|停掉|取消|解鎖|off)(?:一下)?了?",
    rf"從{_ZH_KM}(?:出來|出去|離開|退出|跳出)(?:來|去)?了?",
    r"(?:切換回|切換回到|切回|換回|回到|回去|恢復|恢復成|返回|轉回|變回|改回|調回|切換到|切換成|切到|切成|換成|換到|回)"
    r"(?:一般|正常|普通|大人|成人|家長|爸媽|原本|原來)的?模式去?",
))
_HAS_CJK = re.compile(r"[㐀-鿿]")


@lru_cache(maxsize=2)
def _patterns(zh: bool) -> tuple[list[re.Pattern], list[re.Pattern]]:
    """(leave, enter), compiled at the first sentence that mentions a mode."""
    fix = to_simplified if zh else str
    return [re.compile(fix(p)) for p in (_ZH_LEAVE if zh else _EN_LEAVE)], [re.compile(fix(p)) for p in (_ZH_ENTER if zh else _EN_ENTER)]


def _plain(s: str, zh: bool) -> str:
    """Lower case without punctuation; English words separated by one space, Chinese (simplified) without spaces."""
    s = unicodedata.normalize("NFKC", to_simplified(s) if zh else s).casefold()
    return ("" if zh else " ").join(re.findall(r"[^\W_]+", re.sub("['’§]", "", s)))


def _match(t: str, zh: bool) -> str | None:
    may_enter = True
    if zh and t.endswith("吗") and not re.search("(?:好|行|可以)吗$", t):
        if not re.search("可以|能", t):
            return None                       # 「開兒童模式了嗎」 asks, 「可以開兒童模式嗎」 is a request
        t = t[:-1]
        may_enter = not t.endswith("了")
    leave, enter = _patterns(zh)
    if any(rx.fullmatch(t) for rx in leave):
        return "leave"
    return "enter" if may_enter and any(rx.fullmatch(t) for rx in enter) else None


def parse_kids_mode(text: str, names: Iterable[str] = ()) -> tuple[str, str | None] | None:
    """("enter", name or None) | ("leave", None) | None. The name is one of `names`, as spelled there."""
    if not text or len(text) > 200 or not re.search(r"mod|mood|模式", unicodedata.normalize("NFKC", text), re.I):
        return None
    zh = _HAS_CJK.search(text) is not None
    t = _plain(text, zh)
    if len(t) > (60 if zh else 120):
        return None
    if twice := re.fullmatch(r"(.+?)\1+" if zh else r"(.+?)(?: \1)+", t):   # said again because nothing happened
        t = twice[1]
    for name in sorted(names, key=len, reverse=True):
        n = _plain(name, zh)
        if not n:
            continue
        marked = t.replace(n, "§") if zh else re.sub(rf"\b{re.escape(n)}(?=s?\b)", "§", t)
        if marked != t and (kind := _match(marked, zh)):
            return (kind, name if kind == "enter" else None)
    kind = _match(t, zh)
    return (kind, None) if kind else None
