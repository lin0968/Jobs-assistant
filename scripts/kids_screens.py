"""Kids mode in a real browser (headless Chromium, touch): checks and screenshots, GPU-free.

Starts a small server on port 7878: the real Kids mode router and guard (vv/kids), the real drawing API (vv/draw) when it is
there, the real static files and the CSP of vv/server.py, with a fake login session. Then it walks through: set the PIN, add
children, start Kids mode, nothing of the grown-up interface visible or focusable, wrong PIN, five wrong PINs, countdown, right
PIN, forgotten PIN, a second tab, saved drawings.

    PLAYWRIGHT_BROWSERS_PATH=/workspace/vision-voice-ui/.cache/ms-playwright \\
        flock /workspace/.locks/e2e.lock .venv/bin/python scripts/kids_screens.py            # checks + screenshots
    .venv/bin/python scripts/kids_screens.py --serve                                         # only the server

VV_KIDS_OVERLAY=/path/a:/path/b: worktrees to take files from that are not in this one yet (page wiring, pad, drawings).
Screenshots: VV_KIDS_SHOTS (default /root/vv-kids-cache/shots), kids_*.png.
"""
from __future__ import annotations

import base64
import html
import io
import json
import mimetypes
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OVERLAY = [Path(p) for p in os.environ.get("VV_KIDS_OVERLAY", "").split(":") if p]
SHOTS = Path(os.environ.get("VV_KIDS_SHOTS", "/root/vv-kids-cache/shots"))
PORT = int(os.environ.get("VV_KIDS_PORT", "7878"))
if PORT not in (7878, 7879):
    raise SystemExit("Kids mode UI checks use the scratch ports 7878-7879 only (7870 is the live app)")
URL = f"http://127.0.0.1:{PORT}"
PASSWORD, PIN, WRONG = "a-test-password", "2580", "9753"
OWN = {"kids.js", "kids.css", "panel.js", "panel.css"}
EMOJI = Path("/opt/collaboraoffice/share/fonts/truetype/NotoColorEmoji.ttf")
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/workspace/vision-voice-ui/.cache/ms-playwright")


# ---------------------------------------------------------------- server
def static_path(name: str) -> Path | None:
    roots = [ROOT] if name in OWN else [*OVERLAY, ROOT]
    for r in roots:
        p = (r / "static" / name).resolve()
        if p.is_file() and p.is_relative_to((r / "static").resolve()):
            return p
    return None


def page_html(child: dict | None) -> str:
    page = static_path("index.html").read_text(encoding="utf-8")
    if "/static/kids.js" not in page:   # before the integration: the same tags as the coordinator's index.html
        page = page.replace("</head>", '  <link rel="stylesheet" href="/static/kids.css">\n</head>', 1)
        page = page.replace('  <script src="/static/panel.js"', '  <script src="/static/kids.js" defer></script>\n  <script src="/static/panel.js"', 1)
    if child is None:
        return page
    strip = re.compile(r'^.*(?:docs|documents|cloud_camera|cloud_drive|smart_butler|history_tabs|panel|draw)\.(?:js|css)".*\n', re.M)
    return strip.sub("", page).replace("<body>", f'<body class="kids" data-child="{html.escape(json.dumps(child, ensure_ascii=False), quote=True)}">', 1)


def server_csp() -> str:
    """The app's CSP, read from vv/server.py without importing it (that would load the whole app)."""
    src = (ROOT / "vv" / "server.py").read_text(encoding="utf-8")
    m = re.search(r"^CSP = \((.*?)\)\n\n", src, re.S | re.M)
    text = "".join(re.findall(r'"([^"]*)"', m.group(1)))
    return text.replace("{YT_THUMB_ORIGIN}", "https://i.ytimg.com").replace("{YT_EMBED_ORIGIN}", "https://www.youtube-nocookie.com")


