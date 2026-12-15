"""Reads what the tests need from a saved odt / ods / odp (zipfile + xml): text with its resolved character and paragraph
formatting (named + automatic styles, parents, defaults), lists, tables, cells, slides."""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

_U = {"office": "office", "text": "text", "table": "table", "draw": "drawing", "style": "style", "fo": "xsl-fo-compatible",
      "presentation": "presentation", "number": "datastyle", "svg": "svg-compatible"}
NS = {p: f"urn:oasis:names:tc:opendocument:xmlns:{u}:1.0" for p, u in _U.items()}


def q(name: str) -> str:
    p, n = name.split(":")
    return f"{{{NS[p]}}}{n}"


@dataclass
class Run:
    text: str
    size: float | None = None            # points
    size_asian: float | None = None
    bold: bool = False
    bold_asian: bool = False
    italic: bool = False
    italic_asian: bool = False
    underline: bool = False
    strike: bool = False
    color: str | None = None             # "#rrggbb"
    highlight: str | None = None
    font: str | None = None
    font_asian: str | None = None


@dataclass
class Para:
    runs: list[Run]
    style: str = ""                      # display name of the named style, e.g. "Heading 1"
    level: int | None = None             # text:h outline level
    align: str = "left"                  # left / center / right / justify
    list: str | None = None              # "bullet" / "number"

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)


@dataclass
class Cell:
    text: str = ""
    value: float | str | None = None
    type: str | None = None
    formula: str | None = None
    format: str | None = None            # number / currency / percentage / date / time / text
    run: Run = field(default_factory=lambda: Run(""))
    align: str = "left"


@dataclass
class Box:
    kind: str                            # presentation:class (title, subtitle, outline, ...) or ""
    paras: list[Para]

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paras)


@dataclass
class Doc:
    paras: list[Para] = field(default_factory=list)          # odt, empty ones included
    tables: list[list[list[str]]] = field(default_factory=list)
    cells: dict[str, Cell] = field(default_factory=dict)     # ods, first sheet: "A1" -> Cell
    slides: list[list[Box]] = field(default_factory=list)    # odp

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paras)

    def para(self, part: str) -> Para:
        return next(p for p in self.paras if part in p.text)

    def run(self, part: str) -> Run:
        return next(r for p in self.paras for r in p.runs if part in r.text)

    def slide_text(self, i: int) -> str:
        return "\n".join(b.text for b in self.slides[i])


