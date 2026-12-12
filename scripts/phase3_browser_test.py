"""Phase 3 browser test: the real page in headless Chromium at desktop and phone sizes.

Chromium's fake media devices stand in for the camera (a generated test image as a .y4m video) and the
microphone (a Kokoro test clip, played once when the microphone opens). Checks: page loads with no console
or CSP errors, camera preview, hold-to-talk voice turn with the camera frame, audio played, photo upload +
text fallback, conversation history, "New chat", and no horizontal overflow on the phone.
Screenshots go to data/phase3_shots/ (git-ignored).

Needs a scratch instance running (VV_TEST_URL, default http://127.0.0.1:7871), not the live service.  Run: .venv/bin/python scripts/phase3_browser_test.py
"""
from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
from PIL import Image  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from scripts.phase1_vision_test import img_shapes, img_sign_en, img_sign_zh  # noqa: E402
from vv.config import ROOT  # noqa: E402

import os  # noqa: E402

# Use a scratch instance, not the live service, e.g. VV_TEST_URL=http://127.0.0.1:7871
URL = os.environ.get("VV_TEST_URL", "http://127.0.0.1:7871").rstrip("/") + "/"
USER, PASSWORD = os.environ.get("VV_TEST_USER", ""), os.environ.get("VV_TEST_PASSWORD", "")


def ui_login(page, password: str | None = None, expect_ok: bool = True) -> None:
    """Fill the login form (the page at /login) and submit."""
    page.wait_for_selector("#loginForm")
    page.fill("#username", USER)
    page.fill("#password", password or PASSWORD)
    page.click("#loginBtn")
    if expect_ok:
        page.wait_for_url(URL, timeout=15000)
SHOTS = ROOT / "data" / "phase3_shots"
CLIPS = ROOT / "data" / "test_clips"
TMP = Path(tempfile.mkdtemp(prefix="vv-p3-"))


def write_y4m(img: Image.Image, path: Path, w: int = 640, h: int = 480, frames: int = 30) -> None:
    img = img.convert("RGB").resize((w, h))
    y, cb, cr = [np.asarray(c, dtype=np.uint8) for c in img.convert("YCbCr").split()]
    cb = cb.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3)).astype(np.uint8)
    cr = cr.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3)).astype(np.uint8)
    frame = b"FRAME\n" + y.tobytes() + cb.tobytes() + cr.tobytes()
    path.write_bytes(f"YUV4MPEG2 W{w} H{h} F30:1 Ip A1:1 C420jpeg\n".encode() + frame * frames)


def mic_wav(clip: str) -> tuple[Path, float]:
    """48 kHz copy of a test clip with 0.3 s lead-in; returns path and the hold time needed."""
    a, sr = sf.read(CLIPS / f"{clip}.wav", dtype="float32")
    n = int(len(a) * 48000 / sr)
    a = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)
    a = np.concatenate([np.zeros(int(0.3 * 48000), np.float32), a, np.zeros(48000, np.float32)])
    p = TMP / f"{clip}_48k.wav"
    sf.write(p, a, 48000, subtype="PCM_16")
    return p, len(a) / 48000 - 0.6


def launch(pw, video: Path, audio: Path):
    return pw.chromium.launch(args=[
        "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
        f"--use-file-for-fake-video-capture={video}", f"--use-file-for-fake-audio-capture={audio}%noloop",
        "--autoplay-policy=no-user-gesture-required",
    ])


def wait_reply(page, n_bots: int, timeout: float = 60) -> dict:
    page.wait_for_function(
        f"document.querySelectorAll('.msg.bot .meta').length >= {n_bots}", timeout=timeout * 1000)
    return page.evaluate("""() => {
        const bots = [...document.querySelectorAll('.msg.bot')], users = [...document.querySelectorAll('.msg.user')];
        const b = bots[bots.length - 1], u = users[users.length - 1];
        return {user: u.querySelector('.body').textContent, user_thumb: !!u.querySelector('img.thumb'),
                reply: b.querySelector('.body').textContent, meta: b.querySelector('.meta').textContent,
                replay: !!b.querySelector('.replay'),
                errors: [...document.querySelectorAll('.msg.err')].map(e => e.textContent)};
    }""")


def hold_talk(page, seconds: float) -> None:
    box = page.locator("#talk").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.wait_for_timeout(int(seconds * 1000))
    page.mouse.up()


def overflow(page) -> bool:
    return page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")


