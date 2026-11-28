"""FastAPI web app: the page, and one streaming endpoint per turn.

Listens on 127.0.0.1 only; Caddy adds HTTPS and the login (basic_auth) in front.
Privacy: no image, audio or transcript is written to disk. Conversation history is text only, kept in memory
per browser session (cookie), capped, and dropped after inactivity or on "New chat". Logs contain timings and
sizes only, never content.

Run:  .venv/bin/python -m vv.server
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import secrets
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config import CONFIG
from .images import ImageError, make_image_source
from .llm import Turn
from .pipeline import Assistant
from .tts import has_chinese, to_wav_bytes

log = logging.getLogger("vision-voice")
STATIC = Path(__file__).resolve().parent.parent / "static"

MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_AUDIO_SECONDS = 60
MAX_TEXT_CHARS = 1000
MAX_SESSIONS = 100
SESSION_IDLE_S = 2 * 3600
COOKIE = "vv_sid"


class Sessions:
    """In-memory, text-only conversation history per browser session."""

    def __init__(self):
        self._d: OrderedDict[str, tuple[float, list[Turn]]] = OrderedDict()

    def get(self, sid: str) -> list[Turn]:
        now = time.time()
        for k in [k for k, (t, _) in self._d.items() if now - t > SESSION_IDLE_S]:
            del self._d[k]
        _, hist = self._d.pop(sid, (now, []))
        self._d[sid] = (now, hist)
        while len(self._d) > MAX_SESSIONS:
            self._d.popitem(last=False)
        return hist

    def append(self, sid: str, user: str, assistant: str) -> None:
        hist = self.get(sid)
        hist += [Turn("user", user), Turn("assistant", assistant)]
        del hist[: max(0, len(hist) - 2 * CONFIG.history_turns)]

    def reset(self, sid: str) -> None:
        self._d.pop(sid, None)


class State:
    assistant: Assistant | None = None
    ready = False
    error = ""
    image_source = make_image_source(CONFIG)
    sessions = Sessions()


S = State()


@asynccontextmanager
async def lifespan(app: FastAPI):
    t0 = time.perf_counter()
    S.assistant = Assistant(CONFIG)
    try:
        S.assistant.start()  # blocking (~1 min with warm caches); port opens when models are loaded
        S.ready = True
        log.info("models loaded in %.1fs; image source: %s", time.perf_counter() - t0, S.image_source.name)
    except Exception as e:  # noqa: BLE001
        S.error = f"{type(e).__name__}: {e}"
        log.exception("model start failed")
        raise
    try:
        yield
    finally:
        S.ready = False
        log.info("shutting down models")
        S.assistant.shutdown()
        log.info("stopped")


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; "
       "media-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; "
       "frame-ancestors 'none'; form-action 'self'")


@app.middleware("http")
async def headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["Permissions-Policy"] = "camera=(self), microphone=(self), geolocation=()"
    resp.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


def session_id(request: Request) -> tuple[str, bool]:
    sid = request.cookies.get(COOKIE, "")
    if len(sid) == 43 and sid.replace("-", "").replace("_", "").isalnum():
        return sid, False
    return secrets.token_urlsafe(32), True


def set_cookie(resp, request: Request, sid: str) -> None:
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    resp.set_cookie(COOKIE, sid, httponly=True, samesite="strict", secure=secure, max_age=SESSION_IDLE_S)


@app.get("/")
async def index(request: Request):
    resp = FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
    sid, new = session_id(request)
    if new:
        set_cookie(resp, request, sid)
    return resp


@app.get("/api/health")
async def health():
    taigi = bool(S.ready and S.assistant and S.assistant.asr.taigi_available)
    return {"ready": S.ready, "error": S.error, "image_source": S.image_source.name,
            "browser_image": S.image_source.uses_browser_image, "taigi": taigi}


@app.post("/api/reset")
async def reset(request: Request):
    sid, new = session_id(request)
    S.sessions.reset(sid)
    resp = JSONResponse({"ok": True})
    if new:
        set_cookie(resp, request, sid)
    return resp


def _err(msg: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=status)


async def _read_limited(f: UploadFile | None, limit: int) -> bytes | None:
    if f is None:
        return None
    data = await f.read(limit + 1)
    if len(data) > limit:
        raise ValueError("upload too large")
    return data or None


@app.post("/api/turn")
async def turn(request: Request,
               audio: UploadFile | None = File(None),
               image: UploadFile | None = File(None),
               text: str = Form(""),
               speak: str = Form("1"),
               lang: str = Form("")):
    if not S.ready or S.assistant is None:
        return _err("The assistant is still starting. Please wait a moment.", 503)
    sid, new = session_id(request)
    text = text.strip()[:MAX_TEXT_CHARS]
    # Speech language chosen on the page: 國語 "zh", 台語 "nan", English "en"; empty = auto (zh/en).
    if lang not in ("", "zh", "en", "nan"):
        return _err("Unknown language.")
    if lang == "nan" and not S.assistant.asr.taigi_available:
        return _err("台語 recognition is not enabled on this server.")
    try:
        audio_b = await _read_limited(audio, MAX_AUDIO_BYTES)
        image_b = await _read_limited(image, 8 * 1024 * 1024)
    except ValueError:
        return _err("Upload too large.", 413)
    if not audio_b and not text:
        return _err("Send a voice recording or a text message.")
    try:
        frame = await asyncio.to_thread(S.image_source.frame, image_b)
    except ImageError as e:
        return _err(str(e))
    except NotImplementedError as e:
        return _err(str(e), 501)
    pcm = None
    if audio_b:
        try:
            pcm = await asyncio.to_thread(S.assistant.asr.decode, audio_b)
        except Exception:  # noqa: BLE001
            return _err("Could not read the recording.")
        if len(pcm) < 16000 * 0.3:
            return _err("The recording is too short. Hold the button while you speak.")
        if len(pcm) > 16000 * MAX_AUDIO_SECONDS:
            return _err(f"The recording is too long (max {MAX_AUDIO_SECONDS} s).")

    a = S.assistant
    history = list(S.sessions.get(sid))
    want_audio = speak == "1"

    async def events():
        t0 = time.perf_counter()
        user_text, reply = text, ""
        try:
            if pcm is not None:
                tr = await a.transcribe(pcm, lang or None)
                user_text = tr.text
                yield _line({"type": "transcript", "text": tr.text, "language": tr.language})
                if not tr.text:
                    yield _line({"type": "error", "message": "No speech was recognised. Please try again."})
                    return
                gen = a.reply(tr.text, frame, history, speak=want_audio, t0=t0, language=tr.language)
            else:
                # typed text: Chinese characters -> reply in Chinese, otherwise English
                text_lang = "zh" if has_chinese(text) else "en"
                gen = a.reply(text, frame, history, speak=want_audio, t0=t0, language=text_lang)
            async for ev in gen:
                if ev.kind == "text":
                    yield _line({"type": "delta", "text": ev.text})
                elif ev.kind == "audio" and len(ev.audio):
                    wav = await asyncio.to_thread(to_wav_bytes, ev.audio, ev.sample_rate)
                    yield _line({"type": "audio", "wav": base64.b64encode(wav).decode()})
                elif ev.kind == "done":
                    reply = ev.text
                    tm = {k: round(v, 2) for k, v in ev.timings.items() if isinstance(v, float)}
                    yield _line({"type": "done", "text": reply, "timings": tm})
                    log.info("turn: lang=%s voice=%s image=%s in_chars=%d out_chars=%d timings=%s",
                             lang or "auto", pcm is not None, frame is not None, len(user_text), len(reply), tm)
        except asyncio.CancelledError:  # client went away
            raise
        except Exception:  # noqa: BLE001
            log.exception("turn failed")
            yield _line({"type": "error", "message": "Something went wrong. Please try again."})
        finally:
            if user_text and reply:
                S.sessions.append(sid, user_text, reply)

    resp = StreamingResponse(events(), media_type="application/x-ndjson",
                             headers={"X-Accel-Buffering": "no"})
    if new:
        set_cookie(resp, request, sid)
    return resp


def _line(obj: dict) -> bytes:
    return (json.dumps(obj, ensure_ascii=False) + "\n").encode()


app.mount("/static", StaticFiles(directory=STATIC), name="static")


def main() -> None:
    import uvicorn
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(app, host=CONFIG.host, port=CONFIG.port, access_log=False, proxy_headers=True,
                forwarded_allow_ips="127.0.0.1", timeout_graceful_shutdown=10, log_level="info")


if __name__ == "__main__":
    main()
