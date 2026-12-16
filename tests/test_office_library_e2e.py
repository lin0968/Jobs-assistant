"""Office <-> documents library with the real editor (Collabora), LibreOffice and the page: type in Writer, save under a
name, change the text, save again, close, open by name. Same harness as test_office_voice_e2e.py, fake models.

    PLAYWRIGHT_BROWSERS_PATH=... python -m pytest tests/test_office_library_e2e.py -q       (VV_E2E_PORT, VV_E2E_OFFICE_PORT)
"""
from __future__ import annotations

import io
import shutil

import pytest

pw_api = pytest.importorskip("playwright.sync_api")
if shutil.which("coolwsd") is None or shutil.which("soffice") is None:
    pytest.skip("Collabora (coolwsd) or LibreOffice (soffice) is not installed", allow_module_level=True)

from office_e2e.stack import LOADED, Office, Stack  # noqa: E402

BUTTON, CLOSE, FORM = ".office-card .oc-lib", ".office-card .oc-close", ".office-card form.oc-form"


class User(Office):
    def docs(self) -> list[dict]:
        return self.page.evaluate("async () => (await (await fetch('/api/docs')).json()).docs")

    def pdf_text(self, doc_id: str) -> str:
        from pypdf import PdfReader
        data = bytes(self.page.evaluate("async id => [...new Uint8Array(await (await fetch(`/api/docs/${id}/pdf`)).arrayBuffer())]", doc_id))
        return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages)

    def type(self, text: str) -> None:
        """Real keys into the newest editor (not the code under test)."""
        self.page.wait_for_function(LOADED, timeout=60000)
        frame = self.page.query_selector_all("iframe.vv-office-frame")[-1]
        box = frame.bounding_box()
        self.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        self.page.wait_for_timeout(400)
        self.page.keyboard.type(text, delay=15)
        self.page.wait_for_timeout(400)

    def status(self, text: str, timeout: float = 60000) -> None:
        self.page.wait_for_function("t => [...document.querySelectorAll('.office-card .oc-msg')].some(e => e.textContent.includes(t))",
                                    arg=text, timeout=timeout)


@pytest.fixture(scope="module")
def stack():
    with Stack() as s:
        yield s


@pytest.fixture(scope="module")
def browser():
    with pw_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch()
        except pw_api.Error as e:
            pytest.skip(f"Chromium for Playwright is missing: {str(e).splitlines()[0]}")
        yield b
        b.close()


def test_voice_round_trip(stack, browser):
    u = User(browser, stack, "writer1")
    u.do("open Writer")
    u.type("First version")
    t = u.do("save it as quarterly report", "save")
    assert t.answer == "Saved to your documents as “quarterly report”.", t
    (doc,) = u.docs()
    assert (doc["title"], doc["type"]) == ("quarterly report", "docx") and "First version" in u.pdf_text(doc["id"])
    assert u.page.inner_text(".office-card .oc-title") == "quarterly report"

    u.type(" and second")
    u.do("save", "save")                                   # the plain save updates the library copy of a named document
    (again,) = u.docs()
    assert again["id"] == doc["id"] and again["sha256"] != doc["sha256"] and "First version and second" in u.pdf_text(doc["id"])

    u.type(" and third")
    u.page.click(CLOSE)                                    # no question: it has a name
    u.page.wait_for_selector(".office-card.is-closed", timeout=60000)
    assert u.page.inner_text(".office-card.is-closed .oc-msg").startswith("Saved in your documents")
    assert len(u.docs()) == 1 and "second and third" in u.pdf_text(doc["id"])

    t = u.do("open the quarterly report in Writer")
    assert t.opened["title"] == "quarterly report"
    assert u.read().text.strip() == "First version and second and third"
    assert u.errors == []
    u.close()


def test_buttons_and_the_name_form(stack, browser):
    u = User(browser, stack, "writer2")
    u.do("open Writer")
    u.type("Holiday plan")
    u.page.click(BUTTON)
    u.page.wait_for_selector(FORM, timeout=60000)
    assert u.page.input_value(f"{FORM} input").startswith("Document ") and u.docs() == []
    u.type(" with two more words")                          # the editor stays usable under the question
    u.page.fill(f"{FORM} input", "Summer")
    u.page.press(f"{FORM} input", "Enter")
    u.status("Summer")
    (doc,) = u.docs()
    assert doc["title"] == "Summer" and "Holiday plan with two more words" in u.pdf_text(doc["id"])
    u.page.click(CLOSE)
    u.page.wait_for_selector(".office-card.is-closed", timeout=60000)

    ok = u.page.evaluate("async id => window.VVEditDoc({ id })", doc["id"])       # the library page's "Edit" button
    assert ok is True
    u.page.wait_for_function(LOADED, timeout=60000)
    assert u.page.locator(".office-card:not(.is-closed) .oc-title").inner_text() == "Summer" and len(u.docs()) == 1
    assert u.errors == []
    u.close()


def test_close_asks_for_a_name_and_an_empty_document_leaves_nothing(stack, browser):
    u = User(browser, stack, "calc1")
    u.do("open Writer")
    u.page.wait_for_function(LOADED, timeout=60000)
    u.page.click(CLOSE)
    u.page.wait_for_selector(".office-card.is-closed", timeout=60000)
    assert u.docs() == []
    u.reload()
    u.do("open Calc")
    u.do("A1 輸入 100", "set_cell")
    u.page.click(CLOSE)
    u.page.wait_for_selector(FORM, timeout=60000)
    u.page.press(f"{FORM} input", "Enter")                  # the default name
    u.page.wait_for_selector(".office-card.is-closed", timeout=60000)
    (doc,) = u.docs()
    assert doc["type"] == "xlsx" and doc["title"].startswith("Spreadsheet ") and "100" in u.pdf_text(doc["id"])
    assert u.errors == []
    u.close()
