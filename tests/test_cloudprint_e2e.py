"""Writer -> library -> "print at 7-ELEVEN" end to end: commands typed in the page, a real Collabora, the real PDF conversion,
fake models, temp users and data. The upload on 7-ELEVEN's page is the person's step; here its result (the pickup code) is
typed in, and the test fails if the page or the server contacts any other host.

    PLAYWRIGHT_BROWSERS_PATH=... python -m pytest tests/test_cloudprint_e2e.py -q       (VV_E2E_PORT, VV_E2E_OFFICE_PORT)
"""
from __future__ import annotations

import io
import shutil
from urllib.parse import urlsplit

import pytest

pw_api = pytest.importorskip("playwright.sync_api")
pypdf = pytest.importorskip("pypdf")
if shutil.which("coolwsd") is None:
    pytest.skip("Collabora (coolwsd) is not installed", allow_module_level=True)

from office_e2e.stack import PORT, Office, Stack  # noqa: E402

CODE = "9037552184"


@pytest.fixture(scope="module")
def s():
    with pw_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except pw_api.Error as e:
            pytest.skip(f"Chromium for Playwright is missing: {str(e).splitlines()[0]}")
        with Stack() as stack:
            o = Office(browser, stack, "writer1")
            o.hosts = set()
            o.page.on("request", lambda r: o.hosts.add(urlsplit(r.url).netloc) if r.url.startswith(("http", "ws")) else None)
            yield o
            assert o.hosts <= {f"127.0.0.1:{PORT}"}, o.hosts
            assert not o.errors, o.errors
            o.close()
        browser.close()


def command(turn):
    """The action of the turn's last cloudprint command."""
    ev = [e for e in turn.events if e["type"] == "command" and (e.get("action") or {}).get("type") == "cloudprint"]
    assert ev, (turn, turn.events)
    return ev[-1]["action"]


def get(s, path):
    r = s.ctx.request.get(s.url + path)
    assert r.status == 200, (path, r.status, r.text()[:300])
    return r


def pdf_text(s, path):
    body = get(s, path).body()
    assert body[:5] == b"%PDF-"
    return "".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(body)).pages)


def docs(s):
    return get(s, "/api/docs").json()["docs"]


def card(s, text):
    s.page.wait_for_function("t => document.body.innerText.includes(t)", arg=text, timeout=15000)


def test_a_new_writer_document_gets_into_the_library(s):
    s.do("open Writer")
    s.do("write the first draft about summer", "insert_text")
    t = s.say("save it as quarterly report")
    assert t.ok, t
    d = docs(s)
    assert [x["title"].lower() for x in d] == ["quarterly report"], (d, t)
    assert "first draft about summer" in pdf_text(s, f"/api/docs/{d[0]['id']}/pdf")


def test_print_asks_for_consent_once_then_shows_the_guide(s):
    t = s.say("print the quarterly report at 7-Eleven")
    assert command(t)["op"] == "consent", t
    t = s.say("yes")
    a = command(t)
    assert a["op"] == "guide", t
    job = a["job"]
    assert job["pages"] == 1 and job["cost"]["bw"] == 3 and job["cost"]["color"] == 10
    assert job["upload_url"].startswith("https://print.ibon.com.tw/")
    assert "first draft about summer" in pdf_text(s, job["files"][0]["url"])
    low = t.answer.lower()
    assert "uploaded" not in low and "printed" not in low, t.answer     # nothing was uploaded: the person does that
    link = s.page.locator(f"a[href='{job['upload_url']}']").last
    assert link.get_attribute("target") == "_blank" and "noopener" in link.get_attribute("rel")


def test_the_spoken_code_is_read_back_and_shown(s):
    t = s.say("the pickup code is nine zero three seven five five two one eight four")
    a = command(t)
    assert a["op"] == "code" and a["code"]["code"] == CODE and a["code"]["title"].lower() == "quarterly report", t
    assert a["code"]["check"] is False and 0 < a["code"]["expires"] - a["code"]["added"] <= 72 * 3600
    s.page.wait_for_function("c => document.body.innerText.replace(/[\\s-]/g, '').includes(c)", arg=CODE, timeout=15000)
    assert [c["code"] for c in get(s, "/api/cloudprint/codes").json()["codes"]] == [CODE]


def test_this_document_is_saved_before_it_is_prepared(s):
    """Text typed after the last save must be in the PDF, and the library keeps one document."""
    s.do("write and a second paragraph about autumn", "insert_text")
    t = s.say("print this document at 7-Eleven")
    a = command(t)
    assert a["op"] == "guide", t
    assert "second paragraph about autumn" in pdf_text(s, a["job"]["files"][0]["url"])
    assert len(docs(s)) == 1


def test_the_document_reopens_by_name_in_the_editor(s):
    s.reload()
    t = s.say("open the quarterly report in Writer")
    assert t.ok and t.opened and t.opened["app"] == "writer", t
    s.page.wait_for_function("""() => { const f = [...document.querySelectorAll('iframe.vv-office-frame')].pop();
        try { return f.contentWindow.app.map._docLoaded === true; } catch { return false; } }""", timeout=60000)
    s.do("write a third paragraph about winter", "insert_text")
    t = s.say("save to my documents")
    assert t.ok, t
    d = docs(s)
    assert len(d) == 1
    text = pdf_text(s, f"/api/docs/{d[0]['id']}/pdf")
    assert "summer" in text and "autumn" in text and "winter" in text


def test_codes_are_listed_and_deleted_after_a_question(s):
    t = s.say("show my 7-Eleven codes")
    a = command(t)
    assert a["op"] in ("list", "code") and CODE in str(a), t
    t = s.say("delete the pickup code for the quarterly report")
    assert command(t)["op"] == "delete_confirm", t
    assert len(get(s, "/api/cloudprint/codes").json()["codes"]) == 1        # nothing is deleted before the answer
    t = s.say("yes")
    assert command(t)["op"] == "deleted", t
    assert get(s, "/api/cloudprint/codes").json()["codes"] == []


def test_a_plain_print_is_still_a_plain_print(s):
    t = s.say("print the quarterly report")
    assert not [e for e in t.events if (e.get("action") or {}).get("type") == "cloudprint"], t.events
