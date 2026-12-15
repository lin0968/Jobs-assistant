"""The rules found no command, but the sentence talks about editing the open document: the model may pick ONE of at most
12 candidates that code built from the sentence. The model only returns a number; it never writes an action or a value."""
from __future__ import annotations

import asyncio
import logging
import re

from ..music import detect_music_intent
from . import values
from .schema import ActionError, is_destructive, validate

log = logging.getLogger("vision-voice.office")

MAX_CANDIDATES = 12
MAX_SENTENCE = 200
TIMEOUT_S = 8

_VOCAB = re.compile(
    r"\b(?:text|fonts?|size|bold|italics?|underlin\w*|strike\w*|titles?|headings?|headline|paragraphs?|sentences?|words?|columns?|rows?|cells?"
    r"|slides?|colou?rs?|highlight\w*|bullets?|align\w*|cent(?:er|re)\w*|bigger|larger|smaller|letters)\b"
    r"|字|標題|标题|段|欄|栏|格|列|行|投影片|幻燈片|幻灯片|粗|斜|底線|底线|顏色|颜色|置中|居中|對齊|对齐|清單|清单", re.I)
_QUESTION = re.compile(
    r"^(?:what(?! about)|who|whom|whose|why|how(?! about)|when|where|which|is|are|was|were|does|do|did|has|have|should|tell me|explain|translate|define)\b"
    r"|什麼|什么|為何|为何|誰|谁|哪|怎麼|怎么|如何|多少|是不是|意思|解釋|解释|翻譯|翻译", re.I)
_NOT = re.compile(r"\b(?:not|no|remove|without|un\w*|take (?:off|away)|get rid of|stop)\b|取消|不要|去掉|移除|拿掉|別|别", re.I)
_ATTRS = (("bold", r"\bbold\w*\b|粗"), ("italic", r"\bitalic\w*\b|斜"), ("underline", r"\bunderlin\w*\b|底線|底线"),
          ("strike", r"\bstrike\w*\b|刪除線|删除线"))
_ALIGN = (("center", r"\b(?:cent(?:er|re)\w*|middle)\b|置中|居中|中間|中间"), ("right", r"\bright\b|靠右|右邊|右边"),
          ("left", r"\bleft\b|靠左|左邊|左边"), ("justify", r"\bjustif\w*\b|左右對齊|左右对齐"))
_TARGETS = (("title", r"\b(?:titles?|headline|heading)\b|標題|标题"), ("last_paragraph", r"\blast (?:paragraph|part|line)\b|最後一段|最后一段"),
            ("first_paragraph", r"\bfirst (?:paragraph|part|line)\b|第一段"),
            ("all", r"\b(?:all|everything|whole|entire)\b|全部|整份|整個|整个|所有"))
_TARGET_NAME = {"auto": "the selected or current text", "title": "the title", "last_paragraph": "the last paragraph",
                "first_paragraph": "the first paragraph", "all": "the whole document", "body": "the text box of the slide"}

_SYSTEM = ("A document is open and the user says one sentence. Which command does the user want to run on the document?\n{list}\n"
           "0. none of these: a question, small talk, or a different wish\n"
           "Answer with the number only. If you are not sure, answer 0.")


def may_choose(text: str, app: str) -> bool:
    t = (text or "").strip()
    return (0 < len(t) <= MAX_SENTENCE and _VOCAB.search(t) is not None and _QUESTION.search(t) is None
            and detect_music_intent(t).kind not in ("music", "control") and bool(candidates(t, app)))


# --- nothing matched at all: does the sentence still sound like an edit? (narrower words than _VOCAB, the chat is the alternative)
_EDIT_WORDS = re.compile(
    r"\b(?:bold\w*|italics?|underlin\w*|strikethrough|titles?|headings?|columns?|rows?|cells?(?! phones?)|slides?|fonts?|paragraphs?|bullets?"
    r"|highlight\w*|align\w*|the text|text (?:size|colou?r)|enlarge|shrink|make\b.*\b(?:bigger|larger|smaller))\b"
    r"|放大|縮小|缩小|置中|居中|加粗|粗體|粗体|斜體|斜体|底線|底线|標題|标题|段落|儲存格|储存格|單元格|单元格|投影片|幻燈片|幻灯片|符號|符号"
    r"|(?<!名)字(?!典|幕)|(?<!專)(?<!专)[欄栏]|(?<![系排陳陈並并])列(?![出舉举印車车])", re.I)
_ASKING = re.compile(r"[?？嗎吗]|\b(?:what|how|why)\b|告訴我|告诉我|介紹|介绍", re.I)


def sounds_like_edit(text: str) -> bool:
    """A short sentence with editing vocabulary that is not a question."""
    t = (text or "").strip()
    cjk = len(re.findall(r"[\u3400-\u9fff]", t))
    short = cjk <= 25 if cjk else len(t.split()) <= 12
    return short and len(t) <= MAX_SENTENCE and _EDIT_WORDS.search(t) is not None and not _ASKING.search(t) and not _QUESTION.search(t)


_COLOR = re.compile(values.COLOR_EN + rf"|{values.COLOR_ZH[:-2]}色|(?<=[变成弄改换]){values.COLOR_ZH[:-2]}")
_SIZES = (
    (re.compile(rf"({values.NE})\s*-?\s*(?:points?|pt)\b|\bsize\s+(?:to\s+|of\s+)?({values.NE})(?!\s*times)|({values.NZ})\s*号|(\d+)\s*点|(?:大小|字号|字级)\D{{0,3}}?({values.NZ})"), "abs"),
    (re.compile(rf"({values.NE})\s*(?:times|x)\b|({values.NZ})\s*倍"), "mul"),
)
_SIZE_WORDS = ((r"\b(?:twice|double)\b|加倍", {"mul": 2}), (r"\btriple\b", {"mul": 3}), (r"\bhalf\b|一半", {"mul": 0.5}),
               (r"\b(?:much|way|far|a lot) (?:bigger|larger)\b|\b(?:huge|gigantic|enormous)\b|大很多|大得多|超大", {"add": 8}),
               (r"\b(?:bigger|larger|enlarge|increase|grow|too (?:small|tiny))\b|大[一]?[点些]|放大|变大|加大|太小", {"add": 2}),
               (r"\b(?:smaller|shrink|reduce|decrease|too (?:big|large|huge))\b|小[一]?[点些]|缩小|变小|太大", {"add": -2}))


