"""FastAPI web app: login, the page, and one streaming endpoint per turn.

Listens on 127.0.0.1 only; Caddy adds HTTPS in front. The login is done here (vv/auth.py): a login form,
an HttpOnly/Secure/SameSite=Strict session cookie, sessions kept in memory with idle and absolute timeouts,
a 登出 (logout) button, and a rate limit on failed logins. Everything except the login page needs a session.

Privacy: no image, audio or transcript is written to disk. Conversation history is text only, kept in memory
inside the login session, capped, and dropped on logout, timeout or "New chat". Logs contain timings and
sizes only, never content, passwords or tokens.

Run:  .venv/bin/python -m vv.server
"""
from __future__ import annotations

import asyncio
import base64
import html
import json
import logging
import re
import os
import time
from contextlib import aclosing, asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse

from .account import data_dir_for, get_display_name, make_router  # settings-v4
from .metrics import WAKE, audio_fmt, client_kind, format_fields, turn_fields  # data-history
from .docs.routes import make_docs_router  # docs-library
from .docqa.routes import make_docqa, make_docqa_router  # docs-qa
from .routes_history import (make_history_router, memory_command_reply, memory_prompt,  # data-history
                             record_turn, reset_conv)
from .auth import now as auth_now
from .auth import USERNAME_RE, RateLimiter, Session, SessionStore, UserStore, client_address
from .config import CONFIG
from .health import make_health_router
from .limits import body_gate
from .images import ImageError, make_image_source
from .llm import Turn
from .commands import Executor as CommandExecutor, parse as parse_command
from .commands.lists import ListStore
from .commands.docs import DocsExecutor, parse_docs  # docs-commands
from .office import OfficeService, parse_office
from .office.storage import FolderStorage
from .draw import DrawService, SavedDrawings, make_draw_router  # drawing pad
from .kids import COOKIE as KIDS_COOKIE, KidsGuard, KidsStore, active as kids_active, make_kids_router, parse_kids_mode, public as kids_public
from .kids.turn import KidsSay, kids_turn  # Kids mode
from .kids.voiceprint import VoicePrints
from .office_actions.choose import may_choose
from .office_actions.session import OfficeVoice, Say, open_document  # office-voice
from .music import MusicService, classify_music, clean_query, detect_music_intent, make_music_service, spoken_control, spoken_line
from .pipeline import Assistant
from .tts import has_chinese, to_wav_bytes
from .wake import MAX_FRAME_BYTES as WAKE_MAX_FRAME, WakeSpotter, parse_control

log = logging.getLogger("vision-voice")
STATIC = Path(__file__).resolve().parent.parent / "static"

MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_AUDIO_SECONDS = 60
MAX_TEXT_CHARS = 1000
# security review L1 (cookie tossing): another *.proxy.runpod.net pod could set a Domain cookie named vv_session
# and shadow ours. The __Host- prefix makes the browser refuse any such cookie unless it is Secure, Path=/ and
# host-only (no Domain), which is exactly how _set_cookie sets it. Plain-http local development keeps working:
# browsers treat http://localhost and http://127.0.0.1 as secure contexts and accept the prefix there; for
# another plain-http host use a TLS proxy (the Secure flag already required that before the rename).
COOKIE = "__Host-vv_session"
# Static files: the login page may load only these without a session.
PUBLIC_STATIC = {"style.css", "login.js", "i18n.js"}
PRIVATE_STATIC = {"app.js", "core.js", "music.js", "music.css", "sections.js", "sections.css", "wake.js",
                  "wake-worklet.js"}
PRIVATE_STATIC |= {"panel.js", "panel.css", "devices.js", "clock.js"}  # settings-v4
PRIVATE_STATIC |= {"mobile.js"}  # ui-mobile
PRIVATE_STATIC |= {"commands.js"}  # assistant commands: timer/stopwatch badge and alert
PRIVATE_STATIC |= {"history_tabs.js", "history_tabs.css"}  # data-history
PRIVATE_STATIC |= {"docs.js", "docs.css"}  # docs-ui: library page, print confirmation
PRIVATE_STATIC |= {"office.js", "office.css"}  # office-collabora
PRIVATE_STATIC |= {"pad_core.js", "pad.js", "pad.css", "kids.js", "kids.css"}  # drawing pad, Kids mode
# Section modules (static/sections/): one file per section; integrations are added here later.
SECTION_STATIC = {"cloud_camera.js", "cloud_drive.js", "documents.js", "draw.js", "smart_butler.js"}
# Vendored voice-activity detection (static/vendor/, see LICENSES.md): session required, explicit MIME types
# (application/wasm is needed for streaming WebAssembly compilation).
VENDOR_STATIC = {
    "vad.bundle.min.js": "text/javascript", "vad.worklet.bundle.min.js": "text/javascript",
    "ort.wasm.min.js": "text/javascript", "ort-wasm-simd-threaded.mjs": "text/javascript",
    "ort-wasm-simd-threaded.wasm": "application/wasm", "silero_vad_v5.onnx": "application/octet-stream",
}
# Vendored pdf.js (static/vendor/pdfjs/, legacy build, Apache-2.0, see LICENSES.md): session required.
PDFJS_STATIC = {"pdf.min.mjs": "text/javascript", "pdf.worker.min.mjs": "text/javascript"}  # docs-ui


