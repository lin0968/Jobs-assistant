"""GPU-free vision-voice server for the desktop app's end-to-end tests: the real FastAPI app (login, sessions,
Origin check, cookies, static page) with the fake models of tests/conftest.py. Never the live service.

    .venv/bin/python -I tests/desktop_fake_server.py <port> <users-file>

Creates <users-file> (a TEMP file chosen by the caller; VV_USERS_FILE points there) with user "tester" and the
password from $VV_TEST_PASSWORD. Prints "ready" when listening.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
port, users = int(sys.argv[1]), Path(sys.argv[2])
os.environ["VV_USERS_FILE"] = str(users)  # before vv.config is imported
sys.path[:0] = [str(HERE.parent), str(HERE)]

import bcrypt  # noqa: E402
import uvicorn  # noqa: E402

import vv.auth as auth  # noqa: E402
import vv.server as server  # noqa: E402
from conftest import FakeAssistant, _no_lifespan, write_users  # noqa: E402

write_users(users, {"tester": bcrypt.hashpw(os.environ["VV_TEST_PASSWORD"].encode(), bcrypt.gensalt(4)).decode()})
server.S.assistant = FakeAssistant()
server.S.ready = True
server.S.users = auth.UserStore(users)
server.app.router.lifespan_context = _no_lifespan


@server.app.middleware("http")
async def log_origin(request, call_next):  # lets the test see the Origin header the desktop app sends
    resp = await call_next(request)
    if request.method == "POST":
        print(f"POST {request.url.path} origin={request.headers.get('origin', '-')} status={resp.status_code}", flush=True)
    return resp


config = uvicorn.Config(server.app, host="127.0.0.1", port=port, log_level="warning")
s = uvicorn.Server(config)
orig = s.startup


async def startup(*a, **k):
    await orig(*a, **k)
    print("ready", flush=True)

s.startup = startup
s.run()
