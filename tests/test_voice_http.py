"""Real voice turns through the HTTP endpoint of a RUNNING instance (real models, no fakes).

For each speech language the page can send (國語 "zh", English "en", 台語 "nan") and with no ``lang`` field
at all (auto), it POSTs a test clip (data/test_clips, see scripts/make_test_clips.py) plus an image to
/api/turn and checks: HTTP 200, a transcript event with the right language and a sensible transcript,
reply text, audio chunks that decode as WAV, and a final "done" event with timings.

Point it at a scratch instance, never the live service:
    VV_TEST_URL=http://127.0.0.1:7871 .venv/bin/python -m pytest -q tests/test_voice_http.py -s
Skipped when nothing is listening at VV_TEST_URL.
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
CLIPS = ROOT / "data" / "test_clips"

# (lang field or None, clip, image factory, expected transcript language, words the transcript must contain,
#  reply must be Chinese?)
CASES = [
    ("zh", "q2_sign_zh", img_sign_zh, "zh", ["營業時間"], True),
    ("en", "q3_platform_en", img_sign_en, "en", ["platform", "train"], False),
    # 台語 path: Breeze-ASR-26 writes Mandarin characters; a Mandarin clip stands in until real 台語 clips exist.
    ("nan", "q1_shapes_zh", img_shapes, "nan", ["形狀"], True),
    (None, "q4_bars_en", img_bars, "en", ["bar", "tallest"], False),
]


def _server_up() -> bool:
    try:
        return httpx.get(f"{URL}/api/health", timeout=3).json().get("ready", False)
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(not _server_up(), reason=f"no ready instance at {URL}")


def _jpeg(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


@pytest.mark.parametrize("lang,clip,mk,want_lang,words,zh_reply", CASES,
                         ids=[c[0] or "no-lang-field" for c in CASES])
def test_voice_turn(lang, clip, mk, want_lang, words, zh_reply):
    if lang == "nan" and not httpx.get(f"{URL}/api/health").json().get("taigi"):
        pytest.skip("台語 not enabled on this instance")
    data = {"speak": "1"}
    if lang is not None:
        data["lang"] = lang
    files = {"audio": (f"{clip}.wav", (CLIPS / f"{clip}.wav").read_bytes(), "audio/wav"),
             "image": ("frame.jpg", _jpeg(mk()), "image/jpeg")}
    with httpx.Client(timeout=60) as c:
        c.get(f"{URL}/")  # session cookie, like the page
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
