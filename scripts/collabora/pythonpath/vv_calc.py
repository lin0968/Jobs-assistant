"""Calc part of the voice actions (runs inside the Collabora kit): run(doc, ctx, action) -> result dict, or ActionError(code)."""
import re
import time

import vv_common as common
from vv_common import ActionError, MAX_READ

MAX_COL, MAX_ROW = 16384, 1048576
FUNCS = {"sum": "SUM", "average": "AVERAGE", "min": "MIN", "max": "MAX", "count": "COUNT"}
_AGG = re.compile(r"^=(SUM|AVERAGE|MIN|MAX|COUNT)\(", re.I)
_CELL = re.compile(r"^([A-Z]{1,3})([1-9][0-9]{0,6})$")
VALUE, DATETIME, STRING, FORMULA, HARD, EDIT = 1, 2, 4, 16, 32, 256     # com.sun.star.sheet.CellFlags


# ---- pure helpers -------------------------------------------------------------------------------
def col_index(s):
    """'A' -> 0, 'AA' -> 26."""
    s = str(s or "").strip().upper().replace("$", "")
    if not re.fullmatch(r"[A-Z]{1,3}", s):
        raise ActionError("bad_action")
    n = 0
    for ch in s:
        n = n * 26 + ord(ch) - 64
    if n > MAX_COL:
        raise ActionError("bad_action")
    return n - 1


def col_name(i):
    s, i = "", i + 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def a1(c, r):
    return f"{col_name(c)}{r + 1}"


def parse_range(s):
    """'A1', 'A1:B10', 'B:B', '3:3' -> (kind, c0, r0, c1, r1), 0-based; kind cell / range / cols / rows."""
    if not isinstance(s, str):
        raise ActionError("bad_action")
    parts = s.strip().upper().replace("$", "").split(":")
    if len(parts) > 2:
        raise ActionError("bad_action")
    cells = [_CELL.match(p) for p in parts]
    if all(cells):
        xs, ys = [col_index(m[1]) for m in cells], [int(m[2]) - 1 for m in cells]
        kind = "cell" if len(parts) == 1 or (xs[0] == xs[1] and ys[0] == ys[1]) else "range"
    elif len(parts) == 2 and all(p.isalpha() and p.isascii() for p in parts):
        xs, ys, kind = [col_index(p) for p in parts], [0, MAX_ROW - 1], "cols"
    elif len(parts) == 2 and all(re.fullmatch(r"[1-9][0-9]{0,6}", p) for p in parts):
        xs, ys, kind = [0, MAX_COL - 1], [int(p) - 1 for p in parts], "rows"
    else:
        raise ActionError("bad_action")
    if max(ys) >= MAX_ROW:
        raise ActionError("bad_action")
    return kind, min(xs), min(ys), max(xs), max(ys)


def format_code(kind, dec):
    """Number format string (en-US notation)."""
    d = "." + "0" * dec if dec else ""
    codes = {"number": f"#,##0{d}", "percent": f"0{d}%", "twd": f"[$NT$-404]#,##0{d}", "usd": f"[$$-409]#,##0{d}",
             "date": "YYYY-MM-DD", "text": "@"}
    if kind not in codes:
        raise ActionError("bad_action")
    return codes[kind]


def short_number(v):
    """12.0 -> '12', 3.33333 -> '3.3333' (is also spoken)."""
    if abs(v) >= 1e15:
        return f"{v:g}"
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


# ---- document helpers ---------------------------------------------------------------------------
def _sheet(doc):
    return doc.getCurrentController().getActiveSheet()


def _selection(doc):
    sel = doc.getCurrentSelection()
    if sel is not None and hasattr(sel, "getRangeAddress"):
        return sel
    if sel is not None and hasattr(sel, "getRangeAddresses") and sel.getCount():
        return sel.getByIndex(0)
    raise ActionError("unsupported")        # a shape or a chart is selected


def _box(rng):
    a = rng.getRangeAddress()
    return a.StartColumn, a.StartRow, a.EndColumn, a.EndRow


def _cell(sheet, c, r):
    if c >= MAX_COL or r >= MAX_ROW:
        raise ActionError("unsupported")
    return sheet.getCellByPosition(c, r)


def _rng(doc, spec):
    if spec is None:
        return _selection(doc)
    _, c0, r0, c1, r1 = parse_range(spec)
    return _sheet(doc).getCellRangeByPosition(c0, r0, c1, r1)


