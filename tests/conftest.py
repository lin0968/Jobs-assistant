"""Shared fixtures for the GPU-free tests: fake models, a temp users file, an HTTPS test client
(so the Secure session cookie is sent), and a controllable clock for session timeouts."""
from __future__ import annotations

import io
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import bcrypt
import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import vv.auth as auth  # noqa: E402
import vv.server as server  # noqa: E402
from vv.asr import SpeechRecognizer, Transcript  # noqa: E402
from vv.pipeline import Event  # noqa: E402

PASSWORDS = {"alice": "alice-password-1", "bob": "bob-password-22"}


class FakeASR:
    taigi_available = True
    decode = staticmethod(SpeechRecognizer.decode)


class FakeAssistant:
    def __init__(self):
        self.asr = FakeASR()
        self.calls: list[dict] = []

    async def transcribe(self, pcm, language=None, hint=""):
        lang = language or "en"  # auto: English when unclear (vv/asr.py pick_language)
        return Transcript({"zh": "你好", "en": "hello", "nan": "汝好"}[lang], lang, len(pcm) / 16000, 0.01)

    async def reply(self, text, image, history, speak=True, t0=None, language=None, memory=""):
        self.calls.append({"text": text, "image": image is not None, "language": language, "history": len(history),
                           **({"memory": memory} if memory else {})})
        yield Event("text", text="好的。")
        if speak:
            yield Event("audio", audio=np.zeros(2400, np.float32), sample_rate=24000)
        yield Event("done", text="好的。", timings={"first_token_s": 0.1, "total_s": 0.2})


    async def say(self, text, language, speak=True, t0=None):
        self.calls.append({"say": text, "language": language})
        yield Event("text", text=text)
        if speak:
            yield Event("audio", audio=np.zeros(2400, np.float32), sample_rate=24000)
        yield Event("done", text=text, timings={"first_token_s": 0.0, "total_s": 0.1})

    async def complete(self, system, user, max_tokens=32):
        return '{"music": false, "query": ""}'


@asynccontextmanager
async def _no_lifespan(app):
    yield


def wav_bytes(seconds=1.0) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, (0.1 * np.sin(np.arange(int(16000 * seconds)) / 5)).astype(np.float32), 16000, format="WAV")
    return buf.getvalue()


def jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), "red").save(buf, "JPEG")
    return buf.getvalue()


def write_users(path: Path, users: dict[str, str]) -> None:
    """users: name -> bcrypt hash string."""
    path.write_text(json.dumps({"version": 1, "users": {n: {"hash": h} for n, h in users.items()}}))
    path.chmod(0o600)


@pytest.fixture
def users_file(tmp_path):
    p = tmp_path / "users.json"
    write_users(p, {n: bcrypt.hashpw(pw.encode(), bcrypt.gensalt(4)).decode() for n, pw in PASSWORDS.items()})
    return p


@pytest.fixture
def clock(monkeypatch):
    t = [1_000_000.0]
    monkeypatch.setattr(auth, "now", lambda: t[0])
    return t


@pytest.fixture
def app_client(users_file, monkeypatch):
    fake = FakeAssistant()
    monkeypatch.setattr(server.S, "assistant", fake)
    monkeypatch.setattr(server.S, "ready", True)
    monkeypatch.setattr(server.S, "users", auth.UserStore(users_file))
    monkeypatch.setattr(server.S, "sessions", auth.SessionStore(30 * 60, 12 * 3600))
    monkeypatch.setattr(server.S, "limiter", auth.RateLimiter(5, 15 * 60))
    server.app.router.lifespan_context = _no_lifespan
    with TestClient(server.app, base_url="https://testserver") as c:
        c.fake = fake
        yield c


def login(c, user="alice", password=None):
    return c.post("/api/login", json={"username": user, "password": password or PASSWORDS[user]})
