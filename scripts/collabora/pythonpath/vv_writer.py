"""Writer actions (see vv_common.SCHEMA). run(doc, ctx, action) does one action and returns a result dict."""
import vv_common as c
from com.sun.star.style import LineSpacing
from com.sun.star.style.BreakType import PAGE_BEFORE
from com.sun.star.style.ParagraphAdjust import BLOCK, CENTER, LEFT, RIGHT
from com.sun.star.text.ControlCharacter import PARAGRAPH_BREAK

ALIGN = {"left": LEFT, "center": CENTER, "right": RIGHT, "justify": BLOCK}
STYLES = {"heading1": "Heading 1", "heading2": "Heading 2", "heading3": "Heading 3", "title": "Title", "normal": "Standard"}
LISTS = {"bullet": "List 1", "number": "Numbering 123", "none": ""}
_last = {}          # document id -> (text cursor over the text inserted last, that text); Writer moves the cursor along


def run(doc, ctx, action):
    return _OPS[action["op"]](doc, _view(doc), action)


def _view(doc):
    return doc.getCurrentController().getViewCursor()


# ---- ranges
def _cursor(rng, end=None):
    """Text cursor over rng (or from the start of rng to the end of `end`)."""
    cur = rng.getText().createTextCursorByRange(rng.getStart())
    cur.gotoRange((end or rng).getEnd(), True)
    return cur


def _paragraph(rng):
    cur = rng.getText().createTextCursorByRange(rng.getStart())
    cur.gotoStartOfParagraph(False)
    cur.gotoEndOfParagraph(True)
    return cur


def _paragraphs(doc):
    en = doc.getText().createEnumeration()
    while en.hasMoreElements():
        p = en.nextElement()
        if p.supportsService("com.sun.star.text.Paragraph"):
            yield p


def _last_range(doc, vc=None):
    """The text inserted last, if it is still there unchanged (and, with vc, if the cursor is still in it or at its end)."""
    cur, text = _last.get(doc.RuntimeUID, (None, None))
    try:
        if cur is None or cur.getString() != text:
            return None
        if vc is None:
            return cur
        t, here = cur.getText(), vc.getEnd()
        if t.compareRegionStarts(cur, here) >= 0 and t.compareRegionEnds(cur, here) <= 0:
            return cur
    except Exception:           # cursor in another text (table cell, header), or the text is gone
        pass
    return None


def _find(doc, vc, what):
    d = doc.createSearchDescriptor()
    d.setSearchString(what)
    hit = None
    try:
        hit = doc.findNext(vc.getEnd(), d)
    except Exception:
        pass
    return hit or doc.findFirst(d)


def _target(doc, vc, a):
    """A text range for the action's target; collapsed = empty paragraph."""
    t = a["target"]
    if t == "auto":
        if not vc.isCollapsed():
            return _cursor(vc)
        return _last_range(doc, vc) or _paragraph(vc)
    if t == "selection":
        if vc.isCollapsed():
            raise c.ActionError("empty")
        return _cursor(vc)
    if t == "last":
        cur = _last_range(doc)
        if cur is None:
            raise c.ActionError("not_found")
        return cur
    if t in ("word", "sentence"):
        cur = vc.getText().createTextCursorByRange(vc.getEnd())
        if t == "word":
            if not (cur.gotoStartOfWord(False) or cur.isStartOfWord()):
                cur.gotoPreviousWord(False)
            cur.gotoEndOfWord(True)
        else:
            cur.gotoStartOfSentence(False)
            cur.gotoEndOfSentence(True)
        if cur.isCollapsed():
            raise c.ActionError("not_found")
        return cur
    if t == "paragraph":
        return _paragraph(vc)
    if t in ("last_paragraph", "first_paragraph", "title"):
        full = [p for p in _paragraphs(doc) if p.getString().strip()]
        if not full:
            raise c.ActionError("empty")
        if t == "title":
            heads = [p for p in full if p.ParaStyleName == "Title" or p.ParaStyleName.startswith("Heading")]
            return _cursor((heads or full)[0])
        return _cursor(full[-1 if t == "last_paragraph" else 0])
    if t == "all":
        cur = doc.getText().createTextCursor()
        cur.gotoStart(False)
        cur.gotoEnd(True)
        return cur
    if t == "text":
        hit = _find(doc, vc, a["find"])
        if not hit:
            raise c.ActionError("not_found")
        return _cursor(hit)
    raise c.ActionError("unsupported")


