"""Office <-> documents library (contract C0): DocStore.replace, OfficeLibrary, the HTTP routes and the spoken commands.
Conversions are faked except in the test that says so; the real editor is in test_office_library_e2e.py."""
from __future__ import annotations

import asyncio
import io
import json
import logging
import re
import threading
import time
import zipfile

import pytest
from conftest import login
from fastapi.testclient import TestClient

import docs_samples as samples
import vv.server as server
from vv.docs import DocError, DocStore, convert, extract
from vv.docs import store as store_mod
from vv.docqa.qa import DocQA
from vv.office import library as lib_mod
from vv.office import service as service_mod
from vv.office.blank import blank
from vv.office.intent import parse_library, parse_office, spoken_name
from vv.office.library import LibraryVoice, OfficeLibrary, SavedDoc, save_open_document
from vv.office.storage import FolderStorage
from vv.office_actions import session as sess_mod
from vv.office_actions.session import OfficeVoice

needs_soffice = pytest.mark.skipif(not convert.soffice_bin(), reason="LibreOffice (soffice) not installed")


def pdf(text: str) -> bytes:
    """A one-page PDF with a text layer (ASCII)."""
    body = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("ascii", "replace")
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
            b"<</Length %d>>stream\n%s\nendstream" % (len(body), body), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, at = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (i, o)
    x = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % a for a in at)
    return bytes(out + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % x)


def words(data: bytes) -> str:
    """The text of a sample docx / xlsx / pptx."""
    z = zipfile.ZipFile(io.BytesIO(data))
    return " ".join(re.findall(r"<(?:w:|a:)?t>([^<]*)<", "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xml"))))


@pytest.fixture
def fake(monkeypatch):
    """Fast conversions that keep the text; `fake.fail` = DocError code of the next ones."""
    class Fake:
        fail, ooxml, pdf = None, 0, 0
    f = Fake()

    def to_ooxml(data, ext):
        f.ooxml += 1
        if f.fail:
            raise DocError(f.fail)
        text = "" if data == blank(ext) else data.decode("utf-8", "replace")
        return {"odt": samples.docx, "ods": samples.xlsx, "odp": samples.pptx}[ext](text)

    def to_pdf(data, ext):
        f.pdf += 1
        return pdf(data.decode() if ext == "txt" else words(data))
    monkeypatch.setattr(lib_mod, "to_ooxml", to_ooxml)
    monkeypatch.setattr(convert, "office_to_pdf", to_pdf)
    return f


@pytest.fixture
def lib(tmp_path, fake):
    st, docs = FolderStorage(tmp_path / "office"), DocStore(tmp_path)
    x = OfficeLibrary(lambda: st, lambda: docs)
    x.st, x.ds, x.fake = st, docs, fake
    return x


# ---------------------------------------------------------------- DocStore
def test_replace_keeps_the_document_and_changes_its_content(tmp_path, fake):
    s = DocStore(tmp_path)
    a = s.add("amy", "Report.docx", samples.docx("one"))
    s.rename("amy", a.id, "季報")
    b = s.replace("amy", a.id, "Report.docx", samples.docx("two two"))
    assert (b.id, b.title, b.uploaded) == (a.id, "季報", a.uploaded) and b.sha256 != a.sha256 and b.size != a.size
    assert s.get("amy", a.id) == b and len(s.list("amy")) == 1 and s.text("amy", a.id) == "two two"
    assert b"two two" in s.pdf_path("amy", a.id).read_bytes() and words(s.original_path("amy", a.id).read_bytes()) == "two two"
    for p in (tmp_path / "docs" / "amy").iterdir():
        assert p.stat().st_mode & 0o777 == 0o600 and ".tmp" not in p.name
    with pytest.raises(DocError, match="not found"):
        s.replace("bob", a.id, "x.docx", samples.docx("x"))


def test_old_bytes_again_after_a_replace_are_a_separate_document(tmp_path, fake):
    s, old = DocStore(tmp_path), samples.docx("old")
    a = s.add("amy", "a.docx", old)
    assert s.add("amy", "again.docx", old).id == a.id                        # dedup as before
    s.replace("amy", a.id, "a.docx", samples.docx("new"))
    b = s.add("amy", "b.docx", old)
    assert b.id != a.id and store_mod.valid_id(b.id) and (s.text("amy", a.id), s.text("amy", b.id)) == ("new", "old")
    assert s.add("amy", "c.docx", old).id == b.id and s.add("amy", "d.docx", samples.docx("new")).id == a.id
    assert s.delete("amy", a.id) and s.text("amy", b.id) == "old"
    assert s.add("amy", "e.docx", old, title="Copy", dedup=False).title == "Copy" and len(s.list("amy")) == 2