class State:
    assistant: Assistant | None = None
    ready = False
    error = ""
    image_source = make_image_source(CONFIG)
    users = UserStore(CONFIG.users_file)
    sessions = SessionStore(CONFIG.session_idle_s, CONFIG.session_max_s)
    limiter = RateLimiter(CONFIG.login_fail_limit, CONFIG.login_fail_window_s)
    music = MusicService(None)  # replaced at start: the YouTube provider when an API key is configured
    music_on = CONFIG.music_enabled  # VV_MUSIC=0: no music detection at all (no card, no search)
    commands = CommandExecutor(lists=ListStore(data_dir_for(CONFIG.users_file)))  # vv/commands: timers, clock, calc, weather, lists
    commands_on = os.environ.get("VV_COMMANDS", "1") == "1"  # VV_COMMANDS=0: no command matching at all
    docs: DocsExecutor | None = None  # docs-commands: built on first use (_docs_executor)
    office = OfficeService(lambda: FolderStorage(data_dir_for(S.users.path) / "office"), CONFIG.port)  # VV_OFFICE=1
    office_voice = OfficeVoice()  # office-voice: edit the open document by voice (VV_OFFICE=1, off with VV_OFFICE_VOICE=0)
    draw = DrawService(saved=SavedDrawings(lambda: data_dir_for(S.users.path)))  # drawing pad (vv/draw)
    kids = KidsStore(lambda: data_dir_for(S.users.path))  # Kids mode: child profiles, parent PIN (vv/kids)
    voiceprints = VoicePrints(CONFIG.models_dir)  # optional: a child's voice switches INTO Kids mode, never out of it
    wake = WakeSpotter()  # wake-word spotter (UI v4); loaded on the first /api/wake connection
    wake_conns = 0
    wake_users: dict[str, int] = {}
    cookie_secure = True  # always Secure (browsers accept Secure cookies on http://127.0.0.1 for local tests)


S = State()


@asynccontextmanager
async def lifespan(app: FastAPI):
    t0 = time.perf_counter()
    n_users = len(S.users.names())
    if n_users == 0:
        log.warning("no users in %s: nobody can log in (add one with scripts/add_web_user.sh)", CONFIG.users_file)
    S.music = make_music_service(CONFIG)
    S.assistant = Assistant(CONFIG)
    try:
        S.assistant.start()  # blocking (~1 min with warm caches); port opens when models are loaded
        S.ready = True
        log.info("models loaded in %.1fs; image source: %s; %d login user(s)",
                 time.perf_counter() - t0, S.image_source.name, n_users)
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
        await S.office.close()
        log.info("stopped")


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

# 'wasm-unsafe-eval' allows compiling WebAssembly only (the in-browser voice-activity detector); JS eval stays
# blocked.
# Music (UI v3): frame-src allows only the official embedded YouTube player from the cookie-less domain; img-src
# adds YouTube's thumbnail host. No YouTube script runs in this page (the player is driven by postMessage) and the
# search API is called by the server, so script-src and connect-src are unchanged. No no-referrer policy on "/": the
# embedded player refuses to play without a referrer (the browser default sends only the origin cross-site).
YT_EMBED_ORIGIN = "https://www.youtube-nocookie.com"
DOC_PDF_PATH = re.compile(r"^/api/docs/[0-9a-f]{16}/pdf$")  # integrate-docs
YT_THUMB_ORIGIN = "https://i.ytimg.com"
CSP = ("default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; "
       f"img-src 'self' blob: data: {YT_THUMB_ORIGIN}; media-src 'self' blob:; connect-src 'self'; "
       f"frame-src 'self' {YT_EMBED_ORIGIN}; object-src 'none'; base-uri 'none'; "
       "frame-ancestors 'none'; form-action 'self'")


def _same_origin(request: Request) -> bool:
    """Browsers send Origin on POST. It must be this site (CSRF defence; on RunPod SameSite alone is not
    enough, because every *.proxy.runpod.net page counts as the same site). Allowed: the Host the request was
    sent to; the forwarded host (only with VV_TRUST_PROXY=1); VV_PUBLIC_ORIGIN; this pod's own RunPod proxy
    origin (RUNPOD_POD_ID); any *.proxy.runpod.net only with VV_ALLOW_ANY_RUNPOD_ORIGIN=1.
    Requests without Origin (curl, scripts) are allowed."""
    origin = request.headers.get("origin")
    if not origin:
        return True
    o = urlsplit(origin)
    netloc = o.netloc.lower()
    if netloc and netloc == request.headers.get("host", "").lower():
        return True
    if CONFIG.trust_proxy and netloc and netloc == request.headers.get("x-forwarded-host", "").lower():
        return True
    if f"{o.scheme}://{netloc}" in CONFIG.allowed_origins:
        return True
    if CONFIG.allow_any_runpod_origin and o.scheme == "https" and netloc.endswith(".proxy.runpod.net"):
        return True
    return False


# Kids mode: every HTTP and WebSocket request of a locked session outside the allow-list of vv/kids/guard.py is refused
# (deny by default, also routes added later). Added before headers(), so the refusal gets the security headers too.
app.add_middleware(KidsGuard, child=lambda conn: _kids_child(conn))


