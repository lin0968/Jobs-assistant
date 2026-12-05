"""UI v3 screenshots and browser checks (music card / player, sections, interface language), GPU-free.

Starts its own scratch server (tests/ui_v3_fake_server.py: the real app with slow fake models and a fake music
provider) on port 7884 with a temp users file, logs in as "tester" in headless Chromium (fake camera and
microphone) and saves PNGs to screenshots/v3-<name>-desktop.png and -phone.png (1280x800 and 390x844).
By default there is NO real network: every request that is not to the scratch server is blocked, the YouTube
embed (youtube-nocookie.com/embed/...) is served from tests/fake_yt_player.html and thumbnails (i.ytimg.com) are
a generated placeholder JPEG. Console errors, page errors, CSP violations and blocked requests are failures.

    PLAYWRIGHT_BROWSERS_PATH=/workspace/vision-voice-ui/.cache/ms-playwright \\
        .venv/bin/python -I scripts/ui_v3_screens.py [--only home,settings,...] [--keep-going]

Lead-only flags (they use the real network; never run them in automated tests):
    --real-embed    do not intercept youtube-nocookie.com / i.ytimg.com; only the music-playing shots
                    (v3-music-playing-real-*.png).
    --real-search   start the server with VV_REAL_MUSIC=1 (real YouTube Data API, key file at its configured
                    path) and make ONE search ("play Yellow Coldplay"); prints only status, result count and time.
                    With --real-embed too, the browser then types the same words (served from the server cache).
"""
from __future__ import annotations

import argparse
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "screenshots"
PY = ROOT / ".venv" / "bin" / "python"
FAKE_SERVER = ROOT / "tests" / "ui_v3_fake_server.py"
FAKE_YT = ROOT / "tests" / "fake_yt_player.html"
PORT = int(os.environ.get("VV_V3_PORT", "7884"))
assert PORT == 7884 or PORT > 7890, "scratch port only (7870 is live, 7871-7883 belong to other instances)"
URL = f"http://127.0.0.1:{PORT}"
PASSWORD = os.environ.get("VV_TEST_PASSWORD", "ui-v3-test-only-1")  # test-only value for the temp users file
VIEWPORTS = (("desktop", {"width": 1280, "height": 800}, 1), ("phone", {"width": 390, "height": 844}, 2))
MUSIC_TEXT = "play Yellow by Coldplay"
REAL_SEARCH_TEXT = "play Yellow Coldplay"
YT_EMBED = "https://www.youtube-nocookie.com/embed/**"
YT_THUMBS = "https://i.ytimg.com/**"

# ---- selectors in one place (music.js / sections.js were written in parallel: fix here if they differ) ----
# A comma list matches any of the alternatives.
SEL = {
    "ready": '#status[data-state="ready"]',
    "orb": "#orb",
    "text": "#textInput",
    "send": "#sendBtn",
    "sections_btn": "#sectionsBtn",
    "sections_root": "#sectionsRoot",
    "launcher": "#sectionsRoot .vs-launcher",  # static/sections.js
    "section_page": "#sectionsRoot .vs-page[data-section='camera']",
    # static/music.js classes
    "music_card": ".music-card",
    "card_play": ".music-card[data-status='ok'] .mc-play",
    "player_frame": "iframe.mc-frame[src*='youtube-nocookie.com/embed/']",
    "now_playing": "#nowPlaying",
    "np_pause": "#nowPlaying .np-toggle",
    "np_stop": "#nowPlaying .np-stop",
    "nokey_card": ".music-card[data-status='no_key']",
    "nokey_link": ".music-card[data-status='no_key'] a.mc-primary[href^='https://www.youtube.com/results?search_query=']",
    "settings_btn": "#settingsBtn",
    "settings_open": "#settings[open]",
    "settings_title": "#settingsTitle",
    "ui_lang": "input[name='uiLang'][value='{v}']",
    "settings_done": "#settingsForm footer button.primary",
}
QUIET_STATES = ("idle", "listening")  # the orb after music stops (idle: the mic was never started)

# Reports CSP violations from every frame to the console (page.on("console") collects them) and keeps a list.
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


# ---------------------------------------------------------------- scratch server