def find_color(text: str) -> str | None:
    m = _COLOR.search(values.fold(text))
    return values.color(m[0]) if m else None


def find_size(text: str) -> dict | None:
    f = values.fold(text)
    for rx, kind in _SIZES:
        m = rx.search(f)
        n = values.num(next(g for g in m.groups() if g)) if m else None
        if n is not None:
            return {kind: n}
    return next((dict(v) for rx, v in _SIZE_WORDS if re.search(rx, f)), None)


def find_range(text: str) -> str | None:
    f = values.fold(text)
    for i, ch in enumerate(f):
        if i == 0 or not (f[i - 1].isascii() and f[i - 1].isalnum()):
            r = values.range_at(f, i)
            if r:
                return r[0]
    return None


def _size_words(s: dict) -> str:
    k, v = next(iter(s.items()))
    return f"size {v}" if k == "abs" else f"size × {v}" if k == "mul" else f"{'bigger' if v > 0 else 'smaller'} text"


def candidates(text: str, app: str) -> list[tuple[str, list]]:
    """[(description for the model, validated actions)], never a destructive one."""
    on = _NOT.search(text) is None
    fmt, said = {}, []
    for k, rx in _ATTRS:
        if re.search(rx, text, re.I):
            fmt[k] = on
            said.append(k if on else f"not {k}")
    color, size = find_color(text), find_size(text)
    if size:
        fmt["size"] = size
        said.append(_size_words(size))
    align = next((a for a, rx in _ALIGN if re.search(rx, text, re.I)), None)
    allowed = {"writer": ("title", "last_paragraph", "first_paragraph", "all"), "impress": ("title", "body", "all"), "calc": ()}[app]
    named = [t for t, rx in _TARGETS if t in allowed and re.search(rx, text, re.I)]
    out: list[tuple[str, list]] = []

    def add(label: str, *actions: dict) -> None:
        try:
            acts = validate(list(actions), app)
        except ActionError:
            return
        if not is_destructive(acts) and all(acts != a for _, a in out) and len(out) < MAX_CANDIDATES:
            out.append((label, acts))

    if app == "calc":
        rng = find_range(text)
        places = [({"range": rng}, rng)] if rng else [({"range": None}, "the selected cells")]
    else:
        places = [({"target": t}, _TARGET_NAME[t]) for t in (named or ["auto", *[t for t in allowed if t in ("title", "all")]])]
    for where, name in places:
        if color:
            add(f"make {name} {' and '.join([*said, f'colour {color}'])}", {"op": "format", **where, **fmt, "color": color})
        elif fmt:
            add(f"make {name} {' and '.join(said)}", {"op": "format", **where, **fmt})
        if color and re.search(r"highlight|mark|background|螢光|荧光|底色|背景", text, re.I):
            add(f"highlight {name} with {color}", {"op": "format", **where, "highlight": color})
        if align:
            add(f"align {name}: {align}", {"op": "para", **where, "align": align})
    if app == "calc" and rng:
        for fn, rx in (("sum", r"\b(?:sum|total|add up)\b|總和|加總|合計|总和|加总|合计"), ("average", r"\b(?:average|mean)\b|平均"),
                       ("max", r"\b(?:max\w*|highest|largest)\b|最大|最高"), ("min", r"\b(?:min\w*|lowest|smallest)\b|最小|最低")):
            if re.search(rx, text, re.I):
                add(f"calculate the {fn} of {rng}", {"op": "formula", "fn": fn, "range": rng})
    if app == "impress" and re.search(r"slide|投影片|幻燈片|幻灯片", text, re.I):
        for to, rx in (("next", r"\b(?:next|forward)\b|下一"), ("prev", r"\b(?:previous|back)\b|上一"), ("first", r"\bfirst\b|第一"),
                       ("last", r"\blast\b|最後|最后")):
            if re.search(rx, text, re.I):
                add(f"go to the {to} slide", {"op": "goto_slide", "to": to})
        if re.search(r"\b(?:new|another|add|extra)\b|新|加", text, re.I):
            add("add a new slide", {"op": "new_slide"})
    return out


async def choose(text: str, app: str, complete) -> list | None:
    """The validated actions of the chosen candidate, or None."""
    cands = candidates(text, app)
    if not cands or complete is None:
        return None
    listing = "\n".join(f"{i}. {label}" for i, (label, _) in enumerate(cands, 1))
    try:
        answer = await asyncio.wait_for(complete(_SYSTEM.format(list=listing), text[:MAX_SENTENCE], 4), TIMEOUT_S)
    except Exception as e:  # noqa: BLE001 - the sentence then goes to the normal assistant
        log.warning("office voice: choice failed: %s", type(e).__name__)
        return None
    m = re.fullmatch(r"\s*(\d{1,2})\s*[.。]?\s*", answer or "")
    n = int(m.group(1)) if m else 0
    log.info("office voice: %d candidates, chose %d", len(cands), n)
    if not 1 <= n <= len(cands):
        return None
    try:
        return validate(cands[n - 1][1], app)
    except ActionError:
        return None
