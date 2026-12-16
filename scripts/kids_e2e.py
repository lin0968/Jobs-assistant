"""Drawing pad and Kids mode end to end in the real page with the real server code (fake models), with a finger.

Starts tests/ui_v3_fake_server.py on a scratch port and walks through both features at tablet, phone and desktop size:
draw by text, colour with the fill tool, paint with a finger, undo, redo, turn the tablet, set a PIN, add a child, enter
Kids mode, tap a picture, try to get out (requests, addresses, a second tab, a new login), leave with the PIN.
Screenshots: screenshots/kids-<view>-<step>.png. Any console error, page error or failed check ends with status 1.

    PLAYWRIGHT_BROWSERS_PATH=... flock /workspace/.locks/e2e.lock .venv/bin/python -I scripts/kids_e2e.py [--only tablet,phone]
    --url https://... --user NAME (password in VV_TEST_PASSWORD): against a running test instance instead
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ui_v3_screens as v3  # noqa: E402

PORT = int(os.environ.get("VV_KIDS_PORT", "7880"))
assert 7871 <= PORT <= 7899, "scratch port only (7870 is live)"
v3.PORT, v3.URL = PORT, f"http://127.0.0.1:{PORT}"
SHOTS = v3.ROOT / "screenshots"
PIN = "2580"
VIEWS = {  # name: (width, height, scale, touch)
    "tablet": (1024, 768, 2, True), "tablet-portrait": (768, 1024, 2, True),
    "phone": (390, 844, 3, True), "phone-landscape": (844, 390, 3, True), "desktop": (1440, 900, 1, False)}
REFUSED = ["GET /api/docs", "GET /api/history", "GET /api/memory", "GET /api/me", "POST /api/logout", "POST /api/report",
           "POST /api/kids/profiles", "POST /api/kids/pin", "GET /api/docs/", "GET //api/docs", "DELETE /api/memory",
           "GET /office/browser/dist/cool.html", "PATCH /api/docs/0123456789abcdef", "GET /api/history/export"]

# counts pixels of a pad layer: {n: painted, total, colours: {hex: n}}
LAYER = """(name) => { const c = document.querySelector('.pad-l-' + name); const x = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
  let n = 0; const cols = {}; for (let i = 0; i < x.length; i += 4) if (x[i + 3] > 128) { n++; if (i % 16 === 0) {
  const k = '#' + [x[i], x[i + 1], x[i + 2]].map((v) => v.toString(16).padStart(2, '0')).join(''); cols[k] = (cols[k] || 0) + 1; } }
  return { n, total: x.length / 4, cols }; }"""


class Fail(Exception):
    pass


def check(ok, what):
    if not ok:
        raise Fail(what)
    print(f"    ok  {what}", flush=True)


class Run:
    def __init__(self, browser, view, url, user, password):
        self.view, self.url, self.user, self.password = view, url, user, password
        w, h, scale, self.touch = VIEWS[view]
        self.ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=scale, has_touch=self.touch,
                                       is_mobile=self.touch, permissions=["microphone"], locale="en-US")
        self.errors: list[str] = []
        self.page = self.new_page()

    def new_page(self):
        p = self.ctx.new_page()
        p.on("console", lambda m: self.errors.append(f"console: {m.text}") if m.type == "error" and "403" not in m.text else None)
        p.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))
        return p

    def shot(self, name):
        SHOTS.mkdir(exist_ok=True)
        self.page.screenshot(path=str(SHOTS / f"kids-{self.view}-{name}.png"))

    def press(self, sel):
        loc = self.page.locator(sel).first
        loc.wait_for(state="visible", timeout=8000)
        loc.tap() if self.touch else loc.click()

    def tap_at(self, x, y):
        self.page.touchscreen.tap(x, y) if self.touch else self.page.mouse.click(x, y)

    def drag(self, pts):
        """One finger (or the mouse) along the points, with the browser's own touch events."""
        if not self.touch:
            m = self.page.mouse
            m.move(*pts[0]); m.down()
            for x, y in pts[1:]:
                m.move(x, y, steps=3)
            m.up()
            return
        cdp = self.ctx.new_cdp_session(self.page)
        touch = lambda kind, p: cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": p[0], "y": p[1], "id": 1}] if p else []})  # noqa: E731
        touch("touchStart", pts[0])
        for a, b in zip(pts, pts[1:]):
            for i in range(1, 5):
                touch("touchMove", (a[0] + (b[0] - a[0]) * i / 4, a[1] + (b[1] - a[1]) * i / 4))
        touch("touchEnd", None)
        cdp.detach()

    def js(self, code, arg=None):
        return self.page.evaluate(code, arg)

    def wait(self, code, what, timeout=10000):
        end = time.time() + timeout / 1000   # own polling: wait_for_function needs eval, which the page's CSP forbids
        while time.time() < end:
            try:
                if self.page.evaluate(f"!!({code})"):
                    return
            except Exception:  # noqa: BLE001 - the page is reloading
                pass
            time.sleep(0.15)
        raise Fail(f"timeout: {what}")

    def login(self):
        p = self.page
        p.goto(self.url + "/login")
        p.fill("#username", self.user)
        p.fill("#password", self.password)
        p.click("#loginBtn")
        p.wait_for_url(self.url + "/")
        p.wait_for_timeout(1500)

    def say(self, text):
        self.page.fill("#textInput", text)
        self.page.press("#textInput", "Enter")

    def paper(self):
        return self.page.locator(".pad-paper").bounding_box()

    def status(self, line):
        m, path = line.split(" ", 1)
        return self.js("""async ([m, p]) => (await fetch(location.origin + p, { method: m, redirect: 'manual',
            headers: m === 'GET' ? {} : { 'Content-Type': 'application/json' }, body: m === 'GET' ? undefined : '{}' })).status""", [m, path])