class Server:
    def __init__(self, env_extra: dict[str, str]):
        self.env_extra = env_extra
        self.proc: subprocess.Popen | None = None
        self.lines: list[str] = []

    def __enter__(self):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", PORT)) == 0:
                raise SystemExit(f"port {PORT} is already in use: stop the other scratch server first")
        users = Path(tempfile.mkdtemp(prefix="vv-ui3-")) / "users.json"
        env = {k: v for k, v in os.environ.items() if k not in ("VV_REAL_MUSIC", "VV_FAKE_MUSIC", "VV_FAKE_SAY_MUSIC")}
        env.update({"VV_TEST_PASSWORD": PASSWORD, "PYTHONDONTWRITEBYTECODE": "1", **self.env_extra})
        self.proc = subprocess.Popen([str(PY), "-I", str(FAKE_SERVER), str(PORT), str(users)], cwd=ROOT, env=env,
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


# ---------------------------------------------------------------- page helpers

def placeholder_jpeg() -> bytes:
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (320, 180), (52, 64, 84))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 319, 179), outline=(120, 140, 170), width=4)
    d.polygon([(140, 60), (140, 120), (190, 90)], fill=(230, 235, 245))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return buf.getvalue()


class Run:
    """One browser context (one viewport) and its collected problems."""

    def __init__(self, browser, tag, viewport, scale, real_embed: bool, shots: list[str]):
        self.tag, self.shots, self.real_embed = tag, shots, real_embed
        self.ctx = browser.new_context(viewport=viewport, device_scale_factor=scale,
                                       permissions=["microphone", "camera"])
        self.ctx.add_init_script(CSP_LISTENER)
        self.errors: list[str] = []
        self.blocked: list[str] = []
        if not real_embed:
            # registered first = lowest priority: anything that is not the scratch server is blocked
            self.ctx.route("**/*", self._only_local)
            self.ctx.route(YT_THUMBS, lambda r: r.fulfill(status=200, content_type="image/jpeg", body=THUMB))
            self.ctx.route(YT_EMBED, self._fake_embed)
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

    def _fake_embed(self, route):
        if not FAKE_YT.exists():
            self.errors.append(f"missing {FAKE_YT.relative_to(ROOT)} (fake YouTube player)")
            route.abort()
            return
        route.fulfill(status=200, content_type="text/html; charset=utf-8", body=FAKE_YT.read_bytes())

    def shot(self, name):
        p = SHOTS / f"v3-{name}-{self.tag}.png"
        self.page.screenshot(path=str(p))
        self.shots.append(p.name)

    def state(self) -> str:
        return self.page.get_attribute(SEL["orb"], "data-state") or "?"

    def wait_state(self, states, timeout=15000):
        states = (states,) if isinstance(states, str) else tuple(states)
        sel = ", ".join(f'#orb[data-state="{s}"]' for s in states)
        try:
            self.page.wait_for_selector(sel, state="attached", timeout=timeout)
        except Exception:
            raise Failure(f"waited for orb state {states}, it is {self.state()!r}") from None

    def wait_visible(self, key, timeout=15000, what=None):
        try:
            return self.page.wait_for_selector(SEL[key], state="visible", timeout=timeout)
        except Exception:
            raise Failure(f"{what or key} not visible ({SEL[key]})") from None

    def problems(self) -> list[str]:
        csp = []
        try:
            csp = self.page.evaluate("window.__vvCsp || []")
        except Exception:  # noqa: BLE001
            pass
        out = list(self.errors) + [f"CSP violation: {v}" for v in csp if f"console: CSP violation: {v}" not in self.errors]
        out += [f"blocked external request: {u}" for u in sorted(set(self.blocked))]
        return out

    def close(self):
        self.ctx.close()


THUMB = b""


def login(r: Run):
    p = r.page
    p.goto(URL + "/login")
    p.fill("#username", "tester")
    p.fill("#password", PASSWORD)
    p.click("#loginBtn")
    p.wait_for_url(URL + "/")
    p.wait_for_selector(SEL["ready"], state="attached")
    p.wait_for_timeout(500)


def go_home(r: Run):
    r.page.evaluate("location.hash = '#/'")
    r.page.wait_for_timeout(300)


def set_ui_lang(r: Run, lang: str):
    r.page.check(SEL["ui_lang"].format(v=lang), force=True)
    r.page.wait_for_timeout(400)


def first_char_is_cjk(s: str) -> bool:
    s = s.strip()
    return bool(s) and "　" <= s[0] <= "鿿"


# ---------------------------------------------------------------- steps

def step_home(r: Run):
    lang = r.page.evaluate("document.documentElement.lang")
    if lang != "en":
        raise Failure(f"<html lang> is {lang!r}, expected 'en' (English interface by default)")
    r.shot("home")


