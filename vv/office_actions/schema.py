"""Action catalogue: every op, its fields, types and limits. Unknown op, key or value refuses the whole list."""
from __future__ import annotations

import math
import re

MAX_ACTIONS = 20
MAX_TEXT = 8000
APPS = ("writer", "calc", "impress")
FONTS = ("Noto Sans CJK TC", "Noto Serif CJK TC", "Liberation Sans", "Liberation Serif", "Liberation Mono", "Carlito", "Caladea")
TARGETS = {
    "writer": ("auto", "selection", "last", "word", "sentence", "paragraph", "last_paragraph", "first_paragraph", "title", "all", "text"),
    "impress": ("auto", "title", "body", "all"),
}


class ActionError(ValueError):
    """An action outside the catalogue (message: op / field names only, never document text)."""


def _bad(op, field):
    raise ActionError(f"{op}: bad {field}")


# --- field checks: f(value) -> normalised value, or raises ValueError -----------------------------------------------
def _int(lo, hi, none=False):
    def f(v):
        if v is None and none:
            return None
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v) or not lo <= v <= hi:
            raise ValueError
        return int(v)
    return f


def _enum(*vals):
    def f(v):
        if isinstance(v, bool) or v not in vals:
            raise ValueError
        return v
    return f


def _bool(v):
    if not isinstance(v, bool):
        raise ValueError
    return v


def _text(lo=1, hi=MAX_TEXT):
    def f(v):
        if not isinstance(v, str) or not lo <= len(v) <= hi or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", v):
            raise ValueError
        return v.replace("\r\n", "\n").replace("\r", "\n")
    return f


def _color(v):
    if v == "none":
        return v
    if not isinstance(v, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
        raise ValueError
    return v.upper()


def _solid(v):
    if v == "none":
        raise ValueError
    return _color(v)


def _size(v):
    lim = {"abs": (6, 144), "mul": (0.25, 4), "add": (-40, 40)}
    if not isinstance(v, dict) or len(v) != 1:
        raise ValueError
    k, n = next(iter(v.items()))
    if k not in lim or isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n) or not lim[k][0] <= n <= lim[k][1]:
        raise ValueError
    return {k: int(n) if n == int(n) else round(float(n), 3)}


_MAXCOL, _MAXROW = 16384, 1048576


def col_num(c: str) -> int:
    n = 0
    for ch in c.upper():
        n = n * 26 + ord(ch) - 64
    return n


def _col(none=True):
    def f(v):
        if v is None and none:
            return None
        if not isinstance(v, str) or not re.fullmatch(r"[A-Za-z]{1,3}", v) or col_num(v) > _MAXCOL:
            raise ValueError
        return v.upper()
    return f


def _cell(none=True):
    def f(v):
        if v is None and none:
            return None
        m = re.fullmatch(r"([A-Za-z]{1,3})([1-9]\d{0,6})", v) if isinstance(v, str) else None
        if not m or col_num(m.group(1)) > _MAXCOL or int(m.group(2)) > _MAXROW:
            raise ValueError
        return v.upper()
    return f


def _range(v):
    """"A1", "A1:B10", "B:D", "3:5" -> upper case, corners in order; None = the current selection."""
    if v is None:
        return None
    if not isinstance(v, str):
        raise ValueError
    a, sep, b = v.upper().partition(":")
    if not sep:
        return _cell(False)(a)
    if re.fullmatch(r"[A-Z]{1,3}", a) and re.fullmatch(r"[A-Z]{1,3}", b):
        a, b = sorted((_col(False)(a), _col(False)(b)), key=col_num)
        return f"{a}:{b}"
    if re.fullmatch(r"[1-9]\d{0,6}", a) and re.fullmatch(r"[1-9]\d{0,6}", b):
        lo, hi = sorted((int(a), int(b)))
        if hi > _MAXROW:
            raise ValueError
        return f"{lo}:{hi}"
    a, b = _cell(False)(a), _cell(False)(b)
    (ca, ra), (cb, rb) = (re.fullmatch(r"([A-Z]+)(\d+)", x).groups() for x in (a, b))
    c1, c2 = sorted((ca, cb), key=col_num)
    r1, r2 = sorted((int(ra), int(rb)))
    return f"{c1}{r1}" if (c1, r1) == (c2, r2) else f"{c1}{r1}:{c2}{r2}"


def _cellvalue(v):
    if isinstance(v, bool):
        raise ValueError
    if isinstance(v, (int, float)):
        if not math.isfinite(v) or abs(v) > 1e15:
            raise ValueError
        return int(v) if v == int(v) else v
    v = _text(0, MAX_TEXT)(v)
    if v.lstrip().startswith("="):
        raise ValueError
    return v


def _width(v):
    if v == "auto":
        return v
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 5 <= v <= 200:
        raise ValueError
    return v


def _slide_to(v):
    return v if isinstance(v, str) and v in ("next", "prev", "first", "last") else _int(1, 1000)(v)


def _spacing(v):
    if isinstance(v, bool) or v not in (1, 1.15, 1.5, 2):
        raise ValueError
    return int(v) if v == int(v) else float(v)


_REQ = object()     # required field
_OPT = object()     # optional field without a default
_FMT = {"bold": (_bool, _OPT), "italic": (_bool, _OPT), "underline": (_bool, _OPT), "strike": (_bool, _OPT), "size": (_size, _OPT),
        "color": (_solid, _OPT), "highlight": (_color, _OPT), "font": (_enum(*FONTS), _OPT)}
_ALIGN = (_enum("left", "center", "right", "justify"), _OPT)
_LIST = (_enum("bullet", "number", "none"), _OPT)
_W, _C, _I = ("writer",), ("calc",), ("impress",)
_ALL = APPS
_COUNT20 = {"count": (_int(1, 20), 1)}

