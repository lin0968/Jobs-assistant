"""One turn in Kids mode: decides which of the few allowed things the child wants.

Deny by default: drawing, music (only if the parent allows it), the clock, sums and simple questions. Everything else the
assistant can do (documents, printing, office, weather, lists, memory, ...) is recognised only to answer with a fixed line;
nothing of it is reachable from here. The HTTP side is guarded separately (vv/kids/guard.py).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, AsyncIterator, Awaitable, Callable

from ..commands import parse as parse_command
from ..commands.docs import parse_docs
from ..memory import parse_command as parse_memory
from ..music import classify_music, detect_music_intent, spoken_control, spoken_line
from ..office import parse_office
from .answers import kids_answer
from .guard import parse_kids_mode
from .safety import check_input

KIDS_COMMANDS = {"world_clock", "calc"}   # computed by code, no web, nothing personal

LINES = {
    "leave": ("Please ask your mum or dad to type the PIN.", "請爸爸或媽媽來輸入密碼喔。"),
    "already": ("Kids mode is already on. What shall we draw?", "兒童模式已經開著囉，想畫什麼呢？"),
    "music_off": ("Music is off in Kids mode. Shall we draw something?", "兒童模式現在不能放音樂喔，我們來畫畫好不好？"),
    "feature": ("That one is for grown-ups. Shall we draw something?", "這個是大人用的喔，我們來畫畫好不好？"),
}

# Things a child may ask for that no rule of the normal commands catches; the small model would claim to do them.
_A, _Z = r"(?<![a-z])", r"(?![a-z])"
_FEATURE = re.compile(
    _A + r"(?:e-?mails?|inbox|google|internet|web ?sites?|web ?pages?|browser|youtube|netflix|tiktok|facebook|instagram|wi-?fi|writer|calc|impress)" + _Z
    + "|" + _A + r"(?:open|show|change|go to|read|find|delete|remove|send|scan|upload)" + _Z
    + r".{0,20}" + _A + r"(?:settings?|history|conversations?|files?|folders?|documents?|calendar|messages?|photos?|spreadsheets?|presentations?)" + _Z
    + "|" + _A + r"(?:turn on|switch on|open|start)" + _Z + r".{0,12}" + _A + r"camera" + _Z
    + "|" + _A + r"(?:take|snap)" + _Z + r".{0,12}" + _A + r"(?:photos?|pictures?|selfies?)" + _Z
    + "|" + _A + r"(?:send|write)" + _Z + r".{0,16}" + _A + r"(?:messages?|texts?|letter)" + _Z
    + "|" + _A + r"(?:print|printer|log ?(?:out|off))" + _Z
    + r"|電子郵件|郵件|信箱|網路|上網|網站|網頁|瀏覽器|臉書|抖音|列印|印表機|印出來|相簿|對話紀錄|歷史紀錄|登出|試算表|簡報"
    r"|(?:打開|開啟|看|改|進入|讀|念|刪除|刪掉|找).{0,6}(?:設定|文件|檔案|資料夾|行事曆|訊息|簡訊)|(?:打開|開啟|開).{0,2}(?:相機|鏡頭)"
    r"|幫我(?:拍照|拍張)|傳(?:訊息|簡訊)"
    r"|(?:昨天|上次|之前|剛才|以前).{0,4}(?:聊|說|講)(?:了|過)?(?:什麼|哪些)"
    "|" + _A + r"what did we (?:talk|chat|speak)" + _Z, re.I)

# Questions about the world ("why does it rain", 「什麼是網路」) are answered even when they contain such a word ...
_WONDER = re.compile(
    r"^(?:(?:hey|so|um+|but|and|please|tell me|can you tell me|do you know)[\s,]+)*(?:why|how (?:do|does|did|come|can|are|is|was|were|long|many|much|big|far|high|"
    r"old|fast)|who|where|when|what (?:do|does|did|are|happens|happened)|what(?:'s| is) (?:an?|the)?|is there|are there|do|does|did|can) "
    r"|為什麼|為何|怎麼會|怎麼來的|什麼是|是什麼|是誰|有幾|有多", re.I)
# ... but not questions about the real weather, the day's update or the device itself.
_NOT_WONDER = re.compile(
    _A + r"(?:weather|forecast|temperature|update|briefing|news|uv|my|me|today|tomorrow|tonight|this weekend|settings?)" + _Z
    + "|" + _A + r"(?:can|could|do) you" + _Z + r"|天氣|氣溫|紫外線|今天|明天|後天|週末|新聞|我的|幫我|設定", re.I)


def wonders(text: str) -> bool:
    return _WONDER.search(text) is not None and _NOT_WONDER.search(text) is None


@dataclass
class KidsSay:
    text: str
    lang: str


def line(name: str, lang: str) -> str:
    return LINES[name][1 if lang == "zh" else 0]


def classify(text: str, child: dict, match_draw: Callable[[str], Any], music_active: bool = False) -> tuple[str, Any]:
    """(kind, data): leave, already, draw, music, control, music_off, maybe_music, command, feature or answer. Rules only."""
    mode = parse_kids_mode(text, [child.get("name", "")])
    if mode is not None:
        return ("leave" if mode[0] == "leave" else "already"), None
    hit = check_input(text)          # vv/kids/safety.py: always before the features, "my friend from the internet wants to meet me"
    if hit is not None and hit.kind == "care":
        return "answer", None
    cmd = match_draw(text)
    if cmd is not None:
        return "draw", cmd
    if hit is not None:
        return "answer", None
    intent = detect_music_intent(text)
    if intent.kind == "music":
        return ("music", intent) if child.get("music") else ("music_off", None)
    if intent.kind == "control" and music_active:
        return "control", intent
    cmd = parse_command(text)
    if cmd is not None and cmd.kind in KIDS_COMMANDS:
        return "command", cmd
    if not wonders(text) and (cmd is not None or parse_office(text) or parse_memory(text) is not None
                              or parse_docs(text, pending=False, known=[]) is not None or _FEATURE.search(text)):
        return "feature", None
    if intent.kind == "maybe" and child.get("music"):
        return "maybe_music", intent
    return "answer", None


async def kids_turn(text: str, lang: str, child: dict, *, key: str, user: str, pad: dict | None, music_active: bool,
                    draw, commands, music, complete: Callable[..., Awaitable[str]],
                    history: list[tuple[str, str]]) -> AsyncIterator[dict | KidsSay]:
    """Yields the events for the page and, last, the line to speak. `music` is None when the server has no music."""
    kind, data = classify(text, child, lambda t: draw.match(t, key=key, pad=pad, lang=lang, kids=True), music_active)
    if kind == "maybe_music":
        data = await classify_music(text, complete) if music is not None else None
        kind = "music" if data is not None and data.kind == "music" else "answer"
    if kind in ("music", "control") and music is None:
        kind = "music_off"
    if kind == "draw":
        res = draw.run(data, key=key, user=user, lang=lang, can_save=bool(child.get("save")), kids=True)
        yield res.event
        yield KidsSay(res.say, lang)
    elif kind == "music":
        outcome = await music.search(data.query, lang, user, mode=data.mode)
        say = spoken_line(outcome, lang)
        yield {**outcome.to_event(), "say": say}
        yield KidsSay(say, lang)
    elif kind == "control":
        say = spoken_control(data.action, lang, music_active)
        yield {"type": "music_control", "action": data.action, "say": say}
        yield KidsSay(say, lang)
    elif kind == "command":
        res = await commands.run(data, lang, user)
        yield res.to_event()
        yield KidsSay(res.say, lang)
    elif kind == "answer":
        ans = await kids_answer(complete, text, lang=lang, child=child, history=history)
        yield KidsSay(ans.text, lang)
    else:
        if kind == "leave":
            yield {"type": "kids", "op": "pin"}
        yield KidsSay(line(kind, lang), lang)
