"""GPU-free scratch server for UI work (UI v2): the real FastAPI app with slow fake models, so the page's
thinking / speaking states last long enough to see and screenshot. Never the live service.

    .venv/bin/python -I tests/ui_fake_server.py <port> <users-file>     (VV_TEST_PASSWORD in the environment)

Fake recognizer: lang "zh" -> 國語, "nan" -> 台語, otherwise English (auto). Fake reply: text after VV_FAKE_THINK_S (default
1.5 s), then VV_FAKE_SPEAK_S (default 2.5 s) of quiet audio.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
port, users = int(sys.argv[1]), Path(sys.argv[2])
os.environ["VV_USERS_FILE"] = str(users)  # before vv.config is imported
sys.path[:0] = [str(HERE.parent), str(HERE)]

import bcrypt  # noqa: E402
import numpy as np  # noqa: E402
import uvicorn  # noqa: E402

import vv.auth as auth  # noqa: E402
import vv.server as server  # noqa: E402
from conftest import FakeAssistant, _no_lifespan, write_users  # noqa: E402
from vv.asr import Transcript  # noqa: E402
from vv.pipeline import Event  # noqa: E402

THINK = float(os.environ.get("VV_FAKE_THINK_S", "1.5"))
SPEAK = float(os.environ.get("VV_FAKE_SPEAK_S", "2.5"))


class SlowFake(FakeAssistant):
    async def transcribe(self, pcm, language=None, hint=""):
        lang = language or "en"  # auto: English when unclear (vv/asr.py pick_language)
        text = {"zh": "這是什麼東西？", "en": "What is this?", "nan": "這是啥物？"}[lang]
        return Transcript(text, lang, len(pcm) / 16000, 0.01)

    async def reply(self, text, image, history, speak=True, t0=None, language=None, memory=""):
        await asyncio.sleep(THINK)
        out = "This is a test reply from the fake model." if language == "en" else "這是假模型的測試回答。"
        for part in (out[: len(out) // 2], out[len(out) // 2:]):
            yield Event("text", text=part)
            await asyncio.sleep(0.2)
        if speak:
            sr = 24000
            yield Event("audio", audio=(0.02 * np.sin(np.arange(int(sr * SPEAK)) / 8)).astype(np.float32), sample_rate=sr)
        yield Event("done", text=out, timings={"first_token_s": THINK, "first_audio_s": THINK + 0.4, "total_s": THINK + 0.5})


write_users(users, {"tester": bcrypt.hashpw(os.environ["VV_TEST_PASSWORD"].encode(), bcrypt.gensalt(4)).decode()})
server.S.assistant = SlowFake()
server.S.ready = True
server.S.users = auth.UserStore(users)
server.app.router.lifespan_context = _no_lifespan
config = uvicorn.Config(server.app, host="127.0.0.1", port=port, log_level="warning")
uvicorn.Server(config).run()
