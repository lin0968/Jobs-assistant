"""UI v4 (hands-free) screenshots and browser checks, against a scratch server only.

Reuses scripts/ui_v3_screens.py (scratch server tests/ui_v3_fake_server.py with fake models and fake music, login,
fake YouTube embed routing, problem collection), but on port 7885. The real wake-word spotter runs in the server
(sherpa-onnx KWS, CPU): VV_MODELS_DIR (default /workspace/vision-voice/models) is passed to the server. The
microphone is a WAV made with Kokoro TTS (CPU): silence for most checks, and ~8 s silence + "Hey Jarvis" + ~8 s
silence (Chromium loops it) for the wake-word check. Screenshots: screenshots/v4-<name>-desktop.png / -phone.png.

Checks (each at 1280x800 and 390x844):
    autostart  no click after login -> orb "listening", no gate, mic dot "listening"; v4 layout. Shot "home".
    settings   the "Wake word" fieldset (default words) and the hold-to-talk note. Shot "settings".
    gate       --autoplay-policy=user-gesture-required: "Tap to start" gate, one tap -> listening; after a reload
               the gate is not shown again. Shot "gate". Headless Chromium ignores that flag, so the refusal is
               simulated (GATE_SIM); VV_V4_REAL_GATE=1 uses the flag alone (then tolerant: a note, no failure).
    wake       "play Yellow by Coldplay" -> music; the looping "Hey Jarvis" -> orb "command", player volume 15;
               after the 7 s command timeout -> "music", volume 100. Shots "command", "music".
    blocked    getUserMedia rejected with NotAllowedError, permission "denied" -> orb "blocked", mic dot "blocked",
               an error message about the blocked microphone. Shot "blocked".
Console errors, page errors, CSP violations and external requests are failures.

    PLAYWRIGHT_BROWSERS_PATH=/workspace/vision-voice-ui/.cache/ms-playwright \\
        .venv/bin/python -I scripts/ui_v4_screens.py [--only autostart,settings,gate,wake,blocked] [--keep-going]
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ui_v3_screens as v3  # noqa: E402

ROOT = v3.ROOT
SHOTS = v3.SHOTS
PORT = int(os.environ.get("VV_V4_PORT", "7885"))
assert PORT == 7885 or PORT > 7890, "scratch port only (7870 is live, 7871-7884 belong to other instances)"
URL = f"http://127.0.0.1:{PORT}"
# ui_v3_screens reads these module globals at call time (Server, Run._only_local, login)
v3.PORT, v3.URL = PORT, URL
MODELS = Path(os.environ.get("VV_MODELS_DIR", "/workspace/vision-voice/models"))
KOKORO = MODELS / "tts" / "kokoro-multi-lang-v1_1"
WAKE_PHRASE = "Hey Jarvis"
DEFAULT_WAKE_WORDS = "Hey Jarvis, 嘿 賈維斯, 賈維斯"
FAKE_MEDIA = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]
YT_FRAME = "youtube-nocookie.com/embed/"
Failure = v3.Failure

# navigator.mediaDevices.getUserMedia refuses (like a denied site permission) and the permission query says denied
BLOCK_MIC = """
(() => {
  const deny = () => Promise.reject(new DOMException('Permission denied', 'NotAllowedError'));
  if (navigator.mediaDevices) navigator.mediaDevices.getUserMedia = deny;
  if (navigator.permissions && navigator.permissions.query) {
    const q = navigator.permissions.query.bind(navigator.permissions);
    navigator.permissions.query = (d) => (d && (d.name === 'microphone' || d.name === 'camera'))
      ? Promise.resolve({ name: d.name, state: 'denied', onchange: null,
                          addEventListener() {}, removeEventListener() {} })
      : q(d);
  }
})();
"""

# Headless Chromium (chrome-headless-shell 159) ignores --autoplay-policy=user-gesture-required for AudioContext
# (it starts "running") and has no navigator.getAutoplayPolicy. The page asks getAutoplayPolicy first
# (static/app.js audioAllowed), so this simulates a browser that refuses audio until the user has interacted
# with the document (navigator.userActivation, reset by a reload).
GATE_SIM = """
navigator.getAutoplayPolicy = (kind) =>
  (navigator.userActivation && navigator.userActivation.hasBeenActive) ? 'allowed' : 'disallowed';
