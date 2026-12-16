"""Library PDF -> print-ready PDF file(s) within an upload limit. No network, nothing is logged here.

1. The wanted pages are taken out (all pages: the file stays byte for byte as it is).
2. Too large: photos and scans are stored again as JPEG at 200, then 150 dpi and identical objects are merged. Only
   plain 8-bit grey/RGB images are touched; masks, CMYK, palettes, text and drawing commands never are.
3. Still too large: split into consecutive parts; a single page over the limit is refused ("too_large").
Every file we write is read back and compared with the source (_same_pages). If it differs, it is not used.
"""
from __future__ import annotations

import io
import logging
import re
import struct
import unicodedata
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, NameObject, NumberObject, StreamObject

from ..docs.printjobs import normalize_pages
from .errors import CloudPrintError

logging.getLogger("pypdf").setLevel(logging.CRITICAL)     # its warnings may quote the document

LEVELS = ((200, 80), (150, 70))     # dots per inch at page size, JPEG quality
MAX_PIXELS = 60_000_000             # larger images stay as they are
MAX_NAME = 60


@dataclass
class Part:
    name: str
    data: bytes
    pages: int


@dataclass
class Prepared:
    parts: list[Part]
    pages: int
    selected: list[int]                             # 1-based page numbers of the document
    notes: list[str] = field(default_factory=list)  # "compressed", "split"


def file_name(title: str, n: int = 1, total: int = 1) -> str:
    """「季報」 -> "季報.pdf", part 1 of 2 -> "季報 (1-2).pdf"; only letters of any script, digits and a few signs."""
    t = unicodedata.normalize("NFC", title or "")
    t = "".join(c if unicodedata.category(c)[0] in "LMN" or c in "-_.,+&()（）、" else " " for c in t)
    t = " ".join(re.sub(r"\.pdf$", "", t.strip(), flags=re.I).split())[:MAX_NAME].strip(" .") or "document"
    return f"{t} ({n}-{total}).pdf" if total > 1 else f"{t}.pdf"


def select_pages(pages: str, total: int) -> list[int]:
    """"1-3,5" -> [1, 2, 3, 5]; "" -> all pages."""
    try:
        spec = normalize_pages(pages, total)
    except ValueError as e:
        raise CloudPrintError("bad_request", f"Bad page selection: {e}.") from None
    if not spec:
        return list(range(1, total + 1))
    out: set[int] = set()
    for part in spec.split(","):
        a, _, b = part.partition("-")
        out.update(range(int(a), int(b or a) + 1))
    return sorted(out)


def prepare_pdf(path: Path, title: str, pages: str, limit: int) -> Prepared:
    data = path.read_bytes()
    src = _open(data)
    sel = select_pages(pages, len(src.pages))
    if len(sel) < len(src.pages):
        data = _take(src, [i - 1 for i in sel])
        if data is None:
            raise CloudPrintError("not_printable", "These pages could not be taken out of the PDF.")
        src = _open(data)
    notes = []
    if len(data) > limit:
        small = _compress(src, data, limit)
        if small is not None:
            data, notes = small, ["compressed"]
    files = [(data, len(sel))]
    if len(data) > limit:
        files = _split(_open(data), limit)
        notes.append("split")
    return Prepared([Part(file_name(title, n, len(files)), d, k) for n, (d, k) in enumerate(files, 1)],
                    len(sel), sel, notes)


def _open(data: bytes) -> PdfReader:
    try:
        r = PdfReader(io.BytesIO(data))
        if not r.is_encrypted and len(r.pages):
            for p in r.pages:
                _look(p)            # every page can be read
            return r
    except Exception:  # noqa: BLE001 - any parser error means "we cannot print this"
        pass
    raise CloudPrintError("not_printable", "This PDF is protected or damaged, so it cannot be printed.")


# ---------------------------------------------------------------- taking pages out, checking the result

def _look(page) -> tuple[list[float], tuple]:
    """What a page shows apart from image quality: size, rotation, drawing commands, names of images and fonts,
    stamps and form fields (links do not print, and those to pages left out are dropped)."""
    def sub(d, key):
        v = d.get(key) if d is not None else None
        return v.get_object() if v is not None else None
    content, res = page.get_contents(), sub(page, "/Resources")
    annots = [a.get_object().get("/Subtype") for a in sub(page, "/Annots") or ()]
    return [float(x) for x in (*page.mediabox, *page.cropbox)], (
        page.rotation, content.get_data() if content is not None else b"",
        [sorted(sub(res, k) or ()) for k in ("/XObject", "/Font")], sorted(str(a) for a in annots if a != "/Link"))


def _same_pages(src: PdfReader, idx: list[int], data: bytes) -> bool:
    try:
        out = PdfReader(io.BytesIO(data))
        if out.is_encrypted or len(out.pages) != len(idx):
            return False
        for i, p in zip(idx, out.pages):
            (box, rest), (box2, rest2) = _look(src.pages[i]), _look(p)
            if rest != rest2 or any(abs(a - b) > 0.01 for a, b in zip(box, box2)):     # pypdf rounds coordinates
                return False
        return True
    except Exception:  # noqa: BLE001
        return False


def _bytes(w: PdfWriter) -> bytes:
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def _take(src: PdfReader, idx: list[int]) -> bytes | None:
    """A PDF of these pages (0-based), or None when it cannot be written without a change."""
    try:
        w = PdfWriter()
        w.append(src, pages=list(idx), import_outline=False)
        layers = src.root_object.get("/OCProperties")
        if layers is not None:      # hidden layers must stay hidden
            w._root_object[NameObject("/OCProperties")] = layers.get_object().clone(w)
        data = _bytes(w)
    except Exception:  # noqa: BLE001
        return None
    return data if _same_pages(src, idx, data) else None