def make_app(data: Path):
    from types import SimpleNamespace

    from fastapi import FastAPI, Request
    from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse

    import vv
    for r in OVERLAY:
        vv.__path__.append(str(r / "vv"))
    from vv.kids import KidsStore, PinLimiter, active, allowed_request, make_kids_router, public

    app = FastAPI()
    store = KidsStore(lambda: data)
    sess = SimpleNamespace(user="tester", token="t", kids=None, history=[])
    limiter = PinLimiter()
    limiter.WAITS = {"pin": (7, 60), "password": (7, 60)}   # shorter than in the app, so that the check can wait for it
    st = app.state
    st.sess, st.store, st.calls, st.limiter, st.ready, st.csp, st.turn = sess, store, [], limiter, False, server_csp(), []

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        st.calls.append((request.method, path))
        if sess.kids is not None and not allowed_request(request.method, path, active(sess, store)):
            resp = JSONResponse({"error": "This is off in Kids mode. 兒童模式中無法使用。", "kids": True}, status_code=403)
        else:
            resp = await call_next(request)
        resp.headers["Content-Security-Policy"] = st.csp
        resp.headers["X-Content-Type-Options"] = "nosniff"
        if path == "/" or path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    app.include_router(make_kids_router(lambda r: sess, store, verify_password=lambda u, p: p == PASSWORD, limiter=limiter,
                                        voice=lambda: SimpleNamespace(available=True, enroll=lambda pcms: [0.1] * 192)))
    try:
        from vv.draw import DrawService, SavedDrawings, make_draw_router
        app.include_router(make_draw_router(lambda r: sess, DrawService(saved=SavedDrawings(lambda: data)),
                                            can_save=lambda s: s.kids is None or bool((active(s, store) or {}).get("save")), child_of=lambda s: s.kids))
        st.draw = True
    except ImportError:
        st.draw = False

    @app.get("/")
    async def index():
        child = active(sess, store)
        return HTMLResponse(page_html(public(child) if child else None))

    @app.get("/login")
    async def login():
        return HTMLResponse("<!doctype html><title>login</title><p id=login>login</p>")

    @app.get("/static/{name:path}")
    async def static(name: str):
        p = static_path(name)
        if p is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(p, media_type=mimetypes.guess_type(p.name)[0], headers={"Cache-Control": "no-cache"})

    @app.get("/api/health")
    async def health():
        return {"ready": st.ready, "error": None, "browser_image": True, "taigi": False, "user": sess.user, "music": True, "wake": False}

    @app.get("/api/me")
    async def me():
        return {"user": sess.user, "display_name": ""}

    @app.post("/api/turn")
    async def turn():
        lines = [json.dumps(ev, ensure_ascii=False) + "\n" for ev in st.turn]
        return StreamingResponse(iter(lines), media_type="application/x-ndjson")
    return app


class Server:
    def __enter__(self):
        import uvicorn
        self.tmp = Path(tempfile.mkdtemp(prefix="vv-kids-ui-"))
        self.app = make_app(self.tmp)
        self.srv = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=PORT, log_level="warning"))
        self.thread = threading.Thread(target=self.srv.run, daemon=True)
        self.thread.start()
        for _ in range(100):
            if self.srv.started:
                return self
            time.sleep(0.05)
        raise SystemExit(f"the server did not start on port {PORT} (in use?)")

    def __exit__(self, *exc):
        self.srv.should_exit = True
        self.thread.join(5)
        shutil.rmtree(self.tmp, ignore_errors=True)

    @property
    def state(self):
        return self.app.state


# ---------------------------------------------------------------- browser helpers
def emoji_env(tmp: Path) -> dict:
    """This container has no emoji font of its own; a tablet has one. Only for the screenshots' browser process."""
    if not EMOJI.is_file():
        return dict(os.environ)
    (tmp / "fonts").mkdir(exist_ok=True)
    link = tmp / "fonts" / EMOJI.name
    if not link.exists():
        link.symlink_to(EMOJI)
    conf = tmp / "fonts.conf"
    conf.write_text('<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig><include>/etc/fonts/fonts.conf</include>'
                    f"<dir>{tmp}/fonts</dir><cachedir>{tmp}/fc</cachedir></fontconfig>")
    return {**os.environ, "FONTCONFIG_FILE": str(conf)}


FAILED: list[str] = []
DONE: list[str] = []


def check(ok, what: str, info="") -> bool:
    (DONE if ok else FAILED).append(what)
    print(f"{'ok  ' if ok else 'FAIL'} {what}{'' if ok else f'  -> {info}'}", flush=True)
    return bool(ok)


def wait(p, js: str, timeout: int = 6000) -> None:
    """Until the expression is true (Playwright's wait_for_function needs eval, which the CSP of the page forbids)."""
    end = time.time() + timeout / 1000
    while True:
        try:
            if p.evaluate(f"() => !!({js})"):
                return
        except Exception as e:  # noqa: BLE001 - the page is just being loaded again
            if "navigat" not in str(e) and "destroyed" not in str(e) and "null" not in str(e):
                raise
        if time.time() > end:
            raise TimeoutError(f"waited {timeout} ms for: {js}")
        time.sleep(0.04)


SIZES = {"tablet": (1024, 768), "tabletp": (768, 1024), "phone": (390, 844), "phonel": (844, 390), "desktop": (1440, 900)}

# Everything that can be seen or operated outside the parts that belong to Kids mode.
# the pad's buttons under the lock button (only what is really there: cards scrolled out of sight do not count)
UNDER_LOCK = """() => { const a = document.querySelector('#vvKidsLock').getBoundingClientRect(), hit = new Set();
  for (const fx of [0.02, 0.25, 0.5, 0.75, 0.98]) for (const fy of [0.02, 0.25, 0.5, 0.75, 0.98])
    for (const e of document.elementsFromPoint(a.left + a.width * fx, a.top + a.height * fy)) { const b = e.closest('#vvPad button'); if (b) hit.add(b.className); }
  return [...hit]; }"""
