"""GPU-free scratch server for UI v3 work: the real FastAPI app with slow fake models and a music service, so the
page's states (thinking / speaking / music) can be seen and screenshotted. Never the live service.

    VV_TEST_PASSWORD=... .venv/bin/python -I tests/ui_v3_fake_server.py <port> <users-file>

Prints "ready" on stdout once the port is listening. Login: user "tester", password $VV_TEST_PASSWORD.

Fake recognizer: lang "zh" -> 國語, "nan" -> 台語, auto or "en" -> "What is this?" (English);
VV_FAKE_SAY_MUSIC=1 -> "Play Yellow by Coldplay" (English) so a voice turn can trigger music.
Fake reply: text after VV_FAKE_THINK_S (default 1.5 s), then VV_FAKE_SPEAK_S (default 2.5 s) of quiet audio.
Fake say(): the fixed line, then a short quiet audio, then done (same events as vv.pipeline.Assistant.say).
Fake complete(): always '{"music": false, "query": ""}' (the music-intent check for unclear requests).
Playlists (UI v3.1): "play songs by Coldplay" gets 10 results (FakeProvider honours max_results); control
phrases ("next song", "stop the music") are rule-based, so complete() is not involved.

Music service (server.S.music):
    default                 MusicService(FakeProvider())  canned results, no network
    VV_FAKE_MUSIC=nokey     MusicService(None)            the no-key fallback card
    VV_REAL_MUSIC=1         make_music_service(CONFIG)    the REAL YouTube provider with the key file at its
                                                          configured path (for one manual check by the lead).
This file never prints or logs the API key, queries or results.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
port, users = int(sys.argv[1]), Path(sys.argv[2])
if port == 7870:
    sys.exit("refusing to use the live port 7870")
os.environ["VV_USERS_FILE"] = str(users)  # before vv.config is imported
sys.path[:0] = [str(HERE.parent), str(HERE)]

import bcrypt  # noqa: E402
import numpy as np  # noqa: E402
import uvicorn  # noqa: E402

import vv.auth as auth  # noqa: E402
import vv.server as server  # noqa: E402
from conftest import FakeAssistant, _no_lifespan, write_users  # noqa: E402
from vv.asr import Transcript  # noqa: E402
from vv.config import CONFIG  # noqa: E402
from vv.pipeline import Event  # noqa: E402

THINK = float(os.environ.get("VV_FAKE_THINK_S", "1.5"))
SPEAK = float(os.environ.get("VV_FAKE_SPEAK_S", "2.5"))
SAY_SPEAK = float(os.environ.get("VV_FAKE_SAY_SPEAK_S", "1.0"))
SAY_MUSIC = os.environ.get("VV_FAKE_SAY_MUSIC") == "1"


def quiet_audio(seconds: float, sr: int = 24000) -> np.ndarray:
    return (0.02 * np.sin(np.arange(int(sr * seconds)) / 8)).astype(np.float32)


class SlowFakeV3(FakeAssistant):
    async def transcribe(self, pcm, language=None, hint=""):
        lang = language or "en"
        if SAY_MUSIC:
            return Transcript("Play Yellow by Coldplay", "en", len(pcm) / 16000, 0.01)
        text = {"zh": "這是什麼東西？", "en": "What is this?", "nan": "這是啥物？"}[lang]
        return Transcript(text, lang, len(pcm) / 16000, 0.01)

    async def reply(self, text, image, history, speak=True, t0=None, language=None, memory=""):
        await asyncio.sleep(THINK)
        out = "This is a test reply from the fake model." if language == "en" else "這是假模型的測試回答。"
        for part in (out[: len(out) // 2], out[len(out) // 2:]):
            yield Event("text", text=part)
            await asyncio.sleep(0.2)
        if speak:
            yield Event("audio", audio=quiet_audio(SPEAK), sample_rate=24000)
        yield Event("done", text=out, timings={"first_token_s": THINK, "first_audio_s": THINK + 0.4,
                                               "total_s": THINK + 0.5})

    async def say(self, text, language, speak=True, t0=None):
        yield Event("text", text=text)
        if speak:
            await asyncio.sleep(0.1)
            yield Event("audio", audio=quiet_audio(SAY_SPEAK), sample_rate=24000)
        yield Event("done", text=text, timings={"first_token_s": 0.01, "first_audio_s": 0.1, "total_s": 0.12})

    async def complete(self, system, user, max_tokens=32):
        return '{"music": false, "query": ""}'


def make_music():
    """The music service for this run (see the module docstring). None if vv/music.py is not there yet."""
    try:
        from vv.music import FakeProvider, MusicService, make_music_service
    except ImportError as e:
        print(f"warning: vv.music not importable ({e}); running without a music service", flush=True)
        return None
    if os.environ.get("VV_REAL_MUSIC") == "1":
        svc = make_music_service(CONFIG)
        print(f"music: REAL provider, enabled={bool(getattr(svc, 'enabled', False))}", flush=True)
        return svc
    if os.environ.get("VV_FAKE_MUSIC") == "nokey":
        print("music: no key (fallback card)", flush=True)
        return MusicService(None)
    print("music: fake provider", flush=True)
    return MusicService(FakeProvider())


class ReadyServer(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if not self.should_exit:
            print("ready", flush=True)


write_users(users, {"tester": bcrypt.hashpw(os.environ["VV_TEST_PASSWORD"].encode(), bcrypt.gensalt(4)).decode()})
server.S.assistant = SlowFakeV3()
server.S.ready = True
server.S.users = auth.UserStore(users)
music = make_music()
if music is not None:
    server.S.music = music
server.app.router.lifespan_context = _no_lifespan
ReadyServer(uvicorn.Config(server.app, host="127.0.0.1", port=port, log_level="warning")).run()
