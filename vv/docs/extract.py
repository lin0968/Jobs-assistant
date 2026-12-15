"""Content checks and text extraction for the document library.

detect_type(name, data) decides the type by content (magic bytes), never by the extension alone:
- pdf: starts with "%PDF-"
- docx/xlsx/pptx: a ZIP whose [Content_Types].xml declares the main part of that format (macro-enabled
  variants such as .docm are refused) and that is not a ZIP bomb
- png/jpg: PNG signature / JPEG SOI marker
- txt: only for *.txt names; valid UTF-8 (optional BOM) or UTF-16 with BOM, no NUL characters
"""
from __future__ import annotations

import io
import zipfile

from .errors import DocError

ZIP_MAX_ENTRIES = 5000
ZIP_MAX_UNCOMPRESSED = 300 * 1024 * 1024
ZIP_MAX_RATIO = 200

_OOXML = {
    # type: (main part, content type of the main part)
    "docx": ("/word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"),
    "xlsx": ("/xl/workbook.xml", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"),
    "pptx": ("/ppt/presentation.xml",
             "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"),
}


def _ooxml_type(data: bytes) -> str | None:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except (zipfile.BadZipFile, OSError, ValueError):
        return None
    if len(infos) > ZIP_MAX_ENTRIES:
        return None
    total = sum(i.file_size for i in infos)
    if total > ZIP_MAX_UNCOMPRESSED or total > ZIP_MAX_RATIO * max(len(data), 1):
        return None
    names = {i.filename for i in infos}
    if "[Content_Types].xml" not in names:
        return None
    try:
        ct = z.read("[Content_Types].xml")[:1024 * 1024].decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 - corrupt member
        return None
    for typ, (part, ctype) in _OOXML.items():
        if part.lstrip("/") in names and f'PartName="{part}"' in ct and ctype in ct:
            return typ
    return None


def decode_text(data: bytes) -> str | None:
    """The text of a plain-text upload, or None if it is not clean UTF-8 / UTF-16 text."""
    try:
        if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
            text = data.decode("utf-16")
        else:
            text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    if "\x00" in text:
        return None
    return text.lstrip("﻿")


def detect_type(name: str, data: bytes) -> str:
    """One of pdf|docx|xlsx|pptx|txt|jpg|png, or DocError("bad_type")."""
    head = data[:16]
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"PK\x03\x04"):
        t = _ooxml_type(data)
        if t:
            return t
        raise DocError("bad_type", "Only Word, Excel and PowerPoint files (docx, xlsx, pptx) are supported.")
    if (name or "").lower().endswith(".txt") and decode_text(data) is not None:
        return "txt"
    raise DocError("bad_type", "Unsupported file type (PDF, DOCX, XLSX, PPTX, TXT, JPG, PNG).")


def pdf_info(path) -> tuple[int, str]:
    """(page count, text layer with pages joined by form feeds) of a PDF; (0, "") if unreadable."""
    try:
        from pypdf import PdfReader
        r = PdfReader(str(path))
        pages = len(r.pages)
        parts = []
        for p in r.pages:
            try:
                parts.append((p.extract_text() or "").strip())
            except Exception:  # noqa: BLE001 - one bad page must not lose the others
                parts.append("")
        text = "\f".join(parts)
        return pages, (text if text.replace("\f", "").strip() else "")
    except Exception:  # noqa: BLE001 - encrypted or broken PDFs still upload, without text
        return 0, ""