LEAKS = """() => {
  const ok = '#vvPad, #vvKidsLock, #vvKidsPin, #vvKidsMusic, #gate, #home .center';
  const seen = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none' && (e.checkVisibility ? e.checkVisibility() : e.offsetParent !== null); };
  const sel = 'a[href], button, input, select, textarea, summary, iframe, video, audio, dialog, form, [tabindex], [contenteditable], [role=button], [role=tab]';
  const out = [...document.querySelectorAll(sel)].filter((e) => !e.closest(ok) && seen(e)).map((e) => e.tagName + '#' + e.id + '.' + e.className);
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    const p = n.parentElement;
    if (p && n.data.trim() && !p.closest(ok + ', script, style') && seen(p)) out.push('text: ' + n.data.trim().slice(0, 40));
  }
  return out;
}"""
FOCUS = """() => { const a = document.activeElement; if (!a || a === document.body || a === document.documentElement) return '';
  return a.closest('#vvPad, #vvKidsLock, #vvKidsPin, #vvKidsMusic, #gate, #home .center') ? '' : a.tagName + '#' + a.id; }"""


class Tour:
    def __init__(self, server: Server, browser):
        self.s, self.b = server, browser
        self.errors: list[str] = []

    def page(self, size="tablet", dark=False, ctx=None, lang="en"):
        w, h = SIZES[size]
        own = ctx is None
        if own:
            ctx = self.b.new_context(viewport={"width": w, "height": h}, has_touch=size != "desktop", is_mobile=False, device_scale_factor=1,
                                     color_scheme="dark" if dark else "light", permissions=["microphone"])
            ctx.add_init_script(f"try {{ if (!localStorage.getItem('vv.settings.v1')) localStorage.setItem('vv.settings.v1', JSON.stringify({{uiLang: '{lang}', ver: 2}})); }} catch (e) {{}}")
            ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith((URL, "blob:", "data:")) else r.abort())
        p = ctx.new_page()
        p.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))
        p.on("console", lambda m: self.errors.append(f"console: {m.text}") if m.type == "error" and "Failed to load resource" not in m.text else None)
        return p

    def shot(self, p, name, sel=None):
        SHOTS.mkdir(parents=True, exist_ok=True)
        path = SHOTS / f"kids_{name}.png"
        (p.locator(sel).first if sel else p).screenshot(path=str(path))
        return path

    def tap(self, p, sel):
        loc = p.locator(sel).first
        loc.scroll_into_view_if_needed()
        loc.tap() if p.evaluate("navigator.maxTouchPoints > 0") else loc.click()

    def open_tab(self, p):
        p.goto(URL + "/")
        wait(p, "window.VVPanel && window.VVKids && document.querySelector('#vvTab-kids')")
        p.click("#settingsBtn")
        p.click("#vvTab-kids")
        p.wait_for_selector(".vvk:not([hidden])")

    def seed(self):
        """PIN and two children, directly in the store."""
        st, u = self.s.state.store, "tester"
        if not st.pin_set(u):
            st.set_pin(u, PIN)
        have = {p["name"] for p in st.profiles(u)}
        if "Emma" not in have:
            st.save_profile(u, {"name": "Emma", "avatar": "🐰", "lang": "en", "music": True, "save": True})
        if "小安" not in have:
            st.save_profile(u, {"name": "小安", "avatar": "🦊", "lang": "zh", "music": False, "save": False})

    def pid(self, name="Emma"):
        return next(p["id"] for p in self.s.state.store.profiles("tester") if p["name"] == name)

    def kids_on(self, name="Emma"):
        self.s.state.sess.kids = self.pid(name)

    # ------------------------------------------------------------ the checks
    def parents_tab(self):
        st = self.s.state
        p = self.page("tablet")
        self.open_tab(p)
        check(p.locator("#vvk-pin form").count() == 1 and p.locator("#vvk-kids form").count() == 1, "empty tab shows the PIN form and the child form")
        check(p.locator(".vvk-start").count() == 0 and "step 1" in p.locator(".vvk-need").inner_text(), "start is blocked until there is a PIN")
        self.shot(p, "tab_new")
        self.tap(p, "#vvkPinForm button[type=submit]")
        check("account password" in p.locator("#vvkPinForm .vvp-status").inner_text(), "empty PIN form: asks for the password")
        p.fill("#vvkAccPw", "wrong")
        p.fill("#vvkPin1", "1234"); p.fill("#vvkPin2", "1234")
        self.tap(p, "#vvkPinForm button[type=submit]")
        check("too easy" in p.locator("#vvkPinForm .vvp-status").inner_text(), "an easy PIN is refused")
        p.fill("#vvkPin1", PIN); p.fill("#vvkPin2", PIN)
        self.tap(p, "#vvkPinForm button[type=submit]")
        wait(p, "document.querySelector('#vvkPinForm .vvp-status').textContent.includes('wrong')")
        check(not st.store.pin_set("tester"), "a wrong account password does not set the PIN")
        p.fill("#vvkAccPw", PASSWORD)
        self.tap(p, "#vvkPinForm button[type=submit]")
        p.wait_for_selector("#vvkPinChange")
        check(st.store.check_pin("tester", PIN), "the PIN is set with the account password")
        # child 1
        p.fill("#vvkName-new", "Emma")
        self.tap(p, "#vvk-kids .vvk-avas label:nth-child(4)")
        self.tap(p, "#vvk-kids .vvk-seg label:nth-child(3)")
        self.shot(p, "tab_child_form", "#vvk-kids")
        self.tap(p, "#vvk-kids button[type=submit]")
        p.wait_for_selector("[data-perm=music]", state="attached")
        kid = st.store.profiles("tester")[0]
        check(kid["name"] == "Emma" and kid["lang"] == "en" and not kid["music"] and not kid["save"], "child added; music and saving are off at first", kid)
        for perm in ("music", "save"):
            self.tap(p, f".vvk-switch:has([data-perm={perm}])")
            wait(p, f"!document.querySelector('[data-perm={perm}]').disabled")
        kid = st.store.profiles("tester")[0]
        check(kid["music"] and kid["save"], "the switches change the permissions on the server", kid)
        # child 2, a name that is taken
        self.tap(p, "#vvkAdd")
        p.fill("#vvkName-new", "emma")
        self.tap(p, "#vvk-kids button[type=submit]")
        check("already" in p.locator("#vvk-kids form .vvp-status").inner_text(), "the same name twice is refused")
        p.fill("#vvkName-new", "小安")
        self.tap(p, "#vvk-kids .vvk-seg label:nth-child(2)")
        self.tap(p, "#vvk-kids button[type=submit]")
        wait(p, "document.querySelectorAll('.vvk-kid').length === 2 && !document.querySelector('#vvk-kids form')")
        check(p.locator(".vvk-start").count() == 2 and p.locator(".vvk-start:disabled").count() == 0, "one start button per child")
        # edit and delete
        self.tap(p, ".vvk-kid:nth-child(2) [data-act=edit]")
        p.fill("#vvk-kids form input[type=text]", "小安安")
        self.tap(p, "#vvk-kids button[type=submit]")
        wait(p, "[...document.querySelectorAll('.vvk-who b')].some((b) => b.textContent === '小安安')")
        self.tap(p, ".vvk-kid:nth-child(2) [data-act=delete]")
        self.shot(p, "tab_delete", "#vvk-kids")
        self.tap(p, "[data-act=delete-no]")
        check(len(st.store.profiles("tester")) == 2, "delete asks first")
        self.tap(p, ".vvk-kid:nth-child(2) [data-act=delete]")
        self.tap(p, "[data-act=delete-yes]")
        wait(p, "document.querySelectorAll('.vvk-kid').length === 1")
        check(len(st.store.profiles("tester")) == 1, "a child can be deleted")
        # change PIN: cancel
        self.tap(p, "#vvkPinChange")
        check(p.locator("#vvkPinForm").count() == 1, "Change PIN opens the form again")
        self.tap(p, "#vvkPinForm button[type=button]")
        check(p.locator("#vvkPinChange").count() == 1, "and can be cancelled")
        small = p.evaluate("""() => [...document.querySelectorAll('#vvPane-kids button, #vvPane-kids summary, #vvPane-kids .vvk-switch, #vvPane-kids .vvk-seg span')]
          .filter((e) => e.offsetParent).map((e) => [e.textContent.trim().slice(0, 20) || e.title, e.getBoundingClientRect()]).filter(([, r]) => r.height < 47.5 || r.width < 47.5)
          .map(([t, r]) => `${t} ${Math.round(r.width)}x${Math.round(r.height)}`)""")
        check(not small, "tap targets in the tab are at least 48 px", small)
        p.context.close()

    def tab_looks(self):
        for size, dark, lang in (("tablet", False, "en"), ("phone", False, "zh"), ("tabletp", True, "zh"), ("desktop", False, "en")):
            p = self.page(size, dark, lang=lang)
            self.open_tab(p)
            p.wait_for_timeout(250)
            over = p.evaluate("(() => { const b = document.querySelector('.vvp-body'); return b.scrollWidth - b.clientWidth; })()")
            check(over <= 0, f"tab {size}: no sideways scrolling", over)
            self.shot(p, f"tab_{size}")
            p.evaluate("document.querySelector('#vvk-start').scrollIntoView()")
            self.shot(p, f"tab_{size}_start")
            p.evaluate("document.querySelector('#vvk-draw').scrollIntoView()")
            if self.s.state.draw:
                wait(p, "[...document.querySelectorAll('.vvk-thumb img')].every((i) => i.complete && i.naturalWidth > 0)")
            self.shot(p, f"tab_{size}_draw")
            p.context.close()

    def drawings(self):
        """Two drawings saved in Kids mode by the child, then seen, opened and deleted by the parent."""
        if not self.s.state.draw:
            print("--   no drawing API here: saved drawings not checked")
            return
        from PIL import Image, ImageDraw
        p = self.page("tablet")
        self.kids_on("Emma")
        p.goto(URL + "/")
        for title, col in (("Cat", "#fb8c00"), ("My house", "#1e88e5")):
            im = Image.new("RGB", (1000, 750), "white")
            d = ImageDraw.Draw(im)
            d.ellipse((300, 180, 700, 580), fill=col, outline="#222", width=10)
            d.polygon([(330, 250), (360, 90), (480, 190)], fill=col, outline="#222")
            d.polygon([(670, 250), (640, 90), (520, 190)], fill=col, outline="#222")
            buf = io.BytesIO()
            im.save(buf, "PNG")
            r = p.evaluate("""async (b) => { const r = await fetch('/api/draw/saved', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}); return [r.status, await r.text()]; }""",
                           {"title": title, "word": "cat", "doc": {"page": {"w": 1333, "h": 1000}, "ops": []}, "png": base64.b64encode(buf.getvalue()).decode()})
            check(r[0] == 200, f"the child can save: {title}", r)
        self.s.state.sess.kids = None
        self.open_tab(p)
        p.wait_for_selector(".vvk-thumb img")
        check(p.locator(".vvk-thumb").count() == 2, "the parent sees the child's drawings", p.locator("#vvk-draw").inner_text())
        p.locator(".vvk-thumb").last.scroll_into_view_if_needed()
        wait(p, "[...document.querySelectorAll('.vvk-thumb img')].every((i) => i.complete && i.naturalWidth > 0)")
        check(True, "the thumbnails load")
        self.tap(p, ".vvk-thumb")
        p.wait_for_selector(".vvk-view[open] img")
        wait(p, "document.querySelector('.vvk-view img').naturalWidth > 0")
        self.shot(p, "tab_drawing")
        self.tap(p, ".vvk-view [data-act=delete]")
        self.tap(p, ".vvk-view [data-act=delete-yes]")
        wait(p, "document.querySelectorAll('.vvk-thumb').length === 1 && !document.querySelector('.vvk-view')")
        check(p.locator("#settings").evaluate("d => d.open"), "deleting a drawing keeps the settings open")
        p.context.close()

    def start_and_lock(self):
        st = self.s.state
        p = self.page("tablet")
        other = self.page(ctx=p.context)
        self.open_tab(p)
        other.goto(URL + "/")
        self.tap(p, f"[data-start='{self.pid()}']")
        wait(p, "document.body.classList.contains('kids')")
        check(st.sess.kids == self.pid(), "the big button starts Kids mode for the child")
        wait(other, "document.body.classList.contains('kids')", timeout=5000)
        check(True, "the other open tab follows")
        other.close()
        self.locked(p, "tablet")
        # PIN pad
        self.tap(p, "#vvKidsLock")
        p.wait_for_selector("#vvKidsPin[open]")
        self.shot(p, "pin_tablet")
        small = p.evaluate("[...document.querySelectorAll('.vvk-key')].map((b) => b.getBoundingClientRect()).filter((r) => r.width < 64 || r.height < 64).length")
        check(small == 0, "PIN buttons are at least 64 px")
        self.digits(p, WRONG)
        check(p.locator(".vvk-dots i.on").count() == 4, "a dot for each digit")
        p.evaluate("window.__shake = 0; document.querySelector('.vvk-pin-card').addEventListener('animationstart', (e) => { if (e.animationName === 'vvk-shake') window.__shake++; })")
        self.tap(p, "[data-key=ok]")
        wait(p, "document.querySelector('.vvk-pin-msg').textContent !== '' && window.__shake > 0")
        check("not right" in p.locator(".vvk-pin-msg").inner_text() and p.evaluate("window.__shake") == 1 and p.locator(".vvk-dots i.on").count() == 0,
              "a wrong PIN shakes and clears", p.locator(".vvk-pin-msg").inner_text())
        check(p.evaluate("document.body.classList.contains('kids')"), "still in Kids mode")
        p.keyboard.type(WRONG); p.keyboard.press("Backspace"); p.keyboard.type("1")
        check(p.locator(".vvk-dots i.on").count() == 4, "keyboard digits and Backspace work")
        p.keyboard.press("Enter")
        wait(p, "document.querySelectorAll('.vvk-dots i.on').length === 0")
        for _ in range(3):
            wait(p, "!document.querySelector('[data-key=\"1\"]').disabled")
            self.digits(p, WRONG)
            self.tap(p, "[data-key=ok]")
            wait(p, "document.querySelectorAll('.vvk-dots i.on').length === 0")
        wait(p, "document.querySelector('.vvk-pin-msg').dataset.state === 'wait'")
        msg = p.locator(".vvk-pin-msg").inner_text()
        check(re.search(r"0:0\d", msg) and p.locator("[data-key='1']").is_disabled(), "five wrong PINs: countdown, keys off", msg)
        self.shot(p, "pin_wait")
        self.tap(p, ".vvk-link")
        check(p.locator("#vvkPw").is_enabled() and p.locator(".vvk-pin-msg").inner_text() == "", "a parent can still use the password during the PIN countdown")
        self.tap(p, ".vvk-link")
        check(p.locator(".vvk-pin-msg").get_attribute("data-state") == "wait", "back to the PIN: the countdown goes on")
        self.tap(p, ".vvk-x")
        check(not p.locator("#vvKidsPin").evaluate("d => d.open"), "the PIN pad can be closed")
        self.tap(p, "#vvKidsLock")
        check(p.locator(".vvk-pin-msg").get_attribute("data-state") == "wait", "the countdown goes on after closing and opening")
        wait(p, "!document.querySelector('[data-key=\"1\"]').disabled", timeout=12000)
        self.digits(p, PIN)
        self.tap(p, "[data-key=ok]")
        wait(p, "!document.body.classList.contains('kids') && !!window.VVPanel")
        check(st.sess.kids is None and p.locator("#settingsBtn").is_visible(), "the right PIN leaves Kids mode")
        store = p.evaluate("JSON.stringify([{...localStorage}, {...sessionStorage}, location.href, document.cookie])")
        check(PIN not in store and WRONG not in store, "the PIN is in no storage, cookie or URL", store)
        # forgotten PIN: the account password
        self.kids_on()
        p.reload()
        self.tap(p, "#vvKidsLock")
        self.tap(p, ".vvk-link")
        p.fill("#vvkPw", "nope")
        self.shot(p, "pin_password")
        self.tap(p, ".vvk-pw button")
        wait(p, "document.querySelector('.vvk-pin-msg').textContent !== ''")
        check("password is not right" in p.locator(".vvk-pin-msg").inner_text(), "a wrong password is refused", p.locator(".vvk-pin-msg").inner_text())
        p.fill("#vvkPw", PASSWORD)
        p.keyboard.press("Enter")
        wait(p, "!document.body.classList.contains('kids') && !!window.VVPanel")
        check(st.sess.kids is None, "the account password leaves Kids mode")
        p.context.close()

    def digits(self, p, pin):
        for d in pin:
            self.tap(p, f"[data-key='{d}']")

    def locked(self, p, name):
        """Nothing of the grown-up interface: visible, focusable, reachable by address or by keyboard."""
        wait(p, "window.VVKids && VVKids.active() && !document.querySelector('#settingsBtn')")
        p.wait_for_timeout(400)
        leaks = p.evaluate(LEAKS)
        check(not leaks, f"{name}: nothing of the grown-up interface is visible", leaks)
        gone = p.evaluate("['#settings', '#logout', '#settingsBtn', '#sectionsBtn', '#camToggle', '#upload', '#textForm', '#docUpload', '#viewer', '#sectionsRoot'].filter((s) => document.querySelector(s))")
        check(not gone, f"{name}: settings, log-out, sections, camera, uploads are out of the page", gone)
        bad = set()
        for _ in range(45):
            p.keyboard.press("Tab")
            bad.add(p.evaluate(FOCUS))
        check(bad <= {""}, f"{name}: Tab never reaches anything else", bad)
        for h in ("#/documents", "#/sections", "#/camera"):
            p.evaluate("(h) => { location.hash = h; }", h)
            p.wait_for_timeout(80)
            ok = p.evaluate("location.hash === '#/' && !document.body.classList.contains('vs-active')")
            check(ok and not p.evaluate(LEAKS), f"{name}: {h} shows nothing", p.evaluate("location.hash"))
        codes = p.evaluate("""async () => { const out = {}; for (const u of ['/api/docs', '/api/history', '/api/memory', '/api/me', '/office/x']) out[u] = (await fetch(u)).status; return out; }""")
        check(set(codes.values()) == {403}, f"{name}: the server refuses the rest", codes)
        cam = p.evaluate("navigator.mediaDevices ? navigator.mediaDevices.getUserMedia({video: true}).then(() => 'on', (e) => e.name) : 'none'")
        check(cam in ("NotAllowedError", "none"), f"{name}: the camera stays off", cam)
        keys = p.evaluate("""() => { const out = {};
          const press = (o) => { const e = new KeyboardEvent('keydown', {bubbles: true, cancelable: true, ...o}); document.body.dispatchEvent(e); return e.defaultPrevented; };
          for (const key of ['p', 's', 'o', 'u']) out['Ctrl+' + key] = press({key, ctrlKey: true});
          out.m = press({key: 'm'});
          for (const t of ['dragover', 'drop']) { const e = new DragEvent(t, {bubbles: true, cancelable: true, dataTransfer: new DataTransfer()});
            document.body.dispatchEvent(e); out[t] = e.defaultPrevented; }
          out.window = window.open('/') === null; return out; }""")
        check(all(keys.values()), f"{name}: print, save, open, mute, file drops and new windows are blocked", keys)

    def first_paint(self):
        """The server's page and the style sheets alone (scripts off) already show nothing of the grown-up interface."""
        self.kids_on("Emma")
        ctx = self.b.new_context(viewport={"width": 1024, "height": 768}, java_script_enabled=False)
        p = ctx.new_page()
        p.goto(URL + "/")
        left = p.evaluate(LEAKS)
        check(p.evaluate("document.body.classList.contains('kids') && !window.VVKids") and not left, "first paint: nothing of the grown-up interface without any script", left)
        ctx.close()
        self.s.state.sess.kids = None

    def kids_looks(self):
        for size, dark, who in (("tablet", False, "Emma"), ("tabletp", False, "小安"), ("phone", False, "Emma"), ("phonel", False, "小安"), ("desktop", True, "Emma")):
            self.kids_on(who)
            p = self.page(size, dark)
            p.goto(URL + "/#/documents")
            self.locked(p, size)
            self.shot(p, f"home_{size}")
            over = p.evaluate(UNDER_LOCK)
            check(not over, f"{size}: the lock covers no button of the pad", over)
            p.evaluate("for (const k of ['--sat', '--sar', '--sab', '--sal']) document.documentElement.style.setProperty(k, '47px')")   # a notch on any side
            p.wait_for_timeout(250)
            over = p.evaluate(UNDER_LOCK)
            check(not over, f"{size}: also beside a notch", over)
            p.evaluate("for (const k of ['--sat', '--sar', '--sab', '--sal']) document.documentElement.style.removeProperty(k)")
            p.wait_for_timeout(250)
            self.tap(p, "#vvKidsLock")
            p.wait_for_selector("#vvKidsPin[open]")
            box = p.evaluate("(() => { const r = document.querySelector('.vvk-pin-card').getBoundingClientRect(), d = document.querySelector('#vvKidsPin'); return [r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight, d.scrollHeight - d.clientHeight]; })()")
            check(box[0] and box[1] <= 0, f"{size}: the PIN pad fits the window", box)
            small = p.evaluate("[...document.querySelectorAll('.vvk-key')].filter((b) => { const r = b.getBoundingClientRect(); return r.width < 64 || r.height < 64; }).length")
            check(small == 0, f"{size}: PIN buttons are at least 64 px")
            self.shot(p, f"pin_{size}{'_dark' if dark else ''}")
            p.context.close()
        self.s.state.sess.kids = None

    def timers(self):
        """The PIN pad closes by itself, the session is kept alive while the page is used, a permission change arrives."""
        st = self.s.state
        self.kids_on()
        p = self.page("tablet")
        p.clock.install()
        p.goto(URL + "/")
        wait(p, "window.VVKids && VVKids.active() && !document.querySelector('#settingsBtn')")
        p.evaluate("VVKids.askPin()")
        p.clock.run_for(20000)
        p.keyboard.press("5")
        p.clock.run_for(20000)
        check(p.locator("#vvKidsPin").evaluate("d => d.open"), "the PIN pad stays open while it is used")
        p.clock.run_for(11000)
        check(not p.locator("#vvKidsPin").evaluate("d => d.open"), "the PIN pad closes after 30 s without input")
        n = st.calls.count(("GET", "/api/kids"))
        p.mouse.click(5, 5)
        st.store.save_profile("tester", {"id": self.pid(), "music": False})
        p.clock.run_for(4 * 60000 + 31000)
        p.wait_for_timeout(300)
        check(st.calls.count(("GET", "/api/kids")) == n + 1, "one ping after 4 minutes of use", st.calls.count(("GET", "/api/kids")) - n)
        check(p.evaluate("VVKids.active().music") is False, "a changed permission arrives with the ping")
        st.store.save_profile("tester", {"id": self.pid(), "music": True})
        p.clock.run_for(30 * 60000)
        p.wait_for_timeout(300)
        check(st.calls.count(("GET", "/api/kids")) <= n + 3, "no more pings when nobody is there", st.calls.count(("GET", "/api/kids")) - n)
        p.context.close()
        st.sess.kids = None

    def music(self):
        """A song card leaves the hidden conversation and becomes the small player."""
        self.kids_on()
        p = self.page("tablet")
        p.goto(URL + "/")
        wait(p, "window.VVKids && VVKids.active() && !document.querySelector('#settingsBtn')")
        p.evaluate("""() => {
          window.__m = VVMusic.create({ t: (k) => VVI18n.one(k), nowPlayingEl: document.createElement('div') });
          const li = document.createElement('li'), body = document.createElement('span'); li.append(body); document.getElementById('log').append(li);
          const ev = { type: 'music', status: 'ok', query: 'twinkle', mode: 'single', results: [
            { id: 'aaaaaaaaaaa', title: 'Twinkle Twinkle Little Star', channel: 'Kids Songs', duration_s: 121 }, { id: 'bbbbbbbbbbb', title: 'Another one', channel: 'X', duration_s: 60 }] };
          window.__card = __m.card(ev); body.after(window.__card); window.__ev = ev;
        }""")
        p.wait_for_selector("#vvKidsMusic .music-card")
        p.evaluate("__m.play(VVMusic.cleanResults(__ev)[0], __card)")
        p.wait_for_selector("#vvKidsMusic iframe")
        check(p.evaluate("getComputedStyle(document.querySelector('#vvKidsMusic iframe')).pointerEvents") == "none", "the player itself cannot be tapped")
        links = p.evaluate("[...document.querySelectorAll('a[href]')].filter((a) => a.checkVisibility()).map((a) => a.href)")
        check(not links, "no link leaves the app", links)
        small = p.evaluate("[...document.querySelectorAll('#vvKidsMusic button')].filter((b) => b.checkVisibility()).map((b) => [b.className, b.getBoundingClientRect()]).filter(([, r]) => r.width < 47 || r.height < 47).map(([c, r]) => `${c} ${r.width}x${r.height}`)")
        check(not small, "the player's buttons are at least 48 px", small)
        self.shot(p, "music_tablet")
        self.tap(p, "#vvKidsMusic > .vvk-x")
        check(p.locator("#vvKidsMusic").count() == 0 and not p.evaluate("__m.isActive()"), "closing the player stops the song")
        p.context.close()
        self.s.state.sess.kids = None

    def frozen_tab(self):
        """A parent's tab that missed the message (a tablet freezes tabs in the background) is checked when it is shown."""
        self.s.state.sess.kids = None
        p = self.page("tablet")
        p.add_init_script("delete window.BroadcastChannel;")
        p.goto(URL + "/")
        wait(p, "window.VVKids && window.VVPanel && document.querySelector('#settingsBtn')")
        check(not p.evaluate("document.body.classList.contains('kids')"), "frozen tab: the parent's page is open")
        self.kids_on("Emma")
        p.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        wait(p, "window.VVKids && VVKids.active() && document.readyState === 'complete' && !document.querySelector('#settingsBtn')")
        left = p.evaluate(LEAKS)
        check(not left, "frozen tab: it turns into the Kids mode page as soon as it is shown", left)
        self.s.state.sess.kids = None
        p.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        wait(p, "!document.body.classList.contains('kids') && !!window.VVPanel")
        check(True, "frozen tab: and back when Kids mode has ended")
        p.context.close()

    def enter_by_voice(self):
        """VVKids.enter() for the voice command: a problem is shown, then Kids mode starts."""
        p = self.page("phone")
        p.goto(URL + "/")
        wait(p, "!!window.VVKids")
        p.evaluate("VVKids.enter('nope')")
        p.wait_for_selector("#vvKidsToast")
        check("choose a child" in p.locator("#vvKidsToast").inner_text(), "enter(): the server's message is shown")
        p.evaluate("(id) => { VVKids.enter(id); }", self.pid("小安"))
        wait(p, "document.body.classList.contains('kids')")
        wait(p, "!document.querySelector('#settingsBtn') && VVI18n.getLang() === 'zh'")
        title = p.evaluate("document.querySelector('#vvKidsLock').title")
        check(p.evaluate("document.documentElement.lang") == "zh-Hant-TW" and title.startswith(p.evaluate("VVKids.STRINGS['kids.lock'].zh")), "the page speaks the child's language", title)
        saved = p.evaluate("JSON.parse(localStorage.getItem('vv.settings.v1')).uiLang")
        check(saved == "en", "the parent's own language setting is unchanged", saved)
        self.s.state.sess.kids = None
        p.context.close()

    def voice(self):
        """Voiceprint: consent first, three clips from the (fake) microphone, then deletable."""
        p = self.page("tablet")
        self.open_tab(p)
        card = f".vvk-kid[data-kid='{self.pid()}']"
        self.tap(p, f"{card} .vvk-voice summary")
        check(p.locator(f"{card} [data-act=voice-record]").is_disabled(), "voiceprint: no recording without consent")
        p.check(f"{card} .vvk-agree input")
        self.tap(p, f"{card} [data-act=voice-record]")
        for n in range(3):
            p.wait_for_selector(f"{card} [data-act=voice-clip]:not(:disabled)")
            if n == 0:
                self.shot(p, "tab_voice", card)
            self.tap(p, f"{card} [data-act=voice-clip]")
            p.wait_for_selector(f"{card} [data-act=voice-clip]:disabled")
        p.wait_for_selector(f"{card} [data-act=voice-delete]", timeout=9000)
        check(next(k for k in self.s.state.store.profiles("tester") if k["name"] == "Emma")["voice"], "voiceprint: three clips are sent and only the vector is stored")
        check(p.evaluate("location.hash") in ("", "#/"), "voiceprint: the page is back on Home")
        self.tap(p, f"{card} [data-act=voice-delete]")
        p.wait_for_selector(f"{card} .vvk-agree", state="attached")
        check(not next(k for k in self.s.state.store.profiles("tester") if k["name"] == "Emma")["voice"], "voiceprint: can be deleted")
        p.context.close()


