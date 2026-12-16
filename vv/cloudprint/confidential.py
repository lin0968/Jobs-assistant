"""Does a document look confidential? Only used for a warning before the user hands a file to 7-ELEVEN.

Words are looked for in the title and the text layer, plus two patterns with a check digit: Taiwan ID / resident
numbers and payment card numbers. About one order number in ten passes a check digit by chance, so a pattern counts
only when at least half of the numbers of that shape in the text pass (a list of order numbers does not).
"""
from __future__ import annotations

import re
import unicodedata

_ZH = {"機密": "(?![切度封集閉])", "密件": "(?!副本|抄送)", "限閱": "", "薪資": "", "薪水": "", "身分證": "(?!明)",
       "身份證": "(?!明)", "居留證": "", "護照": "", "病歷": "", "診斷證明": "", "密碼": ""}
_CJK = r"[一-鿿]"
# each word as written, or spaced out on its own as on letterheads (「機 密」, but not 「有機 密度」)
_ZH_RE = re.compile("|".join(f"{w}{after}|(?<!{_CJK}){' '.join(w)}(?! ?{_CJK})" for w, after in _ZH.items()))
_EN_RE = re.compile(
    r"\b(?:confidential|classified document|secret(?!\s+(?:to|of|behind|is|santa|sauce|garden|ingredient|recipe|menu)\b)"
    r"|passwords?|salary|salaries|payroll|pay\s?slips?|passports?|medical\s+(?:records?|history|reports?)"
    r"|social\s+security\s+(?:number|no)|national\s+id|identity\s+card)\b", re.I)

_ID_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z][1289]\d{8}(?![A-Za-z0-9])")
_ID_LETTERS = {c: n for n, c in enumerate("ABCDEFGHJKLMNPQRSTUVXYWZIO", start=10)}
_ID_WEIGHTS = (1, 9, 8, 7, 6, 5, 4, 3, 2, 1, 1)
# 16 digits (15 for Amex), written together or in the usual groups with one kind of separator, standing alone
_CARD_RE = re.compile(r"(?<!\d)(?<!\d[ -])(?:\d{4}([ -]?)\d{4}\1\d{4}\1\d{4}|3[47]\d{2}([ -]?)\d{6}\2\d{5})(?![ -]?\d)")
_CARD_BRANDS = re.compile(r"4|5[1-5]|2(?:22[1-9]|2[3-9]|[3-6]|7[01]|720)|3[47]|35|6011|65|62")


def taiwan_id(s: str) -> bool:
    """Check digit of a national ID (A123456789) or of a resident number in the new format (A800000014)."""
    if not re.fullmatch(r"[A-Z][1289]\d{8}", s):
        return False
    digits = [int(c) for c in f"{_ID_LETTERS[s[0]]}{s[1:]}"]
    return sum(d * w for d, w in zip(digits, _ID_WEIGHTS)) % 10 == 0


def card_number(s: str) -> bool:
    """A known card brand and a correct Luhn check digit."""
    d = re.sub(r"\D", "", s)
    if len(d) not in (15, 16) or not _CARD_BRANDS.match(d) or len(set(d)) == 1:
        return False
    total = sum(int(c) if i % 2 == 0 else sum(divmod(2 * int(c), 10)) for i, c in enumerate(reversed(d)))
    return total % 10 == 0


def _mostly(pattern: re.Pattern, check, text: str) -> bool:
    found = {m.group() for m in pattern.finditer(text)}
    return bool(found) and 2 * sum(map(check, found)) >= len(found)


def looks_confidential(title: str, text: str) -> bool:
    for s in (title or "", text or ""):
        s = unicodedata.normalize("NFKC", s)
        if _ZH_RE.search(s) or _EN_RE.search(s) or _mostly(_ID_RE, taiwan_id, s) or _mostly(_CARD_RE, card_number, s):
            return True
    return False