def step_settings(r: Run):
    p = r.page
    p.click(SEL["settings_btn"])
    p.wait_for_selector(SEL["settings_open"])
    p.wait_for_timeout(300)
    title_en = p.inner_text(SEL["settings_title"])
    r.shot("settings")
    set_ui_lang(r, "zh")
    title_zh = p.inner_text(SEL["settings_title"])
    r.shot("settings-zh")
    lang_zh = p.evaluate("document.documentElement.lang")
    set_ui_lang(r, "en")
    p.click(SEL["settings_done"])
    p.wait_for_timeout(300)
    if first_char_is_cjk(title_en):
        raise Failure(f"English interface: settings title should start in English, got {title_en!r}")
    if not first_char_is_cjk(title_zh):
        raise Failure(f"中文 interface: settings title should start in Chinese, got {title_zh!r}")
    if lang_zh != "zh-Hant-TW":
        raise Failure(f"中文 interface: <html lang> is {lang_zh!r}, expected 'zh-Hant-TW'")


def step_sections(r: Run):
    p = r.page
    p.click(SEL["sections_btn"])
    p.wait_for_timeout(300)
    if not p.evaluate("location.hash").startswith("#/sections"):
        raise Failure(f"sections button did not open #/sections (hash {p.evaluate('location.hash')!r})")
    r.wait_visible("launcher", what="sections launcher")
    if p.is_visible("#home"):
        raise Failure("#home still visible on the launcher page")
    r.shot("sections")
    p.evaluate("location.hash = '#/camera'")
    r.wait_visible("section_page", what="camera section page")
    p.wait_for_timeout(300)
    r.shot("section-camera")
    go_home(r)
    if not p.is_visible("#home"):
        raise Failure("#home not visible after going back home")


def send_text(r: Run, text: str):
    r.page.fill(SEL["text"], text)
    r.page.click(SEL["send"])


def wait_turn_over(r: Run, timeout=20000):
    """Waits until the orb is no longer thinking or speaking (the turn and its spoken line are over)."""
    try:
        r.page.wait_for_function(
            "() => !['thinking', 'speaking'].includes(document.querySelector('#orb').dataset.state)",
            timeout=timeout)
    except Exception:
        raise Failure(f"turn did not finish, orb state {r.state()!r}") from None


def step_music_card(r: Run, text=MUSIC_TEXT):
    send_text(r, text)
    r.wait_visible("music_card", 20000, "music card")
    wait_turn_over(r)  # the spoken line ("Playing ...") has finished
    r.page.wait_for_timeout(500)
    r.shot("music-card")


def step_music_playing(r: Run, suffix=""):
    p = r.page
    if r.state() != "music":
        btn = r.wait_visible("card_play", what="card play button")
        btn.click()
    r.wait_state("music", 20000)
    r.wait_visible("now_playing", what="#nowPlaying pill")
    if not p.query_selector(SEL["player_frame"]):
        raise Failure("no youtube-nocookie embed iframe on the page")
    p.wait_for_timeout(1500 if not suffix else 6000)  # the real player needs longer to show a frame
    r.shot("music-playing" + suffix)
    if suffix:  # real embed: shots only
        return
    pause = r.wait_visible("np_pause", what="pause button in #nowPlaying")
    pause.click()
    r.wait_state(QUIET_STATES, 10000)
    p.wait_for_timeout(300)
    r.shot("music-paused")
    stop = r.wait_visible("np_stop", what="stop button in #nowPlaying")
    stop.click()
    r.wait_state(QUIET_STATES, 10000)
    p.wait_for_timeout(500)
    if p.is_visible(SEL["now_playing"]):
        raise Failure("#nowPlaying still visible after Stop")
    if p.query_selector(SEL["player_frame"]):
        raise Failure("player iframe still on the page after Stop")


def step_nokey(r: Run):
    send_text(r, MUSIC_TEXT)
    r.wait_visible("nokey_card", 20000, "no-key fallback card")
    link = r.wait_visible("nokey_link", what="'Search on YouTube' link")
    href = link.get_attribute("href") or ""
    if not href.startswith("https://www.youtube.com/results?search_query="):
        raise Failure(f"fallback link href {href!r}")
    if link.get_attribute("target") == "_blank" and "noopener" not in (link.get_attribute("rel") or ""):
        raise Failure("target=_blank link without rel=noopener")
    wait_turn_over(r)
    r.page.wait_for_timeout(300)
    r.shot("music-nokey")


def phone_overflow(r: Run):
    if r.tag == "phone" and r.page.evaluate("document.documentElement.scrollWidth > window.innerWidth"):
        wide = r.page.evaluate("""() => [...document.querySelectorAll('body *')]
            .filter((e) => e.getBoundingClientRect().right > window.innerWidth + 1 && e.offsetParent !== null)
            .slice(0, 4).map((e) => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') +
                 (typeof e.className === 'string' && e.className ? '.' + e.className.trim().split(/\\s+/).join('.') : ''))""")
        raise Failure(f"horizontal overflow on phone (past the right edge: {', '.join(wide) or '?'})")