def _one(doc, spec):
    """The named cell, or the top left cell of the selection."""
    if spec is None:
        c, r, _, _ = _box(_selection(doc))
    else:
        kind, c, r, _, _ = parse_range(spec)
        if kind != "cell":
            raise ActionError("bad_action")
    return _cell(_sheet(doc), c, r), c, r


def _show(doc, obj):
    doc.getCurrentController().select(obj)


def prepare(doc, ctx):
    """Finish typing in a cell (moving away and back enters it): an open edit would overwrite what we write, and undo during it
    ends the editor session. Called by the dispatcher before the undo context, and by run()."""
    sel = doc.getCurrentSelection()
    if sel is not None and hasattr(sel, "getRangeAddress"):
        c, r, _, _ = _box(sel)
        _show(doc, _sheet(doc).getCellByPosition(c, r + 1 if r + 1 < MAX_ROW else r - 1))
        _show(doc, sel)


def _type(cell):
    return cell.getType().value        # EMPTY VALUE TEXT FORMULA


def _numeric(cell):
    t = _type(cell)
    if t == "FORMULA":
        return cell.getError() == 0 and cell.FormulaResultType2 == 1
    return t == "VALUE"


def _used(sheet):
    cur = sheet.createCursor()
    cur.gotoEndOfUsedArea(False)
    a = cur.getRangeAddress()
    return a.EndColumn, a.EndRow


def _clip(sheet, rng):
    """The part of the range inside the used area, or None."""
    c0, r0, c1, r1 = _box(rng)
    mc, mr = _used(sheet)
    return None if c0 > mc or r0 > mr else sheet.getCellRangeByPosition(c0, r0, min(c1, mc), min(r1, mr))


def _last_data(sheet, line, rows=True):
    """Index of the last non-empty cell in a column (rows=True) or row, -1 = none."""
    mc, mr = _used(sheet)
    n = mr if rows else mc
    data = sheet.getCellRangeByPosition(line, 0, line, n).getFormulaArray() if rows else \
        sheet.getCellRangeByPosition(0, line, n, line).getFormulaArray()
    vals = [r[0] for r in data] if rows else list(data[0])
    while vals and vals[-1] == "":
        vals.pop()
    return len(vals) - 1


def _text_of(cell):
    """What the cell shows; plain numbers shortened."""
    if not _numeric(cell):
        return cell.getString()
    s, v = cell.getString(), cell.getValue()
    return short_number(v) if re.fullmatch(r"-?[0-9.]+(E[+-]?[0-9]+)?", s) else s


def _enum(typ, value):
    import uno
    return uno.Enum(typ, value)


# ---- actions ------------------------------------------------------------------------------------
def _goto(doc, ctx, a):
    if not a.get("cell"):
        raise ActionError("bad_action")
    _show(doc, _rng(doc, a["cell"]))
    return {"cell": a["cell"].upper()}


def _set_cell(doc, ctx, a):
    v = a.get("value")
    cell, c, r = _one(doc, a.get("cell"))
    if isinstance(v, str):
        if v.lstrip().startswith("="):
            raise ActionError("bad_action")
        cell.setString(v)
    else:
        cell.setValue(float(v))
    _show(doc, cell)
    return {"cell": a1(c, r), "text": _text_of(cell)}


def _run_of_numbers(sheet, c, r, dc, dr):
    """Length of the block of numbers that starts at (c, r) and runs in direction (dc, dr)."""
    n = 0
    while c >= 0 and r >= 0 and _numeric(sheet.getCellByPosition(c, r)) \
            and not _AGG.match(sheet.getCellByPosition(c, r).getFormula()):
        n, c, r = n + 1, c + dc, r + dr
    return n


def _first_empty_below(sheet, c, r):
    while _type(_cell(sheet, c, r)) != "EMPTY":
        r += 1
    return c, r


def _line_source(sheet, line, rows, target):
    """Data of a whole column/row without its own totals at the end: (first, last); target = index of the result cell or None."""
    last = _last_data(sheet, line, rows)
    at = (lambda i: sheet.getCellByPosition(line, i)) if rows else (lambda i: sheet.getCellByPosition(i, line))
    if target is not None and target <= last:
        last = target - 1
    while last >= 0 and (_type(at(last)) == "EMPTY" or _AGG.match(at(last).getFormula())):
        last -= 1
    if last < 0:
        raise ActionError("empty")
    return 0, last


