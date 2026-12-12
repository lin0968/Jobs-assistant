"""Number handling for commands: Chinese numerals -> digits, and a safe arithmetic evaluator (no eval)."""
from __future__ import annotations

import ast
import math
import operator
import re

_DIG = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
        "八": 8, "九": 9}
_UNIT = {"十": 10, "百": 100, "千": 1000}
_CN_RUN = re.compile(r"[零〇一二兩两三四五六七八九十百千萬万]+(?:點[零〇一二兩三四五六七八九]+)?")


def cn_to_int(s: str) -> int | None:
    """「兩百三十五」 -> 235, 「一萬二千」 -> 12000, 「三五」 -> 35 (digit by digit). None if not a number."""
    if not s:
        return None
    if all(c in _DIG for c in s):
        return int("".join(str(_DIG[c]) for c in s))
    total, section, num, last, zero = 0, 0, 0, 1, False
    for c in s:
        if c in _DIG:
            num = _DIG[c]
            zero = zero or num == 0
        elif c in _UNIT:
            section += (num or 1) * _UNIT[c]
            num, last, zero = 0, _UNIT[c], False
        elif c in "萬万":
            total += (section + num) * 10000
            section, num, last, zero = 0, 0, 10000, False
        else:
            return None
    if num and last >= 100 and not zero:   # 一千五 = 1500, 兩萬三 = 23000 (colloquial short form)
        num *= last // 10
    return total + section + num


def _cn_run_to_str(m: re.Match) -> str:
    s = m.group(0)
    whole, _, frac = s.partition("點")
    n = cn_to_int(whole)
    if n is None:
        return s
    if frac:
        return f"{n}." + "".join(str(_DIG[c]) for c in frac)
    return str(n)


def normalize_numbers(text: str) -> str:
    """Replace Chinese numerals with digits and strip thousands separators ("1,200" -> "1200").
    「一下」「一點」-style words are left alone where they are not numbers in practice."""
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    text = text.replace("一下", "\u0000").replace("百分之", "\u0001")   # 等一下: not a number; 百分之 is a word
    # 「一千八五個人」: the short form 一千八 (1800) followed by a new number (5)
    text = re.sub(r"([百千萬万][一二兩三四五六七八九])(?=[一二兩三四五六七八九])", r"\1 ", text)
    text = _CN_RUN.sub(_cn_run_to_str, text)
    tens = "twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
    text = re.sub(rf"\b({tens})[\s-]+(one|two|three|four|five|six|seven|eight|nine)\b",
                  lambda m: str(_EN_WORDS[m.group(1).lower()] + _EN_WORDS[m.group(2).lower()]), text, flags=re.IGNORECASE)
    text = re.sub(r"\b(" + "|".join(_EN_WORDS) + r")\b", lambda m: str(_EN_WORDS[m.group(1).lower()]), text,
                  flags=re.IGNORECASE)
    return text.replace("\u0000", "一下").replace("\u0001", "百分之")


_EN_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                         "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
_EN_WORDS.update({"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90})


# --- safe evaluator -----------------------------------------------------------------------------------------
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv}
_UN = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCS = {"sqrt": math.sqrt}


class CalcError(ValueError):
    pass


def safe_eval(expr: str) -> float:
    """Evaluate + - * / ** % // ( ) and sqrt() on numbers only. Raises CalcError on anything else."""
    if len(expr) > 200:
        raise CalcError("too long")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise CalcError("syntax") from e

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and (abs(b) > 100 or abs(a) > 1e6):
                raise CalcError("too big")
            try:
                return _BIN[type(n.op)](a, b)
            except ZeroDivisionError as e:
                raise CalcError("division by zero") from e
        if isinstance(n, ast.UnaryOp) and type(n.op) in _UN:
            return _UN[type(n.op)](ev(n.operand))
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS
                and len(n.args) == 1 and not n.keywords):
            v = ev(n.args[0])
            if v < 0:
                raise CalcError("domain")
            return _FUNCS[n.func.id](v)
        raise CalcError("not allowed")

    v = ev(tree)
    if isinstance(v, complex) or (isinstance(v, float) and not math.isfinite(v)):
        raise CalcError("not finite")
    return v


def fmt_num(v: float) -> str:
    """12.0 -> "12", 3.14159 -> "3.14", 1234567 -> "1,234,567"."""
    v = round(float(v), 2)
    if v == int(v):
        return f"{int(v):,}"
    return f"{v:,.2f}".rstrip("0").rstrip(".")