def test_replace_can_change_type_and_lose_the_text(tmp_path, fake):
    s = DocStore(tmp_path)
    a = s.add("amy", "a.docx", samples.docx("one"))
    b = s.replace("amy", a.id, "a.pdf", pdf(""))
    names = {p.name for p in (tmp_path / "docs" / "amy").iterdir()} - {"index.json", ".lock"}
    assert (b.type, b.has_text, b.name) == ("pdf", False, "a.pdf") and names == {f"{a.id}.pdf"} and s.text("amy", a.id) == ""
    t = s.add("amy", "n.txt", b"   ")             # a text file without words keeps its original
    assert s.original_path("amy", t.id).read_bytes() == b"   "


def test_failed_replace_changes_nothing(tmp_path, fake, monkeypatch):
    s = DocStore(tmp_path)
    a = s.add("amy", "a.docx", samples.docx("one"))
    before = {p.name: p.read_bytes() for p in (tmp_path / "docs" / "amy").iterdir() if p.is_file()}

    def same():
        return {p.name: p.read_bytes() for p in (tmp_path / "docs" / "amy").iterdir() if p.is_file()} == before
    with pytest.raises(DocError):
        s.replace("amy", a.id, "a.docx", b"no zip")
    monkeypatch.setattr(store_mod, "quota_bytes", lambda: 100)
    with pytest.raises(DocError) as e:
        s.replace("amy", a.id, "a.docx", samples.docx("two"))
    assert e.value.code == "quota" and same()
    monkeypatch.undo()
    monkeypatch.setattr(convert, "office_to_pdf", lambda *_: pdf("two"))
    real, n = DocStore._write_atomic, []

    def full(path, data):
        n.append(path)
        if len(n) == 2:
            raise OSError(28, "No space left on device")
        real(path, data)
    monkeypatch.setattr(DocStore, "_write_atomic", staticmethod(full))
    with pytest.raises(OSError):
        s.replace("amy", a.id, "a.docx", samples.docx("two"))
    assert same() and not list((tmp_path / "docs" / "amy").glob(".tmp*"))


def test_replace_counts_only_the_difference(tmp_path, fake, monkeypatch):
    s = DocStore(tmp_path)
    a = s.add("amy", "a.docx", samples.docx("one"))
    used = s.usage("amy")[0]
    monkeypatch.setattr(store_mod, "quota_bytes", lambda: used + 60)       # no room for a second copy
    assert s.replace("amy", a.id, "a.docx", samples.docx("two")).id == a.id


def test_summary_is_not_reused_after_a_replace(tmp_path, fake):
    s, asked = DocStore(tmp_path), []

    async def llm(system, user, n):
        asked.append(user)
        return f"Summary {len(asked)}."
    qa, a = DocQA(s, llm), s.add("amy", "a.docx", samples.docx("one"))
    assert asyncio.run(qa.summarize("amy", a.id, "en")) == asyncio.run(qa.summarize("amy", a.id, "en")) == "Summary 1."
    s.replace("amy", a.id, "a.docx", samples.docx("two"))
    assert asyncio.run(qa.summarize("amy", a.id, "en")) == "Summary 2." and "two" in asked[1]


# ---------------------------------------------------------------- OfficeLibrary
def test_save_then_update_in_place(lib):
    f = lib.st.create("amy", "文件 2026-12-16 0100.odt", b"hello")
    assert lib.linked("amy", f.id) is None and lib.suggest("amy", f.id) == "文件 2026-12-16 0100"
    a = lib.save("amy", f.id, " 季報 ")
    assert (a.title, a.type, a.name) == ("季報", "docx", "季報.docx") and lib.linked("amy", f.id) == a
    assert lib.ds.text("amy", a.id) == "hello"
    n = lib.fake.pdf
    assert lib.save("amy", f.id).id == a.id and lib.fake.pdf == n                    # nothing new: no conversion
    lib.st.write("amy", f.id, b"hello again")
    b = lib.save("amy", f.id)
    assert (b.id, b.title) == (a.id, "季報") and lib.ds.text("amy", a.id) == "hello again" and len(lib.ds.list("amy")) == 1
    links = lib.st.root / "amy" / "library.json"
    assert links.stat().st_mode & 0o777 == 0o600 and lib.st.stat("amy", f.id).size == 11


@pytest.mark.parametrize("ext,typ", [("odt", "docx"), ("ods", "xlsx"), ("odp", "pptx")])
def test_every_app(lib, ext, typ):
    f = lib.st.create("amy", f"x.{ext}", b"hello")
    m = lib.save("amy", f.id)
    assert (m.type, m.title) == (typ, "x") and lib.ds.text("amy", m.id) == "hello"
    assert lib.open_copy("amy", m.id) == f                                           # the linked office file again