def _formula(doc, ctx, a):
    fn = FUNCS[a["fn"]]
    sheet, spec, target = _sheet(doc), a.get("range"), a.get("cell")
    named = None
    if target is not None:
        _, c, r = _one(doc, target)
        named = (c, r)
    if spec is None:
        src, dest = _auto_source(doc, sheet, named)
    else:
        kind, c0, r0, c1, r1 = parse_range(spec)
        if kind == "cols":
            lasts = []
            for c in range(c0, min(c1, _used(sheet)[0]) + 1):
                try:
                    lasts.append(_line_source(sheet, c, True, named[1] if named and c0 <= named[0] <= c1 else None)[1])
                except ActionError:
                    pass
            if not lasts:
                raise ActionError("empty")
            src = (c0, 0, c1, max(lasts))
            dest = named or _first_empty_below(sheet, c0, _last_data(sheet, c0) + 1)
        elif kind == "rows":
            if r0 != r1:
                raise ActionError("unsupported")
            _, last = _line_source(sheet, r0, False, named[0] if named and named[1] == r0 else None)
            src = (0, r0, last, r0)
            dest = named or (_last_data(sheet, r0, False) + 1, r0)
        else:
            src = (c0, r0, c1, r1)
            dest = named or _dest_for(doc, sheet, src)
    c0, r0, c1, r1 = src
    part = _clip(sheet, sheet.getCellRangeByPosition(*src))
    if part is None or not part.queryContentCells(VALUE | DATETIME | FORMULA).getCount():
        raise ActionError("empty")
    if c0 <= dest[0] <= c1 and r0 <= dest[1] <= r1:
        raise ActionError("bad_action")         # would refer to itself
    cell = _cell(sheet, *dest)
    ref = a1(c0, r0) if (c0, r0) == (c1, r1) else f"{a1(c0, r0)}:{a1(c1, r1)}"
    free = not cell.NumberFormat
    cell.setFormula(f"={fn}({ref})")
    if fn != "COUNT" and free:      # the total of NT$ cells shows NT$
        used = part.queryContentCells(VALUE | DATETIME | FORMULA).getRangeAddresses()[0]
        _total_format(doc, cell, sheet.getCellByPosition(used.StartColumn, used.StartRow).NumberFormat)
    if cell.getError():
        raise ActionError("failed")
    _show(doc, cell)
    return {"value": _text_of(cell), "cell": a1(*dest), "range": ref}


def _dest_for(doc, sheet, src):
    """Current cell if it is free and outside the range, else the first empty cell below the range."""
    c0, r0, c1, r1 = src
    try:
        sc, sr, ec, er = _box(_selection(doc))
    except ActionError:
        sc, sr, ec, er = c0, r0, c0, r0
    if (sc, sr) == (ec, er) and not (c0 <= sc <= c1 and r0 <= sr <= r1) and _type(sheet.getCellByPosition(sc, sr)) == "EMPTY":
        return sc, sr
    col = c0
    for c in range(c0, min(c1, c0 + 50) + 1):       # below the first column that has numbers
        part = _clip(sheet, sheet.getCellRangeByPosition(c, r0, c, r1))
        if part is not None and part.queryContentCells(VALUE | DATETIME).getCount():
            col = c
            break
    return _first_empty_below(sheet, col, r1 + 1)


def _auto_source(doc, sheet, named):
    """No range given: the selected block, else the numbers above, else left of the cell."""
    box = _box(_selection(doc))
    if not named and box[:2] != box[2:]:
        part = _clip(sheet, _selection(doc))
        if part is None:
            raise ActionError("empty")
        src = _box(part)
        return src, _first_empty_below(sheet, src[0], src[3] + 1)
    c, r = named or box[:2]
    if not named and _type(sheet.getCellByPosition(c, r)) != "EMPTY":       # cursor still on the last number: total goes below
        while _type(_cell(sheet, c, r)) != "EMPTY" and not _AGG.match(sheet.getCellByPosition(c, r).getFormula()):
            r += 1
        n = _run_of_numbers(sheet, c, r - 1, 0, -1)
        if not n:
            raise ActionError("empty")
        return (c, r - n, c, r - 1), _first_empty_below(sheet, c, r)
    up = r - 1
    while up >= 0 and _AGG.match(sheet.getCellByPosition(c, up).getFormula()):      # totals already there
        up -= 1
    n = _run_of_numbers(sheet, c, up, 0, -1) if up >= 0 else 0
    if n:
        return (c, up - n + 1, c, up), (c, r)
    n = _run_of_numbers(sheet, c - 1, r, -1, 0) if c else 0
    if n:
        return (c - n, r, c - 1, r), (c, r)
    raise ActionError("empty")


