"""Printing at 7-ELEVEN, page side (cloudprint.js, library page) in headless Chromium: the guided flow on a desktop and on
a phone, wrong codes, several parts, the confidential warning, the user's QR picture, reminders. The server is the
fake-model scratch server of scripts/docs_screens.py on port 7877; /api/cloudprint (contract C1) is the small fake below.

Nothing here contacts 7-ELEVEN: every request that is not to the scratch server is blocked and fails the test, and the
link to their page is only checked by its address, never followed.

    flock /workspace/.locks/e2e.lock .venv/bin/python -m pytest -q tests/test_cloudprint_ui_browser.py

Screenshots (git-ignored) into run/shots: run this file as a script, under the same lock.
"""
import importlib.util
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parent.parent
pw_api = pytest.importorskip("playwright.sync_api")


def _docs_screens():
    """A private copy of the harness module, so that its port is ours and other test files keep theirs."""
    spec = importlib.util.spec_from_file_location("docs_screens_cloudprint", ROOT / "scripts" / "docs_screens.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.PORT, mod.URL = 7877, "http://127.0.0.1:7877"
    return mod


ds = _docs_screens()
UPLOAD, LOOKUP = "https://print.ibon.com.tw/ibonprinter", "https://print.ibon.com.tw/pickupSearch"
HOUR = 3600
DESKTOP = {}
PHONE = {"viewport": {"width": 360, "height": 740}, "scale": 2, "phone": True}
DOC = ds.SAMPLE_DOCS[0]


class FakeCloudPrint:
    """In-memory fake of /api/cloudprint (contract C1). calls: [(method, path, body bytes)]."""

    def __init__(self, *, consent=True, parts=1, warnings=(), notes=(), codes=()):
        self.consent, self.parts, self.warnings, self.notes = consent, parts, list(warnings), list(notes)
        self.codes = [dict(c) for c in codes]
        self.calls, self.jobs, self.n = [], {}, 0
        self.pdf = ds.make_pdf(1)
        self.fail = {}      # "POST codes" -> (status, code): answer the next such request with this error

    def job(self, doc_id="d1", title="Tax return 2025", pages=3, **kw):
        self.n += 1
        jid = f"j{self.n}"
        name = re.sub(r"[^\w ]", "", title)
        files = [{"n": i + 1, "name": f"{name}.pdf" if self.parts == 1 else f"{name} ({i + 1}-{self.parts}).pdf", "pages": pages,
                  "size": 1_234_567, "url": f"/api/cloudprint/jobs/{jid}/files/{i + 1}"} for i in range(self.parts)]
        total = pages * self.parts
        job = {"id": jid, "doc_id": doc_id, "title": title, "provider": "ibon-guided", "files": files, "pages": total,
               "cost": {"bw": 3 * total, "color": 10 * total, "currency": "TWD"}, "color": None, "copies": 1, "notes": self.notes,
               "warnings": self.warnings, "created": time.time(), "upload_url": UPLOAD, "lookup_url": LOOKUP, **kw}
        self.jobs[jid] = job
        return job

    def pickup(self, code, job=None, *, left=72 * HOUR - 60, source="typed", **kw):
        self.n += 1
        cid, now = f"c{self.n}", time.time()
        return {"id": cid, "code": code, "title": job["title"] if job else None, "doc_id": job["doc_id"] if job else None,
                "pages": job["pages"] if job else 0, "cost": job["cost"] if job else None, "added": now, "expires": now + left,
                "source": source, "check": not re.fullmatch(r"\d{10}", code), "has_qr": False, "expires_known": job is not None,
                "part": 1 if job else None, "parts": len(job["files"]) if job else 0,
                "qr_url": f"/api/cloudprint/codes/{cid}/qr", "reminded": [], **kw}

    def handle(self, route):
        req = route.request
        path, method = urlsplit(req.url).path.removeprefix("/api/cloudprint/"), req.method
        body = req.post_data_buffer or b""
        self.calls.append((method, path, body))

        def answer(obj, status=200):
            route.fulfill(status=status, content_type="application/json", body=json.dumps(obj))

        def error(status, code):
            answer({"error": f"internal text for {code}", "code": code}, status)
        if (method, path.split("/")[0]) in self.fail:
            return error(*self.fail.pop((method, path.split("/")[0])))
        data = json.loads(body) if body.startswith(b"{") else {}
        if path == "info":
            return answer({"facts": {}, "consent": self.consent})
        if (method, path) == ("POST", "consent"):
            self.consent = data.get("agree") is True
            return answer({"ok": True})
        if (method, path) == ("POST", "jobs"):
            if not self.consent:
                return error(403, "consent_needed")
            doc = next(d for d in ds.SAMPLE_DOCS if d["id"] == data["doc_id"])
            return answer({"job": self.job(doc["id"], doc["title"], doc["pages"])})
        if m := re.fullmatch(r"jobs/(\w+)/files/(\d+)", path):
            return route.fulfill(status=200, content_type="application/pdf", body=self.pdf,
                                 headers={"Content-Disposition": 'attachment; filename="doc.pdf"'})
        if re.fullmatch(r"jobs/\w+/opened", path) and method == "POST":
            return answer({"ok": True})
        if (method, path) == ("GET", "codes"):
            return answer({"codes": self.codes[::-1]})
        clean = re.sub(r"[\s-]", "", str(data.get("code", ""))).upper()
        if method in ("POST", "PATCH") and "code" in data and not re.fullmatch(r"[0-9A-Z]{6,10}", clean):
            return error(400, "bad_code")
        if (method, path) == ("POST", "codes"):
            p = next((c for c in self.codes if c["code"] == clean), None)     # the same code again: the same entry
            if p is None:
                p = self.pickup(clean, self.jobs.get(data.get("job_id")))
                self.codes.append(p)
            return answer({"code": p})
        m = re.fullmatch(r"codes/(\w+)(?:/(qr|reminded))?", path)
        p = m and next((c for c in self.codes if c["id"] == m[1]), None)
        if not p:
            return error(404, "not_found")
        if m[2] == "qr" and method == "POST":
            p["has_qr"] = True
            return answer({"code": p})
        if m[2] == "qr":
            return route.fulfill(status=200, content_type="image/png", body=qr_like_png())
        if m[2] == "reminded":
            first = data["mark"] not in p["reminded"]
            p["reminded"] += [data["mark"]] if first else []
            return answer({"first": first})
        if method == "PATCH":
            p.update(code=clean, check=not re.fullmatch(r"\d{10}", clean))
            return answer({"code": p})
        if method == "DELETE":
            self.codes.remove(p)
            return answer({"ok": True})
        return error(404, "not_found")

    def seen(self, method, pattern):
        return [c for c in self.calls if c[0] == method and re.fullmatch(pattern, c[1])]


def qr_like_png() -> bytes:
    """A black and white test picture (no real QR code)."""
    import io

    from PIL import Image, ImageDraw
    im = Image.new("RGB", (210, 210), "white")
    d = ImageDraw.Draw(im)
    for y in range(21):
        for x in range(21):
            if (x * 7 + y * 13 + x * y) % 3 == 0:
                d.rectangle([x * 10, y * 10, x * 10 + 9, y * 10 + 9], fill="black")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


SHARE_MOCK = """
window.__shared = [];
Object.defineProperty(Navigator.prototype, 'canShare', {configurable: true, value: (d) => !!(d && d.files && d.files.length)});
Object.defineProperty(Navigator.prototype, 'share', {configurable: true, value: async (d) => {
  if (window.__shareError) throw new DOMException('test', window.__shareError);
  window.__shared.push({name: d.files[0].name, type: d.files[0].type, size: d.files[0].size, active: navigator.userActivation.isActive});
}});
"""


class Run(ds.Run):
    """ds.Run plus our two static files, the fake above, /api/turn answers and (office=True) the office editor's hook."""

    def __init__(self, browser, cp=None, *, lang="en", office=False, phone=False, **kw):
        self.cp, self.office, self.turns, self.hosts = cp or FakeCloudPrint(), office, [], set()

        class Context:   # new_context() with our start scripts
            @staticmethod
            def new_context(**ckw):
                ctx = browser.new_context(accept_downloads=True, timezone_id="Asia/Taipei", **ckw)
                ctx.add_init_script(f"try {{ localStorage.setItem('vv.settings.v1', JSON.stringify({{uiLang: '{lang}'}})); }} catch (e) {{}}")
                ctx.add_init_script("window.__clipboard = []; Object.defineProperty(navigator, 'clipboard', {value: {"
                                    "writeText: async (t) => { window.__clipboard.push(t); }}});")
                if phone:
                    ctx.add_init_script(SHARE_MOCK)
                if office:
                    ctx.add_init_script("window.__edited = []; window.VVEditDoc = (d) => window.__edited.push(d.id);")
                ctx.on("request", lambda r: self.hosts.add(urlsplit(r.url).netloc) if r.url.startswith("http") else None)
                return ctx
        super().__init__(Context, phone=phone, **kw)

    def _route(self, route):
        path = urlsplit(route.request.url).path
        if route.request.url.startswith(ds.URL + "/"):
            if path in ("/static/cloudprint.js", "/static/cloudprint.css"):
                f = ROOT / path.lstrip("/")
                return route.fulfill(status=200, content_type="text/css" if f.suffix == ".css" else "text/javascript", body=f.read_bytes())
            if path.startswith("/api/cloudprint/"):
                return self.cp.handle(route)
            if path == "/api/health" and self.office:
                resp = route.fetch()
                return route.fulfill(response=resp, json={**resp.json(), "office": True})
            if path == "/api/turn" and self.turns:
                events = self.turns.pop(0)
                return route.fulfill(status=200, content_type="application/x-ndjson", body="".join(json.dumps(e) + "\n" for e in events))
        return super()._route(route)

    def say(self, text, *actions, reply="All right."):
        """A typed turn whose answer carries these cloudprint actions."""
        self.turns.append([{"type": "transcript", "text": text, "language": "English"},
                           *({"type": "command", "kind": "cloudprint", "action": {"type": "cloudprint", **a}} for a in actions),
                           {"type": "delta", "text": reply}, {"type": "done", "text": reply, "timings": {}}])
        self.page.fill("#textInput", text)
        self.page.click("#sendBtn")
        self.wait_js("!document.querySelector('.msg.pending') && document.querySelector('#log .msg.bot:last-of-type')")
        self.page.wait_for_timeout(150)

    def print_from_library(self, did="d1"):
        self.library()
        self.page.click(f'#vvdList li[data-id="{did}"] button[data-act="seven"]')

    def count(self, sel):
        return self.page.evaluate("s => document.querySelectorAll(s).length", sel)

    def width_ok(self):
        """No horizontal scroll, neither on the page nor in the chat."""
        w = self.page.evaluate("""() => { const d = document.documentElement, l = document.getElementById('log');
            return [d.scrollWidth - d.clientWidth, l.scrollWidth - l.clientWidth,
              ...[...document.querySelectorAll('.vvcp *')].filter((e) => !e.closest('.sr-only') && e.getClientRects().length
                && e.getBoundingClientRect().right > d.clientWidth + 0.5).map((e) => e.className || e.tagName)]; }""")
        assert w == [0, 0], w

    def touch_ok(self):
        small = self.page.evaluate("""() => [...document.querySelectorAll('.vvcp button, .vvcp a, .vvcp input:not([hidden]), .vvcp summary')]
            .filter((e) => e.getClientRects().length && e.getBoundingClientRect().height < 43.5).map((e) => e.outerHTML.slice(0, 80))""")
        assert not small, small

    def no_follow(self):
        """Clicks on links to other sites do everything except opening the page."""
        self.page.evaluate("""() => document.addEventListener('click', (e) => { const a = e.target.closest('a[target=_blank]');
            if (a) { e.preventDefault(); (window.__opened = window.__opened || []).push(a.href); } })""")


@pytest.fixture(scope="module")
def browser():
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

    def make(cp=None, **kw):
        runs.append(Run(browser, cp, **kw))
        return runs[-1]
    yield make
    for r in runs:
        probs, hosts = r.problems(), r.hosts
        r.close()
        assert not probs, probs
        assert hosts == {urlsplit(ds.URL).netloc}, hosts   # no request to any other host, 7-ELEVEN's included


CARD = "#log .vvcp"


@pytest.mark.parametrize("kw", [DESKTOP, PHONE], ids=["desktop", "phone"])
def test_whole_way(run, kw):
    """Library button -> consent -> guide -> file -> code -> code card -> list -> delete."""
    r = run(FakeCloudPrint(consent=False), **kw)
    p = r.page
    r.no_follow()
    r.print_from_library()
    p.wait_for_selector(f"{CARD}.vvcp-consent")
    assert p.evaluate("location.hash") in ("", "#/", "#/home")
    assert not r.cp.seen("POST", "consent")      # nothing is agreed to by itself
    r.width_ok(); r.touch_ok()
    p.click(f'{CARD} button[data-f="agree"]')
    p.wait_for_selector(f"{CARD}.vvcp-guide")
    assert json.loads(r.cp.seen("POST", "consent")[0][2]) == {"agree": True}
    text = p.inner_text(CARD)
    for part in ("Tax return 2025", "2 pages", "NT$6", "NT$20", "新增檔案", "確認上傳", "開放ibon下載權限", "取件編號"):
        assert part in text, part
    assert r.count(f"{CARD} .vvcp-step") == 3 and "uploaded" not in text.lower() and "printed" not in text.lower()
    r.width_ok(); r.touch_ok()
    # 1. the file
    if kw is PHONE:
        r.wait_js("document.querySelector('.vvcp-guide [data-f=share1]')")
        p.wait_for_timeout(300)                  # the file is fetched ahead of the tap
        p.tap(f'{CARD} [data-f="share1"]')
        r.wait_js("window.__shared.length === 1")
        shared = p.evaluate("window.__shared[0]")
        assert shared == {"name": "Tax return 2025.pdf", "type": "application/pdf", "size": len(r.cp.pdf), "active": True}
    else:
        assert r.count(f'{CARD} [data-f="share1"]') == 0
        assert r.count(f'{CARD} [data-f="dl1"].vvcp-dl') == 1
    with p.expect_download() as dl:
        p.click(f'{CARD} [data-f="dl1"]')
    assert dl.value.url.endswith("/api/cloudprint/jobs/j1/files/1")
    r.wait_js("document.querySelector('.vvcp-guide').dataset.now === '2'")
    handed = len(r.cp.seen("POST", "jobs/j1/opened"))
    assert handed == (2 if kw is PHONE else 1)
    # 2. their page: only the address is checked
    link = p.locator(f"{CARD} a.vvcp-open")
    assert link.get_attribute("href") == UPLOAD and link.get_attribute("target") == "_blank"
    assert link.get_attribute("rel") == "noopener noreferrer"
    link.click()
    assert p.evaluate("window.__opened") == [UPLOAD]
    r.wait_js("document.querySelector('.vvcp-guide').dataset.now === '3'")
    p.wait_for_timeout(100)
    assert len(r.cp.seen("POST", "jobs/j1/opened")) == handed + 1
    # 3. back on this page: the code field has the focus and is in sight
    assert p.evaluate("document.activeElement.className") != "vvcp-input"
    p.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    assert p.evaluate("document.activeElement.className") == "vvcp-input"
    box = p.locator(f"{CARD} .vvcp-input").bounding_box()
    assert 0 <= box["y"] and box["y"] + box["height"] <= p.viewport_size["height"]
    p.keyboard.type("123 456-7890")
    p.keyboard.press("Enter")
    p.wait_for_selector(f"{CARD}.vvcp-code")
    sent = json.loads(r.cp.seen("POST", "codes")[0][2])
    assert sent["job_id"] == "j1"
    assert r.count(CARD) == 1 and r.count(".vvcp-guide") == 0       # the guide turned into the code card
    assert p.get_attribute(f"{CARD} .vvcp-big .vvcp-code", "data-code") == "1234567890"
    assert p.locator(f"{CARD} .vvcp-big .vvcp-grp").all_inner_texts() == ["123", "456", "7890"]
    assert r.count(f"{CARD} .vvcp-check") == 0
    assert "Valid until about" in p.inner_text(CARD) and "2 d 23 h" in p.inner_text(CARD)
    r.width_ok(); r.touch_ok()
    p.click(f'{CARD} [data-f="copy"]')
    r.wait_js("window.__clipboard.length === 1")
    assert p.evaluate("window.__clipboard[0]") == "1234567890"
    assert "Copied" in p.inner_text(CARD)
    p.click(f"{CARD} summary")
    assert "代碼輸入/掃描" in p.inner_text(CARD)
    assert p.get_attribute(f"{CARD} .vvcp-foot a", "href") == LOOKUP
    # the list, and from there the code's own card (the one that is already in the chat moves there)
    r.say("show my pickup codes", {"op": "list", "codes": r.cp.codes})
    r.width_ok(); r.touch_ok()
    p.click(".vvcp-list-x, .vvcp-citem")
    r.wait_js("document.querySelectorAll('#log .vvcp-code.vvcp').length === 1")
    p.click('.vvcp.vvcp-code [data-f="del"]')
    assert not r.cp.seen("DELETE", ".*")
    r.width_ok()
    p.click('.vvcp.vvcp-code [data-f="keep"]')
    p.click('.vvcp.vvcp-code [data-f="del"]')
    p.click('.vvcp.vvcp-code [data-f="delyes"]')
    r.wait_js("document.querySelector('.vvcp-note')")
    r.wait_js("!document.querySelector('#log [data-code]')")        # no card shows the code any more
    assert len(r.cp.seen("DELETE", r"codes/\w+")) == 1 and r.cp.codes == []
    assert "no pickup codes" in p.inner_text("#log")


def test_wrong_code_and_change(run):
    r = run()
    p = r.page
    r.print_from_library()
    p.wait_for_selector(f"{CARD}.vvcp-guide")
    p.click(f"{CARD} .vvcp-save")
    assert "enter the pickup code first" in p.inner_text(f"{CARD} .vvcp-err") and not r.cp.seen("POST", "codes")
    p.fill(f"{CARD} .vvcp-input", "12")
    p.click(f"{CARD} .vvcp-save")
    r.wait_js("document.querySelector('.vvcp-err').textContent.includes('6 to 10')")
    assert "internal text" not in p.inner_text(CARD)
    assert p.input_value(f"{CARD} .vvcp-input") == "12"      # the text stays for a correction
    r.cp.fail[("POST", "codes")] = (429, "")
    p.fill(f"{CARD} .vvcp-input", "ab12-cd")
    assert p.locator(f"{CARD} .vvcp-err").is_hidden()
    p.click(f"{CARD} .vvcp-save")
    r.wait_js("document.querySelector('.vvcp-err').textContent.includes('wait a moment')")
    p.click(f"{CARD} .vvcp-save")
    p.wait_for_selector(f"{CARD}.vvcp-code")
    assert p.get_attribute(f"{CARD} .vvcp-big .vvcp-code", "data-code") == "AB12CD"
    assert "compare" in p.inner_text(f"{CARD} .vvcp-check")
    p.click(f'{CARD} [data-f="change"]')
    assert p.input_value(f"{CARD} .vvcp-input") == "AB12CD"
    p.fill(f"{CARD} .vvcp-input", "987 654 3210")
    p.keyboard.press("Enter")
    r.wait_js("document.querySelector('.vvcp-big .vvcp-code')?.dataset.code === '9876543210'")
    assert r.count(f"{CARD} .vvcp-check") == 0 and len(r.cp.seen("PATCH", r"codes/\w+")) == 1


def test_parts_and_warning(run):
    r = run(FakeCloudPrint(parts=2, warnings=["confidential"], notes=["split"]), **PHONE)
    p = r.page
    r.print_from_library()
    p.wait_for_selector(f"{CARD}.vvcp-guide")
    assert r.count(f"{CARD} .vvcp-file") == 2 and "2 parts" in p.inner_text(CARD)
    assert "private document" in p.inner_text(f"{CARD} .vvcp-warn")
    assert "Pickup code 1 of 2" in p.inner_text(f"{CARD} .vvcp-form")
    r.width_ok(); r.touch_ok()
    p.fill(f"{CARD} .vvcp-input", "1111111111")
    p.click(f"{CARD} .vvcp-save")
    r.wait_js("document.querySelector('.vvcp-guide .vvcp-form').innerText.includes('2 of 2')")
    assert r.count(".vvcp.vvcp-code") == 1 and p.input_value(".vvcp-guide .vvcp-input") == ""
    p.fill(f"{CARD} .vvcp-input", "111 111 1111")                 # the first code again: not taken for the second part
    p.click(f"{CARD} .vvcp-save")
    r.wait_js("document.querySelector('.vvcp-guide .vvcp-err').textContent.includes('already')")
    # the second one is spoken: the guide becomes its card, below the answer
    job = next(iter(r.cp.jobs.values()))
    code = r.cp.pickup("2222222222", job, source="spoken")
    r.cp.codes.append(code)
    r.say("the pickup code is 2222222222", {"op": "code", "code": code}, reply="The code is 2 2 2 2.")
    assert r.count(".vvcp-guide") == 0 and r.count(".vvcp.vvcp-code") == 2
    assert "what I heard" in p.inner_text("#log > li:last-child .vvcp-check")


def test_voice_actions(run):
    """Cards from the turn stream: preparing turns into the guide, questions disappear when answered, one card per code."""
    r = run()
    p = r.page
    job = r.cp.job("d9", "季報")
    r.say("print it at 7-11", {"op": "choose", "candidates": ds.SAMPLE_DOCS[:3]})
    assert r.count(".vvcp-choose .vvcp-item") == 3
    r.say("the second one", {"op": "preparing", "title": "季報"}, {"op": "guide", "job": job}, reply="Download the file, then upload it.")
    assert r.count(CARD) == 1 and r.count(".vvcp-guide") == 1
    body = p.evaluate("[...document.querySelector('.vvcp-guide').closest('li').children].map((e) => e.className.split(' ')[0])")
    assert body[:2] == ["body", "vvcp"]
    # the start of the card is in sight although more text came after it
    assert p.evaluate("""() => { const l = document.getElementById('log').getBoundingClientRect(), c = document.querySelector('.vvcp-guide').getBoundingClientRect();
        return c.top >= l.top - 1 && c.top < l.bottom - 100; }""")
    r.say("enter the code", {"op": "ask_code"})
    assert r.count(CARD) == 1 and p.evaluate("document.activeElement.className") == "vvcp-input"
    code = r.cp.pickup("1234567890", job, source="spoken")
    r.cp.codes.append(code)
    r.say("the code is 1234567890", {"op": "code", "code": code})
    assert r.count(".vvcp-guide") == 0 and r.count(".vvcp.vvcp-code") == 1
    r.say("show the code", {"op": "code", "code": code})
    assert r.count(".vvcp.vvcp-code") == 1 and r.count("#log > li:last-child .vvcp.vvcp-code") == 1
    r.say("delete the code", {"op": "delete_confirm", "code": code})
    assert r.count(".vvcp-delete") == 1
    r.say("yes", {"op": "deleted", "id": code["id"]})
    assert r.count(".vvcp-delete") == 0 and r.count("[data-code]") == 0
    r.say("how do I print there", {"op": "steps"})
    assert "ibon文件下載列印" in p.inner_text(".vvcp-steps-x, .vvcp.vvcp-steps")
    r.say("enter the code", {"op": "ask_code"})
    p.fill(".vvcp-ask .vvcp-input", "5556667778")
    p.click(".vvcp-ask .vvcp-save")
    p.wait_for_selector('[data-code="5556667778"]')
    assert json.loads(r.cp.seen("POST", "codes")[0][2])["job_id"] is None
    r.say("print the contract", {"op": "preparing", "title": "合約"}, reply="That didn't work.")
    assert r.count(".vvcp-preparing") == 0                   # nothing spins on after the turn
    r.say("print it at 7-11", {"op": "consent"})
    r.turns.append([{"type": "transcript", "text": "yes", "language": "English"},
                    {"type": "command", "kind": "cloudprint", "action": {"type": "cloudprint", "op": "guide", "job": job}},
                    {"type": "done", "text": "Here is the file.", "timings": {}}])
    p.click('.vvcp-consent [data-f="agree"]')                # the tap answers the assistant's question
    p.wait_for_selector(".vvcp-guide")
    assert r.count(".vvcp-consent") == 0 and len(r.cp.seen("POST", "consent")) == 1


def test_qr_picture(run, tmp_path):
    cp = FakeCloudPrint()
    r = run(cp, **PHONE)
    p = r.page
    cp.codes.append(cp.pickup("1234567890", cp.job()))
    r.say("show my code", {"op": "code", "code": cp.codes[0]})
    assert r.count(f"{CARD} img") == 0 and r.count(f"{CARD} canvas") == 0 and r.count(f"{CARD} svg") == 0   # no QR code of our own
    p.click(f'{CARD} [data-f="qradd"]')
    r.touch_ok()
    bad = tmp_path / "notes.txt"
    bad.write_text("no picture")
    p.set_input_files(f"{CARD} .vvcp-qr-file", str(bad))
    r.wait_js("document.querySelector('.vvcp .vvcp-err').textContent.includes('PNG or JPG')")
    good = tmp_path / "shot.png"
    good.write_bytes(qr_like_png())
    p.set_input_files(f"{CARD} .vvcp-qr-file", str(good))
    p.wait_for_selector(f"{CARD} .vvcp-qr-btn img")
    posted = cp.seen("POST", r"codes/\w+/qr")
    assert len(posted) == 1 and b'name="file"; filename="shot.png"' in posted[0][2]
    p.click(f"{CARD} .vvcp-qr-btn")
    p.wait_for_selector(".vvcp-qr-large img")
    assert p.locator(".vvcp-qr-large img").bounding_box()["width"] > 300
    p.keyboard.press("Escape")
    assert r.count(".vvcp-qr-large") == 0 and p.evaluate("document.activeElement.className") == "vvcp-qr-btn"


def test_paste_qr_picture(run):
    cp = FakeCloudPrint()
    r = run(cp)
    cp.codes.append(cp.pickup("1234567890", cp.job()))
    r.say("show my code", {"op": "code", "code": cp.codes[0]})
    paste = """(b) => { const d = new DataTransfer(); d.items.add(new File([Uint8Array.from(b)], 'p.png', {type: 'image/png'}));
        document.dispatchEvent(new ClipboardEvent('paste', {clipboardData: d, bubbles: true})); }"""
    r.page.evaluate(paste, list(qr_like_png()))
    r.page.wait_for_timeout(200)
    assert not cp.seen("POST", r"codes/\w+/qr")              # only while the user is adding a picture
    r.page.click(f'{CARD} [data-f="qradd"]')
    r.page.evaluate(paste, list(qr_like_png()))
    r.page.wait_for_selector(f"{CARD} .vvcp-qr-btn img")
    assert len(cp.seen("POST", r"codes/\w+/qr")) == 1


def test_reminder_shown_once(run):
    cp = FakeCloudPrint()
    job = cp.job()
    cp.codes = [cp.pickup("1234567890", job, left=11.5 * HOUR), cp.pickup("2222222222", job, left=40 * HOUR)]
    r = run(cp)
    p = r.page
    p.wait_for_selector(".vvcp-remind")
    assert "123 456 7890" in p.inner_text("#vvcpToast") and "11 h" in p.inner_text("#vvcpToast")
    assert r.count(".vvcp-remind") == 1
    marks = cp.seen("POST", r"codes/\w+/reminded")
    assert [json.loads(c[2]) for c in marks] == [{"mark": "12h"}]
    for _ in range(2):                                       # the tab is visible again: asked again, shown no more
        p.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        p.wait_for_timeout(200)
    p.reload()
    p.wait_for_selector('#status[data-state="ready"]', state="attached")
    p.wait_for_timeout(500)
    assert r.count(".vvcp-remind") == 0 and len(cp.seen("POST", r"codes/\w+/reminded")) == 1
    # another tab was faster: nothing is shown here
    cp.codes[0]["expires"] = time.time() + 1.5 * HOUR
    cp.codes[0]["reminded"] = ["12h"]
    shown = cp.codes[0]
    cp.codes = [dict(shown), cp.codes[1]]
    cp.codes[0]["reminded"] = []
    orig = cp.handle

    def second_tab(route):
        if route.request.url.endswith("/reminded"):
            cp.calls.append(("POST", "asked", b""))
            return route.fulfill(status=200, content_type="application/json", body='{"first": false}')
        return orig(route)
    cp.handle = second_tab
    p.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    p.wait_for_timeout(400)
    assert len(cp.seen("POST", "asked")) == 1 and r.count(".vvcp-remind") == 0


def test_share_needs_a_second_tap_or_fails(run):
    r = run(**PHONE)
    p = r.page
    r.print_from_library()
    p.wait_for_selector(f"{CARD}.vvcp-guide")
    p.wait_for_timeout(300)
    p.evaluate("window.__shareError = 'NotAllowedError'")
    p.tap(f'{CARD} [data-f="share1"]')
    r.wait_js("document.querySelector('.vvcp-status').textContent.includes('once more')")
    p.evaluate("window.__shareError = 'AbortError'")          # the user closed the share sheet: no message
    p.tap(f'{CARD} [data-f="share1"]')
    p.wait_for_timeout(200)
    assert p.locator(f"{CARD} .vvcp-err").is_hidden()
    p.evaluate("window.__shareError = 'DataError'")
    p.tap(f'{CARD} [data-f="share1"]')
    r.wait_js("document.querySelector('.vvcp-err').textContent.includes('use Download')")


def test_library_row(run):
    r = run(office=True, **PHONE)
    p = r.page
    r.library()
    r.wait_js("document.querySelectorAll('#vvdList [data-act=edit]').length === 2")
    ids = p.eval_on_selector_all("#vvdList [data-act=edit]", "b => b.map((e) => e.closest('li').dataset.id)")
    assert ids == ["d3", "d2"] and r.count("#vvdList [data-act=seven]") == 4       # xlsx and docx; 7-ELEVEN for all
    row = p.locator('#vvdList li[data-id="d3"] .vvd-acts')
    visible = row.locator("button:visible")
    assert visible.count() == 4 and row.bounding_box()["height"] < 60              # one row on a 360 px phone
    assert all(visible.nth(i).bounding_box()["height"] >= 44 for i in range(4))
    row.locator(".vvd-more").click()
    assert visible.count() == 9
    assert p.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth") == 0
    row.locator('[data-act="edit"]').click()
    assert p.evaluate("window.__edited") == ["d3"] and p.evaluate("location.hash") in ("", "#/", "#/home")
    r2 = run()                                                                    # no editor on this server: no button
    r2.library()
    r2.page.wait_for_timeout(300)
    assert r2.count("#vvdList [data-act=edit]") == 0 and r2.count("#vvdList [data-act=seven]") == 4


def test_errors_and_retry(run):
    r = run()
    p = r.page
    r.cp.fail[("POST", "jobs")] = (422, "not_printable")
    r.print_from_library()
    p.wait_for_selector(f"{CARD}.vvcp-problem")
    assert "can't be turned into a PDF" in p.inner_text(CARD)
    p.click(f'{CARD} [data-f="retry"]')
    p.wait_for_selector(f"{CARD}.vvcp-guide")
    p.evaluate("VVI18n.setLang('zh')")                       # cards follow the interface language
    assert "輸入取件編號" in p.inner_text(CARD) and "下載 PDF" in p.inner_text(CARD)
