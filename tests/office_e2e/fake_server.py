"""The real FastAPI app with fake models for the office tests (never port 7870):

    VV_TEST_PASSWORD=... python -I tests/office_e2e/fake_server.py <port> <users-file> <user> [<user> ...]
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent.parent
port, users = int(sys.argv[1]), Path(sys.argv[2])
if port == 7870:
    sys.exit("refusing to use the live port 7870")
os.environ["VV_USERS_FILE"] = str(users)  # before vv.config is imported
sys.path[:0] = [str(TESTS.parent), str(TESTS)]

import bcrypt  # noqa: E402
import uvicorn  # noqa: E402

import vv.auth as auth  # noqa: E402
import vv.server as server  # noqa: E402
from conftest import FakeAssistant, _no_lifespan, write_users  # noqa: E402
from vv.pipeline import Event  # noqa: E402

REPLY = "This is a test reply from the fake model."
DRAFT = "Summer is warm and bright."


class Fake(FakeAssistant):
    async def reply(self, text, image, history, speak=True, t0=None, language=None, **_):
        yield Event("text", text=REPLY)
        yield Event("done", text=REPLY, timings={"first_token_s": 0.01, "total_s": 0.02})

    async def complete(self, system, user, max_tokens=32):
        return '{"music": false, "query": ""}' if "music" in system.lower() else DRAFT


h = bcrypt.hashpw(os.environ["VV_TEST_PASSWORD"].encode(), bcrypt.gensalt(4)).decode()
write_users(users, {u: h for u in sys.argv[3:]})
server.S.assistant = Fake()
server.S.ready = True
server.S.users = auth.UserStore(users)
server.app.router.lifespan_context = _no_lifespan
uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=port, log_level="warning")).run()
