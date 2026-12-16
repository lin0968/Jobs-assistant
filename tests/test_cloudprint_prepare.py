"""vv/cloudprint: print-ready PDFs (selection, compression, splitting, names) and the confidential check.
Everything is generated here; nothing contacts 7-ELEVEN."""
from __future__ import annotations

import ast
import io
import os
import re
import zlib
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import FreeText, Link
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, StreamObject, TextStringObject

from vv.cloudprint import CloudPrintError, IbonGuidedProvider, prepare
from vv.cloudprint.confidential import card_number, looks_confidential, taiwan_id
from vv.cloudprint.prepare import file_name, prepare_pdf, select_pages
from vv.docs import convert

PKG = Path(prepare.__file__).parent
MB = 1_000_000
needs_soffice = pytest.mark.skipif(not convert.soffice_bin(), reason="LibreOffice (soffice) not installed")


def photo(w=900, h=1270, n=0, noise=40) -> Image.Image:
    """A scan-like picture: paper, dark bars at places that identify the page, sensor noise."""
    im = Image.new("RGB", (w, h), (236, 232, 220))
    d = ImageDraw.Draw(im)
    for i in range(12):
        d.rectangle((w * .1, h * (.08 + i * .07), w * (.3 + ((i * 7 + n * 3) % 10) * .06), h * (.1 + i * .07)), fill=(30, 30, 60))
    return Image.blend(im, Image.frombytes("RGB", (w, h), os.urandom(w * h * 3)), noise / 255)


def image_pdf(images, **opts) -> bytes:
    b = io.BytesIO()
    images[0].save(b, "PDF", save_all=True, append_images=images[1:], resolution=images[0].width / 8.27, **opts)
    return b.getvalue()


