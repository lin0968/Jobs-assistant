"""Document library UI (docs-ui) in headless Chromium: library list, upload, pdf.js preview, the print confirmation
card, the desktop (window.vvPrint mock), browser (hidden iframe) print paths, print errors and the Device tab
printer section. Uses scripts/docs_screens.py: its own fake-model scratch server on port 7875 with a temp users file,
and a routed fake /api/docs (this branch's server does not serve the docs files or API yet). No real network.

    flock /workspace/.locks/e2e.lock .venv/bin/python -m pytest -q tests/test_docs_ui_browser.py

Skipped when Playwright or its Chromium is missing.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

pw_api = pytest.importorskip("playwright.sync_api")
import docs_screens as ds  # noqa: E402

DOC = ds.SAMPLE_DOCS[0]


@pytest.fixture(scope="module")
def browser():
    if importlib.util.find_spec("PIL") is None:
        pytest.skip("Pillow missing")
    with pw_api.sync_playwright() as pw:
        try:
            b = ds.launch(pw)
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"Chromium for Playwright missing: {e}")
        with ds.Server():
            yield b
        b.close()


@pytest.fixture
def run(browser):
    runs = []

    def make(**kw):
        r = ds.Run(browser, **kw)
        runs.append(r)
        return r
    yield make
    for r in runs:
        probs = r.problems()
        r.close()
        assert not probs, probs


def _print_btn(r, did="d1"):
    r.page.click(f'#vvdList li.vvd-item[data-id="{did}"] button[data-act="print"]')
    r.page.wait_for_selector("#vvDocsCard", timeout=5000)


def test_library_lists_and_upload(run, tmp_path):
    r = run()
    r.library()
    ids = r.page.eval_on_selector_all("#vvdList li.vvd-item", "els => els.map(e => e.dataset.id)")
    assert ids == ["d1", "d3", "d2", "d4"]  # recent first
    r.page.click('.vvd-sort button[data-sort="name"]')
    r.wait_js("document.querySelector('#vvdList li.vvd-item').dataset.id === 'd2'")  # Grocery list
    r.page.fill("#vvdSearch", "grocery")
    r.wait_js("document.querySelectorAll('#vvdList li.vvd-item').length === 1")
    r.page.fill("#vvdSearch", "")
    r.wait_js("document.querySelectorAll('#vvdList li.vvd-item').length === 4")

    f = tmp_path / "meeting_notes.txt"
    f.write_text("hello")
    before = len(r.api.seen("GET", "/api/docs"))
    r.page.set_input_files("#vvdFile", str(f))
    r.wait_js("document.querySelectorAll('#vvdList li.vvd-item').length === 5")
    posts = r.api.seen("POST", "/api/docs")
    assert len(posts) == 1 and b'filename="meeting_notes.txt"' in posts[0][2]
    assert len(r.api.seen("GET", "/api/docs")) > before
    assert "meeting notes" in r.page.inner_text("#vvdProgress")


def test_preview_pages(run):
    r = run()
    r.library()
    r.open_preview("d1")
    assert "1" in r.page.inner_text("#vvdPageOf") and "2" in r.page.inner_text("#vvdPageOf")
    r.page.click("#vvdNext")
    r.page.wait_for_selector('#vvdCanvas[data-rendered="2"]', state="attached", timeout=10000)
    assert r.page.evaluate("document.getElementById('vvdCanvas').width") > 100
    r.page.click("#vvdClose")
    assert r.page.query_selector("#vvDocsPreview") is None


def test_print_cancel_no_job(run):
    r = run()
    r.library()
    _print_btn(r)
    r.page.click("#vvdCancel")
    r.page.wait_for_selector("#vvDocsCard", state="detached")
    r.page.wait_for_timeout(300)
    assert not r.api.seen("POST", "/print-job")
    assert r.api.seen("DELETE", "/api/docs/pending")


def test_delete_confirm_hint(run):
    r = run()
    r.library()
    r.page.evaluate("VVDocs.apply({type: 'docs', op: 'delete_confirm', count: 4})")
    r.page.wait_for_selector("#vvDocsDelete")
    r.page.click("#vvdDeleteCancel")
    r.page.wait_for_selector("#vvDocsDelete", state="detached")
    r.page.wait_for_timeout(300)
    assert r.api.seen("DELETE", "/api/docs/pending")
    assert r.page.query_selector_all("#vvdList li.vvd-item")  # nothing deleted


def test_desktop_print(run):
    r = run(vvprint=True)
    r.library()
    _print_btn(r)
    assert r.page.inner_text("#vvdPrinter") == "HP LaserJet"
    r.page.fill("#vvdCopies", "2")
    r.page.click("#vvdPrint")
    r.wait_js("window.__printed.length === 1")
    jobs = r.api.seen("POST", "/api/docs/d1/print-job")
    assert len(jobs) == 1 and json.loads(jobs[0][2])["copies"] == 2
    printed = r.page.evaluate("window.__printed[0]")
    assert printed["url"] == ds.URL + "/api/docs/print/tok123"
    assert printed["printer"] == "HP LaserJet" and printed["copies"] == 2
    r.wait_js("!document.getElementById('vvDocsCard')")
    assert r.page.inner_text("#vvDocsToast") == "Sent to the printer."


def test_apply_actions(run):
    r = run(vvprint=True)
    r.library()
    r.page.evaluate("d => VVDocs.apply({type: 'docs', op: 'print_confirm', doc: d, opts: {copies: 3}})", DOC)
    r.page.wait_for_selector("#vvDocsCard")
    assert r.page.input_value("#vvdCopies") == "3"
    r.page.evaluate("VVDocs.apply({type: 'docs', op: 'print_cancel'})")
    r.page.wait_for_selector("#vvDocsCard", state="detached")
    job = {"id": "job9", "doc_id": "d1", "title": DOC["title"], "url": "/api/docs/print/tok999", "copies": 1,
           "pages": "", "duplex": "simplex", "color": True}
    r.page.evaluate("([d, j]) => VVDocs.apply({type: 'docs', op: 'print_go', doc: d, job: j})", [DOC, job])
    r.wait_js("window.__printed.length === 1")
    assert r.page.query_selector("#vvDocsCard") is None
    assert r.page.evaluate("window.__printed[0].url") == ds.URL + "/api/docs/print/tok999"
    assert not r.api.seen("POST", "/print-job")  # print_go uses the server's job, no new request
    r.page.evaluate("c => VVDocs.apply({type: 'docs', op: 'choose', candidates: c})", ds.SAMPLE_DOCS[:3])
    r.page.wait_for_selector("#vvDocsChoose .vvd-choice[data-n='3']")
    r.page.click("#vvDocsChoose .vvd-choice[data-n='2']")
    r.page.wait_for_selector('#vvdCanvas[data-rendered="1"]', state="attached", timeout=10000)
    assert r.api.seen("GET", "/api/docs/d2/pdf")


def test_desktop_print_error(run):
    r = run(vvprint=True)
    r.library()
    r.page.evaluate("window.__vvPrintResult = {ok: false, error: 'offline'}")
    _print_btn(r)
    r.page.click("#vvdPrint")
    r.wait_js("window.__printed.length === 1")
    r.wait_js("document.getElementById('vvDocsToast') && !document.getElementById('vvDocsToast').hidden")
    assert r.page.inner_text("#vvDocsToast") == "The printer is offline."
    assert "err" in r.page.get_attribute("#vvDocsToast", "class")


def test_browser_print_iframe(run):
    r = run()
    r.library()
    r.page.evaluate("() => { window.__frames = []; window.__vvDocsPrintHook = (f) => window.__frames.push(f.src); }")
    _print_btn(r, "d3")
    assert r.page.inner_text("#vvdPrinter") == "Browser print dialog"
    r.page.click("#vvdPrint")
    # The hidden iframe gets the PDF URL. Headless Chromium has no PDF viewer, so its load event (which would
    # call the hook instead of print()) does not reliably fire here; check the hook only if it did.
    r.page.wait_for_selector("#vvDocsPrintFrame", state="attached", timeout=5000)
    assert r.page.get_attribute("#vvDocsPrintFrame", "src").endswith("/api/docs/d3/pdf")
    assert all(u.endswith("/api/docs/d3/pdf") for u in r.page.evaluate("window.__frames"))
    assert len(r.api.seen("POST", "/api/docs/d3/print-job")) == 1
    assert r.page.inner_text("#vvDocsToast") == "The print dialog is open."


def test_device_tab_printer_section(run):
    r = run(vvprint=True)
    r.open_device_tab()
    r.page.wait_for_selector("#vvPrinterSection", state="attached")
    r.wait_js("document.querySelectorAll('#vvPrinterSel option').length === 2")
    assert r.page.input_value("#vvPrinterSel") == "HP LaserJet"
    assert r.page.is_checked("#vvPrinterColor")
    r.page.select_option("#vvPrinterDuplex", "long")
    r.wait_js("window.__vvPrintSettings.duplex === 'long'")

    r2 = run()
    r2.open_device_tab()
    assert r2.page.query_selector("#vvPrinterSection") is None