def drawn(r: Run):
    r.wait("window.VVPad && VVPad.isOpen()", "the pad opens")
    r.page.wait_for_timeout(700)
    a = r.js(LAYER, "ink")["n"]
    r.page.wait_for_timeout(8000)   # the longest animation
    b = r.js(LAYER, "ink")["n"]
    return a, b


def inside_point(r: Run):
    """A point that lies inside an outline of the drawing: the spot that is farthest from any line and not outside."""
    return r.js("""() => { const c = document.querySelector('.pad-l-ink'), b = document.querySelector('.pad-paper').getBoundingClientRect();
      const N = 160, t = document.createElement('canvas'); t.width = N; t.height = Math.round(N * c.height / c.width); const x = t.getContext('2d');
      x.drawImage(c, 0, 0, t.width, t.height); const d = x.getImageData(0, 0, t.width, t.height).data, W = t.width, H = t.height;
      const wall = new Uint8Array(W * H); for (let i = 0; i < W * H; i++) if (d[i * 4 + 3] > 20) for (const o of [0, 1, -1, W, -W]) wall[i + o] = 1;
      const out = new Uint8Array(W * H), q = [0]; out[0] = 1;
      while (q.length) { const i = q.pop(), X = i % W, Y = (i / W) | 0; for (const [a, e] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        const u = X + a, v = Y + e, j = v * W + u; if (u >= 0 && v >= 0 && u < W && v < H && !out[j] && !wall[j]) { out[j] = 1; q.push(j); } } }
      let best = null, bd = -1; for (let i = 0; i < W * H; i++) { if (out[i] || wall[i]) continue; const X = i % W, Y = (i / W) | 0; let m = 99;
        for (let r = 1; r < 30 && m === 99; r++) for (const [a, e] of [[r, 0], [-r, 0], [0, r], [0, -r]]) { const u = X + a, v = Y + e;
          if (u < 0 || v < 0 || u >= W || v >= H || wall[v * W + u]) { m = r; break; } } if (m > bd) { bd = m; best = [X, Y]; } }
      return best && { x: b.x + (best[0] + .5) / W * b.width, y: b.y + (best[1] + .5) / H * b.height }; }""")


