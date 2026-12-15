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
import numpy as np  # noqa: E402
import uvicorn  # noqa: E402

import vv.auth as auth  # noqa: E402
import vv.server as server  # noqa: E402
from conftest import FakeAssistant, _no_lifespan, write_users  # noqa: E402
from vv.pipeline import Event  # noqa: E402


class DesktopFakeAssistant(FakeAssistant):
    """FakeAssistant plus the UI v3 calls: say() speaks a fixed line (e.g. "Playing Yellow by Coldplay.") and
    complete() is the short text-only LLM call (the music-intent check for unclear requests)."""

    async def say(self, text, language, speak=True, t0=None):
        self.calls.append({"say": text, "language": language})
        yield Event("text", text=text)
        if speak:
            yield Event("audio", audio=np.zeros(2400, np.float32), sample_rate=24000)
        yield Event("done", text=text, timings={"first_token_s": 0.01, "total_s": 0.02})

    async def complete(self, system, user, max_tokens=32):
        return '{"music": false, "query": ""}'  # clear requests are found by the rules; never guess


def _fake_music_service():
    """MusicService with the offline FakeProvider when vv/music.py exists (UI v3), else None."""
    try:
        from vv.music import FakeProvider, MusicService
    except ImportError:
        return None
    return MusicService(FakeProvider())

write_users(users, {"tester": bcrypt.hashpw(os.environ["VV_TEST_PASSWORD"].encode(), bcrypt.gensalt(4)).decode()})
server.S.assistant = DesktopFakeAssistant()
music = _fake_music_service()
if music is not None:
    server.S.music = music
server.S.ready = True
server.S.users = auth.UserStore(users)
server.app.router.lifespan_context = _no_lifespan


def _fake_pdf(pages: int) -> bytes:
    """A small valid PDF with `pages` pages (each shows its page number) built with pypdf."""
    import io

    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    w = PdfWriter()
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    for i in range(pages):
        page = w.add_blank_page(595, 842)
        content = DecodedStreamObject()
        content.set_data(f"BT /F1 48 Tf 100 700 Td (Page {i + 1}) Tj ET".encode())
        page[NameObject("/Contents")] = w._add_object(content)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): w._add_object(font)})})
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


# Fake print-job downloads for the desktop printing tests (contract C1 shape: GET /api/docs/print/<token>, the
# PDF once, then 410). Tokens: "pdf-<x>" -> a 2-page PDF; "html-<x>" -> an HTML page (not a PDF);
# "fakepdf-<x>" -> Content-Type application/pdf without the %PDF- magic; "redir-<x>" -> 302 to another origin.
# Inserted first so a real docs router (if present) does not shadow it in the tests.
_used_tokens: set[str] = set()


async def _fake_print_job(token: str):
    from fastapi.responses import RedirectResponse, Response

    if token in _used_tokens:
        return Response(status_code=410)
    _used_tokens.add(token)
    print(f"GET print job {token}", flush=True)
    if token.startswith("pdf-"):
        return Response(_fake_pdf(2), media_type="application/pdf")
    if token.startswith("html-"):
        return Response(b"<html><body>not a pdf</body></html>", media_type="text/html")
    if token.startswith("fakepdf-"):
        return Response(b"<html>not really</html>", media_type="application/pdf")
    if token.startswith("redir-"):
        return RedirectResponse("http://127.0.0.2:9/x.pdf", status_code=302)
    return Response(status_code=410)


server.app.add_api_route("/api/docs/print/{token}", _fake_print_job, methods=["GET"])
server.app.router.routes.insert(0, server.app.router.routes.pop())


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
