"""Impress part of the voice actions (runs inside the Collabora kit): run(doc, ctx, action) -> result dict, or ActionError(code)."""
import re

import vv_common as common
from vv_common import ActionError

LAYOUTS = {"blank": 20, "title": 0, "title_content": 1}      # sd AutoLayout: AUTOLAYOUT_NONE / _TITLE / _TITLE_CONTENT
TITLE = ("com.sun.star.presentation.TitleTextShape",)
BODY = ("com.sun.star.presentation.OutlinerShape", "com.sun.star.presentation.SubtitleShape")
_last = {}                                                   # document URL -> the box filled last (same kit = same document)


def slide_index(to, current, count):
    """0-based index of "next" / "prev" / "first" / "last" / 1-based number."""
    i = {"next": current + 1, "prev": current - 1, "first": 0, "last": count - 1}.get(to) if isinstance(to, str) else to - 1
    if i is None:
        raise ActionError("bad_action")
    if not 0 <= i < count:
        raise ActionError("not_found")
    return i


def reset(doc):
    _last.pop(doc.getURL(), None)


# ---- slides and boxes ---------------------------------------------------------------------------
def _page(doc):
    return doc.getCurrentController().getCurrentPage()


def _index(doc):
    return _page(doc).Number - 1


def _go(doc, i):
    doc.getCurrentController().setCurrentPage(doc.getDrawPages().getByIndex(i))


def _shapes(page):
    return [page.getByIndex(i) for i in range(page.getCount())]


def _is_text(sh):
    return sh.supportsService("com.sun.star.drawing.Text")


def _empty(sh):
    return getattr(sh, "IsEmptyPresentationObject", False) or not sh.getString().strip()


def _by_type(page, types):
    return next((sh for sh in _shapes(page) if sh.getShapeType() in types), None)


def _plain(page):
    """Ordinary text boxes from top to bottom (the boxes of our blank presentation load as such)."""
    return sorted((sh for sh in _shapes(page) if sh.getShapeType() == "com.sun.star.drawing.TextShape"), key=lambda sh: sh.getPosition().Y)


def _title(page):
    """Title box, or the upper one of two plain boxes, or a single empty one."""
    sh = _by_type(page, TITLE)
    if sh is None and _by_type(page, BODY) is None:
        plain = _plain(page)
        sh = plain[0] if len(plain) > 1 or plain and _empty(plain[0]) else None
    return sh


def _body(page):
    """Outline or subtitle box, or the first plain box that is not the title."""
    title = _title(page)
    return _by_type(page, BODY) or next((sh for sh in _plain(page) if sh != title), None)


def _selected(doc):
    """The box that is selected or being typed in, else None."""
    try:
        sel = doc.getCurrentSelection()
    except Exception:
        return None
    if sel is None:
        return None
    if hasattr(sel, "getShapeType"):
        return sel if _is_text(sel) else None
    if hasattr(sel, "getCount") and sel.getCount():
        sh = sel.getByIndex(0)
        if hasattr(sh, "getShapeType"):
            return sh if _is_text(sh) else None
    return None


def _dispatch(doc, ctx, command, **args):
    import uno
    props = []
    for k, v in args.items():
        p = uno.createUnoStruct("com.sun.star.beans.PropertyValue")
        p.Name, p.Value = k, v
        props.append(p)
    helper = ctx.getServiceManager().createInstanceWithContext("com.sun.star.frame.DispatchHelper", ctx)
    helper.executeDispatch(doc.getCurrentController().getFrame(), command, "", 0, tuple(props))


def prepare(doc, ctx):
    """End typing in a box: an open text edit keeps its own copy and would overwrite what we write. The box stays selected."""
    sh = _selected(doc)
    if sh is not None:
        _dispatch(doc, ctx, ".uno:SelectObject")
        doc.getCurrentController().select(sh)


def _snapshot(doc, ctx, sh):
    """Make the next change of this box undoable. Text changes through the API are not recorded by Impress; a character command on
    the selected box is, together with the whole old text. So: set its letter spacing to the value it has. An empty box has no
    text to record, so it gets a blank first (undo goes back to that; without it the text would stay)."""
    import uno
    if _empty(sh):
        if hasattr(sh, "IsEmptyPresentationObject"):
            sh.IsEmptyPresentationObject = False
        sh.setString(" ")
    ctrl, before = doc.getCurrentController(), _selected(doc)
    ctrl.select(sh)
    _dispatch(doc, ctx, ".uno:Spacing", Spacing=uno.Any("short", sh.getPropertyValue("CharKerning") or 0))
    ctrl.select(before if before is not None else
                ctx.getServiceManager().createInstanceWithContext("com.sun.star.drawing.ShapeCollection", ctx))