def _portions(rng):
    """Text portions of a range, tables inside it included: each has one set of character attributes."""
    out, todo = [], [rng]
    while todo:
        en = todo.pop().createEnumeration()
        while en.hasMoreElements():
            p = en.nextElement()
            if p.supportsService("com.sun.star.text.TextTable"):
                todo.extend(p.getCellByName(n) for n in p.getCellNames())
            else:
                pe = p.createEnumeration()
                while pe.hasMoreElements():
                    out.append(pe.nextElement())
    return [p for p in out if p.TextPortionType == "Text" and p.getString()]


# ---- writing
def _break(cur):
    """New paragraph at a collapsed cursor; after a heading the next style follows, as with the Enter key."""
    at_end, style = cur.isEndOfParagraph(), cur.ParaStyleName
    cur.getText().insertControlCharacter(cur, PARAGRAPH_BREAK, False)
    if at_end and (style == "Title" or style.startswith("Heading")):
        cur.setAllPropertiesToDefault()
        cur.ParaStyleName = "Standard"


def _to_insert_point(vc, where):
    """Collapse (never replace a selection) and go where the text belongs. Returns a model cursor."""
    vc.collapseToEnd()
    if where == "end":
        vc.gotoEnd(False)
        vc.gotoEnd(False)           # the first one only leaves a table cell
    cur = vc.getText().createTextCursorByRange(vc.getEnd())
    if where == "new_paragraph":
        cur.gotoEndOfParagraph(False)
        if not cur.isStartOfParagraph():
            _break(cur)
    return cur


def insert_text(doc, vc, a):
    cur, text = _to_insert_point(vc, a["where"]), a["text"]
    before = cur.getText().createTextCursorByRange(cur)
    if not cur.isStartOfParagraph() and before.goLeft(1, True) and c.need_space(before.getString(), text[0]):
        cur.getText().insertString(cur, " ", False)
    after = cur.getText().createTextCursorByRange(cur)
    if not cur.isEndOfParagraph() and after.goRight(1, True) and c.need_space(text[-1], after.getString()):
        cur.getText().insertString(cur, " ", False)     # the space goes behind the new text
        cur.goLeft(1, False)
    cur.getText().insertString(cur, text.replace("\n", "\r"), True)        # \r = new paragraph, \n would be a line break
    _last[doc.RuntimeUID] = (cur, cur.getString())
    vc.gotoRange(cur.getEnd(), False)


def new_paragraph(doc, vc, a):
    cur = _to_insert_point(vc, "cursor")
    for _ in range(a["count"]):
        _break(cur)
    vc.gotoRange(cur.getEnd(), False)


def insert_date(doc, vc, a):
    text = c.date_text(a["kind"], a["lang"])
    insert_text(doc, vc, {"text": text, "where": "cursor"})
    return {"text": text}


def insert_table(doc, vc, a):
    cur = _to_insert_point(vc, "cursor")
    table = doc.createInstance("com.sun.star.text.TextTable")
    table.initialize(a["rows"], a["cols"])
    cur.getText().insertTextContent(cur, table, False)
    vc.gotoRange(table.getCellByName("A1").getText().getStart(), False)


def page_break(doc, vc, a):
    cur = _to_insert_point(vc, "cursor")
    if not cur.isStartOfParagraph() or cur.isEndOfParagraph():
        _break(cur)
    cur.BreakType = PAGE_BEFORE
    vc.gotoRange(cur.getEnd(), False)