# op -> (apps, {field: (check, default)}); "target" / "range" are added per app where "where" is True
OPS: dict = {
    "insert_text": (("writer", "impress"), {"text": (_text(), _REQ), "where": (_enum("cursor", "end", "new_paragraph"), "cursor")}, False),
    "new_paragraph": (_W, {"count": (_int(1, 10), 1)}, False),
    "delete": (_W, {}, True),
    "select": (_W, {}, True),
    "replace": (("writer", "calc"), {"find": (_text(1, 500), _REQ), "with": (_text(0, 2000), _REQ), "all": (_bool, False)}, False),
    "format": (_ALL, _FMT, True),
    "para": (_ALL, {"align": _ALIGN, "style": (_enum("heading1", "heading2", "heading3", "title", "normal"), _OPT), "list": _LIST,
                    "spacing": (_spacing, _OPT)}, True),
    "clear_format": (_ALL, {}, True),
    "insert_table": (_W, {"rows": (_int(1, 50), _REQ), "cols": (_int(1, 20), _REQ)}, False),
    "page_break": (_W, {}, False),
    "insert_date": (("writer", "calc"), {"kind": (_enum("date", "time", "datetime"), "date"), "lang": (_enum("zh", "en"), "en")}, False),
    "undo": (_ALL, _COUNT20, False),
    "redo": (_ALL, _COUNT20, False),
    "save": (_ALL, {}, False),
    "close": (_ALL, {}, False),
    "read": (_ALL, {}, True),
    "info": (_ALL, {"what": (_enum("size", "color", "font", "words", "cell"), _REQ)}, False),
    "goto": (_C, {"cell": (_cell(False), _REQ)}, False),
    "set_cell": (_C, {"cell": (_cell(), None), "value": (_cellvalue, _REQ)}, False),
    "formula": (_C, {"fn": (_enum("sum", "average", "min", "max", "count"), _REQ), "range": (_range, None), "cell": (_cell(), None)}, False),
    "number_format": (_C, {"range": (_range, None), "kind": (_enum("number", "percent", "twd", "usd", "date", "text"), _REQ),
                           "decimals": (_int(0, 6, True), None)}, False),
    "col_width": (_C, {"col": (_col(), None), "width": (_width, "auto")}, False),
    "sort": (_C, {"range": (_range, None), "by": (_col(), None), "desc": (_bool, False), "header": (_enum("auto"), "auto")}, False),
    "insert_row": (_C, {"at": (_int(1, _MAXROW, True), None), "count": (_int(1, 50), 1)}, False),
    "delete_row": (_C, {"at": (_int(1, _MAXROW, True), None), "count": (_int(1, 50), 1)}, False),
    "insert_col": (_C, {"at": (_col(), None), "count": (_int(1, 20), 1)}, False),
    "delete_col": (_C, {"at": (_col(), None), "count": (_int(1, 20), 1)}, False),
    "clear_cells": (_C, {"range": (_range, None)}, False),
    "new_slide": (_I, {"layout": (_enum("blank", "title", "title_content"), "title_content"), "title": (_text(1, 2000), _OPT),
                       "body": (_text(), _OPT)}, False),
    "set_title": (_I, {"text": (_text(1, 2000), _REQ)}, False),
    "set_body": (_I, {"text": (_text(), _REQ)}, False),
    "goto_slide": (_I, {"to": (_slide_to, _REQ)}, False),
    "delete_slide": (_I, {"at": (_int(1, 1000, True), None)}, False),
}


def validate_one(a, app: str) -> dict:
    if not isinstance(a, dict) or not isinstance(a.get("op"), str) or a["op"] not in OPS:
        raise ActionError("unknown action")
    op = a["op"]
    apps, fields, where = OPS[op]
    if app not in apps:
        raise ActionError(f"{op}: not for {app}")
    fields = dict(fields)
    if where:
        if app == "calc":
            fields["range"] = (_range, None)
        else:
            fields["target"] = (_enum(*TARGETS[app]), "auto")
            if a.get("target") == "text":
                fields["find"] = (_text(1, 500), _REQ)
    extra = [k for k in a if k != "op" and k not in fields]
    if extra:
        raise ActionError(f"{op}: unknown field")
    out = {"op": op}
    for k, (check, default) in fields.items():
        if k not in a:
            if default is _REQ:
                _bad(op, k)
            if default is not _OPT:
                out[k] = default
            continue
        try:
            out[k] = check(a[k])
        except (ValueError, TypeError, OverflowError):
            _bad(op, k)
    if op in ("format", "para"):
        given = [k for k in (_FMT if op == "format" else ("align", "style", "list", "spacing")) if k in out]
        if not given:
            _bad(op, "fields")
        if op == "para" and app != "writer" and set(given) - {"align"} - ({"list"} if app == "impress" else set()):
            _bad(op, "fields")
    return out


def validate(actions, app: str) -> list[dict]:
    """Normalised copies with the defaults filled in; raises ActionError for anything outside the catalogue."""
    if app not in APPS:
        raise ActionError("unknown app")
    if not isinstance(actions, list) or not 1 <= len(actions) <= MAX_ACTIONS:
        raise ActionError("bad action list")
    return [validate_one(a, app) for a in actions]


def is_destructive(actions) -> bool:
    """Actions the server asks about first."""
    for a in actions:
        op = a.get("op")
        if op in ("delete_row", "delete_col", "delete_slide") or (op == "replace" and a.get("all")) or (op == "delete" and a.get("target") == "all"):
            return True
        if op == "clear_cells":
            r = a.get("range")
            if not r or ":" in r:     # the current selection may be more than one cell
                return True
    return False
