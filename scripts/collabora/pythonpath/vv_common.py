"""Shared by vv_writer / vv_calc / vv_impress: the action catalogue with its limits (checked again here, although page and
server check it too), colours, sizes and character formatting. Importable without UNO, so the tests can use it."""
import re
import time

MAX_ACTIONS, MAX_READ, MIN_SIZE, MAX_SIZE = 20, 1500, 6, 144
FONTS = ("Noto Sans CJK TC", "Noto Serif CJK TC", "Liberation Sans", "Liberation Serif", "Liberation Mono", "Carlito", "Caladea")
SCRIPTS = ("", "Asian", "Complex")      # every character property exists three times; Chinese text uses the Asian one
READ_ONLY = ("read", "info", "select", "goto", "goto_slide")


class ActionError(Exception):
    """code: not_found | empty | unsupported | bad_action | failed"""

    def __init__(self, code="failed"):
        super().__init__(code)
        self.code = code


# ---- values: each check returns the normalised value or raises ValueError
def _str(lo, hi):
    def f(v):
        if not isinstance(v, str) or not lo <= len(v) <= hi:
            raise ValueError
        return v.replace("\r\n", "\n").replace("\r", "\n").replace("\0", "")
    return f


def _int(lo, hi):
    def f(v):
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise ValueError
        return v
    return f


