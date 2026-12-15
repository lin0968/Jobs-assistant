"""Document library UI (docs-ui): browser harness and screenshots, GPU-free.

Starts its own scratch server (tests/ui_v3_fake_server.py: the real app with fake models) on port 7875 with a temp
users file and a temp VV_DATA_DIR, logs in as "tester" in headless Chromium and opens #/documents.

This branch's server does not serve the new files yet and has no /api/docs (see docs/handoff/docs-ui.md), so the
browser context routes them:
  - /static/docs.js, /static/docs.css, /static/vendor/pdfjs/*.mjs are served from disk;
  - /api/docs... is a tiny in-memory fake of contract C1 (list with q/sort, upload, pdf, print-job, rename, delete,
    summary, ask); every request it sees is recorded in FakeDocs.calls;
  - the page's CSP gets 'self' added to frame-src, because browser printing uses a hidden same-origin iframe
    (the real fix belongs to the server, listed in the handoff).
Every other request that is not to the scratch server is blocked.

Screenshots go to screens-docs/ (git-ignored):

    PLAYWRIGHT_BROWSERS_PATH=/workspace/vision-voice-ui/.cache/ms-playwright \\
        flock /workspace/.locks/e2e.lock .venv/bin/python -I scripts/docs_screens.py

tests/test_docs_ui_browser.py imports this module for the same setup. The test password is VV_TEST_PASSWORD if
set, else generated for this run (never printed).
"""
from __future__ import annotations

import io
import json
import os
import re
import secrets
import socket
import subprocess
import tempfile
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
SHOTS = ROOT / "screens-docs"
PY = ROOT / ".venv" / "bin" / "python"
FAKE_SERVER = ROOT / "tests" / "ui_v3_fake_server.py"
PORT = int(os.environ.get("VV_DOCS_PORT", "7875"))
if PORT not in (7875, 7876):
    raise SystemExit("docs UI checks use the scratch ports 7875-7876 only (7870 is the live app)")
URL = f"http://127.0.0.1:{PORT}"
PASSWORD = os.environ.get("VV_TEST_PASSWORD") or secrets.token_urlsafe(18)
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/workspace/vision-voice-ui/.cache/ms-playwright")

DISK_FILES = {
    "/static/docs.js": (STATIC / "docs.js", "text/javascript"),
    "/static/docs.css": (STATIC / "docs.css", "text/css"),
    "/static/vendor/pdfjs/pdf.min.mjs": (STATIC / "vendor" / "pdfjs" / "pdf.min.mjs", "text/javascript"),
    "/static/vendor/pdfjs/pdf.worker.min.mjs": (STATIC / "vendor" / "pdfjs" / "pdf.worker.min.mjs", "text/javascript"),
}

CSP_LISTENER = """
window.__vvCsp = [];
document.addEventListener('securitypolicyviolation', (e) => {
  window.__vvCsp.push(e.violatedDirective + ' ' + (e.blockedURI || ''));
});
"""

# window.vvPrint mock (contract C4). window.__printed collects print() requests; window.__vvPrintResult can
# override the print() result (e.g. {ok:false, error:"offline"}).
VVPRINT_MOCK = """
window.__printed = [];
window.__vvPrintSettings = {printer: "HP LaserJet", duplex: "simplex", color: true};
window.vvPrint = {
  listPrinters: async () => [
    {name: "HP LaserJet", displayName: "HP LaserJet", isDefault: true, status: "idle"},
    {name: "Office Color", displayName: "Office Color", isDefault: false, status: "offline"}],
  getSettings: async () => Object.assign({}, window.__vvPrintSettings),
  setSettings: async (s) => { Object.assign(window.__vvPrintSettings, s); return {ok: true}; },
  print: async (job) => { window.__printed.push(job); return window.__vvPrintResult || {ok: true}; },
  testPage: async () => ({ok: true}),
};
"""


class Failure(AssertionError):
    pass


