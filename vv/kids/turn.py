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

KIDS_COMMANDS = {"world_clock", "calc"}   # computed by code, no web, nothing personal

LINES = {
    "leave": ("Please ask your mum or dad to type the PIN.", "請爸爸或媽媽來輸入密碼喔。"),
    "already": ("Kids mode is already on. What shall we draw?", "兒童模式已經開著囉，想畫什麼呢？"),
    "music_off": ("Music is off in Kids mode. Shall we draw something?", "兒童模式現在不能放音樂喔，我們來畫畫好不好？"),
    "feature": ("That one is for grown-ups. Shall we draw something?", "這個是大人用的喔，我們來畫畫好不好？"),
}

# Things a child may ask for that no rule of the normal commands catches; the small model would claim to do them.
_FEATURE = re.compile(
    r"\b(?:e-?mails?|inbox|google|internet|web ?site|web ?page|browser|youtube|netflix|tiktok|facebook|instagram|wi-?fi)\b"
    r"|\b(?:open|show|change|go to|read)\b.{0,20}\b(?:settings?|history|conversations?|files?|folders?|documents?|calendar|messages?|photos?)\b"
    r"|\b(?:turn on|switch on|open|start)\b.{0,12}\bcamera\b|\b(?:take|snap)\b.{0,12}\b(?:photo|picture|selfie)\b"
    r"|\b(?:send|write)\b.{0,16}\b(?:messages?|texts?|letter to)\b|\b(?:print|printer)\b|\blog ?(?:out|off)\b"
    r"|電子郵件|郵件|信箱|網路|上網|網站|網頁|瀏覽器|臉書|抖音|列印|印表機|印出來|相簿|對話紀錄|歷史紀錄|登出"
    r"|(?:打開|開啟|看|改|進入|讀|念).{0,4}(?:設定|文件|檔案|資料夾|行事曆|訊息|簡訊)|(?:打開|開啟|開).{0,2}(?:相機|鏡頭)|幫我(?:拍照|拍張)|傳(?:訊息|簡訊)", re.I)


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
    cmd = match_draw(text)
    if cmd is not None:
        return "draw", cmd
    intent = detect_music_intent(text)
    if intent.kind == "music":
        return ("music", intent) if child.get("music") else ("music_off", None)
    if intent.kind == "control" and music_active:
        return "control", intent
    cmd = parse_command(text)
    if cmd is not None:
        return ("command", cmd) if cmd.kind in KIDS_COMMANDS else ("feature", None)
    if (parse_office(text) or parse_memory(text) is not None or parse_docs(text, pending=False, known=[]) is not None
            or _FEATURE.search(text)):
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