def main() -> int:
    if "--serve" in sys.argv:
        with Server() as s:
            print(f"serving {URL} (password {PASSWORD!r}); Ctrl-C stops", flush=True)
            s.thread.join()
        return 0
    from playwright.sync_api import sync_playwright
    only = [a for a in sys.argv[1:] if not a.startswith("-")]
    with Server() as s, sync_playwright() as pw:
        browser = pw.chromium.launch(env=emoji_env(s.tmp), args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
        tour = Tour(s, browser)
        for step in ("parents_tab", "start_and_lock", "first_paint", "frozen_tab", "enter_by_voice", "drawings", "voice", "tab_looks", "kids_looks", "music", "timers"):
            if only and step not in only:
                continue
            if step != "parents_tab":
                tour.seed()
            s.state.sess.kids = None
            for kind in ("pin", "password"):
                s.state.limiter.clear(kind, "tester")
            print(f"--- {step}", flush=True)
            try:
                getattr(tour, step)()
            except Exception as e:  # noqa: BLE001 - the other steps still run
                check(False, f"{step} ran to the end", f"{type(e).__name__}: {str(e)[:600]}")
        browser.close()
        check(not tour.errors, "no script errors and no CSP violations", tour.errors[:8])
    print(f"{len(DONE)} ok, {len(FAILED)} failed; screenshots in {SHOTS}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