def run_case(pw, name: str, viewport: dict, mobile: bool, video_img, clip: str, steps) -> list[str]:
    vid = TMP / f"{name}.y4m"
    write_y4m(video_img, vid)
    wav, hold = mic_wav(clip)
    browser = launch(pw, vid, wav)
    # Playwright's wait helpers use eval, which the page CSP blocks; the CSP itself is checked in csp_check().
    ctx = browser.new_context(viewport=viewport, is_mobile=mobile, has_touch=mobile,
                              device_scale_factor=2 if mobile else 1, bypass_csp=True)
    page = ctx.new_page()
    console: list[str] = []
    page.on("console", lambda m: console.append(f"{m.type}: {m.text}") if m.type in ("error", "warning") else None)
    page.on("pageerror", lambda e: console.append(f"pageerror: {e}"))
    page.goto(URL)  # -> redirected to /login
    ui_login(page)
    page.wait_for_function("document.getElementById('status').dataset.state === 'ready'", timeout=30000)
    page.screenshot(path=str(SHOTS / f"{name}_1_loaded.png"))
    report = [f"== {name} ({viewport['width']}x{viewport['height']}{', touch' if mobile else ''})"]
    steps(page, hold, report)
    report.append(f"  horizontal overflow: {overflow(page)}")
    report.append(f"  console errors/warnings: {console or 'none'}")
    browser.close()
    return report


def desktop_steps(page, hold, report):
    page.click("#camToggle")
    page.wait_for_function("document.getElementById('video').videoWidth > 0", timeout=10000)
    report.append("  camera preview: on, " + page.evaluate(
        "`${document.getElementById('video').videoWidth}x${document.getElementById('video').videoHeight}`"))
    # first press opens the microphone (fake device starts the clip) and keeps recording while held
    t0 = time.perf_counter()
    hold_talk(page, hold)
    r = wait_reply(page, 1)
    report.append(f"  voice turn (camera frame): heard={r['user']!r} thumb={r['user_thumb']}\n"
                  f"    reply={r['reply']!r}\n    {r['meta']} | wall {time.perf_counter() - t0 - hold:.2f}s after release"
                  f" | replay button={r['replay']} errors={r['errors']}")
    played = page.evaluate("state.audioCtx ? state.audioCtx.currentTime : 0")
    report.append(f"  audio context time {played:.1f}s (audio played)")
    page.screenshot(path=str(SHOTS / "desktop_2_voice.png"))
    # photo upload + text fallback (photo replaces the camera frame)
    p = Path(tempfile.gettempdir()) / "vv_sign_en.png"
    img_sign_en().save(p)
    page.set_input_files("#upload", str(p))
    page.wait_for_selector("#photo:not([hidden])")
    page.fill("#textInput", "What does this sign say?")
    page.click("#sendBtn")
    r = wait_reply(page, 2)
    report.append(f"  text + uploaded photo: reply={r['reply']!r} thumb={r['user_thumb']} | {r['meta']}")
    # history follow-up (text only, photo removed, camera off)
    page.click("#clearPhoto")
    page.click("#camToggle")
    page.fill("#textInput", "What colour was the circle in the first picture?")
    page.click("#sendBtn")
    r = wait_reply(page, 3)
    report.append(f"  history follow-up (no image): reply={r['reply']!r}")
    page.screenshot(path=str(SHOTS / "desktop_3_upload_text.png"))
    page.click("#reset")
    page.wait_for_timeout(500)
    report.append(f"  new chat: messages left={page.locator('.msg.bot, .msg.user').count()}")


def phone_steps(page, hold, report):
    page.click("#camToggle")
    page.wait_for_function("document.getElementById('video').videoWidth > 0", timeout=10000)
    page.screenshot(path=str(SHOTS / "phone_2_camera.png"))
    t0 = time.perf_counter()
    hold_talk(page, hold)
    r = wait_reply(page, 1)
    report.append(f"  voice turn (camera frame): heard={r['user']!r}\n    reply={r['reply']!r}\n"
                  f"    {r['meta']} | wall {time.perf_counter() - t0 - hold:.2f}s after release | errors={r['errors']}")
    page.fill("#textInput", "那幾點關門？")
    page.click("#sendBtn")
    r = wait_reply(page, 2)
    report.append(f"  text follow-up with camera frame: reply={r['reply']!r} | {r['meta']}")
    page.screenshot(path=str(SHOTS / "phone_3_chat.png"))
    tb = page.locator("#talk").bounding_box()
    report.append(f"  talk button size {tb['width']:.0f}x{tb['height']:.0f} px, "
                  f"bottom at {tb['y'] + tb['height']:.0f} of {page.viewport_size['height']}")


