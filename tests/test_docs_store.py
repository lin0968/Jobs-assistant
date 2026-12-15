"""vv/docs: storage, dedup, quota, isolation, content checks, conversion, text layer, print links."""
from __future__ import annotations

import io
import os
import time
import zipfile

import pytest
from PIL import Image

import docs_samples as samples
from vv.docs import DocError, DocMeta, DocStore, convert, extract, printjobs

needs_soffice = pytest.mark.skipif(not convert.soffice_bin(), reason="LibreOffice (soffice) not installed")


def tiny_pdf(text: str = "Hello PDF") -> bytes:
    """A one-page PDF with a text layer, made with LibreOffice when present, else an image PDF."""
    if convert.soffice_bin():
        return convert.office_to_pdf(text.encode(), "txt")
    return convert.image_to_pdf(png())


def png() -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(b, "PNG")
    return b.getvalue()


def jpg() -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (40, 30), "blue").save(b, "JPEG")
    return b.getvalue()


@pytest.fixture
def store(tmp_path):
    return DocStore(tmp_path)


def test_add_png_dedup_list_rename_delete(store, tmp_path):
    m = store.add("alice", "Photo.PNG", png())
    assert isinstance(m, DocMeta) and len(m.id) == 16 and m.type == "png" and m.title == "Photo"
    assert m.name == "Photo.PNG" and m.pages == 1 and m.has_text is False and m.scope == "user"
    assert set(m.to_dict()) >= {"id", "title", "name", "type", "pages", "size", "uploaded", "last_used", "tags",
                                "has_text", "scope"}
    assert store.pdf_path("alice", m.id).read_bytes().startswith(b"%PDF-")
    time.sleep(0.01)
    again = store.add("alice", "other name.png", png())                 # same bytes -> same document
    assert again.id == m.id and again.last_used > m.last_used and len(store.list("alice")) == 1
    j = store.add("alice", "b.jpg", jpg())
    assert [d.id for d in store.list("alice")] == [j.id, m.id]          # newest first
    assert store.last_upload("alice").id == j.id
    store.touch("alice", m.id)
    assert store.focus("alice").id == m.id
    assert store.rename("alice", m.id, "  Holiday\x00 photo ").title == "Holiday photo"
    with pytest.raises(DocError) as e:
        store.rename("alice", "0" * 16, "x")
    assert e.value.code == "not_found"
    used, limit = store.usage("alice")
    assert used > 0 and limit == 1024 * 1024 * 1024
    assert store.delete("alice", m.id) and not store.delete("alice", m.id)
    assert store.get("alice", m.id) is None
    assert not any(p.name.startswith(m.id) for p in (tmp_path / "docs" / "alice").iterdir())
    assert store.delete_all("alice") == 1 and store.list("alice") == [] and store.usage("alice")[0] == 0


def test_isolation_between_users(store):
    m = store.add("alice", "a.png", png())
    assert store.get("bob", m.id) is None and store.list("bob") == []
    assert store.pdf_path("bob", m.id) is None and store.text("bob", m.id) == ""
    assert not store.delete("bob", m.id) and store.get("alice", m.id)
    assert store.delete_all("bob") == 0 and store.get("alice", m.id)


@pytest.mark.parametrize("user", ["../bob", "a/b", "..", "", ".hidden", "x" * 80])
def test_bad_user_names(store, user):
    with pytest.raises(ValueError):
        store.add(user, "a.png", png())


@pytest.mark.parametrize("doc_id", ["../index", "..", "0" * 15, "/etc/passwd", "ABCDEFABCDEFABCD"])
def test_bad_ids_and_traversal_names(store, doc_id):
    store.add("alice", "a.png", png())
    assert store.get("alice", doc_id) is None and store.pdf_path("alice", doc_id) is None
    assert not store.delete("alice", doc_id)
    m = store.add("alice", "../../etc/passwd.png", jpg())
    assert m.name == "passwd.png" and store.pdf_path("alice", m.id).parent.name == "alice"


def test_magic_byte_rejects(store):
    exe = b"MZ\x90\x00" + b"\x00" * 200
    plain_zip = io.BytesIO()
    with zipfile.ZipFile(plain_zip, "w") as z:
        z.writestr("readme.txt", "hi")
    for name, data in [("x.pdf", exe), ("x.docx", plain_zip.getvalue()), ("x.docm", samples.docm()),
                       ("x.txt", b"abc\x00def"), ("x.txt", b"\xff\xfe\xfd broken utf8 \xc3"),
                       ("x.bin", b"plain text but not .txt"), ("x.png", b"\x89PNG broken")]:
        with pytest.raises(DocError) as e:
            store.add("alice", name, data)
        assert e.value.code in ("bad_type", "convert_failed"), name
    assert store.list("alice") == []


def test_zip_bomb_refused():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "x")
        z.writestr("word/document.xml", b"\0" * (20 * 1024 * 1024))
    with pytest.raises(DocError):
        extract.detect_type("a.docx", buf.getvalue())