def test_another_name_is_a_new_document(lib):
    f = lib.st.create("amy", "x.odt", b"2026")
    a = lib.save("amy", f.id, "Budget 2026")
    assert lib.save("amy", f.id, "budget 2026").id == a.id                           # the same name
    lib.st.write("amy", f.id, b"2027")
    b = lib.save("amy", f.id, "Budget 2027")
    assert b.id != a.id and lib.ds.text("amy", a.id) == "2026" and lib.ds.text("amy", b.id) == "2027"
    assert lib.linked("amy", f.id).id == b.id
    c = lib.save("amy", f.id, "Copy/Kopie")                                          # same bytes, still its own document
    assert c.id not in (a.id, b.id) and c.title == "Copy/Kopie" and c.name == "Copy Kopie.docx"


def test_never_two_documents_with_one_name(lib):
    lib.ds.add("amy", "季報.docx", samples.docx("somebody's"))
    m = lib.save("amy", lib.st.create("amy", "x.odt", b"mine").id, "季報")
    assert m.title == "季報 (2)" and sorted(d.title for d in lib.ds.list("amy")) == ["季報", "季報 (2)"]
    f = lib.st.create("amy", "y.odt", b"mine too")
    n = lib.save("amy", f.id, "季報")
    assert n.title == "季報 (3)"
    lib.st.write("amy", f.id, b"changed")
    assert lib.save("amy", f.id, "季報").id == lib.save("amy", f.id, "季報 (3)").id == n.id       # asked for again: the same document
    lib.ds.rename("amy", n.id, "合約")
    assert lib.save("amy", f.id, "季報").id != n.id                                              # renamed since: 季報 is another one


def test_open_copy_of_an_upload(lib):
    data = samples.docx("uploaded")
    a = lib.ds.add("amy", "Contract.docx", data)
    f = lib.open_copy("amy", a.id)
    assert f.name == "Contract.docx" and lib.st.read("amy", f.id) == data and lib.linked("amy", f.id).id == a.id
    assert lib.open_copy("amy", a.id).id == f.id
    n = lib.fake.ooxml
    lib.st.write("amy", f.id, samples.docx("changed"))
    assert lib.save("amy", f.id).id == a.id and lib.ds.text("amy", a.id) == "changed" and lib.fake.ooxml == n
    p = lib.ds.add("amy", "Scan.pdf", pdf("scan"))
    for user, doc_id, code in (("amy", p.id, "bad_type"), ("amy", "0" * 16, "not_found"), ("bob", a.id, "not_found"), ("amy", "../x", "not_found")):
        with pytest.raises(DocError) as e:
            lib.open_copy(user, doc_id)
        assert e.value.code == code


def test_deleted_meanwhile(lib):
    f = lib.st.create("amy", "x.odt", b"one")
    a = lib.save("amy", f.id, "季報")
    lib.ds.delete("amy", a.id)                                        # the library document is gone
    assert lib.linked("amy", f.id) is None and lib.suggest("amy", f.id) == "季報"
    lib.st.write("amy", f.id, b"two")
    lib.refresh("amy", f.id)
    assert lib.ds.list("amy") == []                                   # an autosave does not bring it back
    b = lib.save("amy", f.id, "季報")
    assert lib.linked("amy", f.id).id == b.id
    next((lib.st.root / "amy").glob(f"{f.id}_*")).unlink()            # the office file is gone
    with pytest.raises(DocError) as e:
        lib.save("amy", f.id)
    assert e.value.code == "not_found" and lib.ds.text("amy", b.id) == "two"
    g = lib.open_copy("amy", b.id)
    assert g.id != f.id and g.name == "季報.docx" and list(lib.st.links("amy")) == [g.id]


def test_deleted_and_uploaded_again_is_not_our_copy(lib):
    """The upload has the same id as before, but the office file has other text."""
    data = samples.docx("v1")
    a = lib.ds.add("amy", "a.docx", data)
    f = lib.open_copy("amy", a.id)
    lib.st.write("amy", f.id, samples.docx("v2"))
    lib.save("amy", f.id)
    lib.ds.delete("amy", a.id)
    again = lib.ds.add("amy", "a.docx", data)
    assert again.id == a.id and lib.linked("amy", f.id) is None
    g = lib.open_copy("amy", again.id)
    assert g.id != f.id and lib.st.read("amy", g.id) == data


@pytest.mark.parametrize("text", ["", "[1]", "{", '{"x": 5}', '{"' + "0" * 16 + '": 7}'])
def test_broken_link_file(lib, text):
    f = lib.st.create("amy", "x.odt", b"one")
    (lib.st.root / "amy" / "library.json").write_text(text)
    assert lib.linked("amy", f.id) is None and lib.save("amy", f.id).id == lib.linked("amy", f.id).id


def test_users_are_separate(lib):
    f = lib.st.create("amy", "x.odt", b"one")
    lib.save("amy", f.id)
    for call in (lib.save, lib.suggest):
        with pytest.raises(DocError) as e:
            call("bob", f.id)
        assert e.value.code == "not_found"
    assert lib.linked("bob", f.id) is None and lib.ds.list("bob") == []