def _format(doc, ctx, a):
    rng, size, out = _rng(doc, a.get("range")), a.get("size"), {}
    common.set_chars(rng, a)
    if a.get("highlight") is not None:
        rng.setPropertyValue("CellBackColor", common.rgb(a["highlight"]))
    if size is not None:
        parts = [rng]
        if "abs" not in size:                       # cells of different sizes keep their proportions
            it, parts = rng.getCellFormatRanges().createEnumeration(), []
            while it.hasMoreElements() and len(parts) < 2000:
                parts.append(it.nextElement())
        for p in parts:
            common.set_size(p, size)
        out["value"] = common.fmt_num(parts[0].getPropertyValue("CharHeight"))
    if a.get("range"):
        _show(doc, rng)
    return out


def _para(doc, ctx, a):
    how = {"left": "LEFT", "center": "CENTER", "right": "RIGHT", "justify": "BLOCK"}.get(a.get("align"))
    if not how:
        raise ActionError("unsupported" if any(a.get(k) is not None for k in ("style", "list", "spacing")) else "bad_action")
    rng = _rng(doc, a.get("range"))
    rng.HoriJustify = _enum("com.sun.star.table.CellHoriJustify", how)
    if a.get("range"):
        _show(doc, rng)
    return {}


def _clear_format(doc, ctx, a):
    rng = _rng(doc, a.get("range"))
    rng.clearContents(HARD | EDIT)
    return {}


def _clear_cells(doc, ctx, a):
    _rng(doc, a.get("range")).clearContents(VALUE | DATETIME | STRING | FORMULA)
    if a.get("range"):
        _show(doc, _rng(doc, a["range"]))
    return {}


def _decimals(sheet, rng, scale, default):
    """2 decimals when a value needs them, else the default."""
    part = _clip(sheet, rng)
    if part is not None:
        for row in part.getDataArray()[:2000]:
            for v in row:
                if isinstance(v, float) and abs(v * scale - round(v * scale)) > 1e-9:
                    return 2
    return default


def _format_key(doc, code):
    import uno
    formats, loc = doc.getNumberFormats(), uno.createUnoStruct("com.sun.star.lang.Locale")
    loc.Language, loc.Country = "en", "US"
    key = formats.queryKey(code, loc, False)
    return formats.addNew(code, loc) if key == -1 else key


def _total_format(doc, cell, key):
    """Format of the source cells, with decimals if the result needs them (an average of whole NT$ amounts)."""
    v, code = cell.getValue(), doc.getNumberFormats().getByKey(key).FormatString
    if key and abs(v - round(v)) > 1e-9 and "." not in code:
        key = _format_key(doc, re.sub(r"0(?=%?$)", "0.00", code))
    cell.NumberFormat = key


def _number_format(doc, ctx, a):
    rng, kind, dec = _rng(doc, a.get("range")), a.get("kind"), a.get("decimals")
    if dec is None:
        dec = 2 if kind == "usd" else _decimals(_sheet(doc), rng, 100 if kind == "percent" else 1, 0)
    key = _format_key(doc, format_code(kind, dec))
    rng.NumberFormat = key
    if kind in ("twd", "usd"):                        # totals of these cells show the same currency
        deps = rng.queryDependents(False).getCells().createEnumeration()
        for _ in range(200):
            if not deps.hasMoreElements():
                break
            cell = deps.nextElement()
            if _AGG.match(cell.getFormula()) and not cell.getFormula().upper().startswith("=COUNT"):
                _total_format(doc, cell, key)
    if a.get("range"):
        _show(doc, rng)
    c, r, _, _ = _box(rng)
    return {"text": _sheet(doc).getCellByPosition(c, r).getString()}


def _cols(doc, spec):
    if spec is None:
        c0, _, c1, _ = _box(_selection(doc))
        return c0, c1
    if ":" in str(spec):
        kind, c0, _, c1, _ = parse_range(spec)
        if kind != "cols":
            raise ActionError("bad_action")
        return c0, c1
    return col_index(spec), col_index(spec)