def make_pdf(pages: int = 2) -> bytes:
    from PIL import Image, ImageDraw
    imgs = []
    for i in range(pages):
        im = Image.new("RGB", (595, 842), "white")
        d = ImageDraw.Draw(im)
        d.rectangle([40, 40, 555, 120], fill=(70, 110, 200) if i == 0 else (200, 110, 70))
        d.text((60, 70), f"Fake document - page {i + 1}", fill="white")
        for y in range(160, 800, 24):
            d.line([60, y, 535 - (y * 7) % 160, y], fill=(150, 150, 150), width=3)
        imgs.append(im)
    buf = io.BytesIO()
    imgs[0].save(buf, format="PDF", save_all=True, append_images=imgs[1:])
    return buf.getvalue()


SAMPLE_DOCS = [
    {"id": "d1", "title": "Tax return 2025", "name": "tax_return_2025.pdf", "type": "pdf", "pages": 2, "size": 182000,
     "uploaded": 1765700000, "last_used": 1765780000},
    {"id": "d2", "title": "Grocery list", "name": "groceries.docx", "type": "docx", "pages": 1, "size": 14200,
     "uploaded": 1765600000, "last_used": 1765600000},
    {"id": "d3", "title": "Household budget", "name": "budget.xlsx", "type": "xlsx", "pages": 3, "size": 52000,
     "uploaded": 1765500000, "last_used": 1765650000},
    {"id": "d4", "title": "Photo of the lease contract with a rather long title that has to wrap", "name": "lease.jpg",
     "type": "jpg", "pages": 1, "size": 2400000, "uploaded": 1765400000, "last_used": 1765400000},
]


class FakeDocs:
    """In-memory fake of the C1 /api/docs API. calls: [(method, path, body bytes)]."""

    def __init__(self):
        self.docs = [dict(d) for d in SAMPLE_DOCS]
        self.calls: list[tuple[str, str, bytes]] = []
        self.pdf = make_pdf(2)
        self.n = 10

    def _json(self, route, obj, status=200):
        route.fulfill(status=status, content_type="application/json", body=json.dumps(obj))

    def _doc(self, did):
        return next((d for d in self.docs if d["id"] == did), None)

    def handle(self, route):
        req = route.request
        u = urlsplit(req.url)
        path, method = u.path, req.method
        body = req.post_data_buffer or b""
        self.calls.append((method, path, body))
        if path == "/api/docs" and method == "GET":
            q = (parse_qs(u.query).get("q") or [""])[0].lower()
            sort = (parse_qs(u.query).get("sort") or ["recent"])[0]
            docs = [d for d in self.docs if q in d["title"].lower() or q in d["name"].lower()]
            docs.sort(key=(lambda d: d["title"].lower()) if sort == "name" else (lambda d: -d["last_used"]))
            return self._json(route, {"docs": docs, "used": sum(d["size"] for d in self.docs), "limit": 500 * 1024 * 1024})
        if path == "/api/docs" and method == "POST":
            m = re.search(rb'filename="([^"]+)"', body)
            name = m.group(1).decode() if m else "upload.pdf"
            self.n += 1
            doc = {"id": f"d{self.n}", "title": Path(name).stem.replace("_", " "), "name": name,
                   "type": Path(name).suffix.lstrip(".").lower() or "pdf", "pages": 2, "size": len(body),
                   "uploaded": 1765800000 + self.n, "last_used": 1765800000 + self.n}
            self.docs.append(doc)
            return self._json(route, {"doc": doc})
        if path == "/api/docs/pending" and method == "DELETE":  # card cancel/close drops a pending voice print
            return self._json(route, {"ok": True})
        if path == "/api/docs" and method == "DELETE":
            self.docs = []
            return self._json(route, {"ok": True})
        m = re.fullmatch(r"/api/docs/([^/]+)(?:/([a-z-]+))?", path)
        if not m:
            return self._json(route, {"error": "not found"}, 404)
        did, sub = m.group(1), m.group(2)
        doc = self._doc(did)
        if doc is None:
            return self._json(route, {"error": "not found"}, 404)
        if sub == "pdf" and method == "GET":
            return route.fulfill(status=200, content_type="application/pdf", body=self.pdf)
        if sub == "print-job" and method == "POST":
            opts = json.loads(body or b"{}")
            job = dict(opts, id="job1", doc_id=did, title=doc["title"], url="/api/docs/print/tok123")
            return self._json(route, {"job": job})
        if sub == "summary" and method == "POST":
            return self._json(route, {"summary": f"A short summary of {doc['title']}."})
        if sub == "ask" and method == "POST":
            return self._json(route, {"answer": "The answer is 42."})
        if sub is None and method == "PATCH":
            doc["title"] = json.loads(body)["title"]
            return self._json(route, {"doc": doc})
        if sub is None and method == "DELETE":
            self.docs.remove(doc)
            return self._json(route, {"ok": True})
        return self._json(route, {"error": "not found"}, 404)

    def seen(self, method, suffix):
        return [c for c in self.calls if c[0] == method and c[1].endswith(suffix)]


