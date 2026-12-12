"""releases-repo/docs/index.html (permanent GitHub Pages link): static checks always; a headless-Chromium run
against a local file server on port 7873 only with VV_BROWSER_TESTS=1 (the pod URL is intercepted, no network):

    VV_BROWSER_TESTS=1 PLAYWRIGHT_BROWSERS_PATH=/workspace/vision-voice-ui/.cache/ms-playwright \\
        flock /workspace/.locks/e2e.lock .venv/bin/python -m pytest -q tests/test_redirect_page.py
"""
import functools
import json
import os
import re
import shutil
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "releases-repo" / "docs"
SCRIPT_PY = (ROOT / "releases-repo" / "scripts" / "endpoint.py").read_text()
PORT = 7873
POD = "https://72lwo5o5646px7-7870.proxy.runpod.net"


def test_static_csp_and_no_external_resources():
    html = (DOCS / "index.html").read_text()
    csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html).group(1)
    for d in ("default-src 'none'", "script-src 'self'", "connect-src 'self'", "base-uri 'none'", "form-action 'none'"):
        assert d in csp
    assert "unsafe-inline" not in csp and "unsafe-eval" not in csp
    assert not re.search(r"<script>(?!\s*</script>)", html)  # no inline script
    assert "style=" not in html and "<style" not in html
    assert not re.search(r'(src|href)="(https?:)?//', html)  # no external resources
    assert "Connecting to the assistant" in html and 'id="retry"' in html


def test_static_same_regex_as_workflow():
    js = (DOCS / "redirect.js").read_text()
    js_re = re.search(r"var URL_RE = /(.+)/;", js).group(1)
    py_re = re.search(r'URL_RE = re\.compile\(r"(.+)"\)', SCRIPT_PY).group(1)
    assert js_re.replace("\\/", "/") == py_re
    assert "server.json?ts=" in js and "location.replace" in js and "innerHTML" not in js


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


@pytest.fixture
def site(tmp_path):
    root = tmp_path / "site"
    shutil.copytree(DOCS, root)
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), functools.partial(_Quiet, directory=str(root)))
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield root, f"http://127.0.0.1:{PORT}/index.html"
    httpd.shutdown()
    httpd.server_close()


browser_only = pytest.mark.skipif(os.environ.get("VV_BROWSER_TESTS") != "1", reason="set VV_BROWSER_TESTS=1")


@pytest.fixture
def page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context()
        pg = ctx.new_page()
        pg.csp_errors = []
        pg.on("console", lambda m: m.type == "error" and pg.csp_errors.append(m.text))
        pod_hits = []
        pg.pod_hits = pod_hits
        ctx.route(re.compile(r"^https://[^/]*\.proxy\.runpod\.net/.*"),
                  lambda route: (pod_hits.append(route.request.url),
                                 route.fulfill(status=200, content_type="text/html", body="<p>pod</p>")))
        yield pg
        b.close()


@browser_only
def test_redirects_to_valid_server(site, page):
    root, url = site
    (root / "server.json").write_text(json.dumps({"server": POD}))
    page.goto(url)
    page.wait_for_url(POD + "/", timeout=10000)
    assert page.pod_hits == [POD + "/"]


@browser_only
def test_invalid_address_shows_fallback_and_last_known(site, page):
    root, url = site
    (root / "server.json").write_text(json.dumps({"server": POD}))
    page.goto(url)
    page.wait_for_url(POD + "/", timeout=10000)  # stores the last known address
    (root / "server.json").write_text(json.dumps({"server": "https://evil.example.com"}))
    page.goto(url)
    page.wait_for_selector("#fallback:not([hidden])", timeout=10000)
    assert "invalid address" in page.text_content("#status")
    assert page.get_attribute("#last-link", "href") == POD
    assert page.url == url
    assert not [e for e in page.csp_errors if "Content Security Policy" in e]


@browser_only
def test_missing_file_then_try_again(site, page):
    root, url = site
    page.goto(url)
    page.wait_for_selector("#fallback:not([hidden])", timeout=10000)
    assert "HTTP 404" in page.text_content("#status")
    assert page.is_hidden("#last-wrap")  # nothing known yet
    (root / "server.json").write_text(json.dumps({"server": POD}))
    page.click("#retry")
    page.wait_for_url(POD + "/", timeout=10000)
