"""Mobile layout screenshots and checks (phone viewports, light and dark), against a scratch server only.

Reuses scripts/ui_v3_screens.py (scratch server tests/ui_v3_fake_server.py with fake models and fake music,
login, fake YouTube embed routing, problem collection) on port 7879 (VV_MOBILE_PORT, 7879 or 7880).
For each viewport 360x740 and 390x844 (device scale 2, is_mobile, has_touch) and each color scheme (light, dark):
    home      after login
    list      "play songs by Coldplay" -> the 10-song list card (.music-card.is-list)
    sheet     after "Show all" (.mc-qmore); on phones the queue should be a bottom sheet (.mc-queue.is-sheet)
    settings  the settings dialog (#settingsBtn), closed again with Escape
plus an "iphone" variant (390x844, light) whose init script sets :root{--sat:47px;--sab:34px} to emulate the
safe-area insets: home + settings.
Screenshots: screenshots/ui-mobile/<vw>x<vh>-<scheme>-<name>.png (iphone: <vw>x<vh>-iphone-<name>.png).

Checks (failures collected, exit code 1 if any):
    no horizontal scroll on every shot (documentElement.scrollWidth <= innerWidth + 1);
    tap targets: every visible button, a[href], input[type=checkbox], input[type=radio] + span, .mc-qrow and
    label.icon-btn in the header (.top) and in the music card / queue sheet is at least 44x44 px
    (.mc-qrow: height >= 48 only);
    console errors, page errors, CSP violations and external requests (as in ui_v3_screens.Run.problems()).

    PLAYWRIGHT_BROWSERS_PATH=/workspace/vision-voice-ui/.cache/ms-playwright \\
        .venv/bin/python -I scripts/ui_mobile_screens.py [--only home,list,sheet,settings,iphone] [--keep-going]
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ui_v3_screens as v3  # noqa: E402

ROOT = v3.ROOT
SHOTS = v3.SHOTS / "ui-mobile"
PORT = int(os.environ.get("VV_MOBILE_PORT", "7879"))
assert PORT in (7879, 7880), "scratch port only: 7879 or 7880 (7870 is live, the others belong to other instances)"
URL = f"http://127.0.0.1:{PORT}"
# ui_v3_screens reads these module globals at call time (Server, Run._only_local, login)
v3.PORT, v3.URL = PORT, URL
Failure = v3.Failure

VIEWPORTS = ((360, 740), (390, 844))
SCHEMES = ("light", "dark")
STEPS = ("home", "list", "sheet", "settings")
IPHONE_VP = (390, 844)
FAKE_MEDIA = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]

# The page's CSP (style-src 'self') blocks an injected <style>; CSSOM setProperty on :root is allowed.
SAFE_AREA = """
(() => {
  const set = () => {
    document.documentElement.style.setProperty('--sat', '47px');
    document.documentElement.style.setProperty('--sab', '34px');
  };
  if (document.documentElement) set(); else document.addEventListener('DOMContentLoaded', set);
})();
"""

# Visible tap targets inside the given roots: [{desc, w, h, row}]
TAPS_JS = """(roots) => {
  const SEL = 'button, a[href], input[type=checkbox], input[type=radio] + span, .mc-qrow, label.icon-btn';
  const seen = new Set(), out = [];
  const visible = (e) => {
    const r = e.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    for (let n = e; n && n.nodeType === 1; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (cs.display === 'none' || cs.visibility === 'hidden' || cs.visibility === 'collapse') return false;
      if (n === e && parseFloat(cs.opacity) === 0) return false;
      if (n.hidden) return false;
    }
    return true;
  };
  const desc = (e) => {
    let s = e.tagName.toLowerCase() + (e.id ? '#' + e.id : '');
    if (typeof e.className === 'string' && e.className.trim()) s += '.' + e.className.trim().split(/\\s+/).join('.');
    if (e.type && e.tagName === 'INPUT') s += '[type=' + e.type + ']';
    const t = (e.getAttribute('aria-label') || e.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 30);
    return t ? s + ' "' + t + '"' : s;
  };
  for (const rs of roots) {
    for (const root of document.querySelectorAll(rs)) {
      for (const e of root.querySelectorAll(SEL)) {
        if (seen.has(e) || !visible(e)) continue;
        seen.add(e);
        const r = e.getBoundingClientRect();
        out.push({desc: (rs === '.top' ? 'header ' : 'card ') + desc(e), w: Math.round(r.width * 10) / 10,
                  h: Math.round(r.height * 10) / 10, row: e.classList.contains('mc-qrow')});
      }
    }
  }
  return out;
}"""


class Run(v3.Run):
    """One mobile browser context: like ui_v3_screens.Run (fake embeds, local-only network, problem collection),
    but with is_mobile/has_touch and a color scheme."""

    def __init__(self, browser, vp, scheme, tag, shots, init_script=None):  # noqa: PLR0913
        self.tag, self.shots, self.real_embed = tag, shots, False
        self.vp = vp
        self.ctx = browser.new_context(viewport={"width": vp[0], "height": vp[1]}, device_scale_factor=2,
                                       is_mobile=True, has_touch=True, color_scheme=scheme,
                                       permissions=["microphone", "camera"])
        self.ctx.add_init_script(v3.CSP_LISTENER)
        if init_script:
            self.ctx.add_init_script(init_script)
        self.errors: list[str] = []
        self.blocked: list[str] = []
        self.embed_plan: list[dict] = []
        self.embed_seen: list[str] = []
        self.ctx.route("**/*", self._only_local)
        self.ctx.route(v3.YT_THUMBS, lambda r: r.fulfill(status=200, content_type="image/jpeg", body=v3.THUMB))
        self.ctx.route(v3.YT_EMBED, self._fake_embed)
        self.page = self.ctx.new_page()
        self.page.on("console", lambda m: self.errors.append(f"console: {m.text}") if m.type == "error" else None)
        self.page.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))
        # "Failed to load resource" console messages carry no URL: record the failing responses as well
        self.page.on("response", lambda resp: self.errors.append(f"http {resp.status}: {resp.url}")
                     if resp.status >= 400 else None)

    def shot(self, name):
        p = SHOTS / f"{self.vp[0]}x{self.vp[1]}-{self.tag}-{name}.png"
        self.page.screenshot(path=str(p))
        self.shots.append(p.name)


class Checker:
    def __init__(self):
        self.failures: list[str] = []
        self.taps: dict[tuple, list[str]] = {}  # (vw, desc, size) -> where seen (dedup across schemes/shots)
        self.measured: set[tuple] = set()  # (vw, desc): distinct tap targets measured

    def overflow(self, r: Run, name: str):
        sw, iw = r.page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
        if sw > iw + 1:
            wide = r.page.evaluate("""() => [...document.querySelectorAll('body *')]
                .filter((e) => e.getBoundingClientRect().right > window.innerWidth + 1 && e.offsetParent !== null)
                .slice(0, 5).map((e) => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') +
                     (typeof e.className === 'string' && e.className.trim() ? '.' + e.className.trim().split(/\\s+/).join('.') : '')
                     + ' (right ' + Math.round(e.getBoundingClientRect().right) + ')')""")
            self.failures.append(f"{r.vp[0]}x{r.vp[1]} {r.tag} {name}: horizontal scroll (scrollWidth {sw} > "
                                 f"innerWidth {iw}; past the right edge: {', '.join(wide) or '?'})")

    def tap_targets(self, r: Run, name: str, roots):
        for t in r.page.evaluate(TAPS_JS, list(roots)):
            self.measured.add((r.vp[0], t["desc"]))
            if t["row"]:
                bad = t["h"] < 48
                need = "height >= 48"
            else:
                bad = t["h"] < 44 or t["w"] < 44
                need = ">= 44x44"
            if bad:
                key = (f"{r.vp[0]}x{r.vp[1]}", t["desc"], f"{t['w']}x{t['h']}", need)
                self.taps.setdefault(key, []).append(f"{r.tag}-{name}")

    def check(self, r: Run, name: str, card: bool):
        self.overflow(r, name)
        self.tap_targets(r, name, [".top"] + ([".music-card", ".mc-queue.is-sheet"] if card else []))

    def all_failures(self) -> list[str]:
        out = list(self.failures)
        for (vp, desc, size, need), where in self.taps.items():
            out.append(f"{vp} tap target {desc}: {size} px (needs {need}) in {', '.join(where)}")
        return out


# ---------------------------------------------------------------- steps

def step_home(r: Run, c: Checker):
    r.page.wait_for_timeout(500)
    r.shot("home")
    c.check(r, "home", card=False)


def step_list(r: Run, c: Checker):
    p = r.page
    r.plan_embeds([])
    v3.send_text(r, v3.LIST_TEXT)
    try:
        p.wait_for_selector(v3.SEL["list_card"], state="visible", timeout=20000)
    except Exception:
        raise Failure(f"no list card ({v3.SEL['list_card']}) after {v3.LIST_TEXT!r}") from None
    q = v3.queue(r)
    if q["n"] != v3.LIST_SIZE:
        raise Failure(f"queue has {q['n']} rows, expected {v3.LIST_SIZE}")
    v3.wait_turn_over(r, 20000)
    p.locator(v3.SEL["list_card"]).last.scroll_into_view_if_needed()
    p.wait_for_timeout(500)
    r.shot("list")
    c.check(r, "list", card=True)


def step_sheet(r: Run, c: Checker, notes: list[str]):
    p = r.page
    card = p.locator(v3.SEL["list_card"]).last
    if card.count() == 0:
        raise Failure("no list card (the list step must run first)")
    more = card.locator(v3.SEL["queue_more"])
    if more.count() == 0 or not more.first.is_visible():
        raise Failure(f"no visible 'Show all' ({v3.SEL['queue_more']}) in the list card")
    more.first.click()
    p.wait_for_timeout(600)
    sheet = p.locator(".mc-queue.is-sheet")
    if sheet.count() == 0:
        msg = f"{r.vp[0]}x{r.vp[1]} {r.tag}: no .mc-queue.is-sheet after 'Show all' (inline expansion)"
        notes.append(msg)
        print("  NOTE", msg, flush=True)
    r.shot("sheet")
    c.check(r, "sheet", card=True)
    # close: "Show less" may now live in the sheet (a different .mc-qmore), so click the visible one
    closer = p.locator(f"{v3.SEL['queue_more']}:visible").last
    if closer.count() == 0:
        raise Failure("no visible .mc-qmore to close the expanded queue / sheet")
    closer.click()
    p.wait_for_timeout(500)
    if p.locator(".mc-queue.is-sheet:visible").count():
        raise Failure(".mc-queue.is-sheet still visible after clicking .mc-qmore again")


def step_settings(r: Run, c: Checker):
    p = r.page
    p.click(v3.SEL["settings_btn"])
    p.wait_for_selector(v3.SEL["settings_open"])
    p.wait_for_timeout(400)
    r.shot("settings")
    c.check(r, "settings", card=False)
    p.keyboard.press("Escape")
    p.wait_for_timeout(400)
    if p.query_selector(v3.SEL["settings_open"]):
        raise Failure("settings dialog still open after Escape")


# ---------------------------------------------------------------- runs

def run_one(browser, vp, scheme, tag, steps, c: Checker, keep_going: bool, shots, init_script=None) -> bool:
    r = Run(browser, vp, scheme, tag, shots, init_script)
    label = f"{vp[0]}x{vp[1]} {tag}"
    ok = True
    try:
        v3.login(r)
        for name, fn in steps:
            try:
                fn(r)
                print(f"  {label:18s} {name}: ok", flush=True)
            except Exception as e:  # noqa: BLE001
                ok = False
                c.failures.append(f"{label} {name}: {e}")
                print(f"  {label:18s} {name}: FAIL {e}", flush=True)
                try:
                    r.shot(f"FAIL-{name}")
                except Exception:  # noqa: BLE001
                    pass
                if not keep_going:
                    break
    except Exception as e:  # noqa: BLE001
        ok = False
        c.failures.append(f"{label}: {e}")
        print(f"  {label:18s} FAIL {e}", flush=True)
    finally:
        c.failures += [f"{label}: {m}" for m in r.problems()]
        r.close()
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="", help="comma list: home,list,sheet,settings,iphone")
    ap.add_argument("--keep-going", action="store_true", help="continue after a failed step")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright

    only = {s for s in a.only.split(",") if s}
    want = lambda s: not only or s in only  # noqa: E731
    v3.THUMB = v3.placeholder_jpeg()
    SHOTS.mkdir(parents=True, exist_ok=True)
    shots: list[str] = []
    notes: list[str] = []
    c = Checker()
    fns = {"home": step_home, "list": step_list, "sheet": lambda r, c: step_sheet(r, c, notes),
           "settings": step_settings}
    names = [s for s in STEPS if want(s)]
    if "sheet" in names and "list" not in names:
        names.insert(names.index("sheet"), "list")  # the sheet needs the list card
    steps = [(n, (lambda f: lambda r: f(r, c))(fns[n])) for n in names]
    with sync_playwright() as pw, v3.Server({}) as srv:
        print("server:", "; ".join(l for l in srv.lines if l.startswith(("music", "warning"))) or "up", flush=True)
        browser = pw.chromium.launch(args=FAKE_MEDIA + [f"--use-file-for-fake-audio-capture={v3.silent_wav()}",
                                                        "--autoplay-policy=no-user-gesture-required"])
        try:
            done = False
            if steps:
                for vp in VIEWPORTS:
                    for scheme in SCHEMES:
                        if not run_one(browser, vp, scheme, scheme, steps, c, a.keep_going, shots) \
                                and not a.keep_going:
                            done = True
                            break
                    if done:
                        break
            if want("iphone") and not (c.all_failures() and not a.keep_going):
                run_one(browser, IPHONE_VP, "light", "iphone",
                        [("home", lambda r: step_home(r, c)), ("settings", lambda r: step_settings(r, c))],
                        c, a.keep_going, shots, init_script=SAFE_AREA)
        finally:
            browser.close()
    print(f"tap targets measured: {len(c.measured)} distinct (viewport, element) pairs", flush=True)
    print(f"{len(shots)} screenshots in {SHOTS.relative_to(ROOT)}/: {', '.join(shots) or 'none'}")
    for n in notes:
        print("NOTE:", n)
    failures = c.all_failures()
    if failures:
        print("FAILURES:")
        for f in failures:
            print("  -", f)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