def _dispatch(doc, ctx, command, **args):
    import uno
    props = []
    for k, v in args.items():
        p = uno.createUnoStruct("com.sun.star.beans.PropertyValue")
        p.Name, p.Value = k, uno.Any("unsigned short", v) if isinstance(v, int) else v
        props.append(p)
    helper = ctx.getServiceManager().createInstanceWithContext("com.sun.star.frame.DispatchHelper", ctx)
    uno.invoke(helper, "executeDispatch", (doc.getCurrentController().getFrame(), command, "", 0, tuple(props)))


def _col_width(doc, ctx, a):
    c0, c1 = _cols(doc, a.get("col"))
    w, sheet = a.get("width") or "auto", _sheet(doc)
    old = doc.getCurrentSelection()
    _show(doc, sheet.getCellRangeByPosition(c0, 0, c1, MAX_ROW - 1))
    # the menu command, not Columns.Width: only this one tells the browser about the new column headers
    if w == "auto":
        _dispatch(doc, ctx, ".uno:SetOptimalColumnWidth", aExtraWidth=200)
    else:
        _dispatch(doc, ctx, ".uno:ColumnWidth", ColumnWidth=int(round(w * 100)))
    _show(doc, old)
    return {"value": str(round(sheet.getColumns().getByIndex(c0).Width / 100))}


def _has_header(rng):
    """A column with a text above a number, or only the first row is bold."""
    rows = rng.getDataArray()
    if len(rows) < 2:
        return False
    if any(isinstance(a, str) and a and isinstance(b, float) for a, b in zip(rows[0], rows[1])):
        return True
    return rng.getCellByPosition(0, 0).CharWeight > 100 >= rng.getCellByPosition(0, 1).CharWeight


def _sort(doc, ctx, a):
    import uno
    sheet = _sheet(doc)
    sel = _selection(doc)
    c, r, ec, er = _box(sel)
    if a.get("range") is not None:
        rng = _clip(sheet, _rng(doc, a["range"]))
    elif r != er:
        rng = _clip(sheet, sel)
    else:
        if _type(sheet.getCellByPosition(c, r)) == "EMPTY":          # cursor beside the table: take the filled area
            first = sheet.queryContentCells(VALUE | DATETIME | STRING | FORMULA)
            if not first.getCount():
                raise ActionError("empty")
            fa = first.getRangeAddresses()[0]
            start = sheet.getCellByPosition(fa.StartColumn, fa.StartRow)
        else:
            start = sheet.getCellByPosition(c, r)
        rng = sheet.createCursorByRange(start)
        rng.collapseToCurrentRegion()
    if rng is None:
        raise ActionError("empty")
    c0, r0, c1, r1 = _box(rng)
    while r1 > r0 and any(_AGG.match(f) for f in sheet.getCellRangeByPosition(c0, r1, c1, r1).getFormulaArray()[0] if isinstance(f, str)):
        r1 -= 1                                                        # totals stay at the bottom
    rng = sheet.getCellRangeByPosition(c0, r0, c1, r1)
    by = col_index(a["by"]) if a.get("by") is not None else c if c0 <= c <= c1 else c0
    if not c0 <= by <= c1:
        raise ActionError("bad_action")
    header = a.get("header", "auto")
    header = _has_header(rng) if header in ("auto", None) else bool(header)
    if r1 - r0 < (2 if header else 1):
        raise ActionError("empty")
    field = uno.createUnoStruct("com.sun.star.table.TableSortField")
    field.Field, field.IsAscending, field.IsCaseSensitive = by - c0, not a.get("desc", False), False

    def prop(name, value):
        p = uno.createUnoStruct("com.sun.star.beans.PropertyValue")
        p.Name, p.Value = name, value
        return p
    rng.sort((prop("SortFields", uno.Any("[]com.sun.star.table.TableSortField", (field,))),
              prop("ContainsHeader", header), prop("IsSortColumns", False)))
    return {"range": f"{a1(c0, r0)}:{a1(c1, r1)}", "value": col_name(by)}


def _rows_cols(doc, ctx, a):
    sheet, (verb, what) = _sheet(doc), a["op"].split("_")
    n, at = a.get("count") or 1, a.get("at")
    c0, r0, _, _ = _box(_selection(doc))
    if what == "row":
        pos, coll = r0 if at is None else at - 1, sheet.getRows()
    else:
        pos, coll = c0 if at is None else col_index(at), sheet.getColumns()
    if verb == "insert":
        coll.insertByIndex(pos, n)
    else:
        coll.removeByIndex(pos, n)
    _show(doc, sheet.getCellByPosition(0, pos) if what == "row" else sheet.getCellByPosition(pos, 0))
    return {"value": str(pos + 1) if what == "row" else col_name(pos)}