def delete(doc, vc, a):
    rng = _target(doc, vc, a)
    if a["target"] == "all":
        for name in doc.getTextTables().getElementNames():
            doc.getTextTables().getByName(name).dispose()
    elif rng.isCollapsed():
        raise c.ActionError("empty")
    rng.setString("")
    if a["target"] == "all":
        rng.setAllPropertiesToDefault()
        rng.ParaStyleName = "Standard"
    if a["target"] in ("paragraph", "last_paragraph", "first_paragraph") and len(list(_paragraphs(doc))) > 1:
        try:
            rng.createEnumeration().nextElement().dispose()        # the empty line too
        except Exception:
            pass


def select(doc, vc, a):
    rng = _target(doc, vc, a)
    vc.gotoRange(rng.getStart(), False)
    vc.gotoRange(rng.getEnd(), True)
    return {"text": c.cut(rng.getString(), 200)}


def replace(doc, vc, a):
    if a["all"]:
        d = doc.createReplaceDescriptor()
        d.setSearchString(a["find"])
        d.setReplaceString(a["with"])
        n = doc.replaceAll(d)
        if not n:
            raise c.ActionError("not_found")
        return {"value": str(n)}
    hit = _find(doc, vc, a["find"])
    if not hit:
        raise c.ActionError("not_found")
    hit.setString(a["with"])
    vc.gotoRange(hit.getEnd(), False)
    return {"value": "1"}


# ---- formatting
def _format_one(rng, a):
    c.set_chars(rng, a)
    if a["highlight"] is not None:
        rng.setPropertyValue("CharBackColor", c.rgb(a["highlight"]))
        if a["highlight"] == "none":
            rng.setPropertyValue("CharHighlight", -1)


def format_(doc, vc, a):
    rng = _target(doc, vc, a)
    if rng.isCollapsed():           # nothing there yet: counts for what is written next at this place
        rng = vc
    _format_one(rng, a)
    if a["size"] is None:
        return None
    if "abs" in a["size"]:
        c.set_size(rng, a["size"])
        return {"value": c.fmt_num(a["size"]["abs"])}
    parts = [] if rng is vc else _portions(rng)
    for p in parts or [rng]:
        c.set_size(p, a["size"])
    return {"value": _sizes(rng, parts)}


def _sizes(rng, parts):
    han = any(ord(ch) > 0x2E7F for ch in rng.getString())
    return ", ".join(c.fmt_num(n) for n in sorted({p.CharHeightAsian if han else p.CharHeight for p in parts or [rng]}))


def para(doc, vc, a):
    rng = _target(doc, vc, a)
    if a["style"] is not None:
        rng.ParaStyleName = STYLES[a["style"]]
    if a["align"] is not None:
        rng.ParaAdjust = ALIGN[a["align"]]
    if a["spacing"] is not None:
        rng.ParaLineSpacing = LineSpacing(0, round(a["spacing"] * 100))        # 0 = proportional, in percent
    if a["list"] is not None:
        rng.NumberingStyleName = LISTS[a["list"]]


def clear_format(doc, vc, a):
    rng = _target(doc, vc, a)
    style = rng.ParaStyleName
    rng.setAllPropertiesToDefault()
    if style:
        rng.ParaStyleName = style


# ---- reading
def read(doc, vc, a):
    text = _target(doc, vc, a).getString().strip()
    if not text:
        raise c.ActionError("empty")
    return {"text": c.cut(text)}


def info(doc, vc, a):
    what = a["what"]
    if what == "words":
        return {"value": str(doc.WordCount)}
    if what == "cell":
        raise c.ActionError("unsupported")
    rng = _target(doc, vc, {"target": "auto"})
    parts = [] if rng.isCollapsed() else _portions(rng)
    if what == "size":
        return {"value": _sizes(rng, parts)}
    first = (parts or [vc])[0]
    if what == "color":
        return {"value": c.hex_color(first.CharColor)}
    return {"value": first.CharFontNameAsian if any(ord(ch) > 0x2E7F for ch in first.getString()) else first.CharFontName}


_OPS = {f.__name__.rstrip("_"): f for f in (insert_text, new_paragraph, insert_date, insert_table, page_break, delete, select,
                                           replace, format_, para, clear_format, read, info)}
