"""vv/cloudprint: jobs, pickup codes, expiry (fake clock), QR images, isolation, locking, cleaning. No 7-ELEVEN contact."""
from __future__ import annotations

import io
import json
import os
import random
import re
import socket
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from test_cloudprint_prepare import cmyk_pdf, dump, text_pdf
from vv.cloudprint import CloudPrint, CloudPrintError, service
from vv.docs import DocStore

H = 3600.0
T0 = 1_797_000_000.0


class Clock:
    now = T0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def cp(tmp_path, clock):
    docs = DocStore(tmp_path)
    c = CloudPrint(lambda: tmp_path, lambda: docs, clock=clock)
    c.docs, c.root = docs, tmp_path / "cloudprint"
    return c


def add_doc(cp, user="alice", name="季報.pdf", pages=3):
    w = text_pdf(pages)
    w.add_metadata({"/Title": name + user})
    return cp.docs.add(user, name, dump(w))


def code_of(e) -> str:
    return e.value.code


def png(color="black", size=(120, 120), **k) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "PNG", **k)
    return b.getvalue()


# ---------------------------------------------------------------- jobs

def test_job_has_the_contract_shape(cp):
    m = add_doc(cp)
    j = cp.prepare("alice", m.id, color=True, copies=2)
    assert set(j) == {"id", "doc_id", "title", "provider", "files", "pages", "cost", "color", "copies", "notes", "warnings",
                      "created", "upload_url", "lookup_url"}
    assert j["title"] == "季報" and j["provider"] == "ibon-guided" and j["doc_id"] == m.id and j["created"] == T0
    assert j["pages"] == 3 and j["cost"] == {"bw": 18, "color": 60, "currency": "TWD"} and j["color"] is True and j["copies"] == 2
    f, = j["files"]
    assert f == {"n": 1, "name": "季報.pdf", "pages": 3, "size": m.size, "url": f"/api/cloudprint/jobs/{j['id']}/files/1"}
    path, name = cp.file("alice", j["id"], 1)
    assert name == "季報.pdf" and path.read_bytes() == cp.docs.pdf_path("alice", m.id).read_bytes()
    assert cp.file("alice", j["id"], 2) is None and cp.file("alice", "0" * 16, 1) is None
    assert cp.job("alice", j["id"]) == j == cp.waiting_job("alice") and cp.job("alice", "../x") is None
    assert cp.prepare("alice", m.id, pages="2-3")["cost"] == {"bw": 6, "color": 20, "currency": "TWD"}


@pytest.mark.parametrize("opts", [{"copies": 0}, {"copies": 100}, {"copies": True}, {"copies": "2"}, {"color": "yes"}, {"pages": "9"},
                                  {"pages": 3}, {"pages": "x"}])
def test_bad_options(cp, opts):
    m = add_doc(cp)
    with pytest.raises(CloudPrintError) as e:
        cp.prepare("alice", m.id, **opts)
    assert code_of(e) == "bad_request"


def test_unknown_and_unprintable_documents(cp):
    for doc_id in ("0" * 16, "", "../../users", "x"):
        with pytest.raises(CloudPrintError) as e:
            cp.prepare("alice", doc_id)
        assert code_of(e) == "not_found"
    locked = text_pdf(1)
    locked.encrypt("user-password")
    m = cp.docs.add("alice", "locked.pdf", dump(locked))
    with pytest.raises(CloudPrintError) as e:
        cp.prepare("alice", m.id)
    assert code_of(e) == "not_printable" and cp.waiting_job("alice") is None


def test_confidential_warning_looks_at_title_and_selected_pages(cp, monkeypatch):
    m = add_doc(cp)
    assert cp.prepare("alice", m.id)["warnings"] == []
    cp.docs.rename("alice", m.id, "員工薪資 2026")
    assert cp.prepare("alice", m.id)["warnings"] == ["confidential"]
    cp.docs.rename("alice", m.id, "季報")
    monkeypatch.setattr(cp.docs, "text", lambda u, d: "a\fA123456789\fb")
    assert cp.prepare("alice", m.id)["warnings"] == ["confidential"] == cp.prepare("alice", m.id, pages="2")["warnings"]
    assert cp.prepare("alice", m.id, pages="1,3")["warnings"] == []        # that page stays here


