"""Numbers, colours, fonts and cell references for the parser: all values come from code, never from the model."""
from __future__ import annotations

import re

from ..commands.numbers import cn_to_int
from ..textnorm import to_simplified
from .schema import col_num

# --- folding: one character in, one character out, so match positions are valid in the original text -----------------
_PAIRS = {"「": '"', "」": '"', "『": '"', "』": '"', "“": '"', "”": '"', "《": '"', "》": '"', "’": "'", "‘": "'", "　": " ", "\t": " ", "\n": " "}


def fold(text: str) -> str:
    """Lower case, half width, Simplified; same length as the input."""
    s = to_simplified(text)
    if len(s) != len(text):
        s = "".join(x if len(x) == 1 else c for c in text for x in (to_simplified(c),))
    out = []
    for c in s:
        c = _PAIRS.get(c, c)
        if 0xFF01 <= ord(c) <= 0xFF5E:
            c = chr(ord(c) - 0xFEE0)
        low = c.lower()
        out.append(low if len(low) == 1 else c)
    return "".join(out)


def Z(pattern: str, flags=0):
    """Compile a pattern written in Traditional Chinese for folded text."""
    return re.compile(to_simplified(pattern), flags)


def is_zh(text: str) -> bool:
    return re.search(r"[㐀-鿿]", text) is not None


# --- numbers ----------------------------------------------------------------------------------------------------------
_ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                                    "sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_BIG = {"hundred": 100, "thousand": 1000, "million": 10 ** 6}
_W = "|".join(sorted([*_ONES, *_TENS, *_BIG], key=len, reverse=True))
NE = rf"(?:\d+(?:,\d{{3}})*(?:\.\d+)?|(?:a\s+(?=hundred|thousand|million))?\b(?:{_W})\b(?:(?:[\s-]+(?:and\s+)?|\s+point\s+)(?:{_W})\b)*)"
_CD = "零〇一二两三四五六七八九"
NZ = rf"(?:\d+(?:,\d{{3}})*(?:\.\d+)?[万千百]?|[{_CD}十百千万]+(?:点[{_CD}]+)?)"
ORD_EN = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}
OE = r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th))"


def num(s: str):
    """"24", "1,200", "twenty four", "one point five", 「二十四」, 「一點五」, "3萬" -> int or float; None if not a number."""
    s = s.strip().lower().replace("點", "点").replace("兩", "两").replace("萬", "万")
    if s in ORD_EN:
        return ORD_EN[s]
    s = re.sub(r"(?<=\d)(st|nd|rd|th)$", "", s)
    s = re.sub(r",(?=\d{3}(?:\D|$))", "", s)
    m = re.fullmatch(r"([-+]?\d+(?:\.\d+)?)([万千百]?)", s)
    if m:
        v = float(m.group(1)) * {"": 1, "百": 100, "千": 1000, "万": 10000}[m.group(2)]
        return int(v) if v == int(v) else v
    if re.fullmatch(rf"[{_CD}十百千万]+(?:点[{_CD}]+)?", s):
        a, _, b = s.partition("点")
        n = cn_to_int(a)
        return float(f"{n}." + "".join(str(cn_to_int(c)) for c in b)) if b and n is not None else n
    words = [w for w in re.split(r"[\s-]+", s) if w and w not in ("and", "a")]
    if not words:
        return None
    whole, frac = (words[:words.index("point")], words[words.index("point") + 1:]) if "point" in words else (words, [])
    total = cur = 0
    for w in whole:
        if w in _ONES:
            cur += _ONES[w]
        elif w in _TENS:
            cur += _TENS[w]
        elif w == "hundred":
            cur = (cur or 1) * 100
        elif w in _BIG:
            total, cur = total + (cur or 1) * _BIG[w], 0
        else:
            return None
    if any(w not in _ONES for w in frac):
        return None
    return float(f"{total + cur}." + "".join(str(_ONES[w]) for w in frac)) if frac else total + cur