class Server:
    def __init__(self):
        self.proc = None
        self.lines: list[str] = []
        self.tmp = Path(tempfile.mkdtemp(prefix="vv-docs-ui-"))
        self.users = self.tmp / "users.json"
        self.data = self.tmp / "data"
        self.data.mkdir()

    def __enter__(self):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", PORT)) == 0:
                raise SystemExit(f"port {PORT} is already in use: stop the other scratch server first")
        env = {k: v for k, v in os.environ.items() if k not in ("VV_REAL_MUSIC", "VV_FAKE_MUSIC", "VV_FAKE_SAY_MUSIC")}
        env.update({"VV_TEST_PASSWORD": PASSWORD, "VV_DATA_DIR": str(self.data), "VV_USERS_FILE": str(self.users),
                    "PYTHONDONTWRITEBYTECODE": "1", "VV_FAKE_THINK_S": "0.3", "VV_FAKE_SPEAK_S": "0.5"})
        self.proc = subprocess.Popen([str(PY), "-I", str(FAKE_SERVER), str(PORT), str(self.users)], cwd=ROOT, env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        ready = threading.Event()

        def drain():
            for line in self.proc.stdout:
                self.lines.append(line.rstrip())
                if line.strip() == "ready":
                    ready.set()
        threading.Thread(target=drain, daemon=True).start()
        if not ready.wait(60):
            self.__exit__()
            raise SystemExit("scratch server did not start:\n" + "\n".join(self.lines[-20:]))
        return self

    def __exit__(self, *exc):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class Run:
    """One browser context (logged in) with the routes above. vvprint=True installs the window.vvPrint mock."""

    def __init__(self, browser, *, viewport=None, scale=1, dark=False, vvprint=False, phone=False):
        viewport = viewport or {"width": 1280, "height": 800}
        kw = {}
        if phone:
            kw = {"has_touch": True, "is_mobile": True,
                  "user_agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
                                "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"}
        self.ctx = browser.new_context(viewport=viewport, device_scale_factor=scale,
                                       color_scheme="dark" if dark else "light", **kw)
        self.ctx.add_init_script(CSP_LISTENER)
        if vvprint:
            self.ctx.add_init_script(VVPRINT_MOCK)
        self.api = FakeDocs()
        self.errors: list[str] = []
        self.console: list[str] = []
        self.blocked: list[str] = []
        self.ctx.route("**/*", self._route)
        self.page = self.ctx.new_page()
        self.page.on("console", lambda m: self.console.append(m.text) if m.type == "error" else None)
        self.page.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))
        self.login()

    def _route(self, route):
        u = route.request.url
        if not u.startswith(URL + "/"):
            if u.startswith(("data:", "blob:")):
                return route.continue_()
            self.blocked.append(u.split("?")[0])
            return route.abort()
        path = urlsplit(u).path
        if path in DISK_FILES:
            f, ctype = DISK_FILES[path]
            return route.fulfill(status=200, content_type=ctype, body=f.read_bytes())
        if path == "/api/docs" or path.startswith("/api/docs/"):
            return self.api.handle(route)
        if path == "/" and route.request.resource_type == "document":
            # The server's CSP has frame-src for YouTube only; docs.js prints through a hidden same-origin iframe.
            # Allow 'self' here until the server's CSP gets it (docs/handoff/docs-ui.md).
            resp = route.fetch()
            headers = dict(resp.headers)
            csp = headers.get("content-security-policy", "")
            headers["content-security-policy"] = csp.replace("frame-src ", "frame-src 'self' ", 1)
            return route.fulfill(response=resp, headers=headers)
        return route.continue_()

    def login(self):
        p = self.page
        p.goto(URL + "/login")
        p.fill("#username", "tester")
        p.fill("#password", PASSWORD)
        p.click("#loginBtn")
        p.wait_for_url(URL + "/", timeout=15000)
        p.wait_for_selector('#status[data-state="ready"]', state="attached", timeout=15000)

    def library(self):
        p = self.page
        p.evaluate("location.hash = '#/documents'")
        p.wait_for_selector("#vvdList li.vvd-item", timeout=10000)
        p.wait_for_timeout(200)

    def wait_js(self, expr: str, timeout: int = 8000):
        """Polls a JS expression with evaluate (wait_for_function would need 'unsafe-eval' under the page's CSP)."""
        for _ in range(max(1, timeout // 100)):
            if self.page.evaluate(expr):
                return
            self.page.wait_for_timeout(100)
        raise Failure(f"timed out waiting for: {expr}")

    def open_preview(self, did="d1"):
        self.page.click(f'#vvdList li.vvd-item[data-id="{did}"] .vvd-main')
        self.page.wait_for_selector('#vvdCanvas[data-rendered="1"]', state="attached", timeout=15000)

    def open_device_tab(self):
        p = self.page
        if not p.evaluate("document.getElementById('settings').open"):
            p.click("#settingsBtn")
        p.wait_for_selector("#settings[open]")
        p.click("#vvTab-device")
        p.wait_for_selector("#vvPane-device", state="visible")
        p.wait_for_timeout(300)

    def problems(self) -> list[str]:
        try:
            csp = self.page.evaluate("window.__vvCsp || []")
        except Exception:  # noqa: BLE001
            csp = []
        return self.errors + [f"CSP violation: {v}" for v in csp] + \
            [f"blocked external request: {u}" for u in sorted(set(self.blocked))]

    def close(self):
        self.ctx.close()


def launch(pw):
    return pw.chromium.launch(args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"])


# ---------------------------------------------------------------- screenshots

def main() -> int:
    from playwright.sync_api import sync_playwright
    SHOTS.mkdir(exist_ok=True)
    saved: list[str] = []
    problems: list[str] = []

    def shot(r, name):
        p = SHOTS / f"{name}.png"
        r.page.screenshot(path=str(p))
        saved.append(str(p))

    with Server(), sync_playwright() as pw:
        b = launch(pw)
        for tag, kw in (("desktop-light", {}), ("desktop-dark", {"dark": True}),
                        ("phone", {"viewport": {"width": 390, "height": 844}, "scale": 2, "phone": True}),
                        ("phone-dark", {"viewport": {"width": 390, "height": 844}, "scale": 2, "phone": True,
                                        "dark": True})):
            r = Run(b, vvprint=tag.startswith("desktop"), **kw)
            r.library()
            shot(r, f"library-{tag}")
            r.open_preview("d1")
            r.page.wait_for_timeout(300)
            shot(r, f"preview-{tag}")
            r.page.click("#vvdClose")
            r.page.click('#vvdList li.vvd-item[data-id="d1"] button[data-act="print"]')
            r.page.wait_for_selector("#vvDocsCard", timeout=5000)
            r.page.wait_for_timeout(200)
            shot(r, f"card-{tag}")
            r.page.click("#vvdCancel")
            r.page.evaluate("VVDocs.apply({type: 'docs', op: 'choose', candidates: %s})" % json.dumps(SAMPLE_DOCS[:3]))
            r.page.wait_for_selector("#vvDocsChoose", timeout=5000)
            shot(r, f"choose-{tag}")
            r.page.keyboard.press("Escape")
            r.page.evaluate("document.getElementById('vvDocsChoose') && document.getElementById('vvDocsChoose').remove()")
            if tag.startswith("desktop"):
                r.open_device_tab()
                r.page.wait_for_selector("#vvPrinterSection", timeout=5000)
                r.page.locator("#vvPrinterSection").scroll_into_view_if_needed()
                shot(r, f"printer-settings-{tag}")
            problems += [f"{tag}: {x}" for x in r.problems()]
            if r.console:
                print(f"{tag} console errors (not fatal):", *sorted(set(r.console)), sep="\n  ")
            r.close()
        b.close()
    print("screenshots:", *saved, sep="\n  ")
    if problems:
        print("PROBLEMS:", *problems, sep="\n  ")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
