"""Shared parts of the zh and en rules: an attribute scanner that must understand the WHOLE phrase, or there is no match."""
from __future__ import annotations

from .schema import ActionError, validate
from .values import range_at

ASK = {
    "text": ("要寫什麼？", "What should I write?"),
    "color": ("要什麼顏色？", "Which colour?"),
    "size": ("字要多大？", "Which font size?"),
    "size_range": ("字級要在 6 到 144 之間。", "The font size must be between 6 and 144."),
    "font": ("這個字型沒有，可以用黑體、明體、Arial 或 Times。", "I don't have that font. You can use Arial, Times, Calibri or Noto Sans."),
    "table": ("表格要幾列幾欄？", "How many rows and columns?"),
    "with": ("要換成什麼？", "Replace it with what?"),
    "value": ("要填什麼？", "What should I enter?"),
    "title": ("標題要寫什麼？", "What should the title be?"),
    "limit": ("這個數字超出範圍，請換一個。", "That number is out of range. Please give another one."),
}


class Ask(Exception):
    """A document command with a missing or impossible value."""
    def __init__(self, key: str):
        super().__init__(key)
        self.key = key


class Scan:
    def __init__(self, app: str):
        self.app, self.fmt, self.para = app, {}, {}
        self.target, self.tkind = None, None     # tkind: gen (the font), pron (this), named
        self.verb = self.to = self.neg = self.al = self.hl = self.sized = self.colored = self.strong = False
        self.dir, self.first = 0, None

    def set_target(self, t: dict, kind: str):
        if self.target is not None and not (self.tkind == "gen" or (self.tkind == "pron" and kind == "named" and not (self.fmt or self.para))):
            return kind == "gen"                  # a second real target: not one phrase
        self.target, self.tkind = t, kind
        return True

    def flag(self, key: str):
        self.fmt[key], self.strong = not self.neg, True

    def negate(self):
        """「把底線拿掉」, "turn the bold off": the negation comes after the attributes."""
        if not self.done():
            self.neg = self.verb = True
            return True
        if set(self.fmt) - {"bold", "italic", "underline", "strike", "highlight"} or set(self.para) - {"list"} or self.neg:
            return False
        self.fmt = {k: "none" if k == "highlight" else False for k in self.fmt}
        self.para = {k: "none" for k in self.para}
        self.strong = True
        return True

    def size(self, k: str, v):
        if "size" in self.fmt:
            return False
        self.fmt["size"] = {k: v}

    def done(self):
        return bool(self.fmt or self.para)


def scan(f: str, app: str, tokens) -> Scan | None:
    s, pos, n = Scan(app), 0, len(f)
    while pos < n:
        if f[pos] in " ,、":
            pos += 1
            continue
        if app == "calc" and (s.target is None or s.tkind != "named"):
            r = range_at(f, pos)
            if r and s.set_target({"range": r[0]}, "named"):
                pos = r[1]
                continue
        for rx, fn in tokens:
            m = rx.match(f, pos)
            if m and m.end() > pos and fn(s, m) is not False:
                pos = m.end()
                s.first = s.first or ("para" if s.para else "format" if s.fmt else None)
                break
        else:
            return None
    return s


def scan_actions(o: str, f: str, app: str, tokens, loose=False) -> list | None:
    s = scan(f, app, tokens)
    if s is None:
        return None
    if s.dir and "size" not in s.fmt and not s.para:
        s.fmt["size"] = {"add": 2 * s.dir}
    if s.hl and "highlight" not in s.fmt and not s.fmt and not s.para:
        s.fmt["highlight"], s.strong = "none" if s.neg else "#FFFF00", True
    if not s.done():
        if s.verb and not s.neg and s.colored:
            raise Ask("color")
        if s.verb and not s.neg and s.sized:
            raise Ask("size")
        return None
    if not (loose or s.strong or s.verb or s.colored or s.target is not None or s.para or "size" in s.fmt):
        return None
    t = where(s.target or {}, app)
    if t and "find" in t:
        t["find"] = o[slice(*t["find"])]
    if t is None:
        return None
    size = s.fmt.get("size", {})
    if ("abs" in size and not 6 <= size["abs"] <= 144) or ("mul" in size and not 0.25 <= size["mul"] <= 4) or not -40 <= size.get("add", 0) <= 40:
        raise Ask("size_range")
    out = []
    if s.fmt:
        out.append({"op": "format", **t, **s.fmt})
    if s.para:
        out.append({"op": "para", **t, **s.para})
    return checked(out[::-1] if s.first == "para" else out, app)      # in spoken order


def where(t: dict, app: str) -> dict | None:
    """The parsed target as the fields this app understands."""
    if app == "calc":
        if "range" in t:
            return {"range": t["range"]}
        return {} if t.get("target", "auto") in ("auto", "selection") else None
    if app == "impress":
        k = t.get("target", "auto")
        return {"target": {"selection": "auto", "paragraph": "auto", "sentence": "auto", "last": "auto", "word": "auto"}.get(k, k)} \
            if k in ("auto", "title", "body", "all", "selection", "paragraph", "sentence", "last", "word") else None
    return None if t.get("target") == "body" else dict(t)


def checked(actions: list, app: str) -> list | None:
    try:
        return validate(actions, app)
    except ActionError:
        return None


def snap_spacing(v) -> float | None:
    best = min((1, 1.15, 1.5, 2), key=lambda x: abs(x - v))
    return best if abs(best - v) <= 0.1 else None