# --- colours ----------------------------------------------------------------------------------------------------------
_BASE = {"red": "#FF0000", "blue": "#0000FF", "green": "#00A933", "yellow": "#FFFF00", "orange": "#FF8000", "purple": "#800080",
         "pink": "#FF66CC", "black": "#000000", "white": "#FFFFFF", "gray": "#808080", "brown": "#7B3F00", "gold": "#D4AF37",
         "cyan": "#00B8D4", "navy": "#000080"}
_LIGHT = {"red": "#FF6666", "blue": "#66B2FF", "green": "#81D41A", "yellow": "#FFFFA6", "orange": "#FFB66C", "purple": "#BF80FF",
          "pink": "#FFB3E6", "gray": "#CCCCCC", "brown": "#B5895B"}
_DARK = {"red": "#C00000", "blue": "#000080", "green": "#006400", "yellow": "#B8A000", "orange": "#C55A11", "purple": "#4B0082",
         "pink": "#C71585", "gray": "#404040", "brown": "#4E2A00"}
_EN_ALIAS = {"grey": "gray", "violet": "purple", "golden": "gold", "turquoise": "cyan", "teal": "cyan", "magenta": "pink"}
_ZH = {"粉红": "pink", "红": "red", "蓝": "blue", "绿": "green", "黄": "yellow", "橘": "orange", "橙": "orange", "紫": "purple", "粉": "pink",
       "黑": "black", "白": "white", "灰": "gray", "棕": "brown", "咖啡": "brown", "褐": "brown", "金": "gold", "青": "cyan"}
COLOR_EN = r"(?:(?:light|pale|dark|deep|bright)\s+)?\b(?:" + "|".join([*_BASE, *_EN_ALIAS]) + r")\b"
COLOR_ZH = r"(?:[浅淡深暗亮鲜大])?(?:" + "|".join(_ZH) + r")色?"


def color(s: str) -> str | None:
    s = s.strip().lower()
    m = re.fullmatch(r"(?:(light|pale|dark|deep|bright)\s+)?(\w+)", s)
    name, mod = None, None
    if m and (m.group(2) in _BASE or m.group(2) in _EN_ALIAS):
        name, mod = _EN_ALIAS.get(m.group(2), m.group(2)), m.group(1)
        light, dark = mod in ("light", "pale"), mod in ("dark", "deep")
    else:
        m = re.fullmatch(r"([浅淡深暗亮鲜大])?(.+?)色?", s)
        if not m or m.group(2) not in _ZH:
            return None
        name = _ZH[m.group(2)]
        light, dark = (m.group(1) or "") in tuple("浅淡"), (m.group(1) or "") in tuple("深暗")
    return (_LIGHT.get(name) if light else _DARK.get(name) if dark else None) or _BASE[name]


# --- fonts ------------------------------------------------------------------------------------------------------------
_FONTS = [(r"noto\s+sans(?:\s+cjk(?:\s+tc)?)?|(?:微软|微軟)?(?:正)?黑体", "Noto Sans CJK TC"), (r"noto\s+serif(?:\s+cjk(?:\s+tc)?)?|(?:新)?(?:细)?明体|宋体", "Noto Serif CJK TC"),
          (r"arial|helvetica|liberation\s+sans", "Liberation Sans"), (r"times(?:\s+new\s+roman)?|liberation\s+serif", "Liberation Serif"),
          (r"courier(?:\s+new)?|liberation\s+mono", "Liberation Mono"), (r"calibri|carlito", "Carlito"), (r"cambria|caladea", "Caladea")]
FONT = r"(?:" + "|".join(p for p, _ in _FONTS) + r")"
FONT_OTHER = r"(?:comic\s+sans(?:\s+ms)?|verdana|georgia|tahoma|roboto|garamond|标楷体|楷体|圆体|仿宋体?|行书|草书)"


def font(s: str) -> str | None:
    return next((name for p, name in _FONTS if re.fullmatch(p, s.strip().lower())), None)


# --- cells ------------------------------------------------------------------------------------------------------------
def col_letter(n: int) -> str:
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