def _split(src: PdfReader, limit: int) -> list[tuple[bytes, int]]:
    out, start, total = [], 0, len(src.pages)
    while start < total:
        lo, hi, best = start + 1, total, None
        while lo <= hi:             # the longest run of pages that fits
            mid = hi if start and hi == total else (lo + hi) // 2      # the rest usually fits: try it first
            data = _take(src, list(range(start, mid)))
            if data is None:
                raise CloudPrintError("not_printable", "This PDF could not be split.")
            if len(data) <= limit:
                best, lo = (data, mid), mid + 1
            else:
                hi = mid - 1
        if best is None:
            raise CloudPrintError("too_large", "One page alone is larger than 7-ELEVEN accepts.")
        out.append((best[0], best[1] - start))
        start = best[1]
    return out


# ---------------------------------------------------------------- compression

def _compress(src: PdfReader, data: bytes, limit: int) -> bytes | None:
    """The smallest faithful version found (the first one under the limit), or None if little was gained."""
    best = None
    for dpi, quality in LEVELS:
        try:
            w = PdfWriter(clone_from=io.BytesIO(data))
            side = max(max(float(p.mediabox.width), float(p.mediabox.height)) for p in w.pages) / 72
            _shrink_images(w, int(min(max(side, 11.7), 16.6) * dpi), quality)     # A4 to A3
            w.compress_identical_objects(remove_identicals=True, remove_orphans=True)
            out = _bytes(w)
        except Exception:  # noqa: BLE001 - keep what we have
            continue
        if len(out) < len(best or data) and _same_pages(src, list(range(len(src.pages))), out):
            best = out
            if len(out) <= limit:
                return out
    return best if best is not None and len(best) < 0.95 * len(data) else None


def _shrink_images(w: PdfWriter, side: int, quality: int) -> None:
    images = [o for o in w._objects if isinstance(o, StreamObject) and o.get("/Subtype") == "/Image"]
    masks = {id(o[k].get_object()) for o in images for k in ("/SMask", "/Mask") if k in o}
    for o in images:
        if id(o) not in masks:
            try:
                _shrink(o, side, quality)
            except Exception:  # noqa: BLE001 - an image we cannot read stays as it is
                continue


def _shrink(o: StreamObject, side: int, quality: int) -> None:
    w, h, n = int(o["/Width"]), int(o["/Height"]), _components(o.get("/ColorSpace"))
    soft = o.get("/SMask")
    if (not n or not 40_000 <= w * h <= MAX_PIXELS or int(o.get("/BitsPerComponent", 8)) != 8 or "/Decode" in o
            or o.get("/ImageMask") or isinstance(o.get("/Mask") and o["/Mask"].get_object(), ArrayObject)
            or (soft is not None and "/Matte" in soft.get_object())):
        return
    im = _decode(o, w, h, n)
    if im is None or im.size != (w, h) or im.mode != ("L" if n == 1 else "RGB"):
        return
    # very long strips may be shown piece by piece on several pages: keep their size
    f = side / max(w, h) if max(w, h) <= 2.5 * min(w, h) else 1
    if f < 0.9:
        im = im.resize((max(1, round(w * f)), max(1, round(h * f))), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, optimize=True)
    if buf.tell() > 0.9 * len(o._data):
        return
    o._data = buf.getvalue()
    o.pop("/DecodeParms", None)
    o[NameObject("/Filter")] = NameObject("/DCTDecode")
    o[NameObject("/Width")], o[NameObject("/Height")] = NumberObject(im.width), NumberObject(im.height)
    o[NameObject("/BitsPerComponent")] = NumberObject(8)


def _components(cs) -> int:
    """1 (grey) or 3 (RGB) colour components, 0 for everything we leave alone."""
    cs = cs.get_object() if cs is not None else None
    if isinstance(cs, ArrayObject) and cs:
        if cs[0] == "/ICCBased":
            n = int(cs[1].get_object().get("/N", 0))
            return n if n in (1, 3) else 0
        cs = cs[0]
    return {"/DeviceGray": 1, "/CalGray": 1, "/DeviceRGB": 3, "/CalRGB": 3}.get(str(cs), 0)


def _decode(o: StreamObject, w: int, h: int, n: int) -> Image.Image | None:
    filt, parms = o.get("/Filter"), o.get("/DecodeParms")
    filt, parms = filt and filt.get_object(), parms and parms.get_object()
    if isinstance(filt, ArrayObject):
        if len(filt) != 1:
            return None
        filt, parms = filt[0], (parms[0].get_object() if isinstance(parms, ArrayObject) and parms else parms)
    if filt == "/DCTDecode" and not parms:
        im = Image.open(io.BytesIO(o._data))
        if im.size == (w, h):
            im.load()
        return im
    if filt != "/FlateDecode":
        return None
    parms = parms or {}
    predictor = int(parms.get("/Predictor", 1))
    if predictor == 1:
        d = zlib.decompressobj()
        raw = d.decompress(o._data, w * h * n + 64)     # bounded: a small stream can hold gigabytes
        return Image.frombytes("L" if n == 1 else "RGB", (w, h), raw[:w * h * n]) if len(raw) >= w * h * n else None
    if predictor >= 10 and int(parms.get("/Colors", 1)) == n and int(parms.get("/Columns", 1)) == w:
        im = Image.open(io.BytesIO(_png(w, h, n, o._data)))      # the stream is exactly the data of a PNG file
        im.load()
        return im
    return None


def _png(w: int, h: int, n: int, idat: bytes) -> bytes:
    def chunk(tag: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))
    head = struct.pack(">IIBBBBB", w, h, 8, 0 if n == 1 else 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")