def csp_check(pw) -> list[str]:
    """Load the page with the CSP enforced, use the camera and upload controls, collect console errors."""
    vid = TMP / "csp.y4m"
    write_y4m(img_shapes(), vid)
    wav, _ = mic_wav("q1_shapes_zh")
    browser = launch(pw, vid, wav)
    page = browser.new_page()
    errs: list[str] = []
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.goto(URL)
    ui_login(page)  # login page and its script under the enforced CSP
    page.wait_for_timeout(1500)
    page.click("#camToggle")
    page.wait_for_timeout(1500)
    p = Path(tempfile.gettempdir()) / "vv_shapes.png"
    img_shapes().save(p)
    page.set_input_files("#upload", str(p))
    page.wait_for_timeout(1000)
    ok = page.evaluate("!document.getElementById('photo').hidden")
    browser.close()
    return [f"== CSP enforced: photo shown={ok}, console errors: {errs or 'none'}"]


def taigi_steps(page, hold, report):
    """台語 selected: technical path only (Mandarin clip; real 台語 recordings come later)."""
    visible = page.locator("#langTaigi").is_visible()
    page.check('input[name="lang"][value="nan"]')
    t0 = time.perf_counter()
    hold_talk(page, hold)
    r = wait_reply(page, 1)
    report.append(f"  台語 option visible={visible}; voice turn: heard={r['user']!r}\n    reply={r['reply']!r}\n"
                  f"    {r['meta']} | wall {time.perf_counter() - t0 - hold:.2f}s after release | errors={r['errors']}")
    page.screenshot(path=str(SHOTS / "taigi_1_voice.png"))


def auth_steps(page, hold, report):
    """Logout, wrong password, protected page, expired session (session ended on the server)."""
    report.append(f"  header shows user: {page.inner_text('#who')!r}, logout button: {page.inner_text('#logout')!r}")
    page.click("#logout")
    page.wait_for_url("**/login?logout=1", timeout=10000)
    report.append(f"  after 登出: url={page.url.replace(URL, '/')} notice={page.inner_text('#notice')!r}")
    page.screenshot(path=str(SHOTS / "auth_1_logged_out.png"))
    page.goto(URL)
    report.append(f"  / without session -> {page.url.replace(URL, '/')}")
    ui_login(page, password="wrong-password-0", expect_ok=False)
    page.wait_for_selector("#error:not([hidden])", timeout=10000)
    report.append(f"  wrong password -> error={page.inner_text('#error')!r}, still at {page.url.replace(URL, '/')}")
    page.screenshot(path=str(SHOTS / "auth_2_wrong_password.png"))
    ui_login(page)
    page.wait_for_function("document.getElementById('status').dataset.state === 'ready'", timeout=30000)
    report.append("  correct password -> page ready")
    # Session ends on the server (as after the idle/absolute timeout): the next action returns to /login.
    page.request.post(URL + "api/logout")
    page.click("#reset")
    page.wait_for_url("**/login?expired=1", timeout=10000)
    report.append(f"  expired session + action -> {page.url.replace(URL, '/')} notice={page.inner_text('#notice')!r}")
    cookies = [c for c in page.context.cookies() if c["name"] == "__Host-vv_session"]
    report.append(f"  cookie flags at login: httpOnly/secure/sameSite checked in tests/test_auth.py; "
                  f"after logout cookie present={bool(cookies)}")


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    out: list[str] = []
    with sync_playwright() as pw:
        out += csp_check(pw)
        out += run_case(pw, "desktop", {"width": 1280, "height": 800}, False, img_shapes(), "q1_shapes_zh",
                        desktop_steps)
        out += run_case(pw, "phone", {"width": 390, "height": 844}, True, img_sign_zh(), "q2_sign_zh",
                        phone_steps)
        out += run_case(pw, "taigi", {"width": 390, "height": 844}, True, img_shapes(), "q5_text_zh",
                        taigi_steps)
        out += run_case(pw, "auth", {"width": 390, "height": 844}, True, img_shapes(), "q1_shapes_zh",
                        auth_steps)
    print("\n".join(out))
    print(f"\nscreenshots: {SHOTS}")


if __name__ == "__main__":
    main()