def col_name(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


class _Styles:
    def __init__(self, roots):
        self.by, self.default, self.lists, self.formats = {}, {}, {}, {}
        for root in roots:
            for e in root.iter():
                name = e.get(q("style:name"))
                if e.tag == q("style:style"):
                    self.by[(e.get(q("style:family")), name)] = e
                elif e.tag == q("style:default-style"):
                    self.default[e.get(q("style:family"))] = e
                elif e.tag == q("text:list-style"):
                    self.lists[name] = e
                elif e.tag.startswith("{" + NS["number"] + "}") and name:
                    self.formats[name] = e.tag.split("}")[1].removesuffix("-style")

    def chain(self, family: str, name: str | None):
        """Style elements from the default to the most specific one."""
        out, seen = [], set()
        while name and name not in seen:
            seen.add(name)
            e = self.by.get((family, name))
            if e is None:
                break
            out.append(e)
            name = e.get(q("style:parent-style-name"))
        d = self.default.get(family)
        return ([d] if d is not None else []) + out[::-1]

    def apply(self, run: dict, family: str, name: str | None, default: bool = True) -> dict:
        run = dict(run)
        chain = self.chain(family, name)
        for e in chain if default else [x for x in chain if x.tag != q("style:default-style")]:
            for p in e.findall(q("style:text-properties")):
                for key, attr in (("size", "fo:font-size"), ("size_asian", "style:font-size-asian")):
                    v = p.get(q(attr)) or ""
                    if v.endswith("%"):
                        run[key] = round((run.get(key) or 12) * float(v[:-1]) / 100, 1)
                    elif v.endswith("pt"):
                        run[key] = float(v[:-2])
                for key, attr, on in (("bold", "fo:font-weight", "bold"), ("bold_asian", "style:font-weight-asian", "bold"),
                                      ("italic", "fo:font-style", "italic"), ("italic_asian", "style:font-style-asian", "italic")):
                    if p.get(q(attr)) is not None:
                        run[key] = p.get(q(attr)) == on
                for key, attr in (("underline", "style:text-underline-style"), ("strike", "style:text-line-through-style")):
                    if p.get(q(attr)) is not None:
                        run[key] = p.get(q(attr)) != "none"
                for key, attr in (("color", "fo:color"), ("highlight", "fo:background-color")):
                    v = p.get(q(attr))
                    if v is not None:
                        run[key] = None if v == "transparent" else v.lower()
                if p.get(q("style:use-window-font-color")) == "true":
                    run["color"] = None
                for key, a, b in (("font", "style:font-name", "fo:font-family"),
                                  ("font_asian", "style:font-name-asian", "style:font-family-asian")):
                    v = p.get(q(a)) or p.get(q(b))
                    if v:
                        run[key] = v.strip("'\"")
        return run

    def align(self, family: str, name: str | None, start: str = "left") -> str:
        v = start
        for e in self.chain(family, name):
            for p in e.findall(q("style:paragraph-properties")):
                v = p.get(q("fo:text-align")) or v
        return {"start": "left", "end": "right"}.get(v, v)

    def named(self, family: str, name: str | None) -> str:
        """Display name of the first style of the chain that is not an automatic one (P1, T3, ...)."""
        for e in self.chain(family, name)[::-1]:
            n = e.get(q("style:display-name")) or e.get(q("style:name")) or ""
            if n and not re.fullmatch(r"(P|T|ce|gr|pr|co|ro)\d+", n):
                return n.replace("_20_", " ")
        return (name or "").replace("_20_", " ")

    def list_kind(self, name: str | None, level: int) -> str | None:
        e = self.lists.get(name)
        for x in (e if e is not None else ()):
            if x.get(q("text:level")) == str(level):
                if x.tag == q("text:list-level-style-number"):
                    return "number" if x.get(q("style:num-format")) else None
                return "bullet"
        return None


def _runs(st: _Styles, e, props: dict) -> list[Run]:
    out: list[Run] = []

    def add(text, p):
        if text:
            if out and out[-1] == Run(out[-1].text, **p):
                out[-1].text += text
            else:
                out.append(Run(text, **p))

    def walk(x, p):
        add(x.text, p)
        for c in x:
            if c.tag == q("text:span"):
                walk(c, st.apply(p, "text", c.get(q("text:style-name"))))
            elif c.tag == q("text:s"):
                add(" " * int(c.get(q("text:c")) or 1), p)
            elif c.tag == q("text:tab"):
                add("\t", p)
            elif c.tag == q("text:line-break"):
                add("\n", p)
            elif c.tag.startswith("{" + NS["text"] + "}") and c.tag not in (q("text:note"), q("text:tracked-changes")):
                walk(c, p)                # fields, links
            add(c.tail, p)
    walk(e, props)
    return out


def _paras(st: _Styles, parent, base: dict | None = None, list_name: str | None = None, level: int = 0, align: str = "left"):
    for e in parent:
        if e.tag in (q("text:p"), q("text:h")):
            name = e.get(q("text:style-name"))
            props = st.apply(base or {}, "paragraph", name, default=base is None)
            kind = None
            if level:
                own = next((x.get(q("style:list-style-name")) for x in st.chain("paragraph", name)[::-1]
                            if x.get(q("style:list-style-name")) is not None), None)
                kind = st.list_kind(list_name or own, level)
            yield Para(_runs(st, e, props), st.named("paragraph", name),
                       int(e.get(q("text:outline-level")) or 1) if e.tag == q("text:h") else None,
                       st.align("paragraph", name, align), kind)
        elif e.tag == q("text:list"):
            own = e.get(q("text:style-name")) or list_name
            for item in e:
                yield from _paras(st, item, base, own, level + 1, align)
        elif e.tag == q("text:section"):
            yield from _paras(st, e, base, list_name, level, align)


def _table_text(t) -> list[list[str]]:
    return [["\n".join("".join(p.itertext()) for p in c.iter(q("text:p"))) for c in r if c.tag == q("table:table-cell")]
            for r in t.iter(q("table:table-row"))]


def _cells(st: _Styles, t) -> dict[str, Cell]:
    cells: dict[str, Cell] = {}
    col_style, i = {}, 0
    for c in t.iter(q("table:table-column")):
        n = int(c.get(q("table:number-columns-repeated")) or 1)
        for k in range(min(n, 64)):
            col_style[i + k] = c.get(q("table:default-cell-style-name"))
        i += n
    row = 0
    for r in t.iter(q("table:table-row")):
        n_rows, col = int(r.get(q("table:number-rows-repeated")) or 1), 0
        for c in r:
            if c.tag not in (q("table:table-cell"), q("table:covered-table-cell")):
                continue
            n = int(c.get(q("table:number-columns-repeated")) or 1)
            own = c.get(q("table:style-name"))
            for k in range(min(n, 64) if n_rows < 1000 else 0):
                style = own or r.get(q("table:default-cell-style-name")) or col_style.get(col + k) or "Default"
                vtype = c.get(q("office:value-type"))
                text = "\n".join("".join(p.itertext()) for p in c.findall(q("text:p")))
                if vtype is None and own is None:
                    continue              # empty and unformatted
                value = c.get(q("office:value"))
                props = st.apply({}, "table-cell", style)
                p = next(iter(c.findall(q("text:p"))), None)
                runs = _runs(st, p, props) if p is not None else []
                fmt = next((x.get(q("style:data-style-name")) for x in st.chain("table-cell", style)[::-1]
                            if x.get(q("style:data-style-name"))), None)
                cells[f"{col_name(col + k)}{row + 1}"] = Cell(
                    text, float(value) if value is not None else (c.get(q("office:date-value")) or text or None), vtype,
                    c.get(q("table:formula")), st.formats.get(fmt), runs[0] if runs else Run("", **props),
                    st.align("table-cell", style))
            col += n
        row += n_rows
    return cells


def _boxes(st: _Styles, page) -> list[Box]:
    out = []
    for f in page:
        if f.tag == q("presentation:notes"):
            continue
        kind = f.get(q("presentation:class")) or ""
        family, name = (("presentation", f.get(q("presentation:style-name"))) if f.get(q("presentation:style-name"))
                        else ("graphic", f.get(q("draw:style-name"))))
        base, align = st.apply({}, family, name), st.align(family, name)
        for box in ([f] if f.tag != q("draw:frame") else f.findall(q("draw:text-box"))):
            out.append(Box(kind, list(_paras(st, box, base, align=align))))
    return out


def load(path: Path) -> Doc:
    with zipfile.ZipFile(path) as z:
        content, styles = ET.fromstring(z.read("content.xml")), ET.fromstring(z.read("styles.xml"))
    st = _Styles([styles, content])
    body = content.find(q("office:body"))[0]
    doc = Doc()
    if body.tag == q("office:text"):
        doc.paras = list(_paras(st, body))
        doc.tables = [_table_text(t) for t in body.findall(q("table:table"))]
    elif body.tag == q("office:spreadsheet"):
        doc.cells = _cells(st, body.find(q("table:table")))
    else:
        doc.slides = [_boxes(st, p) for p in body.findall(q("draw:page"))]
    return doc