def test_a_slow_old_save_never_wins(lib, monkeypatch):
    f = lib.st.create("amy", "x.odt", b"one")
    a, fast = lib.save("amy", f.id), lib_mod.to_ooxml
    monkeypatch.setattr(lib_mod, "to_ooxml", lambda d, e: (time.sleep(0.2 if d == b"old" else 0), fast(d, e))[1])
    lib.st.write("amy", f.id, b"old")
    t = threading.Thread(target=lib.save, args=("amy", f.id))
    t.start()
    time.sleep(0.05)
    lib.st.write("amy", f.id, b"new")
    lib.save("amy", f.id)
    t.join()
    assert lib.ds.text("amy", a.id) == "new"


@needs_soffice
@pytest.mark.parametrize("ext", ["odt", "ods", "odp"])
def test_real_conversion(tmp_path, ext):
    st, docs = FolderStorage(tmp_path / "office"), DocStore(tmp_path)
    z = zipfile.ZipFile(io.BytesIO(blank(ext)))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for i in z.infolist():
            x = z.read(i)
            if i.filename == "content.xml":
                x = re.sub(rb"<text:p/>|<table:table-cell/>|<draw:text-box/>",
                           {"odt": "<text:p>第三季 report</text:p>", "odp": "<draw:text-box><text:p>第三季 report</text:p></draw:text-box>",
                            "ods": '<table:table-cell office:value-type="string"><text:p>第三季 report</text:p></table:table-cell>'}[ext].encode(), x)
            out.writestr(i, x)
    m = OfficeLibrary(lambda: st, lambda: docs).save("amy", st.create("amy", f"x.{ext}", buf.getvalue()).id, "季報")
    assert "report" in docs.text("amy", m.id) and "第三季" in docs.text("amy", m.id) and m.pages >= 1
    assert extract.detect_type("", docs.original_path("amy", m.id).read_bytes()) == m.type


# ---------------------------------------------------------------- HTTP
@pytest.fixture
def web(app_client, monkeypatch, fake):
    monkeypatch.setattr(server.S.office, "enabled", True)
    monkeypatch.setattr(server.S.office_voice, "enabled", True)
    monkeypatch.setattr(server.S, "docs", None)
    for d in (server.S.office_voice._waiting, server.S.office_voice._used, server.S.office_library._asked):
        d.clear()

    async def path():
        return "/office/browser/abc/cool.html"
    monkeypatch.setattr(server.S.office, "editor_path", path)
    assert login(app_client).status_code == 200
    app_client.st, app_client.ds, app_client.conv = server.S.office.storage(), server._docs_store(), fake
    return app_client


def test_library_route(web):
    f = web.st.create("alice", "Document 1.odt", b"hello")
    url = f"/api/office/{f.id}/library"
    r = web.post(url, json={"title": None})
    assert r.status_code == 409 and r.json()["code"] == "name_needed" and r.json()["suggest"] == "Document 1" and r.json()["blank"] is False
    r = web.post(url, json={"title": "季報"})
    assert r.status_code == 200 and r.json()["doc"]["title"] == "季報"
    web.st.write("alice", f.id, b"hello again")
    again = web.post(url, json={"title": None}).json()["doc"]
    assert again["id"] == r.json()["doc"]["id"] and web.ds.text("alice", again["id"]) == "hello again"
    assert "hello again" in web.get(f"/api/docs/{again['id']}/pdf").content.decode("latin-1")
    b = web.st.create("alice", "x.odt", blank("odt"))
    assert web.post(f"/api/office/{b.id}/library", json={}).json()["blank"] is True
    assert web.get("/api/health").json()["office"] is True


def test_library_route_errors(web, monkeypatch):
    other = web.st.create("bob", "secret.odt", b"x")
    f = web.st.create("alice", "a.odt", b"x")
    for title in (None, "mine"):
        r = web.post(f"/api/office/{other.id}/library", json={"title": title})
        assert r.status_code == 404 and r.json()["code"] == "not_found" and "secret" not in r.text
    url = f"/api/office/{f.id}/library"
    assert web.post(url, json={"title": 5}).status_code == web.post(url, json=[1]).status_code == web.post(url, content=b"{").status_code == 400
    web.conv.fail = "convert_failed"
    r = web.post(url, json={"title": "A"})
    assert r.status_code == 422 and r.json()["code"] == "convert_failed" and r.json()["error"] and web.ds.list("alice") == []
    web.conv.fail = None
    monkeypatch.setattr(store_mod, "quota_bytes", lambda: 10)
    r = web.post(url, json={"title": "A"})
    assert r.status_code == 507 and r.json()["code"] == "quota"
    assert web.post(url, json={"title": "A"}, headers={"origin": "https://evil.test"}).status_code == 403
    monkeypatch.setattr(server.S.office, "enabled", False)
    assert web.post(url, json={"title": "A"}).status_code == 404 and web.get("/api/health").json()["office"] is False
    web.cookies.clear()
    assert web.post(url, json={"title": "A"}).status_code == 401 == web.post("/api/office/open", json={"doc_id": f.id}).status_code


