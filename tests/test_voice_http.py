"""Real voice turns through the HTTP endpoint of a RUNNING instance (real models, no fakes).

For each speech language the page can send (國語 "zh", English "en", 台語 "nan") and with no ``lang`` field
at all (auto), it POSTs a test clip (data/test_clips, see scripts/make_test_clips.py) plus an image to
/api/turn and checks: HTTP 200, a transcript event with the right language and a sensible transcript,
reply text, audio chunks that decode as WAV, and a final "done" event with timings.

Point it at a scratch instance, never the live service, with a test login:
    VV_TEST_URL=http://127.0.0.1:7871 VV_TEST_USER=... VV_TEST_PASSWORD=... \
        .venv/bin/python -m pytest -q tests/test_voice_http.py -s
Skipped when nothing is listening at VV_TEST_URL. With VV_TEST_IDLE_S set to the instance's
VV_SESSION_IDLE_S, it also checks that a session really expires after that idle time.
"""
from __future__ import annotations

import base64
import io
import json
import os
import sys
from pathlib import Path

import httpx
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.phase1_vision_test import img_bars, img_shapes, img_sign_en, img_sign_zh  # noqa: E402
from vv.config import ROOT  # noqa: E402
from vv.tts import has_chinese  # noqa: E402

URL = os.environ.get("VV_TEST_URL", "http://127.0.0.1:7871").rstrip("/")
USER, PASSWORD = os.environ.get("VV_TEST_USER", ""), os.environ.get("VV_TEST_PASSWORD", "")
CLIPS = ROOT / "data" / "test_clips"


def img_zh_or_shapes():
    """The Chinese sign needs a CJK font (fonts-noto-cjk). RunPod's container disk, where system fonts live, is
    reset at every pod start, so the font is usually missing there: then use the shapes image. The 國語 turn
    still checks the 國語 transcript and a Chinese spoken reply."""
    try:
        return img_sign_zh()
    except OSError:
        print("\n  (no CJK font: 國語 turn uses the shapes image)")
        return img_shapes()

# (lang field or None, clip, image factory, expected transcript language, words the transcript must contain,
#  reply must be Chinese?)
CASES = [
    ("zh", "q2_sign_zh", img_zh_or_shapes, "zh", ["營業時間"], True),
    ("en", "q3_platform_en", img_sign_en, "en", ["platform", "train"], False),
    # 台語 path: Breeze-ASR-26 writes Mandarin characters; a Mandarin clip stands in until real 台語 clips exist.
    ("nan", "q1_shapes_zh", img_shapes, "nan", ["形狀"], True),
    (None, "q4_bars_en", img_bars, "en", ["bar", "tallest"], False),
]


def login() -> dict:
    """Log in; return the Cookie header. (The session cookie is Secure, so an http:// test client would not
    send it back by itself; on the live site it travels over HTTPS.)"""
    r = httpx.post(f"{URL}/api/login", json={"username": USER, "password": PASSWORD}, timeout=10)
    assert r.status_code == 200, r.text
    return {"Cookie": f"__Host-vv_session={r.cookies['__Host-vv_session']}"}


def _server_up() -> bool:
    try:
        r = httpx.get(f"{URL}/login", timeout=3)
        return r.status_code == 200 and bool(USER and PASSWORD) and \
            httpx.get(f"{URL}/api/health", headers=login(), timeout=3).json().get("ready", False)
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(not _server_up(), reason=f"no ready instance or no VV_TEST_USER at {URL}")


def _jpeg(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


@pytest.mark.parametrize("lang,clip,mk,want_lang,words,zh_reply", CASES,
                         ids=[c[0] or "no-lang-field" for c in CASES])
def test_voice_turn(lang, clip, mk, want_lang, words, zh_reply):
    auth = login()
    if lang == "nan" and not httpx.get(f"{URL}/api/health", headers=auth).json().get("taigi"):
        pytest.skip("台語 not enabled on this instance")
    data = {"speak": "1"}
    if lang is not None:
        data["lang"] = lang
    files = {"audio": (f"{clip}.wav", (CLIPS / f"{clip}.wav").read_bytes(), "audio/wav"),
             "image": ("frame.jpg", _jpeg(mk()), "image/jpeg")}
    with httpx.Client(timeout=60, headers=auth) as c:
        r = c.post(f"{URL}/api/turn", data=data, files=files)
    assert r.status_code == 200, r.text
    events = [json.loads(line) for line in r.text.splitlines() if line.strip()]
    kinds = [e["type"] for e in events]
    assert "error" not in kinds, events
    tr = events[0]
    assert tr["type"] == "transcript" and tr["language"] == want_lang, tr
    assert all(w.lower() in tr["text"].lower() for w in words), tr
    done = events[-1]
    assert done["type"] == "done" and done["text"], done
    assert has_chinese(done["text"]) == zh_reply, done["text"]
    audio = [e for e in events if e["type"] == "audio"]
    assert audio, kinds
    seconds = 0.0
    for e in audio:
        a, sr = sf.read(io.BytesIO(base64.b64decode(e["wav"])))
        seconds += len(a) / sr
    assert seconds > 0.5
    print(f"\n  [{lang or 'no lang'}] heard={tr['text']!r}\n    reply={done['text']!r}"
          f"\n    audio {seconds:.1f}s, timings {done['timings']}")


def test_protected_without_session():
    assert httpx.get(f"{URL}/api/health").status_code == 401
    r = httpx.post(f"{URL}/api/turn", files={"audio": ("a.wav", (CLIPS / "q1_shapes_zh.wav").read_bytes(), "audio/wav")})
    assert r.status_code == 401
    assert httpx.get(f"{URL}/", follow_redirects=False).headers["location"] == "/login"
    assert httpx.post(f"{URL}/api/login", json={"username": USER, "password": "wrong-password"}).status_code == 401


def test_logout_ends_session():
    auth = login()
    assert httpx.get(f"{URL}/api/health", headers=auth).status_code == 200
    assert httpx.post(f"{URL}/api/logout", headers=auth).status_code == 200
    assert httpx.get(f"{URL}/api/health", headers=auth).status_code == 401


@pytest.mark.skipif(not os.environ.get("VV_TEST_IDLE_S"), reason="VV_TEST_IDLE_S not set")
def test_real_idle_timeout():
    import time
    idle = int(os.environ["VV_TEST_IDLE_S"])
    auth = login()
    time.sleep(idle / 2)
    assert httpx.get(f"{URL}/api/health", headers=auth).status_code == 200  # refreshes the idle timer
    time.sleep(idle + 2)
    assert httpx.get(f"{URL}/api/health", headers=auth).status_code == 401