def _add(doc, page, kind, x, y, w, h):
    """New box at a place given in parts of the slide size."""
    from com.sun.star.awt import Point, Size
    sh = doc.createInstance(kind)
    page.add(sh)
    sh.setPosition(Point(int(page.Width * x), int(page.Height * y)))
    sh.setSize(Size(int(page.Width * w), int(page.Height * h)))
    return sh


def _need_title(doc):
    page = _page(doc)
    return _title(page) or _add(doc, page, "com.sun.star.presentation.TitleTextShape", .05, .05, .9, .17)


def _need_body(doc):
    page = _page(doc)
    sh = _body(page)
    if sh is None:
        sh = _add(doc, page, "com.sun.star.drawing.TextShape", .05, .25, .9, .65)
        sh.TextAutoGrowHeight = True
    return sh


def _auto(doc):
    sh = _selected(doc)
    if sh is not None:
        return sh
    page, last = _page(doc), _last.get(doc.getURL())
    if last is not None:
        for sh in _shapes(page):
            if sh == last:
                return sh
    body, title = _body(page), _title(page)
    if body is not None and not _empty(body):
        return body
    if title is not None and not _empty(title):
        return title
    return body or title


def _boxes(doc, a, filled=True):
    """Boxes of the target; filled = only boxes with text."""
    t, page = a.get("target") or "auto", _page(doc)
    if t in ("auto", "selection"):
        got = [_auto(doc) if t == "auto" else _selected(doc)]
    elif t == "title":
        got = [_title(page)]
    elif t == "body":
        got = [_body(page)]
    elif t == "all":
        got = [sh for sh in _shapes(page) if _is_text(sh)]
    else:
        raise ActionError("unsupported")
    got = [sh for sh in got if sh is not None]
    if filled:
        got = [sh for sh in got if not _empty(sh)]
    if not got:
        raise ActionError("empty")
    return got


def _fill(doc, ctx, sh, text):
    _snapshot(doc, ctx, sh)
    sh.setString(text.rstrip("\n"))
    if hasattr(sh, "IsEmptyPresentationObject"):
        sh.IsEmptyPresentationObject = False
    _last[doc.getURL()] = sh
    return {"text": common.cut(text)}


# ---- actions ------------------------------------------------------------------------------------
def _new_slide(doc, ctx, a):
    pages, layout = doc.getDrawPages(), a.get("layout") or "title_content"
    if layout == "blank" and (a.get("title") or a.get("body")):
        layout = "title_content"
    n = pages.getCount()
    # the menu command (behind the current slide, the view moves there): pages.insertNewByIndex() cannot be undone
    _dispatch(doc, ctx, ".uno:InsertPage", PageName="", WhatLayout=LAYOUTS[layout], IsPageBack=True, IsPageObj=True)
    if pages.getCount() != n + 1:
        raise ActionError("failed")
    page = _page(doc)
    reset(doc)
    if a.get("title"):
        _fill(doc, ctx, _need_title(doc), a["title"])
    if a.get("body"):
        _fill(doc, ctx, _need_body(doc), a["body"])
    return {"value": str(page.Number)}


def _set_title(doc, ctx, a):
    sh = _need_title(doc)
    plain = sh.getShapeType() not in TITLE and _empty(sh)
    out = _fill(doc, ctx, sh, a["text"])
    if plain:                                               # an ordinary box (blank presentation) has body size
        common.set_size(_whole(sh), {"abs": 40})
    return out


def _set_body(doc, ctx, a):
    return _fill(doc, ctx, _need_body(doc), a["text"])


def _goto_slide(doc, ctx, a):
    i = slide_index(a.get("to"), _index(doc), doc.getDrawPages().getCount())
    _go(doc, i)
    return {"value": str(i + 1)}


def _delete_slide(doc, ctx, a):
    pages, at = doc.getDrawPages(), a.get("at")
    i = _index(doc) if at is None else slide_index(at, 0, pages.getCount())
    if pages.getCount() < 2:
        raise ActionError("unsupported")                    # the last slide cannot go
    reset(doc)
    pages.remove(pages.getByIndex(i))
    _go(doc, min(i, pages.getCount() - 1))
    return {"value": str(i + 1)}


def _insert_text(doc, ctx, a):
    """Into the selected box, else the body (behind its text); after "title ..." the next text goes into the body too."""
    text, where, sh = a["text"], a.get("where") or "cursor", _selected(doc)
    if sh is None:
        sh = _auto(doc)
        if sh is None or sh == _title(_page(doc)):
            sh = _need_body(doc)
    if _empty(sh):
        return _fill(doc, ctx, sh, text)
    _snapshot(doc, ctx, sh)
    old = sh.getString()
    cur = sh.createTextCursor()
    cur.gotoEnd(False)
    if where == "new_paragraph":
        text = "\n" + text
    elif common.need_space(old[-1:], text[:1]):
        text = " " + text
    sh.insertString(cur, text, False)
    _last[doc.getURL()] = sh
    return {"text": common.cut(a["text"])}