def test_open_route(web, monkeypatch):
    a = web.ds.add("alice", "Budget.xlsx", samples.xlsx("42"))
    ev = web.post("/api/office/open", json={"doc_id": a.id, "lang": "zh"}).json()
    g = server.S.office.tokens.check(ev["access_token"], ev["file_id"])
    assert (ev["type"], ev["app"], ev["title"], g.user) == ("office", "calc", "Budget", "alice") and "Budget" in ev["say"]
    assert web.st.read("alice", ev["file_id"]) == samples.xlsx("42") and "voice" not in ev
    assert ev["file_id"] in server.S.office_voice._opened
    assert web.post("/api/office/open", json={"doc_id": a.id}).json()["file_id"] == ev["file_id"]
    p, other = web.ds.add("alice", "Scan.pdf", pdf("x")), web.ds.add("bob", "His.docx", samples.docx("x"))
    for doc_id, status, code in ((p.id, 415, "bad_type"), (other.id, 404, "not_found"), ("", 404, "not_found"), ("../..", 404, "not_found")):
        r = web.post("/api/office/open", json={"doc_id": doc_id})
        assert (r.status_code, r.json()["code"]) == (status, code)

    async def none():
        return None
    monkeypatch.setattr(server.S.office, "editor_path", none)
    assert web.post("/api/office/open", json={"doc_id": a.id}).json()["error"] == "unavailable"


def test_every_stored_change_reaches_the_library(web, monkeypatch):
    """Also an autosave, and the save of a closed browser tab: nobody asks for a library copy then."""
    monkeypatch.setattr(service_mod, "_SYNC_S", 0.05)
    f, new = web.st.create("alice", "a.odt", b"one"), web.st.create("alice", "b.odt", b"one")
    m = server.S.office.library.save("alice", f.id, "季報")
    with TestClient(server.app, client=("127.0.0.1", 5)) as host:
        for x in (f, new):
            for text in (b"two", b"three"):
                tok = server.S.office.tokens.issue("alice", x.id)[0]
                r = host.post(f"/wopi/files/{x.id}/contents", params={"access_token": tok}, content=text, headers={"x-cool-wopi-isautosave": "true"})
                assert r.status_code == 200
        for _ in range(100):
            if web.ds.text("alice", m.id) == "three":
                break
            time.sleep(0.02)
    assert web.ds.text("alice", m.id) == "three" and len(web.ds.list("alice")) == 1


def test_stopping_the_app_still_updates_the_library(lib):
    """Collabora stores the open documents when it stops, seconds before the app ends."""
    f = lib.st.create("amy", "a.odt", b"one")
    m = lib.save("amy", f.id, "季報")

    async def go():
        svc = service_mod.OfficeService(lambda: lib.st, 7881, 1, enabled=True, library=lib)
        lib.st.write("amy", f.id, b"last words")
        svc._follow("amy", f.id)
        await svc.close()
        assert not svc._sync and not svc._tasks
    asyncio.run(go())
    assert lib.ds.text("amy", m.id) == "last words"


def test_open_copy_with_an_odd_title(lib):
    a = lib.ds.add("amy", "x.docx", samples.docx("x"), title='???/..')
    assert lib.open_copy("amy", a.id).name == "document.docx"


# ---------------------------------------------------------------- voice
WRITER_EXTRA = {"results": [{"op": "save", "ok": True}]}


class Talk:
    """Plays the page: posts a sentence and answers every office_actions event from another thread."""

    def __init__(self, c):
        self.c, self.answer, self.before = c, {"ok": True, "error": None, **WRITER_EXTRA}, None

    def __call__(self, text, doc=None):
        data, out = {"text": text, "speak": "0", **({"office": json.dumps(doc)} if doc else {})}, {}
        t = threading.Thread(target=lambda: out.update(r=self.c.post("/api/turn", data=data)))
        t.start()
        done = set()
        while t.is_alive():
            for cid in set(server.S.office_voice._waiting) - done:
                done.add(cid)
                if self.before:
                    self.before()        # what the editor stores for this save
                if self.answer is not None:
                    self.c.post("/api/office/result", json={"id": cid, **self.answer})
            time.sleep(0.005)
        ev = [json.loads(x) for x in out["r"].text.splitlines() if x.strip()]
        assert ev[-1]["type"] == "done", ev
        return [e for e in ev if e["type"] not in ("delta", "done")], ev[-1]["text"]


@pytest.fixture
def talk(web):
    return Talk(web)


@pytest.fixture
def card(web):
    f = web.st.create("alice", "Document 1.odt", b"hello")
    return {"app": "writer", "file_id": f.id}


def kinds(ev):
    return [e["type"] for e in ev]


