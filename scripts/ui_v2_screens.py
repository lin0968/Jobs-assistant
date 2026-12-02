"""UI v2 screenshots and a smoke check against the scratch UI instance (scripts/dev_ui.sh, fake models, port 7871).

Headless Chromium with fake devices: the camera is Chromium's test pattern, the microphone plays a speech clip
(made on the CPU with Kokoro) between stretches of silence, so the real in-browser VAD detects a turn and sends
it automatically. Captures each orb state at desktop (1280x800) and phone (390x844) width into screenshots/.
"paused" and "error" are forced through the page's state machine (they need 1+ minutes or a failure).

    PLAYWRIGHT_BROWSERS_PATH=.cache/ms-playwright /workspace/vision-voice/.venv/bin/python -I scripts/ui_v2_screens.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
URL = os.environ.get("VV_TEST_URL", "http://127.0.0.1:7871").rstrip("/")
assert not URL.endswith(":7870"), "never against the live service"
PASSWORD = os.environ.get("VV_TEST_PASSWORD", "ui-dev-test-only-1")
SHOTS = ROOT / "screenshots"
MODELS = Path(os.environ.get("VV_MODELS_DIR", "/workspace/vision-voice/models"))


def make_clip(path: Path) -> None:
    import sherpa_onnx
    k = MODELS / "tts" / "kokoro-multi-lang-v1_1"
    cfg = sherpa_onnx.OfflineTtsKokoroModelConfig(
        model=str(k / "model.onnx"), voices=str(k / "voices.bin"), tokens=str(k / "tokens.txt"),
        lexicon=f"{k / 'lexicon-us-en.txt'},{k / 'lexicon-zh.txt'}", data_dir=str(k / "espeak-ng-data"),
        dict_dir=str(k / "dict"))
    tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(kokoro=cfg, num_threads=4, provider="cpu")))
    a = tts.generate("Hello there. Can you tell me what you see in front of me right now?", sid=1, speed=1.0)
    sr = a.sample_rate
    speech = np.asarray(a.samples, dtype=np.float32)
    sil = lambda s: np.zeros(int(sr * s), np.float32)  # noqa: E731
    sf.write(path, np.concatenate([sil(3.0), speech, sil(12.0)]), sr, subtype="PCM_16")


def run(page, tag: str, errors: list[str]) -> list[str]:
    shots = []

    def shot(name):
        p = SHOTS / f"{tag}-{name}.png"
        page.screenshot(path=str(p))
        shots.append(p.name)

    def wait_state(s, timeout=20000):
        try:
            page.wait_for_selector(f'#orb[data-state="{s}"]', timeout=timeout, state="attached")
        except Exception:
            raise AssertionError(f"{tag}: waited for {s}, orb is {page.get_attribute('#orb', 'data-state')}; "
                                 f"console: {errors[-5:]}; log: {page.inner_text('#log')[-300:]}") from None

    page.goto(URL + "/login")
    page.fill("#username", "tester"); page.fill("#password", PASSWORD); page.click("#loginBtn")
    page.wait_for_url(URL + "/")
    page.wait_for_selector('#status[data-state="ready"]', state="attached")
    shot("01-idle")
    page.click("#orb", force=True)
    def mic(): return page.get_attribute("#micLive", "data-mic") if page.is_visible("#micLive") else "hidden"
    wait_state("listening"); page.wait_for_timeout(800); shot("02-listening")
    assert mic() == "on", f"badge while listening: {mic()}"
    wait_state("hearing"); page.wait_for_timeout(600); shot("03-hearing")
    wait_state("thinking"); shot("04-thinking")
    assert mic() == "paused", f"badge while thinking: {mic()}"
    wait_state("speaking"); page.wait_for_timeout(400); shot("05-speaking")
    assert mic() == "paused" and "Mic paused" in page.inner_text("#micLive"), f"badge while speaking: {mic()}"
    wait_state("listening", 15000)
    assert "聽到" in page.inner_text("#heard"), "heard tag missing"
    page.wait_for_timeout(300)
    assert mic() == "on", f"badge after the turn: {mic()}"
    shot("06-listening-after-turn")
    page.click("#muteBtn"); wait_state("muted")
    page.wait_for_timeout(300)
    assert not page.is_visible("#micLive"), "mic indicator should be off when muted"
    shot("07-muted")
    page.click("#muteBtn"); wait_state("listening")
    page.evaluate("machine.send('timeout')"); wait_state("paused"); page.wait_for_timeout(300); shot("08-paused-forced")
    page.evaluate("machine.send('fail')"); wait_state("error"); shot("09-error-forced")
    page.click("#orb", force=True); wait_state("listening")
    # settings dialog; switch camera on and to hold-to-talk, then check they survive a reload
    page.click("#settingsBtn"); page.wait_for_selector("#settings[open]")
    page.check('input[name="camera"]'); page.wait_for_timeout(1200)
    page.check('input[name="inputMode"][value="hold"]', force=True)
    page.check('input[name="language"][value="en"]', force=True)
    shot("10-settings")
    page.keyboard.press("Escape")
    page.wait_for_timeout(500); shot("11-hold-to-talk-camera")
    assert mic() in ("paused", "hidden"), f"badge in hold mode before a press: {mic()}"
    page.reload(); page.wait_for_selector('#status[data-state="ready"]', state="attached"); page.wait_for_timeout(1200)
    assert page.get_attribute("#orb", "data-hold") == "true", "input mode not kept after reload"
    assert "Hold the orb" in page.inner_text("#stateLabel")
    assert page.is_visible("#video"), "camera setting not kept after reload"
    assert page.query_selector("#holdBtn") is None, "separate hold button should be gone"
    # hold-to-talk turn with the English override
    page.hover("#orb", force=True); page.mouse.down(); page.wait_for_timeout(2500); page.mouse.up()
    wait_state("thinking"); wait_state("speaking"); wait_state("listening", 15000)
    assert "English" in page.inner_text("#heard"), page.inner_text("#heard")
    shot("12-after-hold-turn-english")
    # transcript off
    page.click("#settingsBtn"); page.uncheck('input[name="transcript"]'); page.click('#settingsForm footer button.primary')
    shot("13-transcript-hidden")
    page.click("#viewerClose"); page.wait_for_timeout(300)
    assert not page.is_visible("#viewer"), "x should turn the camera off"
    page.click("#settingsBtn"); page.click("#resetSettings"); page.keyboard.press("Escape")
    if tag == "phone":
        overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        assert not overflow, "horizontal overflow on phone"
    return shots


def main() -> int:
    SHOTS.mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="vv-ui2-"))
    clip = tmp / "speech.wav"
    make_clip(clip)
    results = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=[
            "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={clip}", "--autoplay-policy=no-user-gesture-required"])
        for tag, vp in (("desktop", {"width": 1280, "height": 800}), ("phone", {"width": 390, "height": 844})):
            ctx = browser.new_context(viewport=vp, device_scale_factor=2 if tag == "phone" else 1,
                                      permissions=["microphone", "camera"])
            page = ctx.new_page()
            errors: list[str] = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            results[tag] = run(page, tag, errors)
            bad = [e for e in errors if "Content Security Policy" in e or "Refused" in e or "Uncaught" in e]
            print(f"{tag}: {len(results[tag])} screenshots; console errors: {errors or 'none'}")
            if bad:
                print("CSP/script errors:", bad); return 1
            ctx.close()
        browser.close()
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