STEPS_MAIN = (("home", step_home), ("settings", step_settings), ("sections", step_sections),
              ("music-card", step_music_card), ("music-playing", step_music_playing))


# ---------------------------------------------------------------- runs

def browse(pw, steps, real_embed=False, keep_going=False) -> tuple[list[str], list[str]]:
    """Runs the steps at both viewports against the running server. Returns (shots, failures)."""
    shots, failures = [], []
    browser = pw.chromium.launch(args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                                       "--autoplay-policy=no-user-gesture-required"])
    try:
        for tag, vp, scale in VIEWPORTS:
            r = Run(browser, tag, vp, scale, real_embed, shots)
            try:
                login(r)
                for name, fn in steps:
                    try:
                        fn(r)
                        phone_overflow(r)
                        print(f"  {tag:7s} {name}: ok", flush=True)
                    except Exception as e:  # noqa: BLE001
                        failures.append(f"{tag} {name}: {e}")
                        print(f"  {tag:7s} {name}: FAIL {e}", flush=True)
                        try:
                            r.shot(f"FAIL-{name}")
                        except Exception:  # noqa: BLE001
                            pass
                        if not keep_going:
                            break
            finally:
                failures += [f"{tag}: {m}" for m in r.problems()]
                r.close()
            if failures and not keep_going:
                break
    finally:
        browser.close()
    return shots, failures


def real_search_once() -> None:
    """ONE turn through the real YouTube provider; prints only the status, result count and time."""
    import httpx
    with httpx.Client(base_url=URL, timeout=30) as c:
        r = c.post("/api/login", json={"username": "tester", "password": PASSWORD})
        r.raise_for_status()
        cookie = r.cookies.get("vv_session")  # Secure cookie: httpx will not send it over http, so set it by hand
        t0 = time.perf_counter()
        resp = c.post("/api/turn", data={"text": REAL_SEARCH_TEXT, "speak": "0"},
                      headers={"Cookie": f"vv_session={cookie}"})
        dt = time.perf_counter() - t0
    status, count = f"http {resp.status_code}", None
    for line in resp.text.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "music":
            status, count = ev.get("status"), len(ev.get("results") or [])
            break
    print(f"real search: status={status} results={count} time={dt:.2f}s", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--real-embed", action="store_true", help="real YouTube embed and thumbnails (lead only)")
    ap.add_argument("--real-search", action="store_true", help="real YouTube Data API, one search (lead only)")
    ap.add_argument("--only", default="", help="comma list of steps: home,settings,sections,music-card,"
                                               "music-playing,nokey")
    ap.add_argument("--keep-going", action="store_true", help="continue after a failed step")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright

    global THUMB
    THUMB = placeholder_jpeg()
    SHOTS.mkdir(exist_ok=True)
    only = {s for s in a.only.split(",") if s}
    shots, failures = [], []
    with sync_playwright() as pw:
        if a.real_search or a.real_embed:
            env = {"VV_REAL_MUSIC": "1"} if a.real_search else {}
            with Server(env) as srv:
                print("server:", "; ".join(l for l in srv.lines if l.startswith(("music", "warning"))), flush=True)
                if a.real_search:
                    real_search_once()
                if a.real_embed:
                    text = REAL_SEARCH_TEXT if a.real_search else MUSIC_TEXT
                    s, f = browse(pw, (("music-card", lambda r: step_music_card(r, text)),
                                       ("music-playing", lambda r: step_music_playing(r, "-real"))),
                                  real_embed=True, keep_going=a.keep_going)
                    shots += s; failures += f
        else:
            steps = [s for s in STEPS_MAIN if not only or s[0] in only]
            if steps:
                with Server({}) as srv:
                    print("server:", "; ".join(l for l in srv.lines if l.startswith(("music", "warning"))), flush=True)
                    s, f = browse(pw, steps, keep_going=a.keep_going)
                    shots += s; failures += f
            if (not only or "nokey" in only) and (a.keep_going or not failures):
                with Server({"VV_FAKE_MUSIC": "nokey"}):
                    s, f = browse(pw, (("nokey", step_nokey),), keep_going=a.keep_going)
                    shots += s; failures += f
    print(f"{len(shots)} screenshots in {SHOTS.relative_to(ROOT)}/: {', '.join(shots) or 'none'}")
    if failures:
        print("FAILURES:")
        for f in failures:
            print("  -", f)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
