"""Minimal OOXML samples generated with zipfile (no binary fixtures in git) for tests/test_docs_*.py."""
from __future__ import annotations

import io
import zipfile

_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_ODOC = _REL + "/officeDocument"


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, s in files.items():
            z.writestr(n, s)
    return buf.getvalue()


def _ct(overrides: dict[str, str]) -> str:
    o = "".join(f'<Override PartName="{p}" ContentType="{c}"/>' for p, c in overrides.items())
    return ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
            'content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
            'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>' + o + "</Types>")


def _rels(rels: list[tuple[str, str, str]]) -> str:
    r = "".join(f'<Relationship Id="{i}" Type="{t}" Target="{g}"/>' for i, t, g in rels)
    return f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{_PKG_REL}">{r}</Relationships>'


def docx(text: str = "Hello docs library 季報") -> bytes:
    doc = ('<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
           f'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')
    return _zip({"[Content_Types].xml": _ct({"/word/document.xml": "application/vnd.openxmlformats-officedocument."
                                                                   "wordprocessingml.document.main+xml"}),
                 "_rels/.rels": _rels([("rId1", _ODOC, "word/document.xml")]),
                 "word/document.xml": doc})


def docm() -> bytes:
    """A macro-enabled Word file (must be refused)."""
    z = docx()
    zz = zipfile.ZipFile(io.BytesIO(z))
    files = {n: zz.read(n).decode() for n in zz.namelist()}
    files["[Content_Types].xml"] = _ct({"/word/document.xml": "application/vnd.ms-word.document.macroEnabled.main+xml"})
    return _zip(files)


def xlsx(value: str = "Quarterly 42") -> bytes:
    wb = ('<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/'
          f'2006/main" xmlns:r="{_REL}"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>')
    sh = ('<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/'
          f'2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>{value}</t></is></c></row></sheetData>'
          '</worksheet>')
    return _zip({"[Content_Types].xml": _ct({
                    "/xl/workbook.xml": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
                    "/xl/worksheets/sheet1.xml": "application/vnd.openxmlformats-officedocument.spreadsheetml."
                                                 "worksheet+xml"}),
                 "_rels/.rels": _rels([("rId1", _ODOC, "xl/workbook.xml")]),
                 "xl/_rels/workbook.xml.rels": _rels([("rId1", _REL + "/worksheet", "worksheets/sheet1.xml")]),
                 "xl/workbook.xml": wb, "xl/worksheets/sheet1.xml": sh})


def pptx(text: str = "Slide hello") -> bytes:
    p = "http://schemas.openxmlformats.org/presentationml/2006/main"
    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    pres = (f'<?xml version="1.0" encoding="UTF-8"?><p:presentation xmlns:p="{p}" xmlns:r="{_REL}" xmlns:a="{a}">'
            '<p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst><p:sldSz cx="9144000" cy="6858000"/>'
            '<p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
    slide = (f'<?xml version="1.0" encoding="UTF-8"?><p:sld xmlns:p="{p}" xmlns:a="{a}" xmlns:r="{_REL}"><p:cSld>'
             '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
             '<p:sp><p:nvSpPr><p:cNvPr id="2" name="T"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm>'
             '<a:off x="914400" y="914400"/><a:ext cx="6000000" cy="1000000"/></a:xfrm><a:prstGeom prst="rect">'
             f'<a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:p><a:r><a:t>{text}</a:t></a:r></a:p>'
             '</p:txBody></p:sp></p:spTree></p:cSld></p:sld>')
    return _zip({"[Content_Types].xml": _ct({
                    "/ppt/presentation.xml": "application/vnd.openxmlformats-officedocument.presentationml."
                                             "presentation.main+xml",
                    "/ppt/slides/slide1.xml": "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"}),
                 "_rels/.rels": _rels([("rId1", _ODOC, "ppt/presentation.xml")]),
                 "ppt/_rels/presentation.xml.rels": _rels([("rId2", _REL + "/slide", "slides/slide1.xml")]),
                 "ppt/presentation.xml": pres, "ppt/slides/slide1.xml": slide})