"""


# ---------------------------------------------------------------- microphone WAVs

def make_wavs(out: Path) -> tuple[Path, Path]:
    """silence.wav (20 s) and wake.wav (~8 s silence + "Hey Jarvis" + ~8 s silence), 48 kHz mono 16-bit."""
    import numpy as np
    import soundfile as sf
    sr = 48000
    silence, wake = out / "silence.wav", out / "wake.wav"
    sf.write(silence, np.zeros(sr * 20, dtype=np.float32), sr, subtype="PCM_16")
    import sherpa_onnx
    d = KOKORO
    # "Jarvis" is not in Kokoro's English lexicon (it would be skipped): an extra lexicon file with its phones
    extra = out / "lexicon-extra.txt"
    extra.write_text("jarvis ʤ ˈ ɑ ɹ v ə s\n", encoding="utf-8")
    kok = sherpa_onnx.OfflineTtsKokoroModelConfig(
        model=str(d / "model.onnx"), voices=str(d / "voices.bin"), tokens=str(d / "tokens.txt"),
        lexicon=f"{extra},{d / 'lexicon-us-en.txt'},{d / 'lexicon-zh.txt'}",
        data_dir=str(d / "espeak-ng-data"), dict_dir=str(d / "dict"))
    tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(kokoro=kok, num_threads=4, provider="cpu")))
    a = tts.generate(WAKE_PHRASE, sid=0, speed=1.0)
    x = np.asarray(a.samples, dtype=np.float32)
    # linear resample to 48 kHz (Kokoro: 24 kHz)
    n = int(round(len(x) * sr / a.sample_rate))
    x = np.interp(np.arange(n) * a.sample_rate / sr, np.arange(len(x)), x).astype(np.float32)
    peak = float(np.max(np.abs(x))) or 1.0
    x *= 0.7 / peak
    pad = np.zeros(sr * 8, dtype=np.float32)
    sf.write(wake, np.concatenate([pad, x, pad]), sr, subtype="PCM_16")
    print(f"mic wavs: silence 20 s, wake {(2 * len(pad) + len(x)) / sr:.1f} s ({WAKE_PHRASE!r} {len(x) / sr:.2f} s)",
          flush=True)
    return silence, wake


# ---------------------------------------------------------------- run helpers

class Run(v3.Run):
    def __init__(self, browser, tag, viewport, scale, shots, init_script: str | None = None):
        super().__init__(browser, tag, viewport, scale, False, shots)
        if init_script:
            self.ctx.add_init_script(init_script)  # applies from the next navigation (login) on

    def shot(self, name):
        p = SHOTS / f"v4-{name}-{self.tag}.png"
        self.page.screenshot(path=str(p))
        self.shots.append(p.name)

    def fresh_page(self):
        """Replaces the page with a new one (a new document without any user activation), same context."""
        old = self.page
        self.page = self.ctx.new_page()
        self.page.on("console", lambda m: self.errors.append(f"console: {m.text}") if m.type == "error" else None)
        self.page.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))
        old.close()


def wait_attr(r: Run, sel: str, what: str, timeout=15000):
    try:
        r.page.wait_for_selector(sel, state="attached", timeout=timeout)
    except Exception:
        raise Failure(f"{what}: {sel} not reached (orb {r.state()!r}, mic dot "
                      f"{r.page.get_attribute('#micDot', 'data-mic')!r})") from None


def player_frame(r: Run):
    frames = [f for f in r.page.frames if YT_FRAME in f.url]
    if not frames:
        raise Failure("no fake YouTube player frame")
    return frames[-1]


def player_info(r: Run) -> dict:
    return player_frame(r).evaluate(
        "() => ({state: document.getElementById('state').textContent, volume: window.fakeVolume})")


def wait_player(r: Run, key: str, value, timeout=5000, why=""):
    deadline = time.monotonic() + timeout / 1000
    info = {}
    while time.monotonic() < deadline:
        try:
            info = player_info(r)
            if info.get(key) == value:
                return info
        except Failure:
            pass
        except Exception:  # noqa: BLE001  (frame navigating)
            pass
        r.page.wait_for_timeout(100)
    raise Failure(f"{why}: fake player {key} should be {value!r}, player is {info or '?'}, orb {r.state()!r}")


def login_fresh(r: Run):
    """Logs in, then opens the app in a new page, so the app document has no user activation from the login."""
    v3.login(r)
    r.fresh_page()
    r.page.goto(URL + "/")
    r.page.wait_for_selector(v3.SEL["ready"], state="attached")


# ---------------------------------------------------------------- steps

def step_autostart(r: Run):
    p = r.page
    wait_attr(r, '#orb[data-state="listening"]', "autostart without a click", 15000)
    wait_attr(r, '#micDot[data-mic="listening"]', "mic dot", 5000)
    if p.is_visible("#gate"):
        raise Failure("#gate visible although autoplay is allowed")
    lay = p.evaluate("""() => {
      const q = (s) => document.querySelector(s);
      const kids = [...q('header.top').children];
      const ix = (id) => kids.findIndex((e) => e.id === id);
      const box = (e) => e ? e.getBoundingClientRect() : null;
      const orb = box(q('#orb')), center = box(q('.center'));
      const vis = (id) => { const b = box(q('#' + id)); return !!b && b.width > 0 && b.height > 0; };
      return {controls: !!q('.controls'), mute: !!q('#muteBtn'), reset: !!q('#chatDetails summary #reset'),
              cam: ix('camToggle'), photo: ix('photoBtn'), settings: ix('settingsBtn'),
              visCam: vis('camToggle'), visPhoto: vis('photoBtn'), visSettings: vis('settingsBtn'),
              dx: orb && center ? (orb.left + orb.width / 2) - (center.left + center.width / 2) : null};
    }""")
    bad = []
    if lay["controls"]:
        bad.append(".controls element present")
    if lay["mute"]:
        bad.append("#muteBtn present")
    if not lay["reset"]:
        bad.append("#reset not inside #chatDetails summary")
    for k in ("cam", "photo", "settings"):
        if lay[k] < 0:
            bad.append(f"#{ {'cam': 'camToggle', 'photo': 'photoBtn', 'settings': 'settingsBtn'}[k]} not a child of header.top")
    if min(lay["cam"], lay["photo"], lay["settings"]) >= 0:
        # next to the settings button: camToggle, photoBtn (+ the hidden #upload input), settingsBtn
        if not (lay["cam"] < lay["photo"] < lay["settings"] and lay["settings"] - lay["cam"] <= 3):
            bad.append(f"#camToggle/#photoBtn not next to #settingsBtn (header child indexes {lay['cam']}, "
                       f"{lay['photo']}, {lay['settings']})")
    for k in ("visCam", "visPhoto", "visSettings"):
        if not lay[k]:
            bad.append(f"{k[3:].lower()} button not visible")
    if lay["dx"] is None or abs(lay["dx"]) > 2:
        bad.append(f"orb not horizontally centred in .center (offset {lay['dx']} px)")
    if bad:
        raise Failure("layout: " + "; ".join(bad))
    p.wait_for_timeout(500)
    r.shot("home")


def step_settings(r: Run):
    p = r.page
    p.click(v3.SEL["settings_btn"])
    p.wait_for_selector(v3.SEL["settings_open"])
    p.wait_for_timeout(300)
    fs = p.locator("#settings fieldset", has=p.locator("input[name=wakeWords]"))
    if fs.count() != 1:
        raise Failure("no settings fieldset with input[name=wakeWords]")
    legend = fs.locator("legend").inner_text().strip()
    if not legend.startswith("Wake word"):
        raise Failure(f"wake fieldset legend {legend!r}, expected 'Wake word ...'")
    val = p.input_value("input[name=wakeWords]")
    if val != DEFAULT_WAKE_WORDS:
        raise Failure(f"wakeWords value {val!r}, expected {DEFAULT_WAKE_WORDS!r}")
    note = p.locator('#settings [data-i18n="set.holdNote"]')
    note.scroll_into_view_if_needed()
    if not note.is_visible():
        raise Failure("hold-to-talk note not visible")
    fs.scroll_into_view_if_needed()
    p.wait_for_timeout(300)
    r.shot("settings")
    p.click(v3.SEL["settings_done"])
    p.wait_for_timeout(300)


def step_gate(r: Run, notes: list[str]):
    login_fresh(r)
    p = r.page
    try:
        p.wait_for_selector('#gate:not([hidden]), #orb[data-state="listening"]', state="attached", timeout=10000)
    except Exception:
        raise Failure(f"neither the gate nor listening after login (orb {r.state()!r})") from None
    p.wait_for_timeout(300)
    r.shot("gate")
    if not p.is_visible("#gate"):
        msg = (f"{r.tag}: gate: headless Chromium allowed audio despite --autoplay-policy=user-gesture-required "
               f"(orb {r.state()!r}); the gate could not be checked")
        notes.append(msg)
        print("  NOTE", msg, flush=True)
        return
    if r.state() == "listening":
        raise Failure("orb already listening while the gate is shown")
    p.click("#gateBtn")
    p.wait_for_timeout(300)
    if p.is_visible("#gate"):
        raise Failure("#gate still visible after the tap")
    wait_attr(r, '#orb[data-state="listening"]', "listening after the gate tap", 10000)
    p.reload()
    p.wait_for_selector(v3.SEL["ready"], state="attached")
    p.wait_for_timeout(1500)
    if p.is_visible("#gate"):
        raise Failure("full #gate shown again after a reload (sessionStorage vv.gate)")
    label = p.inner_text("#stateLabel").strip()
    print(f"  {r.tag:7s} gate: after reload orb {r.state()!r}, status line {label!r}", flush=True)
    if r.state() != "listening" and not label.startswith("Tap to start"):
        raise Failure(f"after reload: orb {r.state()!r} and the status line {label!r} does not say 'Tap to start'")


def step_wake(r: Run):
    p = r.page
    v3.send_text(r, v3.MUSIC_TEXT)
    r.wait_visible("music_card", 20000, "music card")
    try:
        r.wait_state("music", 20000)
    except Failure:
        r.wait_visible("card_play", what="card play button").click()
        r.wait_state("music", 20000)
    wait_player(r, "state", "playing", 10000, "music start")
    wait_player(r, "volume", 100, 3000, "music start")
    t0 = time.monotonic()
    r.wait_state("command", 40000)
    print(f"  {r.tag:7s} wake: command after {time.monotonic() - t0:.1f} s of music", flush=True)
    wait_player(r, "volume", 15, 3000, "ducked after the wake word")
    wait_attr(r, '#micDot[data-mic="listening"]', "mic dot in command", 3000)
    r.shot("command")
    t1 = time.monotonic()
    try:
        r.wait_state("music", 15000)
    except Failure:
        # the VAD may have taken the end of the wake word as a command: the turn runs, then music comes back
        print(f"  {r.tag:7s} wake: note: not back to music within 15 s (orb {r.state()!r}), waiting for a turn",
              flush=True)
        r.wait_state("music", 25000)
    print(f"  {r.tag:7s} wake: back to music after {time.monotonic() - t1:.1f} s", flush=True)
    wait_player(r, "volume", 100, 3000, "unducked after the command timeout")
    p.wait_for_timeout(300)
    r.shot("music")
    r.wait_visible("np_stop", what="stop button in #nowPlaying").click()
    r.wait_state(("listening", "hearing", "thinking", "speaking"), 10000)


def step_blocked(r: Run):
    p = r.page
    wait_attr(r, '#orb[data-state="blocked"]', "blocked microphone", 15000)
    wait_attr(r, '#micDot[data-mic="blocked"]', "mic dot", 5000)
    msgs = p.eval_on_selector_all(".msg.sys.err", "els => els.map((e) => e.textContent)")
    if not any("microphone" in m.lower() and "blocked" in m.lower() for m in msgs):
        raise Failure(f"no .msg.sys.err about the blocked microphone (messages: {msgs})")
    p.wait_for_timeout(300)
    r.shot("blocked")


# ---------------------------------------------------------------- runs

def browse(pw, args, steps, keep_going, failures, shots, init_script=None, login=v3.login):
    browser = pw.chromium.launch(args=args)
    try:
        for tag, vp, scale in v3.VIEWPORTS:
            r = Run(browser, tag, vp, scale, shots, init_script)
            ok = True
            try:
                if login:
                    login(r)
                for name, fn in steps:
                    try:
                        fn(r)
                        v3.phone_overflow(r)
                        print(f"  {tag:7s} {name}: ok", flush=True)
                    except Exception as e:  # noqa: BLE001
                        ok = False
                        failures.append(f"{tag} {name}: {e}")
                        print(f"  {tag:7s} {name}: FAIL {e}", flush=True)
                        try:
                            r.shot(f"FAIL-{name}")
                        except Exception:  # noqa: BLE001
                            pass
                        if not keep_going:
                            break
            except Exception as e:  # noqa: BLE001
                ok = False
                failures.append(f"{tag}: {e}")
                print(f"  {tag:7s} FAIL {e}", flush=True)
            finally:
                failures += [f"{tag}: {m}" for m in r.problems()]
                r.close()
            if not ok and not keep_going:
                break
    finally:
        browser.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="", help="comma list of checks: autostart,settings,gate,wake,blocked")
    ap.add_argument("--keep-going", action="store_true", help="continue after a failed step")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright

    only = {s for s in a.only.split(",") if s}
    want = lambda s: not only or s in only  # noqa: E731
    v3.THUMB = v3.placeholder_jpeg()
    SHOTS.mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="vv-ui4-"))
    silence, wake = make_wavs(tmp)
    shots: list[str] = []
    failures: list[str] = []
    notes: list[str] = []
    stop = lambda: failures and not a.keep_going  # noqa: E731
    with sync_playwright() as pw, v3.Server({"VV_MODELS_DIR": str(MODELS)}) as srv:
        print("server:", "; ".join(l for l in srv.lines if l.startswith(("music", "warning"))) or "up", flush=True)
        allow = ["--autoplay-policy=no-user-gesture-required"]
        main_steps = [s for s in (("autostart", step_autostart), ("settings", step_settings)) if want(s[0])]
        if main_steps:
            browse(pw, FAKE_MEDIA + allow + [f"--use-file-for-fake-audio-capture={silence}"], main_steps,
                   a.keep_going, failures, shots)
        if want("gate") and not stop():
            browse(pw, FAKE_MEDIA + ["--autoplay-policy=user-gesture-required",
                                     f"--use-file-for-fake-audio-capture={silence}"],
                   [("gate", lambda r: step_gate(r, notes))], a.keep_going, failures, shots, login=None,
                   init_script=None if os.environ.get("VV_V4_REAL_GATE") == "1" else GATE_SIM)
        if want("wake") and not stop():
            browse(pw, FAKE_MEDIA + allow + [f"--use-file-for-fake-audio-capture={wake}"], [("wake", step_wake)],
                   a.keep_going, failures, shots)
        if want("blocked") and not stop():
            browse(pw, allow, [("blocked", step_blocked)], a.keep_going, failures, shots, init_script=BLOCK_MIC)
    print(f"{len(shots)} screenshots in {SHOTS.relative_to(ROOT)}/: {', '.join(shots) or 'none'}")
    for n in notes:
        print("NOTE:", n)
    if failures:
        print("FAILURES:")
        for f in failures:
            print("  -", f)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