def test_say_the_name_at_once(talk, card, web):
    talk.before = lambda: web.st.write("alice", card["file_id"], b"just typed")
    ev, said = talk("save it as quarterly report", card)
    assert kinds(ev) == ["office_actions", "office_saved"] and ev[0]["actions"] == [{"op": "save"}]
    m = web.ds.list("alice")[0]
    assert (m.title, ev[1]["doc"]["id"], ev[1]["file_id"]) == ("quarterly report", m.id, card["file_id"])
    assert web.ds.text("alice", m.id) == "just typed"                     # the editor's save came first
    assert said == "Saved to your documents as “quarterly report”."
    talk.before = lambda: web.st.write("alice", card["file_id"], b"more")
    ev, said = talk("儲存到檔案庫。", card)
    assert said == "已存到文件庫，名稱是『quarterly report』。" and web.ds.text("alice", m.id) == "more" and len(web.ds.list("alice")) == 1


@pytest.mark.parametrize("ask,answer,title", [
    ("儲存到文件庫", "季報。", "季報"), ("儲存到文件庫", "就叫季報吧", "季報"), ("save to my documents", "Quarterly report?", "Quarterly report"),
    ("save to my documents", "call it summer plan", "summer plan"), ("save to my documents", "yes", "Document 1"),
    ("save to my documents", "save it as plan B", "plan B"), ("儲存到文件庫", "列印清單", "列印清單"), ("儲存到文件庫", "存成季報，", "季報"),
])
def test_asks_for_a_name(talk, card, web, ask, answer, title):
    ev, said = talk(ask, card)
    assert ev == [] and said in ("這份文件要叫什麼名字？", "What should I call this document?") and web.ds.list("alice") == []
    ev, said = talk(answer, card)
    assert kinds(ev) == ["office_actions", "office_saved"] and [m.title for m in web.ds.list("alice")] == [title] and title in said
    assert kinds(talk("季報", card)[0]) != ["office_actions", "office_saved"]            # the question is over


def test_asked_twice_asks_again(talk, card, web):
    for _ in range(2):
        ev, said = talk("儲存到文件庫", card)
        assert ev == [] and said == "這份文件要叫什麼名字？"
    talk("季報", card)
    assert [m.title for m in web.ds.list("alice")] == ["季報"]


@pytest.mark.parametrize("answer", ["取消", "不用了", "cancel", "Never mind.", "現在幾點？", "open Writer"])
def test_name_question_can_be_left(talk, card, web, answer):
    talk("儲存到文件庫", card)
    ev, said = talk(answer, card)
    assert web.ds.list("alice") == [] and "office_saved" not in kinds(ev)
    assert (kinds(ev)[:1] == ["office"]) == (answer == "open Writer")
    talk("季報", card)
    assert web.ds.list("alice") == []