def text_pdf(n: int, size=(595, 842)) -> PdfWriter:
    """n pages with a text operator each ("Page 1" …), without fonts from outside."""
    w = PdfWriter()
    font = w._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                                           NameObject("/BaseFont"): NameObject("/Helvetica")}))
    for i in range(n):
        p = w.add_blank_page(*size)
        p[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        s = StreamObject()
        s.set_data(f"BT /F1 24 Tf 72 700 Td (Page {i + 1}) Tj ET".encode())
        p[NameObject("/Contents")] = w._add_object(s)
    return w


def dump(w: PdfWriter) -> bytes:
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def run(tmp_path, data: bytes, pages="", limit=14 * MB, title="季報"):
    p = tmp_path / "in.pdf"
    p.write_bytes(data)
    return prepare_pdf(p, title, pages, limit)


def texts(data: bytes) -> list[str]:
    return [p.extract_text().strip() for p in PdfReader(io.BytesIO(data)).pages]


def pictures(data: bytes) -> list[Image.Image]:
    return [p.images[0].image.convert("L") for p in PdfReader(io.BytesIO(data)).pages]


def alike(a: Image.Image, b: Image.Image) -> float:
    """Mean grey difference after scaling to one small size (0 = same picture)."""
    a, b = (x.resize((60, 85), Image.BOX).tobytes() for x in (a, b))
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


# ---------------------------------------------------------------- page selection, names

@pytest.mark.parametrize("pages,want", [("", [1, 2, 3, 4, 5, 6]), ("3-5", [3, 4, 5]), ("1-3,5", [1, 2, 3, 5]),
                                        (" 2 ", [2]), ("5,1-2,2", [1, 2, 5]), ("1–2，4", [1, 2, 4]), ("1-6", [1, 2, 3, 4, 5, 6])])
def test_page_selection(tmp_path, pages, want):
    got = run(tmp_path, dump(text_pdf(6)), pages)
    assert got.selected == want and got.pages == len(want) == got.parts[0].pages and got.notes == []
    assert texts(got.parts[0].data) == [f"Page {i}" for i in want]


@pytest.mark.parametrize("pages", ["0", "7", "3-9", "4-2", "a", "1-", "1;2", "-3", "1" * 200, "1-99999999999"])
def test_bad_page_selection(tmp_path, pages):
    with pytest.raises(CloudPrintError) as e:
        run(tmp_path, dump(text_pdf(6)), pages)
    assert e.value.code == "bad_request"


def test_whole_document_is_kept_byte_for_byte(tmp_path):
    data = dump(text_pdf(4))
    assert run(tmp_path, data).parts[0].data == data and run(tmp_path, data, "1-4").parts[0].data == data


@pytest.mark.parametrize("title,want", [
    ("季報", "季報.pdf"), ("Budget 2026", "Budget 2026.pdf"), ("合約.PDF", "合約.pdf"), ("a/b\\c:d*e?f\"g<h>i|j", "a b c d e f g h i j.pdf"),
    ("../../etc/passwd", "etc passwd.pdf"), ("  ", "document.pdf"), ("", "document.pdf"), ("...", "document.pdf"),
    ("報告‮txt\n\x00.", "報告 txt.pdf"), ("हिन्दी रिपोर्ट", "हिन्दी रिपोर्ट.pdf"), ("季報（最終版）", "季報（最終版）.pdf"), ("🎉", "document.pdf")])
def test_file_names(title, want):
    assert file_name(title) == want


def test_file_names_of_parts_and_length():
    assert [file_name("季報", n, 2) for n in (1, 2)] == ["季報 (1-2).pdf", "季報 (2-2).pdf"]
    long = file_name("很長的標題" * 40, 2, 3)
    assert long.endswith(" (2-3).pdf") and len(long) <= prepare.MAX_NAME + 10


# ---------------------------------------------------------------- what we cannot print

def test_encrypted_broken_and_empty_are_not_printable(tmp_path):
    locked, owner = text_pdf(2), text_pdf(2)
    locked.encrypt("user-password")
    owner.encrypt("", "owner-password")          # opens without a password, but is still protected
    good = dump(text_pdf(2))
    for data in (dump(locked), dump(owner), b"%PDF-1.7\nnot a pdf at all", b"%PDF-", good[:200], dump(PdfWriter())):
        with pytest.raises(CloudPrintError) as e:
            run(tmp_path, data)
        assert e.value.code == "not_printable" and e.value.status == 422


# ---------------------------------------------------------------- compression

def test_big_scans_are_compressed_and_stay_the_same_pages(tmp_path):
    src = [photo(1500, 2120, n, 90) for n in range(6)]
    data = image_pdf(src, quality=95)
    assert len(data) > 14 * MB
    got = run(tmp_path, data)
    assert got.notes == ["compressed"] and len(got.parts) == 1 and got.pages == 6
    out = got.parts[0].data
    assert len(out) <= 14 * MB and len(PdfReader(io.BytesIO(out)).pages) == 6
    for i, (a, b) in enumerate(zip(src, pictures(out))):
        assert alike(a.convert("L"), b) < 4 < alike(src[(i + 1) % 6].convert("L"), b), i        # right page, not damaged


def test_resolution_is_reduced_but_enough_to_read(tmp_path):
    data = image_pdf([photo(3300, 4670, n, 12) for n in range(2)], quality=92)       # 400 dpi scans
    got = run(tmp_path, data, limit=len(data) // 3)
    im = pictures(got.parts[0].data)[0]
    assert got.notes[0] == "compressed" and im.width / 8.27 >= 145 and im.size[0] < 3300


def test_identical_images_are_stored_once(tmp_path):
    one = photo(900, 1270, noise=90)
    data = image_pdf([one] * 8, quality=95)
    got = run(tmp_path, data, limit=len(data) // 3)
    out = PdfReader(io.BytesIO(got.parts[0].data))
    ids = {p["/Resources"]["/XObject"].raw_get(next(iter(p["/Resources"]["/XObject"]))).idnum for p in out.pages}
    assert got.notes == ["compressed"] and len(ids) == 1 and len(out.pages) == 8


def add_image(w: PdfWriter, page, name: str, width: int, height: int, data: bytes, **entries) -> StreamObject:
    s = StreamObject()
    s._data = data
    s.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
              NameObject("/Width"): NumberObject(width), NameObject("/Height"): NumberObject(height),
              NameObject("/BitsPerComponent"): NumberObject(8), NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
              NameObject("/Filter"): NameObject("/FlateDecode"),
              **{NameObject("/" + k): v for k, v in entries.items()}})
    ref = w._add_object(s)
    page[NameObject("/Resources")].setdefault(NameObject("/XObject"), DictionaryObject())[NameObject(name)] = ref
    return s


def png_rows(im: Image.Image) -> bytes:
    """Flate data with PNG predictors, as many PDF writers store pictures."""
    b = io.BytesIO()
    im.save(b, "PNG")
    d, out, i = b.getvalue(), b"", 8
    while i < len(d):
        n = int.from_bytes(d[i:i + 4], "big")
        out += d[i + 8:i + 8 + n] if d[i + 4:i + 8] == b"IDAT" else b""
        i += n + 12
    return out


def test_only_plain_images_are_touched(tmp_path):
    """Grey/RGB pictures shrink (also with PNG rows); soft masks, colour keys, inverted and CMYK images stay as they are."""
    im = photo(700, 990, noise=30)
    rgb, n = im.tobytes(), NumberObject
    rows = DictionaryObject({NameObject("/Predictor"): n(15), NameObject("/Colors"): n(3), NameObject("/Columns"): n(700)})
    w = text_pdf(1)
    p = w.pages[0]
    alpha = add_image(w, p, "/Alpha", 700, 990, zlib.compress(os.urandom(700 * 990)), ColorSpace=NameObject("/DeviceGray"))
    cmyk = io.BytesIO()
    im.convert("CMYK").save(cmyk, "JPEG", quality=98)
    add_image(w, p, "/Plain", 700, 990, zlib.compress(rgb), SMask=alpha.indirect_reference)
    add_image(w, p, "/Rows", 700, 990, png_rows(im), DecodeParms=rows)
    add_image(w, p, "/Key", 700, 990, zlib.compress(rgb), Mask=ArrayObject([n(0), n(5)] * 3))
    add_image(w, p, "/Inverted", 700, 990, zlib.compress(rgb), Decode=ArrayObject([n(1), n(0)] * 3))
    add_image(w, p, "/Cmyk", 700, 990, cmyk.getvalue(), Filter=NameObject("/DCTDecode"), ColorSpace=NameObject("/DeviceCMYK"))
    add_image(w, p, "/Bomb", 700, 990, zlib.compress(b"\0" * 1000), ColorSpace=NameObject("/DeviceRGB"))      # too short
    data = dump(w)
    got = run(tmp_path, data, limit=len(data) - 2 * len(zlib.compress(rgb)) // 3)
    xo = PdfReader(io.BytesIO(got.parts[0].data)).pages[0]["/Resources"]["/XObject"]
    before = PdfReader(io.BytesIO(data)).pages[0]["/Resources"]["/XObject"]
    assert got.notes == ["compressed"] and texts(got.parts[0].data) == ["Page 1"]
    for name in ("/Alpha", "/Key", "/Inverted", "/Cmyk", "/Bomb"):
        assert xo[name]._data == before[name]._data, name
    assert xo["/Plain"]["/SMask"]._data == before["/Alpha"]._data
    for name in ("/Plain", "/Rows"):
        assert xo[name]["/Filter"] == "/DCTDecode" and "/DecodeParms" not in xo[name]
        assert alike(Image.open(io.BytesIO(xo[name]._data)).convert("L"), im.convert("L")) < 3, name


def test_decompression_bomb_in_an_image_is_bounded(tmp_path, monkeypatch):
    w = text_pdf(1)
    add_image(w, w.pages[0], "/Bomb", 300, 300, zlib.compress(b"\0" * 80 * MB))
    add_image(w, w.pages[0], "/Noise", 300, 300, zlib.compress(os.urandom(270_000)))
    seen = []
    real = Image.frombytes
    monkeypatch.setattr(prepare.Image, "frombytes", lambda mode, size, raw, *a: seen.append(len(raw)) or real(mode, size, raw, *a))
    data = dump(w)
    run(tmp_path, data, limit=len(data) - 100_000)
    assert seen and max(seen) <= 300 * 300 * 3


# ---------------------------------------------------------------- splitting

def cmyk_pdf(n: int, w=1010, h=1430) -> bytes:
    """CMYK scans: never recompressed, so a big one has to be split."""
    return image_pdf([photo(w, h, i, 60).convert("CMYK") for i in range(n)], quality=96)


def test_too_big_after_compression_is_split_at_the_real_limit(tmp_path):
    data = cmyk_pdf(7)
    limit = int(IbonGuidedProvider().facts()["limits"]["max_total_mb"] * MB)
    assert limit < len(data) < 25 * MB
    p = tmp_path / "in.pdf"
    p.write_bytes(data)
    got = IbonGuidedProvider().prepare(p, "季報 2026")
    assert got.notes == ["split"] and [x.name for x in got.parts] == ["季報 2026 (1-2).pdf", "季報 2026 (2-2).pdf"]
    assert all(len(x.data) < limit for x in got.parts) and sum(x.pages for x in got.parts) == got.pages == 7
    out = [im for x in got.parts for im in pictures(x.data)]
    for i, (a, b) in enumerate(zip(pictures(data), out)):
        assert alike(a, b) == 0, i                    # every page once, in order, untouched
    assert [len(PdfReader(io.BytesIO(x.data)).pages) for x in got.parts] == [x.pages for x in got.parts]


def test_parts_are_as_long_as_possible(tmp_path):
    data = cmyk_pdf(9, 300, 420)
    page = len(data) / 9
    got = run(tmp_path, data, limit=int(page * 4.5))
    assert [x.pages for x in got.parts] == [4, 4, 1]
    assert [x.name for x in got.parts] == [f"季報 ({n}-3).pdf" for n in (1, 2, 3)]


def test_one_page_over_the_limit(tmp_path):
    data = cmyk_pdf(2, 500, 700)
    with pytest.raises(CloudPrintError) as e:
        run(tmp_path, data, limit=len(data) // 4)
    assert e.value.code == "too_large" and e.value.status == 413


def test_compressed_and_split(tmp_path):
    data = image_pdf([photo(800, 1130, n, 120) for n in range(6)], quality=95)
    got = run(tmp_path, data, limit=len(data) // 5)
    assert got.notes == ["compressed", "split"] and sum(x.pages for x in got.parts) == 6
    assert all(len(x.data) <= len(data) // 5 for x in got.parts)


def test_a_result_that_differs_is_never_used(tmp_path, monkeypatch):
    data = image_pdf([photo(800, 1130, n, 90) for n in range(4)], quality=95)
    monkeypatch.setattr(prepare, "_same_pages", lambda *a: False)
    assert prepare._compress(prepare._open(data), data, len(data) // 2) is None
    with pytest.raises(CloudPrintError) as e:
        run(tmp_path, data, limit=len(data) // 2)
    assert e.value.code == "not_printable"


def test_same_pages_sees_a_damaged_copy():
    data = dump(text_pdf(3))
    src = PdfReader(io.BytesIO(data))
    assert prepare._same_pages(src, [0, 1, 2], data)
    for change in (lambda w: w.remove_page(1), lambda w: w.pages[1].rotate(90), lambda w: w.pages[0]["/Contents"].set_data(b""),
                   lambda w: w.pages[2].mediabox.upper_right.__class__ and w.pages[2].scale_by(.5)):
        w = PdfWriter(clone_from=io.BytesIO(data))
        change(w)
        assert not prepare._same_pages(src, [0, 1, 2], dump(w))
    assert not prepare._same_pages(src, [0, 1, 2], b"%PDF-1.4 rubbish")


# ---------------------------------------------------------------- things that must survive taking pages out

def test_links_stamps_layers_and_rotation(tmp_path):
    w = text_pdf(5)
    w.add_annotation(0, Link(rect=(50, 50, 200, 80), target_page_index=4))          # a table of contents
    w.add_annotation(0, FreeText(text="APPROVED", rect=(50, 100, 200, 150)))
    w.pages[1].rotate(90)
    hidden = w._add_object(DictionaryObject({NameObject("/Type"): NameObject("/OCG"), NameObject("/Name"): TextStringObject("Draft")}))
    w._root_object[NameObject("/OCProperties")] = DictionaryObject({
        NameObject("/OCGs"): ArrayObject([hidden]),
        NameObject("/D"): DictionaryObject({NameObject("/OFF"): ArrayObject([hidden])})})
    w.pages[0]["/Resources"][NameObject("/Properties")] = DictionaryObject({NameObject("/OC1"): hidden})
    out = PdfReader(io.BytesIO(run(tmp_path, dump(w), "1-2").parts[0].data))
    assert [a.get_object()["/Subtype"] for a in out.pages[0]["/Annots"]].count("/FreeText") == 1
    assert out.pages[1].rotation == 90 and len(out.pages) == 2
    off = out.trailer["/Root"]["/OCProperties"]["/D"]["/OFF"][0]
    assert off.get_object()["/Name"] == "Draft"       # the hidden layer is still hidden, and it is the page's layer
    assert off.get_object() == out.pages[0]["/Resources"]["/Properties"]["/OC1"]


@needs_soffice
def test_real_office_pdf_selection_and_split(tmp_path):
    text = "\f".join(f"第{i}頁 季度報告 Quarter {i}\n" + "內容 content " * 40 for i in range(1, 7))
    data = convert.text_to_pdf(text)
    n = len(PdfReader(io.BytesIO(data)).pages)
    assert n >= 6
    got = run(tmp_path, data, "2-3")
    assert texts(got.parts[0].data) == texts(data)[1:3]
    whole = run(tmp_path, data, limit=len(data) - 1)
    assert [t for x in whole.parts for t in texts(x.data)] == texts(data)


# ---------------------------------------------------------------- confidential check

def test_check_digits():
    assert taiwan_id("A123456789") and taiwan_id("F131104093") and not taiwan_id("A123456788") and not taiwan_id("A323456789")
    assert taiwan_id("A800000014") and not taiwan_id("a123456789")
    for n in ("4111 1111 1111 1111", "5555555555554444", "3782-822463-10005", "3530111333300000", "6011111111111117", "2223003122003222"):
        assert card_number(n), n
    for n in ("4111 1111 1111 1112", "0000 0000 0000 0000", "9781234567897", "1234567812345670"):
        assert not card_number(n), n


@pytest.mark.parametrize("title,text", [
    ("機密會議紀錄", ""), ("", "本文件為密件"), ("x", "機 密\n會議紀錄"), ("員工薪資表", ""), ("", "限閱 內部資料"), ("護照影本", ""),
    ("", "身分證字號："), ("病歷摘要", ""), ("", "預設密碼 abc"), ("", "ＣＯＮＦＩＤＥＮＴＩＡＬ"), ("Confidential report", ""),
    ("Top Secret", ""), ("", "Your password: x"), ("Salary 2026", ""), ("Passport scan", ""), ("", "medical records of"),
    ("", "申請人 A123456789 王小明"), ("", "card 4111 1111 1111 1111"), ("", "卡號5555555555554444，到期"), ("", "Ａ１２３４５６７８９")])
def test_looks_confidential(title, text):
    assert looks_confidential(title, text)


@pytest.mark.parametrize("text", [
    "", "會議通知 2026/12/16 下午三點", "電話 0912-345-678、02-2345-6789、+886 912 345 678", "訂單編號 A123456788", "統一編號 04595257",
    "發票號碼 AB-12345678 AB12345678 總計 1,234 元", "Order 2026121600012345, tracking 9400 1000 0000 0000 0000 00",
    "ISBN 978-957-13-1234-5 EAN 4710088412345", "The secretary wrote the secret to good soup", "司機密切注意路況，飛機密度", "有機 密度 很高",
    "密件副本：王小明", "請攜帶身分證明文件", "帳號 012-345-678901234", "2026-12-16 14:35:22 4321 1234", "IP 192.168.100.200 MAC 00:1A:2B:3C:4D:5E",
    "\n".join(f"B2000123{i:02d} 已出貨" for i in range(30)),                              # order numbers shaped like an ID
    "\n".join(f"{4000 + 13 * i} {4100 + 7 * i} {4200 + 11 * i} {4300 + i}" for i in range(40))])     # a table of amounts
def test_normal_texts_are_not_confidential(text):
    assert not looks_confidential("季報", text)


# ---------------------------------------------------------------- no automation, ever

def test_package_has_no_network_code():
    """7-ELEVEN's terms rule out automated uploads: nothing in the package may be able to reach the network."""
    banned = {"playwright", "httpx", "requests", "aiohttp", "urllib3", "socket", "ssl", "http", "ftplib", "smtplib", "websockets",
              "websocket", "selenium", "pyppeteer", "subprocess", "asyncio", "webbrowser", "pycurl", "paramiko", "importlib"}
    files = sorted(PKG.rglob("*.py"))
    assert len(files) >= 7
    for f in files:
        src = f.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(src)):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level else [])
            for name in names:
                assert name.split(".")[0] not in banned and name not in ("urllib.request", "urllib"), f"{f.name}: {name}"
        assert not re.search(r"__import__|\burlopen\b|\bos\.(system|popen|exec|spawn)", src), f.name
        assert "ibon.com.tw" not in src, f"{f.name}: addresses belong into ibon.json"


def test_guided_provider_only_says_what_the_user_does():
    p = IbonGuidedProvider()
    f = p.facts()
    assert p.submit({"id": "x"}) == {"uploaded": False, "next": "user_uploads", "code": None, "upload_url": f["upload_url"]}
    assert p.status("1234567890") == {"known": False, "lookup_url": f["lookup_url"]}


def test_facts_are_complete_and_safe_to_change():
    f = IbonGuidedProvider().facts()
    assert f["upload_url"] == "https://print.ibon.com.tw/ibonprinter" and f["lookup_url"] == "https://print.ibon.com.tw/pickupSearch"
    assert f["limits"]["max_files"] == 8 and f["limits"]["max_total_mb"] == 15 and "pdf" in f["limits"]["types"]
    assert f["validity_hours"] == 72 and f["ready_after_minutes"] == 5 and f["code"] == {"min": 6, "max": 10, "usual_digits": 10}
    assert f["prices"] == {"currency": "TWD", "A4": {"bw": 3, "color": 10}, "A3": {"bw": 4, "color": 20}}
    assert f["checked"] == "2026-12-16" and f["sources"]
    for k in ("upload_steps", "machine_steps", "other_ways"):
        assert len(f[k]["zh"]) == len(f[k]["en"]) >= 2 and all(f[k]["zh"] + f[k]["en"])
    f["prices"]["A4"]["bw"] = 99
    assert IbonGuidedProvider().facts()["prices"]["A4"]["bw"] == 3        # callers get a copy
