"""Homophone repair: what speech recognition writes for a command word -> the word that was meant. Used once, only when
the sentence as heard is no document command; the repaired sentence must then parse completely."""
from __future__ import annotations

import re

from .values import Z, fold

_LAN = "蘭|攔|籃|藍(?!色|底)|闌|瀾|爛|嵐|懶|覽|南|蓝(?!色|底)"
_ZH = [(Z(p), r) for p, r in [
    (r"自[型形行]|字[形行]", "字型"), (r"^自(?![己我動由])|自(?=放大|縮小|變|大|小|體|太|改|加)", "字"),
    (r"至終|[致至制智治志製]中|至忠|[置致]終", "置中"), (r"(?:橡木|像目|項木|向目|像木|橡目|相目|象目|向木|專案|向幕|項幕)符號", "項目符號"), (r"加出|[佳家]粗|加[促初醋]", "加粗"),
    (r"斜[題提]|[鞋協血]體", "斜體"), (r"[低抵]線|底[現限縣]|地線", "底線"), (r"富[原源]|復[員元]|複原|[付附]原|傅園", "復原"), (r"重作", "重做"), (r"幻行", "換行"), (r"投影[騙篇偏]|頭影片", "投影片"),
    (r"[表標飆][提]|表題|標體", "標題"), (r"考(?=[左右])", "靠"), (r"靠又", "靠右"),
]]
_ZH_CALC = [(Z(p), r) for p, r in [
    (rf"(?<=[a-z])\s*(?:{_LAN})", "欄"), (r"^[基機雞積績雞]\s*[數輸書]入", "A1 輸入"), (r"(?<=[a-z]\d)\s*[書數舒樹]入", " 輸入"), (r"(?<=[a-z]\d\d)\s*[書數舒樹]入", " 輸入"), (r"^[書數舒樹]入", "輸入"),
]]
_EN = [(re.compile(p), r) for p, r in [
    (r"\bunder line\b", "underline"), (r"\b(?:bolt|bald|bowled)\b", "bold"), (r"^(?:undue|on do|and do|un do)\b", "undo"), (r"\b(?:sent her|senter|centre it|central) (?=it\b|this\b)", "center "),
    (r"\bhigh light\b", "highlight"), (r"\bit a lick\b|\bitalics?k\b", "italic"), (r"\bhead in\b", "heading"),
]]
_EN_CALC = [(re.compile(p), r) for p, r in [
    (r"^(?:some|son|sun)(?: of| up)? (?=(?:the )?(?:columns? [a-z]\b|rows? \d|cells? [a-z]|[a-z]{1,2} ?\d))", "sum "), (r"(?<=[a-z]\d)'?s\b|(?<=[a-z]\d\d)'?s\b", ""), (r"\bcolon (?=[a-z]\b)", "column "),
]]
HEARD = re.compile("|".join([*(f"(?:{rx.pattern})" for rx, _ in _ZH), Z(rf"[a-z]\s*(?:{_LAN})").pattern]))      # command words misheard: never a text to search for


def repair(text: str, app: str) -> str | None:
    """The sentence with the misheard command words replaced, or None if there is nothing to repair."""
    o = text
    for rx, rep in _ZH + (_ZH_CALC if app == "calc" else []) + _EN + (_EN_CALC if app == "calc" else []):
        for m in reversed(list(rx.finditer(fold(o)))):
            o = o[:m.start()] + rep + o[m.end():]
    return o if o != text else None


def keeps_text(actions: list, heard: str) -> bool:
    """Text that goes into the document must be as it was heard."""
    return all(str(a[k]) in heard for a in actions for k in ("text", "value", "find", "with", "title", "body") if isinstance(a.get(k), str))