def test_size_and_quota(store, monkeypatch):
    monkeypatch.setenv("VV_DOCS_MAX_MB", "1")
    with pytest.raises(DocError) as e:
        store.add("alice", "big.txt", b"a" * (1024 * 1024 + 1))
    assert e.value.code == "too_large" and e.value.status == 413
    monkeypatch.setenv("VV_DOCS_QUOTA_MB", "1")
    with pytest.raises(DocError) as e:
        for i in range(10):
            b = io.BytesIO()
            Image.frombytes("RGB", (300, 300), os.urandom(270000)).save(b, "PNG")   # incompressible
            store.add("alice", f"{i}.png", b.getvalue())
    assert 1 <= len(store.list("alice")) < 10
    assert e.value.code == "quota" and e.value.status == 507


def test_text_detection_utf16_and_bom():
    assert extract.detect_type("a.txt", "héllo 你好".encode("utf-16")) == "txt"
    assert extract.decode_text("﻿abc".encode("utf-8")) == "abc"
    assert extract.detect_type("a.TXT", "季報".encode()) == "txt"


def test_txt_upload_has_text_layer(store):
    m = store.add("alice", "notes.txt", "第一行 季報\nsecond line".encode())
    assert m.type == "txt" and m.has_text and m.pages >= 1
    assert "季報" in store.text("alice", m.id)
    assert store.pdf_path("alice", m.id).read_bytes().startswith(b"%PDF-")


def test_pillow_text_fallback():
    pdf = convert._text_to_pdf_pillow("a\n" * 200 + "中文")
    assert pdf.startswith(b"%PDF-")


@needs_soffice
@pytest.mark.parametrize("kind,needle", [("docx", "季報"), ("xlsx", "Quarterly 42"), ("pptx", "Slide hello")])
def test_office_conversion_real_libreoffice(store, kind, needle):
    data = getattr(samples, kind)()
    m = store.add("alice", f"report.{kind}", data)
    assert m.type == kind and m.pages == 1 and m.has_text
    assert needle in store.text("alice", m.id)
    assert store.pdf_path("alice", m.id).read_bytes().startswith(b"%PDF-")
    assert store.original_path("alice", m.id).read_bytes() == data


@needs_soffice
def test_pdf_upload_and_pages(store):
    pdf = tiny_pdf("Page one text")
    m = store.add("alice", "scan.pdf", pdf)
    assert m.type == "pdf" and m.pages == 1 and "Page one" in store.text("alice", m.id)
    assert store.pdf_path("alice", m.id).read_bytes() == pdf


def test_conversion_timeout(monkeypatch, tmp_path):
    fake = tmp_path / "soffice"
    fake.write_text("#!/bin/sh\nsleep 30\n")
    fake.chmod(0o755)
    monkeypatch.setattr(convert, "soffice_bin", lambda: str(fake))
    monkeypatch.setattr(convert, "timeout_s", lambda: 0.5)
    t = time.time()
    with pytest.raises(DocError) as e:
        convert.office_to_pdf(samples.docx(), "docx")
    assert e.value.code == "convert_failed" and time.time() - t < 10


def test_print_job_one_time_and_expiry(store, monkeypatch):
    m = store.add("alice", "a.png", png())
    job = printjobs.make_job(store, "alice", m.id, {"copies": 2, "pages": "1", "duplex": "long", "color": False})
    assert job["doc_id"] == m.id and job["pages_total"] == 1 and job["copies"] == 2 and job["duplex"] == "long"
    assert job["url"].startswith("/api/docs/print/") and job["expires"] > time.time()
    token = job["url"].rsplit("/", 1)[1]
    assert printjobs.redeem(token) == ("alice", m.id)
    assert printjobs.redeem(token) is None                               # one-time
    job2 = printjobs.make_job(store, "alice", m.id, {})
    t2 = job2["url"].rsplit("/", 1)[1]
    p64, sig = t2.split(".")
    assert printjobs.redeem(p64 + "." + sig[:-2] + ("AA" if sig[-2:] != "AA" else "BB")) is None   # forged
    real = time.time
    monkeypatch.setattr(printjobs.time, "time", lambda: real() + printjobs.JOB_TTL + 1)
    assert printjobs.redeem(t2) is None                                  # expired


@pytest.mark.parametrize("opts", [{"copies": 0}, {"copies": 21}, {"copies": "2"}, {"copies": True},
                                  {"duplex": "both"}, {"pages": "2"}, {"pages": "a-b"}, {"pages": "3-1"},
                                  {"color": "yes"}])
def test_print_job_bad_options(store, opts):
    m = store.add("alice", "a.png", png())
    with pytest.raises(ValueError):
        printjobs.make_job(store, "alice", m.id, opts)


def test_print_job_pages_and_unknown_doc(store):
    assert printjobs.normalize_pages(" 1-3, 5 ", 9) == "1-3,5"
    assert printjobs.normalize_pages("", 9) == ""
    with pytest.raises(DocError):
        printjobs.make_job(store, "alice", "0" * 16, {})