def _portions(sh):
    """Text portions of a box, each with one size."""
    out, paras = [], sh.createEnumeration()
    while paras.hasMoreElements():
        it = paras.nextElement().createEnumeration()
        while it.hasMoreElements():
            out.append(it.nextElement())
    return out


def _whole(sh):
    cur = sh.createTextCursor()
    cur.gotoStart(False)
    cur.gotoEnd(True)
    return cur


def _format(doc, ctx, a):
    out = {}
    for sh in _boxes(doc, a):
        _snapshot(doc, ctx, sh)
        cur = _whole(sh)
        common.set_chars(cur, a)
        if a.get("highlight") is not None:
            cur.setPropertyValue("CharBackColor", common.rgb(a["highlight"]))
        if a.get("size") is not None:
            for p in _portions(sh):
                common.set_size(p, a["size"])
            out["value"] = common.fmt_num(_whole(sh).CharHeight)
    return out


def _para(doc, ctx, a):
    if a.get("style") is not None or a.get("spacing") is not None:
        raise ActionError("unsupported")
    for sh in _boxes(doc, a, filled=a.get("list") is not None):
        _snapshot(doc, ctx, sh)
        if a.get("align"):
            from com.sun.star.style.ParagraphAdjust import BLOCK, CENTER, LEFT, RIGHT
            _whole(sh).ParaAdjust = {"left": LEFT, "center": CENTER, "right": RIGHT, "justify": BLOCK}[a["align"]]
        if a.get("list"):
            _list(sh, a["list"])
    return {}


def _list(sh, kind):
    import uno
    paras = sh.createEnumeration()
    while paras.hasMoreElements():
        p = paras.nextElement()
        if kind == "none":
            p.NumberingLevel = -1
            p.ParaLeftMargin, p.ParaFirstLineIndent = 0, 0
            continue
        if p.NumberingLevel is None or p.NumberingLevel < 0:
            p.NumberingLevel = 0
        rules, level = p.NumberingRules, {"LeftMargin": 1000, "FirstLineOffset": -800}
        level.update({"NumberingType": 6, "BulletChar": "•"} if kind == "bullet" else {"NumberingType": 4, "Suffix": "."})
        props = []
        for k, v in level.items():
            pv = uno.createUnoStruct("com.sun.star.beans.PropertyValue")
            pv.Name, pv.Value = k, v
            props.append(pv)
        uno.invoke(rules, "replaceByIndex", (p.NumberingLevel, uno.Any("[]com.sun.star.beans.PropertyValue", tuple(props))))
        p.NumberingRules = rules


def _clear_format(doc, ctx, a):
    for sh in _boxes(doc, a):
        _snapshot(doc, ctx, sh)
        _whole(sh).setAllPropertiesToDefault()
    return {}


def _read(doc, ctx, a):
    t = a.get("target") or "auto"
    boxes = _boxes(doc, {"target": "all"} if t == "auto" and _selected(doc) is None else a)      # the whole slide
    boxes.sort(key=lambda sh: (sh.getPosition().Y, sh.getPosition().X))
    return {"text": common.cut("\n".join(sh.getString() for sh in boxes))}


def _info(doc, ctx, a):
    what = a.get("what")
    if what == "cell":
        raise ActionError("unsupported")
    if what == "words":
        text = " ".join(sh.getString() for sh in _shapes(_page(doc)) if _is_text(sh) and not _empty(sh))
        return {"value": str(len(re.findall(r"[㐀-鿿豈-﫿]|[^\s㐀-鿿豈-﫿]+", text)))}
    cur = _boxes(doc, {}, filled=False)[0].createTextCursor()
    cur.gotoStart(False)
    return {"value": {"size": lambda: common.fmt_num(cur.CharHeight), "font": lambda: cur.CharFontName,
                      "color": lambda: common.hex_color(cur.CharColor)}[what]()}


OPS = {"new_slide": _new_slide, "set_title": _set_title, "set_body": _set_body, "goto_slide": _goto_slide, "delete_slide": _delete_slide,
       "insert_text": _insert_text, "format": _format, "para": _para, "clear_format": _clear_format, "read": _read, "info": _info}


def run(doc, ctx, action):
    fn = OPS.get(action.get("op"))
    if fn is None:
        raise ActionError("unsupported")
    if action["op"] not in ("read", "info"):
        prepare(doc, ctx)
    return fn(doc, ctx, action)