_OW = "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty"
_RN = rf"(?:\d{{1,6}}|\b(?:{_OW})\b|[一二两三四五六七八九十]+)"
CELL = rf"(?<![a-z0-9])[a-z]{{1,2}}[\s-]?{_RN}(?![0-9a-z])"
_CELL = re.compile(rf"(?:(?:the\s+)?(?:cell|单元格|储存格|格子)\s*)?({CELL})(?:\s*(?:cell|这个?储存格|这个?单元格|储存格|单元格|这一?格|格))?")
_TO = r"\s*(?:to|through|thru|until|till|-|~|:|到|至|and)\s*"
_P = [   # (pattern, builder): the longest match at a position wins
    (re.compile(rf"(?:(?:the\s+)?(?:cells?|range)\s+)?(?:from\s+|从)?(?:cell\s+)?({CELL}){_TO}(?:cell\s+)?({CELL})(?:\s*(?:这些|的)?(?:储存格|单元格))?"), lambda m: cellref(m[1]) + ":" + cellref(m[2])),
    (re.compile(rf"(?:the\s+)?columns?\s+([a-z]{{1,2}})(?:\s*(?:to|through|-|:|and)\s*(?:column\s+)?([a-z]{{1,2}}))?(?![a-z0-9'])"), lambda m: f"{m[1]}:{m[2] or m[1]}".upper()),
    (re.compile(r"(?:the\s+)?([a-z]{1,2})\s+columns?\b"), lambda m: f"{m[1]}:{m[1]}".upper() if m[1] not in ("a", "to", "by", "of", "in", "it", "my") else None),
    (re.compile(rf"(?:the\s+)?rows?\s+({NE})(?:\s*(?:to|through|-|:)\s*(?:row\s+)?({NE}))?"), lambda m: f"{num(m[1])}:{num(m[2] or m[1])}"),
    (re.compile(rf"(?:the\s+)?({OE})\s+(row|column)\b"), lambda m: f"{num(m[1])}:{num(m[1])}" if m[2] == "row" else f"{col_letter(num(m[1]))}:{col_letter(num(m[1]))}"),
    (re.compile(r"(?:the\s+)?(?:header|heading|title)\s+row\b|(?:表头|标题[列行])"), lambda m: "1:1"),
    (re.compile(r"第?\s*([a-z]{1,2})\s*[栏列行]?\s*[到至]\s*第?([a-z]{1,2})\s*[栏列行]"), lambda m: f"{m[1]}:{m[2]}".upper()),
    (re.compile(r"第?\s*(?<![a-z])([a-z]{1,2})\s*(?:这一?)?[栏列行]"), lambda m: f"{m[1]}:{m[1]}".upper()),
    (re.compile(r"[栏列行]\s*([a-z])(?![a-z0-9])"), lambda m: f"{m[1]}:{m[1]}".upper()),
    (re.compile(rf"第\s*({NZ})\s*[列行]?\s*[到至]\s*第?\s*({NZ})\s*[列行]"), lambda m: f"{num(m[1])}:{num(m[2])}"),
    (re.compile(rf"第\s*({NZ})\s*[列行]"), lambda m: f"{num(m[1])}:{num(m[1])}"),
    (re.compile(rf"第\s*({NZ})\s*栏"), lambda m: f"{col_letter(num(m[1]))}:{col_letter(num(m[1]))}"),
    (_CELL, lambda m: cellref(m[1])),
]


def cellref(s: str) -> str | None:
    m = re.fullmatch(r"([a-z]{1,2})[\s-]?(.+)", s.strip().lower())
    n = num(m.group(2)) if m else None
    return f"{m.group(1).upper()}{n}" if isinstance(n, int) and n > 0 and col_num(m.group(1)) <= 16384 else None


def range_at(f: str, pos: int = 0):
    """(range, end) for the longest cell reference starting at pos, or None."""
    best = None
    for rx, build in _P:
        m = rx.match(f, pos)
        if m and m.end() > pos and (best is None or m.end() > best[1]):
            r = build(m)
            if r:
                best = (r, m.end())
    return best


def range_of(f: str) -> str | None:
    f = f.strip()
    r = range_at(f)
    return r[0] if r and r[1] == len(f) else None
