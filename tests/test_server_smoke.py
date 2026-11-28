"""GPU-free smoke test of vv/server.py: a fake Assistant stands in for the models.

Exercises every branch of /api/turn (voice in each language, typed text, image, errors) and /api/health,
/api/reset. Run: .venv/bin/python -m pytest -q tests/   (or: .venv/bin/python tests/test_server_smoke.py)
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

import vv.server as server  # noqa: E402
from vv.asr import SpeechRecognizer, Transcript  # noqa: E402
from vv.pipeline import Event  # noqa: E402


class FakeASR:
    taigi_available = True
    decode = staticmethod(SpeechRecognizer.decode)


class FakeAssistant:
    def __init__(self):
        self.asr = FakeASR()
        self.calls: list[dict] = []

    async def transcribe(self, pcm, language=None):
        lang = language or "zh"
        return Transcript({"zh": "你好", "en": "hello", "nan": "汝好"}[lang], lang, len(pcm) / 16000, 0.01)

    async def reply(self, text, image, history, speak=True, t0=None, language=None):
        self.calls.append({"text": text, "image": image is not None, "language": language, "history": len(history)})
        yield Event("text", text="好的。")
        if speak:
            yield Event("audio", audio=np.zeros(2400, np.float32), sample_rate=24000)
        yield Event("done", text="好的。", timings={"first_token_s": 0.1, "total_s": 0.2})


def wav_bytes(seconds=1.0) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, (0.1 * np.sin(np.arange(int(16000 * seconds)) / 5)).astype(np.float32), 16000, format="WAV")
    return buf.getvalue()


def jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), "red").save(buf, "JPEG")
    return buf.getvalue()


def make_client() -> tuple[TestClient, FakeAssistant]:
    fake = FakeAssistant()
    server.S.assistant, server.S.ready = fake, True
    server.app.router.lifespan_context = _no_lifespan  # do not load models
    return TestClient(server.app), fake


from contextlib import asynccontextmanager  # noqa: E402


@asynccontextmanager
async def _no_lifespan(app):
    yield


def events(resp) -> list[dict]:
    assert resp.status_code == 200, resp.text
    return [json.loads(l) for l in resp.text.splitlines() if l.strip()]


def test_all_branches():
    c, fake = make_client()
    with c:
        h = c.get("/api/health").json()
        assert h["ready"] and h["taigi"], h
        assert "Content-Security-Policy" in c.get("/").headers
        for lang, heard in (("zh", "你好"), ("en", "hello"), ("nan", "汝好"), ("", "你好")):
            ev = events(c.post("/api/turn", data={"lang": lang, "speak": "1"},
                               files={"audio": ("a.wav", wav_bytes(), "audio/wav"),
                                      "image": ("f.jpg", jpeg_bytes(), "image/jpeg")}))
            kinds = [e["type"] for e in ev]
            assert ev[0] == {"type": "transcript", "text": heard, "language": lang or "zh"}, ev[0]
            assert "audio" in kinds and kinds[-1] == "done", kinds
            assert fake.calls[-1]["language"] == (lang or "zh") and fake.calls[-1]["image"]
        # typed text: language from the text itself
        ev = events(c.post("/api/turn", data={"text": "What is this?", "speak": "0"}))
        assert [e["type"] for e in ev] == ["delta", "done"] and fake.calls[-1]["language"] == "en"
        events(c.post("/api/turn", data={"text": "這是什麼？"}))
        assert fake.calls[-1]["language"] == "zh"
        assert fake.calls[-1]["history"] > 0  # history kept per session
        assert c.post("/api/reset").json() == {"ok": True}
        events(c.post("/api/turn", data={"text": "hi"}))
        assert fake.calls[-1]["history"] == 0
        # errors
        assert c.post("/api/turn", data={}).status_code == 400
        assert c.post("/api/turn", data={"text": "x", "lang": "fr"}).status_code == 400
        assert c.post("/api/turn", data={"text": "x"}, files={"image": ("f.jpg", b"notanimage", "image/jpeg")}).status_code == 400
        assert c.post("/api/turn", files={"audio": ("a.wav", wav_bytes(0.1), "audio/wav")}).status_code == 400
        fake.asr.taigi_available = False
        assert c.post("/api/turn", data={"lang": "nan"}, files={"audio": ("a.wav", wav_bytes(), "audio/wav")}).status_code == 400


if __name__ == "__main__":
    test_all_branches()
    print("server smoke test: OK")