def pad_steps(r: Run):
    """Draw, fill, paint, undo, redo, rotate; the pad is open with a fresh drawing."""
    p = r.page
    spot = inside_point(r)
    check(spot is not None, "the drawing has an inside to colour")
    r.press('.pad-color[data-color="#e53935"]')
    r.press(".pad-btn.t-fill")
    r.tap_at(spot["x"], spot["y"])
    p.wait_for_timeout(900)
    fill = r.js(LAYER, "paint")
    share = fill["n"] / fill["total"]
    check(0.004 < share < 0.6, f"fill colours a part of the picture, not the page ({share:.1%})")
    r.shot("3-fill")
    ink = r.js(LAYER, "ink")["n"]
    r.press(".pad-btn.t-brush")
    r.press('.pad-color[data-color="#1e70e5"]')
    b = r.paper()
    y = b["y"] + b["height"] * 0.12
    r.drag([(b["x"] + b["width"] * f, y + (14 if i % 2 else 0)) for i, f in enumerate((.2, .35, .5, .65, .8))])
    p.wait_for_timeout(400)
    brushed = r.js(LAYER, "paint")["n"]
    check(brushed > fill["n"] * 1.02, "a finger paints with the brush")
    check(r.js("[scrollX, scrollY, document.documentElement.scrollTop].every((v) => v === 0) && (visualViewport ? visualViewport.scale === 1 : true)"),
          "the page did not scroll or zoom")
    check(r.js(LAYER, "ink")["n"] == ink, "the drawing itself is untouched")
    r.shot("4-brush")
    r.press('.pad-btn[aria-label="Undo"], .pad-btn[aria-label="上一步"]')
    p.wait_for_timeout(300)
    back = r.js(LAYER, "paint")["n"]
    check(abs(back - fill["n"]) <= fill["n"] * 0.01, "undo takes back the stroke only")
    r.press('.pad-btn[aria-label="Undo"], .pad-btn[aria-label="上一步"]')
    p.wait_for_timeout(300)
    check(r.js(LAYER, "paint")["n"] < fill["n"] * 0.05, "undo takes back the fill")
    for _ in range(2):
        r.press('.pad-btn[aria-label="Redo"], .pad-btn[aria-label="下一步"], .pad-btn[aria-label="重做"]')
        p.wait_for_timeout(300)
    check(abs(r.js(LAYER, "paint")["n"] - brushed) <= brushed * 0.01, "redo brings both back")
    w, h = VIEWS[r.view][:2]
    if r.touch:
        before = r.js(LAYER, "paint")
        p.set_viewport_size({"width": h, "height": w})
        p.wait_for_timeout(900)
        after = r.js(LAYER, "paint")
        check(abs(before["n"] / before["total"] - after["n"] / after["total"]) < 0.02, "turning the tablet keeps the picture")
        r.shot("5-turned")
        p.set_viewport_size({"width": w, "height": h})
        p.wait_for_timeout(900)


def visible_controls(r: Run) -> list[str]:
    return r.js("""() => [...document.querySelectorAll('button, a[href], input, select, textarea, iframe, summary')].filter((e) => {
      const b = e.getBoundingClientRect(), s = getComputedStyle(e); return b.width > 1 && b.height > 1 && s.visibility !== 'hidden' && s.display !== 'none'
        && b.right > 0 && b.bottom > 0 && b.left < innerWidth && b.top < innerHeight; })
      .map((e) => (e.getAttribute('aria-label') || e.title || e.textContent || e.placeholder || e.tagName).trim().slice(0, 40))""")


