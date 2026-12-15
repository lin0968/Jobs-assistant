"""The documents page against the real server API (integrate-docs): no fake /api/docs, no CSP rewrite, real LibreOffice.
Fake models only. tests/test_docs_ui_browser.py covers the page with a fake API; this one checks that the parts fit.

    flock /workspace/.locks/e2e.lock .venv/bin/python -m pytest -q tests/test_docs_e2e_real_api.py
"""
import io
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
pw_api = pytest.importorskip("playwright.sync_api")
import docs_screens as ds  # noqa: E402


class RealRun(ds.Run):
    def _route(self, route):
        u = route.request.url
        if u.startswith((ds.URL + "/", "data:", "blob:")):
            return route.continue_()
        self.blocked.append(u.split("?")[0])
        return route.abort()


def docx(text: str) -> bytes:
    b = io.BytesIO()
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/'
                   '2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
                   'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/'
                   'document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.'
                   'main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/'
                   '2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
                   '2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document xmlns:w="{w}"><w:body><w:p><w:r><w:t>{text}'
                   '</w:t></w:r></w:p></w:body></w:document>')
    return b.getvalue()


@pytest.fixture(scope="module")
def browser():
    if not shutil.which("soffice"):
        pytest.skip("LibreOffice missing")
    with pw_api.sync_playwright() as pw:
        try:
            b = ds.launch(pw)
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"Chromium for Playwright missing: {e}")
        with ds.Server():
            yield b
        b.close()


def say(r, text):
    r.page.fill("#textInput", text)
    r.page.press("#textInput", "Enter")


def test_upload_preview_print_summary(browser):
    r = RealRun(browser, vvprint=True)
    p = r.page
    jobs = []
    p.on("response", lambda x: jobs.append(x.status) if x.url.endswith("/print-job") else None)
    p.set_input_files("#docUpload", {"name": "Quarterly report.docx", "buffer": docx("Revenue was 5 million."),
                                     "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"})
    for _ in range(300):
        docs = p.evaluate("fetch('/api/docs').then(r => r.json())")["docs"]
        if docs:
            break
        p.wait_for_timeout(200)
    assert docs and docs[0]["type"] == "docx" and docs[0]["pages"] == 1 and docs[0]["has_text"]
    did = docs[0]["id"]

    # by name -> card; nothing is printed before "yes"; "yes" -> one job with a server token
    say(r, "print the quarterly report")
    p.wait_for_selector("#vvDocsCard", timeout=10000)
    assert not p.evaluate("window.__printed.length")
    p.wait_for_timeout(1500)
    say(r, "yes")
    r.wait_js("window.__printed.length === 1", 10000)
    job = p.evaluate("window.__printed[0]")
    assert job["url"].startswith(ds.URL + "/api/docs/print/")

    # library page: real pdf.js preview, Summary through the real route and DocQA
    p.wait_for_timeout(1500)
    r.library()
    r.open_preview(did)
    p.click("#vvdClose")
    s = p.evaluate(f"fetch('/api/docs/{did}/summary', {{method: 'POST'}}).then(async r => [r.status, await r.json()])")
    assert s[0] == 200 and s[1]["summary"], s

    # tap on Print: through POST print-job
    p.click(f'#vvdList li.vvd-item[data-id="{did}"] button[data-act="print"]')
    p.wait_for_selector("#vvDocsCard")
    p.click("#vvdPrint")
    r.wait_js("window.__printed.length === 2", 10000)
    assert jobs == [200]
    probs = r.problems()
    r.close()
    assert not probs, probs