def test_name_question_ends_after_90_seconds(talk, card, web, monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(server.S.office_library, "clock", lambda: t[0])
    talk("儲存到文件庫", card)
    t[0] += 89
    talk("季報", card)
    assert len(web.ds.list("alice")) == 1
    other = {"app": "writer", "file_id": web.st.create("alice", "b.odt", b"x").id}
    talk("儲存到文件庫", other)
    t[0] += 91
    talk("合約", other)
    assert len(web.ds.list("alice")) == 1


@pytest.mark.parametrize("answer,words_", [
    ({"ok": False, "error": "failed"}, ["沒有存到文件庫"]), ({"ok": False, "error": "no_document"}, ["沒有存到文件庫", "沒有打開的文件"]),
    (None, ["沒有存到文件庫", "沒有回應"])])
def test_never_saved_when_the_editor_did_not_save(talk, card, web, monkeypatch, answer, words_):
    monkeypatch.setattr(sess_mod, "TIMEOUT_MS", 50)
    monkeypatch.setattr(lib_mod, "GRACE_S", 0.05)
    talk.answer = answer
    ev, said = talk("存成季報", card)
    assert kinds(ev) == ["office_actions"] and web.ds.list("alice") == [] and all(w in said for w in words_) and "已存" not in said


def test_library_copy_failed(talk, card, web):
    web.conv.fail = "quota"
    ev, said = talk("save it as plan", card)
    assert ev[-1] == {"type": "office_saved", "file_id": card["file_id"], "doc": None, "code": "quota"}
    assert said == "It's saved in the editor, but not in your documents. Your document library is full. Please delete some documents first."


def test_name_is_taken(talk, card, web):
    web.ds.add("alice", "季報.docx", samples.docx("other"))
    ev, said = talk("存成季報", card)
    assert "已經有一份『季報』" in said and "季報 (2)" in said and ev[-1]["doc"]["title"] == "季報 (2)"


def test_no_open_document(talk, web):
    for text, words_ in (("儲存到文件庫", "沒有打開"), ("save it as plan", "no open document")):
        ev, said = talk(text)
        assert ev == [] and words_ in said


def test_plain_save_updates_a_linked_document_only(talk, card, web):
    ev, said = talk("存檔", card)
    assert kinds(ev) == ["office_actions"] and said == "好了。" and web.ds.list("alice") == []
    m = server.S.office.library.save("alice", card["file_id"], "季報")
    talk.before = lambda: web.st.write("alice", card["file_id"], b"new text")
    ev, said = talk("save", card)
    assert kinds(ev) == ["office_actions", "office_saved"] and said == "Done." and web.ds.text("alice", m.id) == "new text"
    talk.before = lambda: web.st.write("alice", card["file_id"], b"newer")
    web.conv.fail = "convert_failed"
    ev, said = talk("存檔", card)
    assert ev[-1]["code"] == "convert_failed" and "沒有存到文件庫" in said


def test_spoken_close_does_not_lose_the_text(talk, card, web):
    ev, said = talk("close the document", card)
    assert ev[0]["actions"] == [{"op": "close"}] and ev[1]["type"] == "office_saved"
    assert said == "Closed. It's in your documents as “Document 1”." and web.ds.list("alice")[0].title == "Document 1"
    empty = {"app": "calc", "file_id": web.st.create("alice", "x.ods", blank("ods")).id}
    ev, said = talk("close the document", empty)
    assert kinds(ev) == ["office_actions"] and said == "Done." and len(web.ds.list("alice")) == 1
    talk.answer = {"ok": False, "error": "failed"}
    other = {"app": "writer", "file_id": web.st.create("alice", "y.odt", b"text").id}
    ev, said = talk("close the document", other)
    assert kinds(ev) == ["office_actions"] and "didn't work" in said and len(web.ds.list("alice")) == 1


def test_open_by_name(talk, web):
    a = web.ds.add("alice", "2026 Q3 季報.docx", samples.docx("x"))
    for text in ("用 Writer 打開季報", "用Rider開啟季報。", "編輯季報", "open the quarterly report in Writer", "Open the quarterly report in Rider.",
                 "edit the quarterly report"):
        ev, said = talk(text)
        assert kinds(ev) == ["office"] and ev[0]["title"] == "2026 Q3 季報" and "2026 Q3 季報" in said, text
        assert server.S.office.library.linked("alice", ev[0]["file_id"]).id == a.id
    b = web.ds.add("alice", "Budget.xlsx", samples.xlsx("42"))
    assert talk("open the budget in Writer")[0][0]["app"] == "calc"                    # its own app
    assert talk("edit the budget")[0][0]["title"] == b.title


def test_open_unknown_or_not_editable(talk, web):
    web.ds.add("alice", "Contract.pdf", pdf("x"))
    ev, said = talk("edit the contract")
    assert ev == [] and said == "“Contract” is a PDF file. It can't be edited here."
    ev, said = talk("用 Writer 打開履歷")
    assert ev == [] and said == "在文件庫裡找不到叫『履歷』的文件。"
    web.ds.add("bob", "履歷.docx", samples.docx("x"))
    assert "找不到" in talk("編輯履歷")[1]


def test_several_documents_numbered(talk, web):
    ids = {web.ds.add("alice", f"合約 {n}.docx", samples.docx(n)).title: n for n in ("ACME", "Beta")}
    ev, said = talk("編輯合約")
    assert ev == [] and "1." in said and "2." in said and said.endswith("第幾個？")
    second = re.search(r"2\. (.+?)。", said).group(1)
    ev, said = talk("第五個")
    assert ev == [] and "1 到 2" in said
    ev, said = talk("第二個")
    assert ev[0]["title"] == second and words(web.st.read("alice", ev[0]["file_id"])) == ids[second]
    talk("編輯合約")
    assert "取消" in talk("取消")[1] and talk("第二個")[0] == []


def test_other_commands_keep_their_meaning(talk, web):
    web.ds.add("alice", "季報.docx", samples.docx("x"))
    for text in ("打開 Writer", "open Writer", "open Rider"):
        ev, _ = talk(text)
        assert ev[0]["type"] == "office" and web.st.read("alice", ev[0]["file_id"]) == blank("odt")
    ev, _ = talk("打開季報")
    assert ev[0]["type"] == "command" and ev[0]["action"]["op"] == "open"
    assert talk("列印季報")[0][0]["action"]["op"] == "print_confirm" and talk("好")[0][0]["action"]["op"] == "print_go"
    ev, said = talk("edit the title")
    assert "library" not in said and said == "好的。"                                  # an ordinary chat turn


def test_nothing_of_it_is_remembered_or_logged(talk, card, web, caplog):
    caplog.set_level(logging.INFO)
    talk("存成機密季報", card)
    talk("編輯機密季報")
    assert "機密季報" not in caplog.text and "hello" not in caplog.text and "command=office_save" in caplog.text
    assert server.S.sessions.get(web.cookies.get(server.COOKIE)).history == []


def test_save_open_document_contract(web, card):
    """The interface other features use: events, then one SavedDoc."""
    async def go(answer):
        out, voice = [], OfficeVoice(enabled=True)
        async for x in save_open_document(voice, server.S.office.library, token="t", user="alice", doc=card, lang="en"):
            out.append(x)
            if isinstance(x, dict) and x["type"] == "office_actions":
                assert voice.resolve("t", {"id": x["id"], **answer}) and web.ds.list("alice") == []
        return out
    out = asyncio.run(go({"ok": False, "error": "failed"}))
    assert isinstance(out[-1], SavedDoc) and out[-1].doc is None and out[-1].error.startswith("Not saved")
    out = asyncio.run(go({"ok": True}))
    assert out[-1].error is None and out[-1].doc.title == "Document 1" and all(isinstance(x, dict) for x in out[:-1])


# ---------------------------------------------------------------- rules
SAVES = """儲存到文件庫|儲存到檔案庫。|存到我的文件|幫我存到文件庫|把這份文件存到文件庫|保存到文件库|放到我的檔案庫|save to my documents|Save it to My Documents.|
save this to my library|put it in my documents|please save the document to my files|存成PDF|save it as a PDF"""
NAMED = """存成季報=季報|存成季報，=季報|把它存成季報。=季報|另存新檔叫季報=季報|儲存為第三季報告=第三季報告|把它存到文件庫，名字叫季報=季報|存為季報=季報|存成「季報」=季報|
用季報的名字存到文件庫=季報|存成季報到文件庫=季報|save it as quarterly report=quarterly report|Save it as "Plan B".=Plan B|save as summer letter?=summer letter|
save this document as the budget 2027, please=budget 2027|save it to my documents as plan=plan|save this to my documents called plan=plan"""
OPENS = """用 Writer 打開季報=季報/writer|用Rider開啟季報。=季報/writer|用Riter開啟季報。=季報/writer|用 RIDERY 開啟季報=季報/writer|在 Writer 裡打開季報=季報/writer|把季報用 Writer 打開=季報/writer|打開季報，用 Writer=季報/writer|
用 Excel 打開預算=預算/calc|編輯合約=合約/|請幫我編輯合約=合約/|打開合約來編輯=合約/|open the contract in Writer=contract/writer|Open the quarterly report in Rider.=quarterly report/writer|
use Writer to open the contract=contract/writer|open Writer with the contract=contract/writer|edit the budget=budget/|can you edit the budget for me?=budget/|
continue editing the proposal=proposal/|open the document called summer in Writer=summer/writer"""
NOT_OURS = """|存檔|儲存|save|save it|save the document|打開 Writer|用 Writer 打開|打開季報|open Writer|open the contract|open a new document in Writer|用 Writer 開一個新的文件|
編輯標題|編輯這份文件|edit the title|edit this document|write hello in Writer|save the date as next friday|add milk to my shopping list|add a slide to my presentation|
open the door in summer|move the text to the right|make it bold|把標題改成紅色|列印合約|save me a seat|存錢|我想存錢買房子"""


def split(s):
    return s.replace("\n", "").split("|")


@pytest.mark.parametrize("text", split(SAVES))
def test_rules_save(text):
    c = parse_library(text)
    assert (c.op, c.title) == ("save", "") and parse_office(text) is None


@pytest.mark.parametrize("text", split(NAMED))
def test_rules_save_as(text):
    said, name = text.split("=")
    assert (parse_library(said).op, parse_library(said).title) == ("save", name)


@pytest.mark.parametrize("text", split(OPENS))
def test_rules_open(text):
    said, want = text.split("=")
    c = parse_library(said)
    assert c.op == "open" and f"{c.query}/{c.app or ''}" == want and parse_office(said) is None


@pytest.mark.parametrize("text", ["開啟Ridery。", "開啟 Riter", "open Rider", "Open Ryder.", "打開 RIDER"])
def test_writer_as_it_is_heard(text):
    assert parse_office(text) == "writer"


@pytest.mark.parametrize("text", split(NOT_OURS))
def test_rules_leave_the_rest_alone(text):
    assert parse_library(text) is None


def test_spoken_names():
    for text, name in (("季報，", "季報"), ("叫季報", "季報"), ("名字是季報", "季報"), ("the name is plan B.", "plan B"), ("How to cook", "How to cook"),
                       ("what time is it?", None), ("現在幾點？", None), ("", None), ("x" * 200, None)):
        assert spoken_name(text) == name


def test_question_belongs_to_one_session(lib):
    v = LibraryVoice(lib, OfficeVoice(enabled=True))
    v._asked["a"] = lib_mod._Question("name", v.clock() + 90, doc={"app": "writer", "file_id": "0" * 16})
    assert v.match("b", "amy", "季報") is None and v.match("a", "amy", "季報").title == "季報" and v.match("a", "amy", "季報") is None