@app.middleware("http")
async def headers(request: Request, call_next):
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and not _same_origin(request):  # docs-ui: PATCH/DELETE too
        resp: Response = JSONResponse({"error": "Cross-site request refused."}, status_code=403)
    elif (refused := body_gate(request, lambda r: current_session(r) is not None)) is not None:
        resp = refused  # input bounds before auth/body parsing (vv/limits.py)
    else:
        resp = await call_next(request)
    # integrate-docs: the document PDF (/api/docs/<id>/pdf) may be framed by this site only, for the browser
    # print fallback (hidden iframe + print()); everything else stays unframable, except the office editor below.
    pdf_frame = request.method == "GET" and DOC_PDF_PATH.match(request.url.path) is not None
    # office: the editor's page keeps Collabora's own policy (it needs inline styles etc.) and only we may frame it
    editor_csp = (resp.headers.get("Content-Security-Policy") if S.office.enabled
                  and request.url.path.startswith("/office/browser/") else None)
    if editor_csp:
        csp = f"{editor_csp}, frame-ancestors 'self'"
    elif pdf_frame:  # a plugin document in Chrome: object-src 'none' could stop the built-in viewer, so a narrow CSP
        csp = "default-src 'none'; frame-ancestors 'self'; object-src 'self'; base-uri 'none'"
    else:
        csp = CSP
    resp.headers["Content-Security-Policy"] = csp
    resp.headers["Permissions-Policy"] = "camera=(self), microphone=(self), geolocation=()"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN" if pdf_frame or editor_csp else "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    # no-referrer everywhere except the page that embeds the YouTube player: it refuses to play without a
    # referrer, so "/" keeps the browser default (only the origin is sent cross-site).
    resp.headers["Referrer-Policy"] = ("strict-origin-when-cross-origin" if request.url.path == "/"
                                       else "no-referrer")
    if request.url.path.startswith("/api/") or request.url.path in ("/", "/login"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------- sessions

def current_session(request: Request) -> Session | None:
    s = S.sessions.get(request.cookies.get(COOKIE))
    if s is not None and s.user not in S.users.names():  # user removed from the users file
        S.sessions.delete(s.token)
        return None
    return s


def _kids_child(conn) -> dict | None:
    """The child of a request in Kids mode (with the permissions of this moment), None in normal mode."""
    s = current_session(conn)
    return kids_active(s, S.kids) if s is not None else None


def require_session(request: Request) -> Session:
    s = current_session(request)
    if s is None:
        raise HTTPException(status_code=401, detail="Please log in.")
    return s


# settings-v4: account endpoints (vv/account.py); stores are looked up per request (tests swap them).
app.include_router(make_router(require_session, lambda: S.users, lambda: S.sessions, lambda: S.limiter,
                               lambda: S.users.path))
# data-history: Conversations + Memory API (vv/routes_history.py), per-user only.
app.include_router(make_history_router(require_session, lambda: data_dir_for(S.users.path)))
# docs-library: personal document library + print links (vv/docs/routes.py, docs/DOCUMENTS.md).
def _docs_store():  # integrate-docs: the store for the current users file (tests swap it)
    from .docs import DocStore
    return DocStore(data_dir_for(S.users.path))


def _docs_llm():  # integrate-docs: the LLM for document Q&A, None while the models load
    return S.assistant if S.ready else None   # Assistant.complete


DOCQA = make_docqa(_docs_store, _docs_llm)  # docs-qa: one summary cache shared by the routes and voice commands


def _clear_docs_pending(user: str) -> None:  # integrate-docs: a tap on the card ends the voice confirmation
    if S.docs is not None:
        S.docs.clear_pending(user)


@app.delete("/api/docs/pending")  # integrate-docs: registered before /api/docs/{doc_id}
async def docs_pending_clear(request: Request):
    _clear_docs_pending(require_session(request).user)
    return {"ok": True}


app.include_router(make_docs_router(require_session, lambda: data_dir_for(S.users.path),
                                    on_job=_clear_docs_pending))
# docs-qa: POST /api/docs/{id}/summary and /ask (vv/docqa/routes.py).
app.include_router(make_docqa_router(require_session, _docs_store, _docs_llm, qa=DOCQA))


# ops: /healthz and /internal/smoke (vv/health.py) and /robots.txt, no session.
app.include_router(make_health_router(lambda: S))


def _ws_user(ws: WebSocket) -> str | None:
    """User of a WebSocket with a valid session from this site (the same checks as /api/wake). Nobody in Kids mode: an
    editor that is still open in another tab is closed too (S.office._session_ok)."""
    s = S.sessions.get(ws.cookies.get(COOKIE))
    if s is None or s.user not in S.users.names() or not ws.headers.get("origin") or not _same_origin(ws):
        return None
    if s.kids is not None:
        return None
    return s.user


# office-collabora: WOPI host (loopback + token) and the login-protected editor proxy (vv/office/service.py).
S.office._session_ok = lambda ws: _ws_user(ws) is not None
app.include_router(S.office.router(require_session, _ws_user, lambda u: u in S.users.names()))

# drawing pad: words, doodles, saved drawings (vv/draw/routes.py)
app.include_router(make_draw_router(require_session, S.draw, can_save=lambda s: s.kids is None or bool(
    (kids_active(s, S.kids) or {}).get("save")), child_of=lambda s: s.kids))


def _kids_fresh(sess: Session) -> None:
    """Entering and leaving Kids mode starts a new conversation: the child never sees the parent's, nor the other way round."""
    sess.history.clear()
    reset_conv(sess)
    S.draw.forget(sess.token)
    _clear_docs_pending(sess.user)
    S.office_voice.take_pending(sess.token)


def _kids_enter(sess: Session, pid: str) -> None:
    sess.kids = pid
    _kids_fresh(sess)
    log.info("kids mode on")


def _kids_leave(sess: Session) -> None:
    sess.kids, sess.kids_left = None, auth_now()
    _kids_fresh(sess)
    log.info("kids mode off")


# Kids mode: parent PIN, child profiles, enter / leave (vv/kids/routes.py)
app.include_router(make_kids_router(require_session, lambda: S.kids, verify_password=lambda u, p: S.users.verify(u, p),
                                    on_enter=_kids_enter, on_leave=_kids_leave, voice=lambda: S.voiceprints))


# office-voice: POST /api/office/result, the page's answer to an office_actions event.
app.include_router(S.office_voice.router(require_session, lambda: S.office.enabled and S.office_voice.enabled))


@app.get("/robots.txt")
async def robots():
    return Response("User-agent: *\nDisallow: /\n", media_type="text/plain")


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


def _set_cookie(resp: Response, token: str) -> None:
    resp.set_cookie(COOKIE, token, httponly=True, secure=S.cookie_secure, samesite="strict",
                    max_age=CONFIG.session_max_s, path="/")


def _clear_cookie(resp: Response) -> None:
    resp.delete_cookie(COOKIE, httponly=True, secure=S.cookie_secure, samesite="strict", path="/")


def client_ip(request: Request) -> str:
    """Client IP for the login rate limit: see auth.client_address (CF-Connecting-IP / X-Forwarded-For only
    with VV_TRUST_PROXY=1)."""
    direct = request.client.host if request.client else "?"
    return client_address(direct, request.headers, CONFIG.trust_proxy)


# ---------------------------------------------------------------- login / logout

@app.get("/login")
async def login_page(request: Request):
    if current_session(request) is not None:
        return RedirectResponse("/", status_code=303)
    return FileResponse(STATIC / "login.html")


@app.post("/api/login")
async def login(request: Request):
    try:
        body = await request.json()
        username, password = str(body.get("username", ""))[:64], str(body.get("password", ""))[:256]
    except Exception:  # noqa: BLE001
        return _err("Bad request.")
    ip = client_ip(request)
    keys = (f"ip:{ip}",) + ((f"user:{username.lower()}",) if USERNAME_RE.match(username) else ())
    wait = S.limiter.blocked(*keys)
    if wait > 0:
        log.warning("login rate-limited (ip=%s)", ip)
        mins = max(1, round(wait / 60))
        return _err(f"嘗試次數過多，請 {mins} 分鐘後再試。Too many attempts; try again in {mins} min.", 429)
    ok = await asyncio.to_thread(S.users.verify, username, password)
    if not ok:
        S.limiter.fail(*keys)
        log.info("login failed (ip=%s)", ip)  # the typed username is not logged
        return _err("帳號或密碼錯誤。Wrong username or password.", 401)
    S.limiter.clear(*keys)
    old = request.cookies.get(COOKIE)
    if old:
        S.sessions.delete(old)
    s = S.sessions.create(username)
    s.kids = await asyncio.to_thread(S.kids.device_profile, username, request.cookies.get(KIDS_COOKIE))  # a locked tablet stays locked
    log.info("login ok user=%s (ip=%s)", username, ip)
    resp = JSONResponse({"ok": True, "user": username})
    _set_cookie(resp, s.token)
    return resp


@app.post("/api/logout")
async def logout(request: Request):
    s = current_session(request)
    if s is not None:
        S.sessions.delete(s.token)
        log.info("logout user=%s", s.user)
    resp = JSONResponse({"ok": True})
    _clear_cookie(resp)
    return resp


# ---------------------------------------------------------------- page and static files

@app.get("/")
async def index(request: Request):
    s = current_session(request)
    if s is None:
        return RedirectResponse("/login", status_code=303)
    child = kids_active(s, S.kids)
    return HTMLResponse(kids_page(child)) if child is not None else FileResponse(STATIC / "index.html")


# Kids mode gets the same page without the scripts of the adult features, and with the child's profile on <body>.
KIDS_STRIP = re.compile(r'^.*(?:docs|documents|cloud_camera|cloud_drive|smart_butler|history_tabs|panel|draw)\.(?:js|css)".*\n', re.M)


def kids_page(child: dict) -> str:
    data = json.dumps(kids_public(child), ensure_ascii=False)
    page = KIDS_STRIP.sub("", (STATIC / "index.html").read_text(encoding="utf-8"))
    return page.replace("<body>", f'<body class="kids" data-child="{html.escape(data, quote=True)}">', 1)


@app.get("/static/{name}")
async def static_file(name: str, request: Request):
    if name in PRIVATE_STATIC:
        require_session(request)
    elif name not in PUBLIC_STATIC:
        raise HTTPException(status_code=404, detail="Not found.")
    return FileResponse(STATIC / name, headers={"Cache-Control": "no-cache"})


@app.get("/static/sections/{name}")
async def section_file(name: str, request: Request):
    require_session(request)
    if name not in SECTION_STATIC:
        raise HTTPException(status_code=404, detail="Not found.")
    return FileResponse(STATIC / "sections" / name, media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/static/vendor/{name}")
async def vendor_file(name: str, request: Request):
    require_session(request)
    if name not in VENDOR_STATIC:
        raise HTTPException(status_code=404, detail="Not found.")
    return FileResponse(STATIC / "vendor" / name, media_type=VENDOR_STATIC[name],
                        headers={"Cache-Control": "no-cache"})


@app.get("/static/vendor/pdfjs/{name}")  # docs-ui: pdf.js module + worker for the document preview
async def pdfjs_file(name: str, request: Request):
    require_session(request)
    if name not in PDFJS_STATIC:
        raise HTTPException(status_code=404, detail="Not found.")
    return FileResponse(STATIC / "vendor" / "pdfjs" / name, media_type=PDFJS_STATIC[name],
                        headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------- API (session required)

@app.get("/api/health")
async def health(request: Request):
    s = require_session(request)
    taigi = bool(S.ready and S.assistant and S.assistant.asr.taigi_available)
    return {"ready": S.ready, "error": S.error, "image_source": S.image_source.name,
            "browser_image": S.image_source.uses_browser_image, "taigi": taigi, "user": s.user,
            "music": S.music.enabled, "wake": S.wake.available,
            "display_name": get_display_name(s.user, data_dir_for(S.users.path))}  # settings-v4


@app.post("/api/reset")
async def reset(request: Request):
    s = require_session(request)
    s.history.clear()
    reset_conv(s)  # data-history: New chat starts a new stored conversation
    return {"ok": True}


MAX_QUERY_CHARS = 100


@app.post("/api/music/search")
async def music_search(request: Request):
    """Search YouTube for a song (the card's "other results" / search again). Same shape as the turn's music
    event, without "say". The query goes to Google from the server; it is not logged."""
    s = require_session(request)
    try:
        body = await request.json()
        raw = body.get("query", "")
        if not isinstance(raw, str) or len(raw) > MAX_QUERY_CHARS:
            return _err("Enter a song to search for.")
        query = clean_query(raw)
        lang = "zh" if body.get("lang") == "zh" else "en"
    except Exception:  # noqa: BLE001
        return _err("Bad request.")
    if not query or len(query) > MAX_QUERY_CHARS:
        return _err("Enter a song to search for.")
    outcome = await S.music.search(query, lang, s.user)
    return outcome.to_event()


async def _music_intent(a, text: str):
    """Music request? Clear phrasings are decided by rules; only borderline ones ask the LLM (short, greedy)."""
    intent = detect_music_intent(text)
    if intent.kind == "maybe":
        complete = getattr(a, "complete", None)
        intent = await classify_music(text, complete) if complete else None
    return intent if intent is not None and intent.kind in ("music", "control") else None


def _err(msg: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=status)


async def _read_limited(f: UploadFile | None, limit: int) -> bytes | None:
    if f is None:
        return None
    data = await f.read(limit + 1)
    if len(data) > limit:
        raise ValueError("upload too large")
    return data or None


def _remember(s: Session, user_text: str, reply: str) -> None:
    s.history += [Turn("user", user_text), Turn("assistant", reply)]
    del s.history[: max(0, len(s.history) - 2 * CONFIG.history_turns)]


def _docs_executor() -> DocsExecutor | None:  # docs-commands
    """The document-command executor, built lazily; None while the document store (vv.docs) is not available."""
    if S.docs is None:
        try:
            from .docs import DocStore   # C1 (docs-library branch)
        except ImportError:
            return None
        try:
            store, qa = DocStore(data_dir_for(S.users.path)), DOCQA   # integrate-docs: shared DocQA
        except Exception:  # noqa: BLE001 - a broken store must not break normal chat turns
            log.exception("document store unavailable")
            return None
        S.docs = DocsExecutor(store, qa=qa)
    return S.docs


@app.post("/api/turn")
async def turn(request: Request,
               audio: UploadFile | None = File(None),
               image: UploadFile | None = File(None),
               text: str = Form(""),
               speak: str = Form("1"),
               lang: str = Form(""),
               music: str = Form("0"),
               printer: str = Form(""),  # docs-commands: desktop default printer name (optional)
               office_field: str = Form("", alias="office"),  # office-voice: {"app", "file_id"} of the open document
               pad_field: str = Form("", alias="pad")):  # drawing pad: what is on it, while it is open (static/pad.js context())
    sess = require_session(request)
    if not S.ready or S.assistant is None:
        return _err("The assistant is still starting. Please wait a moment.", 503)
    text = text.strip()[:MAX_TEXT_CHARS]
    # Speech language chosen on the page: 國語 "zh", 台語 "nan", English "en", Spanish "es", Hindi "hi"; empty = auto.
    if lang not in ("", "zh", "en", "nan", "es", "hi"):
        return _err("Unknown language.")
    if lang == "nan" and not S.assistant.asr.taigi_available:
        return _err("台語 recognition is not enabled on this server.")
    pad = _pad_context(pad_field)
    child = kids_active(sess, S.kids)   # Kids mode: live permissions of this child
    if child is not None:
        image, office_field, printer = None, "", ""      # no camera, no documents, no printer in Kids mode
        if not lang and child.get("lang") in ("zh", "en"):
            lang = child["lang"]                          # the parent chose the child's language: no guessing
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
    history = list(sess.history)
    data_dir = data_dir_for(S.users.path)                                         # data-history
    fmt = audio_fmt(audio.content_type if audio is not None else None, audio_b)   # content-free metrics
    client = client_kind(request.headers.get("user-agent"), request.headers.get("x-vv-client"))
    want_audio = speak == "1"
    music_active = music == "1"   # the page has a song playing or paused (for "next song", 「下一首」, …)

    page_origin = request.headers.get("origin") or str(request.base_url).rstrip("/")   # office: postMessage origin

    voice_on = S.commands_on and S.office.enabled and S.office_voice.enabled   # office-voice

    async def open_office(app_: str, lang_: str) -> dict:
        ev = await S.office.open_new(app_, sess.user, lang_, page_origin)
        if ev.get("file_id"):
            S.office_voice.opened(sess.token, ev["file_id"])     # a command that comes soon waits for the editor to load
        return ev if voice_on else {**ev, "voice": False}      # the card hides its "say what to change" hint

    async def events():
        t0 = time.perf_counter()
        user_text, reply, intent, mem, asr_s, cmd, office, voice = text, "", None, None, None, None, None, None
        draw = kids_cmd = voice_child = None
        try:
            if pcm is not None:
                WAKE.utterance(id(sess))
                who = asyncio.create_task(asyncio.to_thread(_voice_child, sess, pcm))   # optional voiceprint, next to the ASR
                tr = await (_hear(a, pcm, lang, sess, pad) if pad is not None else a.transcribe(pcm, lang or None))
                user_text, asr_s = tr.text, tr.seconds_asr
                voice_child = await who
                yield _line({"type": "transcript", "text": tr.text, "language": tr.language})
                if not tr.text:
                    yield _line({"type": "error", "message": "No speech was recognised. Please try again."})
                    return
                reply_lang = tr.language
            else:
                # typed text: Chinese characters -> Chinese, Devanagari -> Hindi, otherwise English
                reply_lang = "zh" if has_chinese(text) else ("hi" if re.search(r"[\u0900-\u097f]", text) else "en")
            music_lang = "zh" if reply_lang in ("zh", "nan") else "en"   # 台語 in Mandarin; es/hi fixed lines in English
            kids_cmd = (await asyncio.to_thread(_kids_command, sess.user, user_text, music_lang)   # "start kids mode for Emma"
                        or _kids_enter_event(voice_child, music_lang))
            mem = (await asyncio.to_thread(memory_command_reply, data_dir, sess.user, user_text)
                   if kids_cmd is None else None)
            # office: the exact phrases "open Writer / Calc / Impress" (VV_OFFICE=1 only) come before the document commands
            if kids_cmd is None and mem is None and S.commands_on and S.office.enabled:
                office = parse_office(user_text)
            # drawing pad: "draw a cat"; with the pad open also "undo", "red", "another one". While a document is open
            # and the pad is not, the document's own commands come first ("draw a table").
            def match_draw():
                return S.draw.match(user_text, key=sess.token, pad=pad, lang=music_lang, kids=False)
            if kids_cmd is None and mem is None and office is None and S.commands_on and (pad is not None or not office_field):
                draw = match_draw()
            taken = kids_cmd is not None or mem is not None or office is not None or draw is not None
            # docs-commands: document commands after memory, before the other commands. "yes"/「好」/"cancel"
            # are document answers only while a print (or delete-all, or a numbered choice) waits for this user.
            dcmd, docs_ex = None, (_docs_executor() if not taken and S.commands_on else None)
            if docs_ex is not None:
                known = await asyncio.to_thread(docs_ex.titles, sess.user)
                dcmd = parse_docs(user_text, pending=docs_ex.has_pending(sess.user), known=known)
            # office-voice: editing the open document comes before the document commands; only "yes"/「好」 etc. answers
            # whichever question is newer (print, or a destructive edit)
            doc = None
            if voice_on:
                asked = S.office_voice.take_pending(sess.token)   # any sentence ends an open question
                if not taken:
                    doc = await asyncio.to_thread(open_document, office_field, sess.user, S.office.storage())
                    q = docs_ex.pending(sess.user) if dcmd is not None and dcmd.op in ("confirm", "cancel", "pick") else None
                    voice = S.office_voice.match(user_text, doc, asked, q["expires"] - docs_ex.ttl if q else None)
            if voice is not None:
                pass
            elif dcmd is not None:
                cmd = dcmd
            elif not taken and S.commands_on:
                cmd = parse_command(user_text)   # rules only, no LLM call (vv/commands)
            if not taken and office_field and voice is None and cmd is None and S.commands_on:
                draw = match_draw()
                taken = draw is not None
            if doc is not None and voice is None and cmd is None and not taken and may_choose(user_text, doc["app"]):
                voice = await S.office_voice.choose(user_text, doc, a.complete)
            intent = (await _music_intent(a, user_text)
                      if S.music_on and not taken and cmd is None and voice is None else None)
            if doc is not None and voice is None and cmd is None and intent is None and not taken:
                voice = S.office_voice.unclear(user_text, doc)   # not to the chat model: it would claim a change
            if kids_cmd is not None:
                yield _line(kids_cmd[0])
                gen = a.say(kids_cmd[1], music_lang, speak=want_audio, t0=t0)
            elif draw is not None:
                res = S.draw.run(draw, key=sess.token, user=sess.user, lang=music_lang, can_save=True, kids=False)
                yield _line(res.event)
                gen = a.say(res.say, music_lang, speak=want_audio, t0=t0)
            elif mem is not None:   # explicit "remember …" / 「記住…」 / forget / list (vv/memory.py)
                gen = a.say(mem[0], mem[1], speak=want_audio, t0=t0)
            elif office is not None:
                ev_office = await open_office(office, music_lang)
                yield _line(ev_office)
                gen = a.say(ev_office["say"], music_lang, speak=want_audio, t0=t0)
            elif voice is not None:
                async with aclosing(S.office_voice.run(
                        voice, token=sess.token, user=sess.user, lang=music_lang, doc=doc, complete=getattr(a, "complete", None),
                        open_new=lambda app_: open_office(app_, music_lang))) as steps:
                    async for ev in steps:
                        if isinstance(ev, Say):
                            line = ev
                        else:
                            yield _line(ev)
                gen = a.say(line.text, line.lang, speak=want_audio, t0=t0)
            elif cmd is not None:
                result = (await docs_ex.run(cmd, music_lang, sess.user, printer=printer.strip()[:200] or None)  # docs-commands
                          if dcmd is not None else await S.commands.run(cmd, music_lang, sess.user))
                yield _line(result.to_event())
                gen = a.say(result.say, music_lang, speak=want_audio, t0=t0)
            elif intent is not None and intent.kind == "control":
                say = spoken_control(intent.action, music_lang, music_active)
                yield _line({"type": "music_control", "action": intent.action if music_active else "none", "say": say})
                gen = a.say(say, music_lang, speak=want_audio, t0=t0)
            elif intent is not None:
                outcome = await S.music.search(intent.query, music_lang, sess.user, mode=intent.mode)
                say = spoken_line(outcome, music_lang)
                yield _line({**outcome.to_event(), "say": say})
                gen = a.say(say, music_lang, speak=want_audio, t0=t0)
            else:
                block = await asyncio.to_thread(memory_prompt, data_dir, sess.user)
                if doc is not None:
                    block = S.office_voice.chat_memory(block, music_lang)
                gen = a.reply(user_text, frame, history, speak=want_audio, t0=t0, language=reply_lang,
                              **({"memory": block} if block else {}))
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
                    log.info("turn: lang=%s voice=%s image=%s music=%s command=%s in_chars=%d out_chars=%d timings=%s %s",
                             lang or "auto", pcm is not None, frame is not None, intent is not None,
                             ("docs_" + cmd.op if dcmd is not None else cmd.kind) if cmd is not None  # docs-commands
                             else "office_voice" if voice is not None else "draw_" + res.op if draw is not None
                             else "kids_mode" if kids_cmd is not None else "-",
                             len(user_text), len(reply), tm,
                             format_fields(turn_fields(ev.timings, asr_s, fmt, client, intent is not None)))
        except asyncio.CancelledError:  # client went away
            raise
        except Exception:  # noqa: BLE001
            log.exception("turn failed")
            yield _line({"type": "error", "message": "Something went wrong. Please try again."})
        finally:
            if user_text and reply and sess.kids is None:   # Kids mode switched on meanwhile: not into the child's conversation
                if voice is None and draw is None and kids_cmd is None:   # "make it bold" -> "Done." in the context teaches the chat model to claim edits
                    _remember(sess, user_text, reply)
                if intent is None and not taken and cmd is None and voice is None:   # music, command and memory-command turns are not stored
                    record_turn(data_dir, sess, user_text, reply, reply_lang, frame is not None)

    async def kids_events():
        """A turn in Kids mode: its own path (vv/kids/turn.py); nothing of events() above is reachable from here."""
        t0 = time.perf_counter()
        user_text, asr_s, reply_lang, kind = text, None, "zh" if has_chinese(text) else "en", "-"
        fin: dict = {}
        try:
            if pcm is not None:
                WAKE.utterance(id(sess))
                tr = await _hear(a, pcm, lang, sess, pad)
                user_text, asr_s, reply_lang = tr.text, tr.seconds_asr, tr.language
                yield _line({"type": "transcript", "text": tr.text, "language": tr.language})
                if not tr.text:
                    yield _line({"type": "error", "message": "No speech was recognised. Please try again."})
                    return
            pairs = [(u.text, r.text) for u, r in zip(history[::2], history[1::2])]
            say = None
            async with aclosing(kids_turn(
                    user_text, "zh" if reply_lang in ("zh", "nan") else "en", child, key=sess.token, user=sess.user, pad=pad,
                    music_active=music_active, draw=S.draw, commands=S.commands, music=S.music if S.music_on else None,
                    complete=a.complete, history=pairs)) as steps:
                async for ev in steps:
                    if isinstance(ev, KidsSay):
                        say = ev
                    else:
                        kind = ev["type"]
                        yield _line(ev)
            async for out in _reply_lines(a.say(say.text, say.lang, speak=want_audio, t0=t0), fin):
                yield out
            log.info("turn: kids voice=%s event=%s in_chars=%d out_chars=%d %s", pcm is not None, kind, len(user_text), len(say.text),
                     format_fields(turn_fields(fin.get("timings", {}), asr_s, fmt, client, kind == "music")))
        except asyncio.CancelledError:  # client went away
            raise
        except Exception:  # noqa: BLE001
            log.exception("kids turn failed")
            yield _line({"type": "error", "message": "Something went wrong. Please try again."})
        finally:
            if user_text and fin.get("text") and sess.kids is not None:   # in memory only, never stored
                _remember(sess, user_text, fin["text"])

    return StreamingResponse(kids_events() if child is not None else events(), media_type="application/x-ndjson",
                             headers={"X-Accel-Buffering": "no"})


async def _hear(a: Assistant, pcm, lang: str, sess: Session, pad: dict | None):
    """Speech recognition while the drawing pad is open or in Kids mode: with example sentences for short commands, and with a
    second attempt in the other language when the first one was a guess and gave no command."""
    tr = await a.transcribe(pcm, lang or None, hint="draw")
    if lang or tr.language not in ("zh", "en") or getattr(tr, "sure", True) or S.draw.knows(tr.text, key=sess.token, pad=pad):
        return tr
    two = await a.transcribe(pcm, "en" if tr.language == "zh" else "zh", hint="draw")
    if S.draw.knows(two.text, key=sess.token, pad=pad) or two.score > tr.score:
        two.seconds_asr += tr.seconds_asr
        return two
    return tr


async def _reply_lines(gen, fin: dict):
    """The events of a spoken reply as NDJSON lines; `fin` gets the full text and the timings."""
    async for ev in gen:
        if ev.kind == "text":
            yield _line({"type": "delta", "text": ev.text})
        elif ev.kind == "audio" and len(ev.audio):
            wav = await asyncio.to_thread(to_wav_bytes, ev.audio, ev.sample_rate)
            yield _line({"type": "audio", "wav": base64.b64encode(wav).decode()})
        elif ev.kind == "done":
            fin.update(text=ev.text, timings=ev.timings)
            yield _line({"type": "done", "text": ev.text,
                         "timings": {k: round(v, 2) for k, v in ev.timings.items() if isinstance(v, float)}})


def _pad_context(raw: str) -> dict | None:
    """The `pad` form field while the drawing pad is open, None when it is closed, missing or malformed."""
    if not raw or len(raw) > 2000:
        return None
    try:
        pad = json.loads(raw)
    except ValueError:
        return None
    return pad if isinstance(pad, dict) and pad.get("open") is True else None


def _kids_command(user: str, text: str, lang: str) -> tuple[dict, str] | None:
    """(page event, spoken line) for "start kids mode (for Emma)" / 「開啟兒童模式」, else None. The page then enters through
    POST /api/kids/enter (it sets the device cookie) and reloads."""
    kids = S.kids.profiles(user)
    cmd = parse_kids_mode(text, [k["name"] for k in kids])
    if cmd is None:
        return None
    zh = lang == "zh"
    none = {"type": "kids", "op": "none"}
    if cmd[0] == "leave":
        return none, "兒童模式沒有開啟。" if zh else "Kids mode is not on."
    if not S.kids.pin_set(user) or not kids:
        return ({"type": "kids", "op": "setup"}, "請先在設定的「兒童」分頁設定家長密碼和孩子的檔案。" if zh
                else "Please set a parent PIN and add a child in Settings, under Kids, first.")
    picked = [k for k in kids if cmd[1] and k["name"] == cmd[1]] or (kids if len(kids) == 1 else [])
    if not picked:
        names = [k["name"] for k in kids]
        return none, f"要幫誰開？{'、'.join(names)}？" if zh else f"For whom? {', '.join(names)}?"
    return _kids_enter_event(picked[0], lang)


def _kids_enter_event(child: dict | None, lang: str) -> tuple[dict, str] | None:
    if child is None:
        return None
    return ({"type": "kids", "op": "enter", "profile": child["id"]},
            f"好，幫{child['name']}開啟兒童模式。" if lang == "zh" else f"OK, Kids mode for {child['name']}.")


KIDS_VOICE_PAUSE_S = 10 * 60   # after a parent has left Kids mode the child's voice does not switch it on again for a while


def _voice_child(sess: Session, pcm) -> dict | None:
    """The child whose stored voiceprint matches this recording (only when a parent has set one up), else None."""
    try:
        voices = S.kids.voices(sess.user)
        if not voices or not S.kids.pin_set(sess.user) or (sess.kids_left and auth_now() - sess.kids_left < KIDS_VOICE_PAUSE_S):
            return None
        hit = S.voiceprints.match(pcm, voices)
        return S.kids.profile(sess.user, hit[0]) if hit else None
    except Exception:  # noqa: BLE001 - optional: never in the way of a turn
        log.exception("voiceprint failed")
        return None


# ---------------------------------------------------------------- wake word (UI v4)
# While the assistant is busy (music plays or it speaks), the page streams the microphone as 16 kHz int16 frames
# here; the keyword spotter looks for the wake word and every frame is dropped right after (never stored, never
# logged). Same login session and Origin check as the other API calls (a WebSocket gets no CORS protection).
WAKE_MAX_CONNS = 16          # all users together (each connection costs one small CPU stream)
WAKE_MAX_PER_USER = 3        # a few tabs / devices per user
WAKE_MAX_SECONDS = 30 * 60   # audio per connection; then it is closed and the page reconnects
WAKE_IDLE_S = 60             # no message for this long: closed (the page streams ~10 frames/s while busy)
# security review L2: pace and count everything a client sends.
WAKE_BYTES_PER_S = 16000 * 2  # real time for 16 kHz int16 mono
WAKE_PACE = 1.5              # audio accepted at up to 1.5x real time; frames beyond that are dropped unheard
WAKE_BURST_S = 2.0           # head start for the pacing (network jitter, a queued burst after a stall)
WAKE_TEXT_COST = 3200        # each text message costs as much as 0.1 s of audio (budget and pacing)
WAKE_MAX_STARTS = 10         # "start" messages per connection per WAKE_START_WINDOW_S; more: closed (1008)
WAKE_START_WINDOW_S = 60.0
_wake_clock = time.monotonic  # replaced in tests


@app.websocket("/api/wake")
async def wake_ws(ws: WebSocket):
    s = S.sessions.get(ws.cookies.get(COOKIE))
    if s is not None and s.user not in S.users.names():
        s = None
    if s is None or not ws.headers.get("origin") or not _same_origin(ws):
        await ws.close(code=1008)   # policy violation: no session or another site
        return
    if (not S.wake.available or S.wake_conns >= WAKE_MAX_CONNS
            or S.wake_users.get(s.user, 0) >= WAKE_MAX_PER_USER):
        await ws.accept()
        await ws.send_json({"type": "error", "message": "wake word unavailable"})
        await ws.close(code=1013)
        return
    S.wake_conns += 1  # counted before the first await, so concurrent connects cannot pass the limits
    S.wake_users[s.user] = S.wake_users.get(s.user, 0) + 1
    session = None
    budget = WAKE_MAX_SECONDS * WAKE_BYTES_PER_S
    paced, t0 = 0, None        # bytes counted for pacing since the first message, and its time
    starts: list[float] = []   # times of recent "start" messages
    try:
        await ws.accept()
        while True:
            try:
                msg = await asyncio.wait_for(ws.receive(), WAKE_IDLE_S)
            except asyncio.TimeoutError:
                await ws.close(code=1000)
                break
            if msg["type"] == "websocket.disconnect":
                break
            data, text = msg.get("bytes"), msg.get("text")
            if data is None and text is None:
                continue
            cost = len(data) if data is not None else WAKE_TEXT_COST + len(text)
            budget -= cost
            if budget < 0:
                await ws.close(code=1000)
                break
            t = _wake_clock()
            if t0 is None:
                t0 = t
            over_pace = paced + cost > (t - t0 + WAKE_BURST_S) * WAKE_BYTES_PER_S * WAKE_PACE
            if not over_pace:
                paced += cost
            if data is not None:
                if session is None or len(data) > WAKE_MAX_FRAME or len(data) % 2:
                    await ws.close(code=1003)
                    break
                if over_pace:  # faster than 1.5x real time: dropped without being looked at
                    continue
                found = await asyncio.to_thread(session.accept, data)
                del data
                for phrase in found:
                    WAKE.detection(id(s))   # data-history: content-free counter
                    await ws.send_json({"type": "wake", "phrase": phrase})
                continue
            if over_pace:  # a text flood: dropped unparsed
                continue
            try:
                ctl = await asyncio.to_thread(parse_control, text)  # the first call loads the lexicons
            except ValueError as e:
                await ws.send_json({"type": "error", "message": str(e)})
                continue
            if ctl["type"] == "start":
                starts = [x for x in starts if t - x < WAKE_START_WINDOW_S] + [t]
                if len(starts) > WAKE_MAX_STARTS:
                    await ws.close(code=1008)
                    break
                if session is not None:  # a new start replaces the old spotter stream: close it first
                    old, session = session, None
                    old.close()
                try:
                    session = await asyncio.to_thread(S.wake.make_session, ctl["phrases"], ctl["busy"])
                except (ValueError, RuntimeError) as e:
                    await ws.send_json({"type": "error", "message": str(e)})
                    continue
                await ws.send_json({"type": "ready", "phrases": session.phrases})
            elif ctl["type"] == "busy" and session is not None:
                session.set_busy(ctl["busy"])
            elif ctl["type"] == "stop":
                await ws.close(code=1000)
                break
    except WebSocketDisconnect:
        pass
    finally:
        log.info("wake: closed %s", format_fields(WAKE.snapshot()))   # counts only (data-history)
        S.wake_conns -= 1
        S.wake_users[s.user] -= 1
        if not S.wake_users[s.user]:
            del S.wake_users[s.user]
        if session is not None:
            session.close()


def _line(obj: dict) -> bytes:
    return (json.dumps(obj, ensure_ascii=False) + "\n").encode()


def main() -> None:
    import uvicorn
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(app, host=CONFIG.host, port=CONFIG.port, access_log=False, proxy_headers=True,
                forwarded_allow_ips="127.0.0.1", timeout_graceful_shutdown=10, log_level="info")


if __name__ == "__main__":
    main()