def _replace(doc, ctx, a):
    find, new = a.get("find"), a.get("with", "")
    if not isinstance(find, str) or not find or not isinstance(new, str) or new.lstrip().startswith("="):
        raise ActionError("bad_action")
    sheet = _sheet(doc)
    d = sheet.createReplaceDescriptor()
    d.SearchString, d.ReplaceString, d.SearchCaseSensitive, d.SearchWords = find, new, False, False
    if a.get("all"):
        n = sheet.replaceAll(d)
        if not n:
            raise ActionError("not_found")
        return {"value": str(n)}
    hit = sheet.findFirst(d)
    if hit is None:
        raise ActionError("not_found")
    c, r, _, _ = _box(hit)
    cell = sheet.getCellByPosition(c, r)
    old = cell.getFormula()
    txt = re.sub(re.escape(find), lambda m: new, old, count=1, flags=re.I)
    if _type(cell) == "TEXT" and not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", txt):
        cell.setString(txt)
    else:
        cell.setFormula(txt)
    _show(doc, cell)
    return {"value": "1", "cell": a1(c, r)}


def _insert_date(doc, ctx, a):
    t = time.gmtime(time.time() + 8 * 3600)          # Asia/Taipei like vv/clock.py (the kit runs in UTC)
    cell, c, r = _one(doc, None)
    iso, code = {"time": ("%H:%M", "HH:MM"), "datetime": ("%Y-%m-%d %H:%M", "YYYY-MM-DD HH:MM")}.get(a.get("kind"), ("%Y-%m-%d", "YYYY-MM-DD"))
    cell.setFormula(time.strftime(iso, t))
    cell.NumberFormat = _format_key(doc, code)
    return {"cell": a1(c, r), "text": cell.getString()}


def _read(doc, ctx, a):
    rng = _rng(doc, a.get("range"))
    part = _clip(_sheet(doc), rng)
    if part is None:
        raise ActionError("empty")
    c0, r0, c1, r1 = _box(part)
    lines, size = [], 0
    for y in range(r1 - r0 + 1):
        row = [_text_of(part.getCellByPosition(x, y)) for x in range(min(c1 - c0 + 1, 50))]
        if any(row):
            lines.append("\t".join(row).rstrip())
            size += len(lines[-1]) + 1
        if size > MAX_READ or y > 500:
            break
    if not lines:
        raise ActionError("empty")
    if a.get("range"):
        _show(doc, rng)
    return {"text": "\n".join(lines)[:MAX_READ]}


def _info(doc, ctx, a):
    what, (cell, c, r) = a.get("what"), _one(doc, None)
    if what == "cell":
        return {"value": a1(c, r), "cell": a1(c, r), "text": _text_of(cell)[:MAX_READ]}
    if what == "size":
        return {"value": common.fmt_num(cell.CharHeight)}
    if what == "color":
        return {"value": common.hex_color(cell.CharColor)}
    if what == "font":
        return {"value": cell.CharFontName}
    if what == "words":
        box = _box(_selection(doc))
        part = _clip(_sheet(doc), _selection(doc) if box[:2] != box[2:] else _sheet(doc))
        text = " ".join(str(v) for row in part.getDataArray() for v in row if v != "") if part is not None else ""
        return {"value": str(len(re.findall(r"[㐀-鿿豈-﫿]|[^\s㐀-鿿豈-﫿]+", text)))}
    raise ActionError("bad_action")


OPS = {"goto": _goto, "set_cell": _set_cell, "formula": _formula, "format": _format, "para": _para, "clear_format": _clear_format,
       "clear_cells": _clear_cells, "number_format": _number_format, "col_width": _col_width, "sort": _sort,
       "insert_row": _rows_cols, "delete_row": _rows_cols, "insert_col": _rows_cols, "delete_col": _rows_cols,
       "replace": _replace, "insert_date": _insert_date, "read": _read, "info": _info}


def run(doc, ctx, action):
    fn = OPS.get(action.get("op"))
    if fn is None:
        raise ActionError("unsupported")
    if action["op"] not in common.READ_ONLY:
        prepare(doc, ctx)
    return fn(doc, ctx, action)
