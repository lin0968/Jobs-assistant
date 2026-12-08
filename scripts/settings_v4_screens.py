"""Settings panel v4 + clock: browser checks and screenshots, GPU-free.

Starts its own scratch server (tests/ui_v3_fake_server.py: the real app with fake models) on port 7873 with a temp
users file and a temp VV_DATA_DIR, logs in as "tester" in headless Chromium (fake camera and microphone) and checks:
the header clock (Taipei time, en and zh formats), every panel tab (screenshots desktop 1280x800 and phone 390x844
in screenshots/v4set-<tab>-<desktop|phone>.png, plus v4set-home-*), arrow-key tab navigation, the live level meter
with the fake microphone, display name -> #who (also after a reload), a report with the turns of one typed turn
(file in the temp data dir, at most 5 turns), and a password change -> log out -> log in with the new password.
Every request that is not to the scratch server is blocked. Console errors, page errors, CSP violations and
blocked requests are failures.

    PLAYWRIGHT_BROWSERS_PATH=/workspace/vision-voice-ui/.cache/ms-playwright \\
        .venv/bin/python -I scripts/settings_v4_screens.py

The test password is VV_TEST_PASSWORD if set, else generated for this run (never printed).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "screenshots"
PY = ROOT / ".venv" / "bin" / "python"
FAKE_SERVER = ROOT / "tests" / "ui_v3_fake_server.py"
PORT = int(os.environ.get("VV_V4SET_PORT", "7873"))
if PORT != 7873:
    sys.exit("settings v4 checks use the scratch port 7873 only (7870 is the live app)")
URL = f"http://127.0.0.1:{PORT}"
PASSWORD = os.environ.get("VV_TEST_PASSWORD") or secrets.token_urlsafe(18)
NEW_PASSWORD = secrets.token_urlsafe(15)
VIEWPORTS = (("desktop", {"width": 1280, "height": 800}, 1), ("phone", {"width": 390, "height": 844}, 2),
             ("dark-desktop", {"width": 1280, "height": 800}, 1))  # one dark-mode pass (prefers-color-scheme: dark)
TABS = ("settings", "device", "user", "conversations", "memory", "report")
TAIPEI = timezone(timedelta(hours=8))
WD_EN = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
WD_ZH = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
MON_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

CSP_LISTENER = """
window.__vvCsp = [];
document.addEventListener('securitypolicyviolation', (e) => {
  const v = e.violatedDirective + ' ' + (e.blockedURI || '');
  window.__vvCsp.push(v);
  console.error('CSP violation: ' + v);
});
"""


class Failure(AssertionError):
    pass


class Server:
    def __init__(self):
        self.proc = None
        self.lines: list[str] = []
        self.tmp = Path(tempfile.mkdtemp(prefix="vv-v4set-"))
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
    def __init__(self, browser, tag, viewport, scale, shots):
        self.tag, self.shots = tag, shots
        self.ctx = browser.new_context(viewport=viewport, device_scale_factor=scale, permissions=["microphone", "camera"],
                                       color_scheme="dark" if tag.startswith("dark") else "light")
        self.ctx.add_init_script(CSP_LISTENER)
        self.errors: list[str] = []
        self.blocked: list[str] = []
        self.allow_403 = 0
        self.ctx.route("**/*", self._only_local)
        self.page = self.ctx.new_page()
        self.page.on("console", lambda m: self.errors.append(f"console: {m.text}") if m.type == "error" else None)
        self.page.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))

    def _only_local(self, route):
        u = route.request.url
        if u.startswith(URL + "/") or u.startswith(("data:", "blob:")):
            route.continue_()
        else:
            self.blocked.append(u.split("?")[0])
            route.abort()

    def shot(self, name):
        p = SHOTS / f"v4set-{name}-{self.tag}.png"
        self.page.screenshot(path=str(p))
        self.shots.append(p.name)

    def problems(self) -> list[str]:
        try:
            csp = self.page.evaluate("window.__vvCsp || []")
        except Exception:  # noqa: BLE001
            csp = []
        # step_password sends a wrong current password on purpose: one 403 console line is expected
        out, skip = [], self.allow_403
        for e in self.errors:
            if skip and "status of 403" in e:
                skip -= 1
                continue
            out.append(e)
        out += [f"CSP violation: {v}" for v in csp if f"console: CSP violation: {v}" not in self.errors]
        out += [f"blocked external request: {u}" for u in sorted(set(self.blocked))]
        return out

    def close(self):
        self.ctx.close()


# ---------------------------------------------------------------- helpers

def login(r: Run, password: str):
    p = r.page
    p.goto(URL + "/login")
    p.fill("#username", "tester")
    p.fill("#password", password)
    p.click("#loginBtn")
    p.wait_for_url(URL + "/", timeout=10000)
    p.wait_for_selector('#status[data-state="ready"]', state="attached")
    p.wait_for_timeout(400)


def expected_clock(lang: str, now: datetime) -> str:
    t = now.astimezone(TAIPEI)
    if lang == "zh":
        return f"{t.year}年{t.month}月{t.day}日 {WD_ZH[t.weekday()]} {t:%H:%M}"
    return f"{WD_EN[t.weekday()]} {t.day} {MON_EN[t.month - 1]} {t.year} {t:%H:%M}"


def check_clock(r: Run, lang: str):
    text = r.page.inner_text("#vvClock").strip()
    now = datetime.now(timezone.utc)
    want = {expected_clock(lang, now + timedelta(seconds=d)) for d in (-60, 0, 60)}
    if r.tag == "phone":  # compact form: weekday and year hidden by CSS
        want = {_compact(w, lang) for w in want}
    ok = re.sub(r"\s+", " ", text) in want
    if not ok:
        raise Failure(f"clock {lang}: {text!r}, expected one of {sorted(want)}")


def _compact(full: str, lang: str) -> str:
    if lang == "zh":  # "2026年12月8日 星期二 09:15" -> "12月8日 09:15"
        m = re.match(r"\d+年(\S+) \S+ (\d\d:\d\d)", full)
        return f"{m.group(1)} {m.group(2)}"
    parts = full.split(" ")  # "Tue 8 Dec 2026 09:15" -> "8 Dec 09:15"
    return f"{parts[1]} {parts[2]} {parts[4]}"


def wait_js(p, expr: str, timeout: int = 5000):
    """Polls a JS expression with evaluate (wait_for_function would need 'unsafe-eval' under the page's CSP)."""
    for _ in range(max(1, timeout // 100)):
        if p.evaluate(expr):
            return
        p.wait_for_timeout(100)
    raise Failure(f"timed out waiting for: {expr}")


def open_panel(r: Run):
    p = r.page
    if not p.evaluate("document.getElementById('settings').open"):
        p.click("#settingsBtn")
    p.wait_for_selector("#settings[open]")
    p.wait_for_timeout(200)


def close_panel(r: Run):
    r.page.click("#settings .vvp-head button")
    r.page.wait_for_selector("#settings:not([open])", state="attached")


def tab(r: Run, name: str):
    r.page.click(f"#vvTab-{name}")
    r.page.wait_for_selector(f'#vvTab-{name}[aria-selected="true"]', state="attached")
    r.page.wait_for_selector(f"#vvPane-{name}", state="visible")


def set_ui_lang(r: Run, lang: str):
    open_panel(r)
    tab(r, "settings")
    r.page.check(f"input[name='uiLang'][value='{lang}']", force=True)
    r.page.wait_for_timeout(300)


def no_page_overflow(r: Run):
    w = r.page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
    if w[0] > w[1] + 1:
        raise Failure(f"page wider than the viewport: {w[0]} > {w[1]}")


# ---------------------------------------------------------------- steps

def step_home_clock(r: Run, srv: Server):
    p = r.page
    p.wait_for_selector("#vvClock", state="visible")
    check_clock(r, "en")
    order = p.evaluate("""[...document.querySelector('header.top').children].map(e => e.id || e.className)""")
    if order.index("vvClock") > order.index("spacer"):
        raise Failure(f"clock should come before the spacer: {order}")
    r.shot("home")
    set_ui_lang(r, "zh")
    check_clock(r, "zh")
    close_panel(r)
    r.shot("home-zh")
    set_ui_lang(r, "en")
    close_panel(r)
    check_clock(r, "en")


def step_tabs(r: Run, srv: Server):
    p = r.page
    open_panel(r)
    for t in TABS:
        tab(r, t)
        if t == "device":
            p.wait_for_timeout(1500)
        else:
            p.wait_for_timeout(250)
        no_page_overflow(r)
        r.shot(t)
    # keyboard: ArrowRight from the last tab wraps to the first, ArrowLeft back
    p.focus("#vvTab-report")
    p.keyboard.press("ArrowRight")
    if p.get_attribute("#vvTab-settings", "aria-selected") != "true":
        raise Failure("ArrowRight on the last tab should select Settings")
    p.keyboard.press("ArrowLeft")
    if p.get_attribute("#vvTab-report", "aria-selected") != "true":
        raise Failure("ArrowLeft on Settings should select Report")
    p.keyboard.press("Home")
    if not p.evaluate("document.activeElement.id === 'vvTab-settings'"):
        raise Failure("Home should focus the Settings tab")
    # the app's settings form still works from the Settings tab (app.js listens for input)
    p.check("input[name='transcript']")  # make sure it is on, then off and on again
    p.uncheck("input[name='transcript']")
    if not p.evaluate("document.body.classList.contains('no-transcript')"):
        raise Failure("unchecking Show transcript in the Settings tab did not reach app.js")
    p.check("input[name='transcript']")
    # last-used tab is remembered: close on Device, reopen -> Device
    tab(r, "device")
    close_panel(r)
    open_panel(r)
    if p.get_attribute("#vvTab-device", "aria-selected") != "true":
        raise Failure("the panel should reopen on the last-used tab")
    tab(r, "settings")
    close_panel(r)


def step_device(r: Run, srv: Server):
    p = r.page
    open_panel(r)
    tab(r, "device")
    vals = []
    for _ in range(20):
        p.wait_for_timeout(150)
        vals.append(int(p.get_attribute("#vvPane-device .vvp-meter", "aria-valuenow") or 0))
    if max(vals) <= 0 or len(set(vals)) < 2:
        raise Failure(f"level meter does not move with the fake mic: {vals}")
    status = p.inner_text("#vvLevelStatus")
    if "denied" in status.lower() or not status.strip():
        raise Failure(f"level status: {status!r}")
    n_mics = p.evaluate("document.getElementById('vvMic').options.length")
    if n_mics < 2:
        raise Failure("microphone list should have Default plus the fake microphone")
    p.wait_for_selector("#vvCamPreview", state="visible", timeout=5000)
    # choosing a camera mirrors into the app's camera setting
    cam = p.evaluate("[...document.getElementById('vvCamera').options].map(o => o.value).find(v => v)")
    if cam:
        p.select_option("#vvCamera", cam)
        p.wait_for_timeout(300)
        got = p.evaluate("JSON.parse(localStorage.getItem('vv.settings.v1')).cameraId")
        if got != cam:
            raise Failure(f"camera choice did not reach app.js settings: {got!r}")
    # mute toggle reflects #muteBtn
    before = p.get_attribute("#muteBtn", "aria-pressed")
    p.click("#vvMute")
    p.wait_for_timeout(400)
    after = p.get_attribute("#muteBtn", "aria-pressed")
    mirror = p.get_attribute("#vvMute", "aria-pressed")
    if after != mirror:
        raise Failure(f"#vvMute aria-pressed {mirror} does not follow #muteBtn {after} (was {before})")
    p.fill("#vvVolume", "60")
    p.dispatch_event("#vvVolume", "input")
    if p.evaluate("JSON.parse(localStorage.getItem('vv.devices')).volume") != 0.6:
        raise Failure("volume not saved in vv.devices")
    p.click("#vvTestSound")
    tab(r, "settings")
    p.wait_for_timeout(300)
    if p.evaluate("!!document.getElementById('vvCamPreview').srcObject"):
        raise Failure("camera preview still running after leaving the Device tab")
    close_panel(r)


def step_display_name(r: Run, srv: Server):
    p = r.page
    open_panel(r)
    tab(r, "user")
    wait_js(p, "document.getElementById('vvUsername').textContent === 'tester'")
    p.fill("#vvDisplayName", "Tess Ter")
    p.click("#vvProfileForm button[type=submit]")
    wait_js(p, "document.getElementById('who').textContent === 'Tess Ter'", 5000)
    close_panel(r)
    p.reload()
    p.wait_for_selector('#status[data-state="ready"]', state="attached")
    wait_js(p, "document.getElementById('who').textContent === 'Tess Ter'", 5000)
    p.wait_for_timeout(3500)  # app.js health polling must not put the user name back
    if p.inner_text("#who") != "Tess Ter":
        raise Failure(f"#who after reload: {p.inner_text('#who')!r}")


def step_report(r: Run, srv: Server):
    p = r.page
    p.fill("#textInput", "Hello there")
    p.click("#sendBtn")
    p.wait_for_selector("#log li.msg.bot:not(.pending)", timeout=15000)
    p.wait_for_timeout(800)
    open_panel(r)
    tab(r, "report")
    p.check("input[name='kind'][value='problem']", force=True)
    p.fill("#vvReportText", "The test report text")
    p.check("#vvReportTurns")
    p.click("#vvPane-report summary")
    preview = p.inner_text("#vvReportPreview")
    if "Hello there" not in preview or "[Problem]" not in preview:
        raise Failure(f"report preview: {preview!r}")
    r.shot("report-filled")
    p.click("#vvReportForm button[type=submit]")
    p.wait_for_selector('#vvPane-report .vvp-status[data-state="ok"]', timeout=5000)
    files = sorted((srv.data / "reports").glob("*.json"))
    if not files:
        raise Failure("no report file in the temp data dir")
    rec = json.loads(files[-1].read_text())
    if rec.get("kind") != "problem" or rec.get("text") != "The test report text":
        raise Failure(f"report content: {rec}")
    turns = rec.get("turns") or []
    if not 1 <= len(turns) <= 5 or turns[0] != {"role": "user", "text": "Hello there"}:
        raise Failure(f"report turns: {turns}")
    close_panel(r)


def step_password(r: Run, srv: Server):
    global PASSWORD
    p = r.page
    open_panel(r)
    tab(r, "user")
    p.fill("#vvPwOld", PASSWORD)
    p.fill("#vvPwNew", "short")
    p.fill("#vvPwNew2", "short")
    p.click("#vvPasswordForm button[type=submit]")
    p.wait_for_selector('#vvPasswordForm .vvp-status[data-state="err"]')
    r.allow_403 = 1
    p.fill("#vvPwOld", "wrong-" + PASSWORD)
    p.fill("#vvPwNew", NEW_PASSWORD)
    p.fill("#vvPwNew2", NEW_PASSWORD)
    p.click("#vvPasswordForm button[type=submit]")
    p.wait_for_selector('#vvPasswordForm .vvp-status[data-state="err"]')
    p.wait_for_timeout(300)
    p.fill("#vvPwOld", PASSWORD)
    p.click("#vvPasswordForm button[type=submit]")
    p.wait_for_selector('#vvPasswordForm .vvp-status[data-state="ok"]', timeout=10000)
    PASSWORD = NEW_PASSWORD
    p.click("#vvLogout")
    p.wait_for_url(re.compile(r".*/login.*"), timeout=10000)
    login(r, PASSWORD)


def step_phone_layout(r: Run, srv: Server):
    p = r.page
    open_panel(r)
    box = p.evaluate("(() => { const r = document.getElementById('settings').getBoundingClientRect(); "
                     "return [r.width, window.innerWidth, getComputedStyle(document.querySelector('.vvp-tabs')).overflowX]; })()")
    if box[0] < box[1] - 1:
        raise Failure(f"phone: the panel should be full width ({box[0]} < {box[1]})")
    if box[2] not in ("auto", "scroll"):
        raise Failure(f"phone: tab strip should scroll horizontally, overflow-x={box[2]}")
    close_panel(r)
    if p.is_visible(".top h1") or not p.is_visible("#vvClock"):
        raise Failure("phone: the title should be hidden and the clock shown on a small phone")


def step_empty_groups(r: Run, srv: Server):
    """No visible settings group without content; an added fieldset with data-vv-group shows its group."""
    p = r.page
    open_panel(r)
    tab(r, "settings")
    blank = p.evaluate("""[...document.querySelectorAll('#settingsForm > .vvp-group')].filter((g) => g.offsetParent
        && ![...g.children].some((c) => c.tagName !== 'H3' && c.offsetHeight > 0)).map((g) => g.id)""")
    if blank:
        raise Failure(f"blank settings groups are visible: {blank}")
    close_panel(r)


def step_dark(r: Run, srv: Server):
    p = r.page
    if not p.evaluate("matchMedia('(prefers-color-scheme: dark)').matches"):
        raise Failure("dark run: prefers-color-scheme is not dark")
    r.shot("home")
    open_panel(r)
    for t in ("settings", "device", "user", "report"):
        tab(r, t)
        p.wait_for_timeout(400)
        r.shot(t)
    close_panel(r)


STEPS = {
    "desktop": (("home-clock", step_home_clock), ("tabs", step_tabs), ("device", step_device),
                ("display-name", step_display_name), ("report", step_report), ("password", step_password)),
    "phone": (("home-clock", step_home_clock), ("tabs", step_tabs), ("layout", step_phone_layout)),
    "dark-desktop": (("empty-groups", step_empty_groups), ("dark", step_dark)),
}


def main() -> int:
    from playwright.sync_api import sync_playwright
    SHOTS.mkdir(exist_ok=True)
    shots, failures = [], []
    with Server() as srv, sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                                           "--autoplay-policy=no-user-gesture-required"])
        try:
            for tag, vp, scale in VIEWPORTS:
                r = Run(browser, tag, vp, scale, shots)
                try:
                    login(r, PASSWORD)
                    for name, fn in STEPS[tag]:
                        try:
                            fn(r, srv)
                            print(f"  {tag:7s} {name}: ok", flush=True)
                        except Exception as e:  # noqa: BLE001
                            failures.append(f"{tag} {name}: {e}")
                            print(f"  {tag:7s} {name}: FAIL {e}", flush=True)
                            try:
                                r.shot(f"FAIL-{name}")
                            except Exception:  # noqa: BLE001
                                pass
                            break
                finally:
                    failures += [f"{tag}: {m}" for m in r.problems()]
                    r.close()
        finally:
            browser.close()
    print(f"{len(shots)} screenshots in screenshots/: {', '.join(shots) or 'none'}")
    if failures:
        print("FAILURES:")
        for f in failures:
            print("  -", f)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