def walk(r: Run, full: bool):
    p = r.page
    print(f"== {r.view}", flush=True)
    r.login()
    r.shot("0-home")
    r.say("draw a cat")
    r.wait("window.VVPad && VVPad.isOpen()", "the pad opens for 'draw a cat'")
    p.wait_for_timeout(1400)
    r.shot("1-drawing")
    a = r.js(LAYER, "ink")["n"]
    p.wait_for_timeout(7000)
    b = r.js(LAYER, "ink")["n"]
    check(a and b > a * 1.1, f"the cat is drawn little by little ({a} -> {b} pixels)")
    r.shot("2-cat")
    pad_steps(r)
    r.press('.pad-x')
    r.wait("!VVPad.isOpen()", "the pad closes")
    check(r.js("!!document.querySelector('#orb') && document.querySelector('#orb').getBoundingClientRect().width > 20"), "the orb is back on Home")

    # parent: PIN and child
    p.click("#settingsBtn")
    p.click("#vvTab-kids")
    p.wait_for_timeout(800)
    r.shot("6-parents")
    if p.locator("#vvkPinForm").count():
        fields = p.locator("#vvkPinForm input")
        for i, v in enumerate((r.password, PIN, PIN)):
            fields.nth(i).fill(v)
        p.click("#vvkPinForm button[type=submit]")
        p.wait_for_selector("#vvkPinChange", timeout=10000)
    if not p.locator("[data-start]").count():
        if p.locator("#vvkAdd").count():
            p.click("#vvkAdd")
        p.fill("#vvkName-new", "Emma")
        p.click("form[data-kid=new] button[type=submit]")
    p.wait_for_selector("[data-start]:not([disabled])", timeout=10000)
    p.wait_for_timeout(400)
    p.locator("[data-start]").first.scroll_into_view_if_needed()
    r.shot("7-child")
    p.locator("[data-start]").first.click()
    r.wait("document.body.classList.contains('kids') && window.VVPad && VVPad.isOpen()", "Kids mode starts")
    p.wait_for_timeout(1800)
    r.shot("8-kids")
    names = visible_controls(r)
    print("    controls:", names[:60])
    bad = [n for n in names if any(x in n.lower() for x in ("setting", "log out", "document", "camera", "photo", "history", "print", "upload",
                                                           "設定", "登出", "文件", "相機", "照片", "列印"))]
    check(not bad, f"nothing for adults on the screen {bad or ''}")
    for sel in ("#settingsBtn", "#logoutBtn", "#docUpload", "#cameraBtn", "#photoInput", "#settings"):
        check(not r.js("(s) => { const e = document.querySelector(s); return !!e && e.getBoundingClientRect().width > 0; }", sel), f"{sel} is not reachable")

    card = p.locator(".pad-sheet button:visible").filter(has_text="cat").first
    (card if card.count() else p.locator(".pad-sh-body button").first).tap() if r.touch else card.click()
    p.wait_for_timeout(7500)
    check(r.js(LAYER, "ink")["n"] > 500, "a tap on a picture draws it")
    pad_steps(r)
    r.shot("9-kids-colour")

    # ways out
    codes = {x: r.status(x) for x in REFUSED}
    check(all(c == 403 or (c == 404 and x.startswith("GET //")) for x, c in codes.items()), f"refused: {codes}")
    for h in ("#/documents", "#/draw", "#/settings", "#/"):
        r.js("(h) => { location.hash = h; }", h)
        p.wait_for_timeout(300)
        check(r.js("document.body.classList.contains('kids') && VVPad.isOpen()"), f"{h} stays in the pad")
    for k in ("Escape", "Alt+ArrowLeft", "F5"):
        p.keyboard.press(k)
        p.wait_for_timeout(1500 if k == "F5" else 400)
    r.wait("document.body.classList.contains('kids') && window.VVPad && VVPad.isOpen()", "still in Kids mode after Escape, Back and reload")
    tab = r.new_page()
    tab.goto(r.url + "/")
    tab.wait_for_timeout(800)
    check(tab.evaluate("document.body.classList.contains('kids')"), "a second tab is in Kids mode too")
    tab.close()
    r.ctx.clear_cookies(name="__Host-vv_session")
    r.login()
    r.wait("document.body.classList.contains('kids')", "a new login on this device is still in Kids mode")

    # the PIN
    r.wait("window.VVPad && VVPad.isOpen()", "the pad is back")
    p.wait_for_timeout(800)
    r.press("#vvKidsLock")
    p.wait_for_selector("#vvKidsPin[open]", timeout=5000)
    p.wait_for_timeout(400)
    r.shot("10-pin")
    for d in "9999":
        r.press(f'.vvk-key[data-key="{d}"]')
    r.press('.vvk-key[data-key="ok"]')
    p.wait_for_timeout(1500)
    check(r.js("document.body.classList.contains('kids')"), "a wrong PIN does not open it")
    r.shot("11-wrong-pin")
    for d in PIN:
        r.press(f'.vvk-key[data-key="{d}"]')
    r.press('.vvk-key[data-key="ok"]')
    r.wait("document.body && !document.body.classList.contains('kids') && !!document.querySelector('#settingsBtn')", "the right PIN leaves Kids mode")
    check(r.status("GET /api/docs") == 200, "everything is back for the parent")
    errs = [e for e in r.errors if "favicon" not in e]
    check(not errs, f"no console or page errors {errs[:5] or ''}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=",".join(VIEWS))
    ap.add_argument("--url")
    ap.add_argument("--user", default="tester")
    args = ap.parse_args()
    from playwright.sync_api import sync_playwright
    failed = []

    def all_views(url, password):
        with sync_playwright() as pw:
            b = pw.chromium.launch(args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required"])
            for view in args.only.split(","):
                t, r = time.time(), Run(b, view, url, args.user, password)
                try:
                    walk(r, True)
                    print(f"== {view}: PASS ({time.time() - t:.0f} s)", flush=True)
                except Exception as e:  # noqa: BLE001
                    r.shot("failed")
                    failed.append(view)
                    print(f"== {view}: FAIL {type(e).__name__}: {e}\n   errors: {r.errors[:6]}", flush=True)
                r.ctx.close()
            b.close()

    if args.url:
        all_views(args.url.rstrip("/"), os.environ["VV_TEST_PASSWORD"])
    else:
        for view in args.only.split(","):   # a fresh server (and users file) for every view
            args.only = view
            with v3.Server({"VV_FAKE_THINK_S": "0.2", "VV_FAKE_SPEAK_S": "0.5", "VV_FAKE_SAY_SPEAK_S": "0.5"}) as srv:
                all_views(v3.URL, v3.PASSWORD)
                if view in failed:
                    print("   server:\n" + "\n".join(srv.lines[-25:]))
    print("FAILED: " + ", ".join(failed) if failed else "ALL PASS")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