def _num(lo, hi):
    def f(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise ValueError
        return v
    return f


def _one(*allowed):
    def f(v):
        if isinstance(v, (bool, dict, list)) != isinstance(allowed[0], bool) or v not in allowed:
            raise ValueError
        return v
    return f


def _re(pattern):
    rx = re.compile(pattern)

    def f(v):
        if not isinstance(v, str) or not rx.fullmatch(v):
            raise ValueError
        return v.upper()
    return f


def _size(v):
    if not isinstance(v, dict) or len(v) != 1:
        raise ValueError
    k, n = next(iter(v.items()))
    lo, hi = {"abs": (MIN_SIZE, MAX_SIZE), "mul": (0.25, 4), "add": (-40, 40)}.get(k) or (1, 0)
    return {k: _num(lo, hi)(n)}


def _color(v):
    if v == "none":
        return v
    return _re(r"#[0-9A-Fa-f]{6}")(v)


def _value(v):
    return _str(0, 2000)(v) if isinstance(v, str) else _num(-1e15, 1e15)(v)


_bool = _one(True, False)
_cell = _re(r"[A-Za-z]{1,3}[1-9][0-9]{0,6}")
_col = _re(r"[A-Za-z]{1,3}")
_range = _re(r"[A-Za-z]{1,3}[1-9][0-9]{0,6}(:[A-Za-z]{1,3}[1-9][0-9]{0,6})?|[A-Za-z]{1,3}:[A-Za-z]{1,3}|[1-9][0-9]{0,6}:[1-9][0-9]{0,6}")
_target = _one("auto", "selection", "last", "word", "sentence", "paragraph", "last_paragraph", "first_paragraph", "title", "all", "text", "body")
_where = {"target": (_target, "auto"), "find": (_str(1, 500), None), "range": (_range, None)}
REQ = object()                          # no default: the field must be there
_ALL, _W, _C, _I = ("writer", "calc", "impress"), ("writer",), ("calc",), ("impress",)
FORMAT_KEYS = ("bold", "italic", "underline", "strike", "size", "color", "highlight", "font")
PARA_KEYS = ("align", "style", "list", "spacing")

# op -> (apps, {field: (check, default)}); null = the default
SCHEMA = {
    "insert_text": (("writer", "impress"), {"text": (_str(1, 8000), REQ), "where": (_one("cursor", "end", "new_paragraph"), "cursor")}),
    "new_paragraph": (_W, {"count": (_int(1, 10), 1)}),
    "delete": (_W, {"target": _where["target"], "find": _where["find"]}),
    "select": (_W, {"target": _where["target"], "find": _where["find"]}),
    "replace": (("writer", "calc"), {"find": (_str(1, 500), REQ), "with": (_str(0, 2000), REQ), "all": (_bool, False)}),
    "format": (_ALL, {**_where, "bold": (_bool, None), "italic": (_bool, None), "underline": (_bool, None), "strike": (_bool, None),
                      "size": (_size, None), "color": (_color, None), "highlight": (_color, None), "font": (_one(*FONTS), None)}),
    "para": (_ALL, {**_where, "align": (_one("left", "center", "right", "justify"), None),
                    "style": (_one("heading1", "heading2", "heading3", "title", "normal"), None),
                    "list": (_one("bullet", "number", "none"), None), "spacing": (_one(1, 1.15, 1.5, 2), None)}),
    "clear_format": (_ALL, _where),
    "insert_table": (_W, {"rows": (_int(1, 50), REQ), "cols": (_int(1, 20), REQ)}),
    "page_break": (_W, {}),
    "insert_date": (("writer", "calc"), {"kind": (_one("date", "time", "datetime"), "date"), "lang": (_one("zh", "en"), "en")}),
    "undo": (_ALL, {"count": (_int(1, 20), 1)}),
    "redo": (_ALL, {"count": (_int(1, 20), 1)}),
    "read": (_ALL, _where),
    "info": (_ALL, {"what": (_one("size", "color", "font", "words", "cell"), REQ)}),
    "goto": (_C, {"cell": (_cell, REQ)}),
    "set_cell": (_C, {"cell": (_cell, None), "value": (_value, REQ)}),
    "formula": (_C, {"fn": (_one("sum", "average", "min", "max", "count"), REQ), "range": (_range, None), "cell": (_cell, None)}),
    "number_format": (_C, {"range": (_range, None), "kind": (_one("number", "percent", "twd", "usd", "date", "text"), REQ), "decimals": (_int(0, 6), None)}),
    "col_width": (_C, {"col": (_col, None), "width": (lambda v: v if v == "auto" else _num(5, 200)(v), "auto")}),
    "sort": (_C, {"range": (_range, None), "by": (_col, None), "desc": (_bool, False), "header": (_one("auto"), "auto")}),
    "insert_row": (_C, {"at": (_int(1, 1048576), None), "count": (_int(1, 50), 1)}),
    "delete_row": (_C, {"at": (_int(1, 1048576), None), "count": (_int(1, 50), 1)}),
    "insert_col": (_C, {"at": (_col, None), "count": (_int(1, 20), 1)}),
    "delete_col": (_C, {"at": (_col, None), "count": (_int(1, 20), 1)}),
    "clear_cells": (_C, {"range": (_range, None)}),
    "new_slide": (_I, {"layout": (_one("blank", "title", "title_content"), "title_content"), "title": (_str(1, 500), None), "body": (_str(1, 8000), None)}),
    "set_title": (_I, {"text": (_str(1, 500), REQ)}),
    "set_body": (_I, {"text": (_str(1, 8000), REQ)}),
    "goto_slide": (_I, {"to": (lambda v: v if v in ("next", "prev", "first", "last") else _int(1, 1000)(v), REQ)}),
    "delete_slide": (_I, {"at": (_int(1, 1000), None)}),
}


def check(action, app):
    """A copy with every field of the op filled in (missing ones = default, mostly None). Raises ActionError."""
    if not isinstance(action, dict) or not isinstance(action.get("op"), str) or action["op"] not in SCHEMA:
        raise ActionError("bad_action")
    op = action["op"]
    apps, fields = SCHEMA[op]
    if app not in apps:
        raise ActionError("unsupported")
    if set(action) - set(fields) - {"op"}:
        raise ActionError("bad_action")
    out = {"op": op}
    for k, (f, default) in fields.items():
        v = action.get(k)
        if v is None:
            if default is REQ:
                raise ActionError("bad_action")
            out[k] = default
            continue
        try:
            out[k] = f(v)
        except (ValueError, TypeError):
            raise ActionError("bad_action") from None
    if op in ("format", "para") and all(out.get(k) is None for k in (FORMAT_KEYS if op == "format" else PARA_KEYS)):
        raise ActionError("bad_action")
    if out.get("target") == "text" and not out.get("find"):
        raise ActionError("bad_action")
    if op == "set_cell" and isinstance(out["value"], str) and out["value"].lstrip().startswith("="):
        raise ActionError("bad_action")          # formulas only through the op "formula"
    return out


# ---- small helpers
def rgb(color):
    """"#RRGGBB" -> int for UNO; "none" -> -1 (automatic / no fill)"""
    return -1 if color == "none" else int(color[1:], 16)


def hex_color(n):
    return "auto" if n is None or n < 0 else f"#{n & 0xFFFFFF:06X}"


def new_size(old, size):
    """New height in pt (steps of 0.5) from the old one and {"abs"|"mul"|"add": n}, kept within MIN_SIZE..MAX_SIZE."""
    k, n = next(iter(size.items()))
    v = n if k == "abs" else (old or 12) * n if k == "mul" else (old or 12) + n
    return float(min(MAX_SIZE, max(MIN_SIZE, round(v * 2) / 2)))


def fmt_num(v):
    return f"{v:g}" if isinstance(v, (int, float)) and abs(v) < 1e6 else str(v)


def date_text(kind, lang, now=None):
    t = now or time.gmtime(time.time() + 8 * 3600)      # Taiwan time (UTC+8, no summer time); the jail has no tz data
    if lang == "zh":
        d, h = f"{t.tm_year}年{t.tm_mon}月{t.tm_mday}日", f"{t.tm_hour:02d}:{t.tm_min:02d}"
    else:
        d, h = f"{t.tm_mday} {time.strftime('%B', t)} {t.tm_year}", f"{t.tm_hour:02d}:{t.tm_min:02d}"
    return {"date": d, "time": h, "datetime": f"{d} {h}"}[kind]


def char_props(action):
    """UNO character properties (Western, Asian and Complex) of a "format" action, without size and highlight, whose
    handling depends on the document type."""
    out = {}
    if action.get("bold") is not None:
        out.update({"CharWeight" + s: 150.0 if action["bold"] else 100.0 for s in SCRIPTS})
    if action.get("font") is not None:
        out.update({"CharFontName" + s: action["font"] for s in SCRIPTS})
    if action.get("underline") is not None:
        out["CharUnderline"] = 1 if action["underline"] else 0
    if action.get("strike") is not None:
        out["CharStrikeout"] = 1 if action["strike"] else 0
    if action.get("color") is not None:
        out["CharColor"] = rgb(action["color"])
    return out


def set_props(obj, props):
    for k, v in props.items():
        obj.setPropertyValue(k, v)


def set_chars(obj, action):
    """Apply a "format" action except size and highlight to a UNO text range, shape text or cell range."""
    set_props(obj, char_props(action))
    if action.get("italic") is not None:
        from com.sun.star.awt.FontSlant import ITALIC, NONE
        set_props(obj, {"CharPosture" + s: ITALIC if action["italic"] else NONE for s in SCRIPTS})


def set_size(obj, size):
    """Absolute or relative size on one object; Western and Asian text scale from their own size."""
    for s in SCRIPTS:
        name = "CharHeight" + s
        obj.setPropertyValue(name, new_size(obj.getPropertyValue(name), size))


def cut(text, limit=MAX_READ):
    return text if len(text) <= limit else text[:limit - 1] + "…"


def need_space(before, first):
    """True if inserted text starting with `first` needs a space after the character `before`."""
    if not before or not first or not first.isascii() or not first.isalnum():
        return False
    return before.isascii() and (before.isalnum() or before in ".,;:!?)")