def test_waiting_job_is_the_newest_without_a_code(cp, clock):
    a, b = add_doc(cp, name="a.pdf"), add_doc(cp, name="b.pdf")
    ja = cp.prepare("alice", a.id)
    clock.now += 60
    jb = cp.prepare("alice", b.id)
    assert cp.waiting_job("alice")["id"] == jb["id"]
    assert cp.add_code("alice", "1111111111")["title"] == "b"
    assert cp.waiting_job("alice")["id"] == ja["id"]
    c = cp.add_code("alice", "2222222222", job_id=ja["id"], source="spoken")
    assert c["title"] == "a" and c["source"] == "spoken" and cp.waiting_job("alice") is None
    assert cp.delete_code("alice", c["id"]) and cp.waiting_job("alice")["id"] == ja["id"]
    clock.now = T0 + 72 * H - 1
    assert cp.waiting_job("alice")["id"] == ja["id"]
    clock.now = T0 + 72 * H
    assert cp.waiting_job("alice") is None


def test_split_job_waits_for_a_code_per_part(cp, monkeypatch):
    data = cmyk_pdf(6, 300, 420)
    monkeypatch.setattr(service.IbonGuidedProvider, "prepare",
                        lambda self, pdf, title, pages="": service_prepare(pdf, title, pages, len(data) * 2 // 3))
    from vv.cloudprint.prepare import prepare_pdf as service_prepare
    m = cp.docs.add("alice", "掃描.pdf", data)
    j = cp.prepare("alice", m.id)
    assert j["notes"] == ["split"] and [f["name"] for f in j["files"]] == ["掃描 (1-2).pdf", "掃描 (2-2).pdf"]
    first, second = (f["pages"] for f in j["files"])
    a = cp.add_code("alice", "1111111111")
    assert (a["part"], a["parts"], a["pages"], a["cost"]["bw"]) == (1, 2, first, 3 * first)
    assert cp.waiting_job("alice")["id"] == j["id"]
    b = cp.add_code("alice", "2222222222")
    assert (b["part"], b["pages"]) == (2, second) and first + second == 6 and cp.waiting_job("alice") is None
    cp.delete_code("alice", a["id"])
    assert cp.add_code("alice", "3333333333", job_id=j["id"], part=1)["part"] == 1


# ---------------------------------------------------------------- codes

@pytest.mark.parametrize("text,want", [("123 456-7890", "1234567890"), ("１２３４５６７８９０", "1234567890"), (" ab12cd ", "AB12CD"),
                                       ("123–456.789、0", "1234567890"), ("123　456\t7890\n", "1234567890")])
def test_clean_code(cp, text, want):
    assert cp.clean_code(text) == want


@pytest.mark.parametrize("text", ["", None, "12345", "12345678901", "12345六7890", "1234/5678", "<script>", "a" * 5000, "١٢٣٤٥٦٧٨٩٠", "12 34"])
def test_wrong_codes(cp, text):
    with pytest.raises(CloudPrintError) as e:
        cp.clean_code(text)
    assert code_of(e) == "bad_code"
    with pytest.raises(CloudPrintError):
        cp.add_code("alice", text)
    assert cp.codes("alice") == [] and not cp.root.joinpath("alice", "index.json").exists()


def test_pickup_has_the_contract_shape_and_changes(cp, clock):
    m = add_doc(cp)
    j = cp.prepare("alice", m.id, copies=2)
    c = cp.add_code("alice", "123 456-7890", j["id"])
    assert set(c) >= {"id", "code", "title", "doc_id", "pages", "cost", "added", "expires", "source", "check", "has_qr", "qr_url", "reminded"}
    assert (c["code"], c["title"], c["doc_id"], c["pages"], c["cost"]) == ("1234567890", "季報", m.id, 3, {"bw": 18, "color": 60, "currency": "TWD"})
    assert c["check"] is False and c["has_qr"] is False and c["reminded"] == [] and c["qr_url"] == f"/api/cloudprint/codes/{c['id']}/qr"
    assert cp.code("alice", c["id"]) == c and cp.codes("alice") == [c]
    clock.now += 5 * H
    changed = cp.change_code("alice", c["id"], "ab-12cd")
    assert changed["code"] == "AB12CD" and changed["check"] is True and changed["expires"] == c["expires"]
    with pytest.raises(CloudPrintError) as e:
        cp.change_code("alice", c["id"], "12")
    assert code_of(e) == "bad_code" and cp.code("alice", c["id"])["code"] == "AB12CD"
    assert cp.delete_code("alice", c["id"]) is True and cp.delete_code("alice", c["id"]) is False
    with pytest.raises(CloudPrintError) as e:
        cp.change_code("alice", c["id"], "1234567890")
    assert code_of(e) == "not_found" and cp.code("alice", c["id"]) is None


def test_code_without_a_document_and_the_same_code_twice(cp, clock):
    c = cp.add_code("alice", "1234567890")
    assert c["doc_id"] is None and c["title"] == "" and c["pages"] == 0 and c["cost"] is None
    assert c["expires"] == T0 + 72 * H and c["expires_known"] is False          # the latest possible moment
    clock.now += 60
    assert cp.add_code("alice", "123-456-7890") == c and len(cp.codes("alice")) == 1
    j = cp.prepare("alice", add_doc(cp).id)
    linked = cp.add_code("alice", "1234567890", j["id"])                        # now the user says what it belongs to
    assert linked["id"] == c["id"] and linked["title"] == "季報" and linked["expires_known"] and len(cp.codes("alice")) == 1
    with pytest.raises(CloudPrintError) as e:
        cp.add_code("alice", "9999999999", "0" * 16)
    assert code_of(e) == "not_found"


def test_codes_newest_first(cp, clock):
    for i in range(3):
        cp.add_code("alice", f"111111111{i}")
        clock.now += 10
    assert [c["code"][-1] for c in cp.codes("alice")] == ["2", "1", "0"]


# ---------------------------------------------------------------- validity

def test_expiry_counts_from_the_hand_over(cp, clock):
    j = cp.prepare("alice", add_doc(cp).id)
    clock.now = T0 + 1 * H
    unknown = cp.add_code("alice", "1111111111", j["id"])
    assert unknown["expires"] == T0 + 72 * H                  # never opened: counted from the preparation
    cp.delete_code("alice", unknown["id"])
    clock.now = T0 + 10 * H
    assert cp.opened("alice", j["id"]) and not cp.opened("alice", "0" * 16) and not cp.opened("bob", j["id"])
    clock.now += 600
    cp.opened("alice", j["id"])                               # second tap of the same visit
    clock.now += 600
    c = cp.add_code("alice", "2222222222", j["id"])
    assert c["expires"] == T0 + (10 + 72) * H
    clock.now = T0 + 30 * H
    cp.opened("alice", j["id"])                               # looking again later does not make the old upload younger
    assert cp.code("alice", c["id"])["expires"] == T0 + 82 * H
    again = cp.add_code("alice", "3333333333", j["id"])       # uploaded again
    assert again["expires"] == T0 + 102 * H


def test_expiry_is_never_later_than_the_truth(cp, clock):
    """An upload made during the last visit to 7-ELEVEN's page, or without any known visit, is never shown as valid for
    too long, however often the link is tapped. (Not covered by the contract's rule: the first tap for hours after the
    upload and before the code is told; see docs/IBON.md.)"""
    rnd = random.Random(7)
    m = add_doc(cp)
    for i in range(80):
        j, visits = cp.prepare("alice", m.id), rnd.random() < .8
        for _ in range(rnd.randint(0, 2)):                    # visits that led to nothing
            clock.now += rnd.uniform(2, 20) * H
            visits and cp.opened("alice", j["id"])
        clock.now += rnd.uniform(1.1, 5) * H
        visits and cp.opened("alice", j["id"])
        clock.now += rnd.uniform(5, 1200)
        upload = clock.now
        for _ in range(rnd.randint(0, 3)):                    # more taps while the page is open
            clock.now += rnd.uniform(1, 1500)
            visits and cp.opened("alice", j["id"])
        clock.now += rnd.uniform(1, 900)
        c = cp.add_code("alice", f"{i:010d}", j["id"])
        assert upload + 72 * H - (1300 if visits else 50 * H) <= c["expires"] <= upload + 72 * H


def test_expired_things_are_removed_with_their_files(cp, clock):
    j = cp.prepare("alice", add_doc(cp).id)
    c = cp.add_code("alice", "1234567890", j["id"])
    cp.set_qr("alice", c["id"], png())
    d = cp.root / "alice"
    assert (d / f"{j['id']}-1.pdf").is_file() and (d / f"{c['id']}.png").is_file()
    clock.now = T0 + 72 * H - 1
    assert len(cp.codes("alice")) == 1 and cp.job("alice", j["id"]) and cp.qr_path("alice", c["id"])
    clock.now = T0 + 72 * H
    assert cp.codes("alice") == [] and cp.job("alice", j["id"]) is None and cp.code("alice", c["id"]) is None
    assert cp.file("alice", j["id"], 1) is None and cp.qr_path("alice", c["id"]) is None
    assert sorted(p.name for p in d.iterdir()) == ["index.json", "index.json.lock"]


def test_prepared_pdf_goes_after_72_h_but_a_late_code_still_fits(cp, clock):
    j = cp.prepare("alice", add_doc(cp).id)
    clock.now = T0 + 71.5 * H
    cp.opened("alice", j["id"])
    clock.now = T0 + 72.2 * H
    assert cp.job("alice", j["id"]) is None and not list((cp.root / "alice").glob("*.pdf"))
    c = cp.add_code("alice", "1234567890", j["id"])           # typed into the card that is still open
    assert c["title"] == "季報" and c["expires"] == T0 + 143.5 * H


def test_deleting_the_document_deletes_its_print_files(cp):
    m, other = add_doc(cp), add_doc(cp, name="b.pdf")
    j, keep = cp.prepare("alice", m.id), cp.prepare("alice", other.id)
    c = cp.add_code("alice", "1234567890", j["id"])
    cp.docs.delete("alice", m.id)
    assert cp.job("alice", j["id"]) is None and [p.name for p in (cp.root / "alice").glob("*.pdf")] == [f"{keep['id']}-1.pdf"]
    assert cp.code("alice", c["id"])["title"] == "季報"        # the code is still valid at 7-ELEVEN


def test_users_who_do_not_come_back_are_cleaned_too(cp, clock):
    cp.prepare("bob", add_doc(cp, "bob").id)
    assert list((cp.root / "bob").glob("*.pdf"))
    clock.now = T0 + 80 * H
    cp.codes("alice")
    assert not list((cp.root / "bob").glob("*.pdf"))


def test_caps_drop_the_oldest(cp, clock, monkeypatch):
    monkeypatch.setattr(service, "MAX_JOBS", 4)
    monkeypatch.setattr(service, "MAX_CODES", 3)
    m = add_doc(cp)
    ids = []
    for i in range(6):
        clock.now += 1
        ids.append(cp.prepare("alice", m.id)["id"])
        cp.add_code("alice", f"00000000{i:02d}")
    assert [cp.job("alice", i) is not None for i in ids] == [False, False, True, True, True, True]
    assert [c["code"] for c in cp.codes("alice")] == ["0000000005", "0000000004", "0000000003"]
    assert len(list((cp.root / "alice").glob("*.pdf"))) == 4
    monkeypatch.setattr(service, "MAX_STORED", int(2.5 * m.size))
    clock.now += 1
    last = cp.prepare("alice", m.id)["id"]
    assert cp.job("alice", last) and len(list((cp.root / "alice").glob("*.pdf"))) == 2


# ---------------------------------------------------------------- reminders, consent

def test_reminders_once_each(cp):
    c = cp.add_code("alice", "1234567890")
    assert cp.mark_reminded("alice", c["id"], "12h") is True and cp.mark_reminded("alice", c["id"], "12h") is False
    assert cp.mark_reminded("alice", c["id"], "2h") is True and cp.code("alice", c["id"])["reminded"] == ["12h", "2h"]
    for args, want in (((c["id"], "1h"), "bad_request"), ((c["id"], None), "bad_request"), (("0" * 16, "2h"), "not_found")):
        with pytest.raises(CloudPrintError) as e:
            cp.mark_reminded("alice", *args)
        assert code_of(e) == want


def test_consent_is_per_user_and_stays(cp, clock):
    assert not cp.has_consent("alice") and not cp.root.exists()       # asking creates nothing
    cp.give_consent("alice")
    clock.now += 1000 * H
    assert cp.has_consent("alice") and not cp.has_consent("bob")


# ---------------------------------------------------------------- QR images

def test_qr_is_stored_as_clean_png(cp):
    c = cp.add_code("alice", "1234567890")
    info = PngInfo()
    info.add_text("Comment", "private note")
    exif = Image.Exif()
    exif[0x010F] = "SecretCamera"
    exif[0x0112] = 6                                                   # rotated by 90 degrees
    b = io.BytesIO()
    im = Image.new("RGB", (200, 100), "white")
    im.paste("black", (0, 0, 50, 100))
    im.save(b, "JPEG", exif=exif, quality=95)
    for data, size in ((png(pnginfo=info), (120, 120)), (b.getvalue(), (100, 200))):
        out = cp.set_qr("alice", c["id"], data)
        raw = cp.qr_path("alice", c["id"]).read_bytes()
        got = Image.open(io.BytesIO(raw))
        assert out["has_qr"] and got.format == "PNG" and got.size == size and not got.info and not got.getexif()
        assert b"private note" not in raw and b"SecretCamera" not in raw
    assert got.getpixel((50, 10))[0] < 40 < 200 < got.getpixel((50, 190))[0]            # turned upright
    assert cp.change_code("alice", c["id"], "1234567891")["has_qr"]                        # a typo does not lose it


def test_qr_webp_transparency_and_size(cp):
    c = cp.add_code("alice", "1234567890")
    b = io.BytesIO()
    Image.new("RGBA", (3000, 2000), (0, 0, 0, 0)).save(b, "WEBP", lossless=True)
    cp.set_qr("alice", c["id"], b.getvalue())
    got = Image.open(cp.qr_path("alice", c["id"]))
    assert got.mode == "RGB" and max(got.size) == service.QR_SIDE and got.getpixel((5, 5)) == (255, 255, 255)


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
def test_bad_qr_images(cp):
    c = cp.add_code("alice", "1234567890")
    gif, bomb = io.BytesIO(), io.BytesIO()
    Image.new("L", (10, 10)).save(gif, "GIF")
    Image.new("1", (12000, 12000)).save(bomb, "PNG")
    for data in (b"", b"<svg onload=alert(1)>", b"\x89PNG\r\n\x1a\nrubbish", png()[:60], gif.getvalue(), bomb.getvalue(), b"%PDF-1.4"):
        with pytest.raises(CloudPrintError) as e:
            cp.set_qr("alice", c["id"], data)
        assert code_of(e) == "bad_image"
    with pytest.raises(CloudPrintError) as e:
        cp.set_qr("alice", c["id"], png() + b"\0" * service.MAX_QR_BYTES)
    assert code_of(e) == "too_large"
    with pytest.raises(CloudPrintError) as e:
        cp.set_qr("alice", "0" * 16, png())
    assert code_of(e) == "not_found" and not cp.code("alice", c["id"])["has_qr"] and not list((cp.root / "alice").glob("*.png"))


# ---------------------------------------------------------------- isolation, files, locking

def test_two_users_never_see_each_other(cp):
    j = cp.prepare("alice", add_doc(cp).id)
    c = cp.add_code("alice", "1234567890", j["id"])
    cp.set_qr("alice", c["id"], png())
    assert cp.codes("bob") == [] and cp.code("bob", c["id"]) is None and cp.job("bob", j["id"]) is None
    assert cp.file("bob", j["id"], 1) is None and cp.qr_path("bob", c["id"]) is None and cp.waiting_job("bob") is None
    assert not cp.delete_code("bob", c["id"]) and cp.code("alice", c["id"])
    for f in (lambda: cp.prepare("bob", j["doc_id"]), lambda: cp.add_code("bob", "1234567890", j["id"]),
              lambda: cp.change_code("bob", c["id"], "0987654321"), lambda: cp.set_qr("bob", c["id"], png())):
        with pytest.raises(CloudPrintError) as e:
            f()
        assert code_of(e) == "not_found"
    assert cp.add_code("bob", "1234567890")["title"] == ""            # the same code, known to bob himself


@pytest.mark.parametrize("user", ["../bob", "a/b", "..", "", ".hidden", "x" * 80, "a..b", "a\n"])
def test_bad_user_names(cp, user):
    for f in (lambda: cp.codes(user), lambda: cp.give_consent(user), lambda: cp.add_code(user, "1234567890"),
              lambda: cp.prepare(user, "0" * 16)):
        with pytest.raises(ValueError):
            f()


@pytest.mark.parametrize("bad", ["..", "../../users.json", "0" * 16 + "/..", "index", "", "%2e%2e"])
def test_ids_cannot_leave_the_folder(cp, bad):
    cp.add_code("alice", "1234567890")
    assert cp.job("alice", bad) is None and cp.file("alice", bad, 1) is None and cp.qr_path("alice", bad) is None
    assert cp.code("alice", bad) is None and not cp.delete_code("alice", bad) and not cp.opened("alice", bad)


def test_modes(cp):
    j = cp.prepare("alice", add_doc(cp).id)
    c = cp.add_code("alice", "1234567890", j["id"])
    cp.set_qr("alice", c["id"], png())
    assert cp.root.stat().st_mode & 0o777 == 0o700 == (cp.root / "alice").stat().st_mode & 0o777
    files = list((cp.root / "alice").iterdir())
    assert len(files) == 4 and all(p.stat().st_mode & 0o777 == 0o600 for p in files)


def test_concurrent_writes_lose_nothing(cp, tmp_path):
    cps = [CloudPrint(lambda: tmp_path, lambda: cp.docs) for _ in range(4)]       # as separate processes would
    with ThreadPoolExecutor(16) as ex:
        codes = list(ex.map(lambda i: cps[i % 4].add_code("alice", f"{i:010d}"), range(40)))
        assert {c["code"] for c in cps[0].codes("alice")} == {f"{i:010d}" for i in range(40)}
        first = list(ex.map(lambda i: cps[i % 4].mark_reminded("alice", codes[0]["id"], "12h"), range(24)))
        same = list(ex.map(lambda i: cps[i % 4].add_code("alice", "7777777777")["id"], range(16)))
    assert first.count(True) == 1 and len(set(same)) == 1 and len(cp.codes("alice")) == 41


def test_damaged_index_is_set_aside(cp):
    cp.add_code("alice", "1234567890")
    p = cp.root / "alice" / "index.json"
    for bad in ("{oops", "[]", '{"consent": 1}', ""):
        p.write_text(bad)
        assert cp.codes("alice") == []
        assert (p.parent / "index.bad.json").read_text() == bad
        assert cp.add_code("alice", "1234567891")["code"] == "1234567891"
    assert json.loads(p.read_text())["version"] == 1


# ---------------------------------------------------------------- logs, network

def test_logs_hold_no_titles_or_codes(cp, caplog):
    caplog.set_level("DEBUG")
    m = cp.docs.add("alice", "薪資機密計畫.pdf", dump(text_pdf(2)))
    j = cp.prepare("alice", m.id)
    c = cp.add_code("alice", "AB34567890", j["id"])
    cp.set_qr("alice", c["id"], png())
    cp.change_code("alice", c["id"], "CD34567890")
    with pytest.raises(CloudPrintError):
        cp.add_code("alice", "ZZ9")
    assert m.id in caplog.text and j["id"] in caplog.text
    assert not re.search("薪資|機密|AB34567890|CD34567890|ZZ9|Page 1", caplog.text)


def test_the_whole_flow_opens_no_connection(cp, monkeypatch):
    def no(*a, **k):
        raise AssertionError("network access")
    for name in ("connect", "connect_ex", "sendto", "bind"):
        monkeypatch.setattr(socket.socket, name, no, raising=False)
    for name in ("getaddrinfo", "create_connection", "gethostbyname"):
        monkeypatch.setattr(socket, name, no)
    cp.give_consent("alice")
    j = cp.prepare("alice", add_doc(cp).id)
    assert cp.provider.submit(j)["code"] is None and cp.provider.submit(j)["uploaded"] is False
    assert cp.provider.status("1234567890")["known"] is False
    cp.opened("alice", j["id"])
    c = cp.add_code("alice", "1234567890")
    cp.set_qr("alice", c["id"], png())
    assert cp.codes("alice") and os.listdir(cp.root / "alice")
