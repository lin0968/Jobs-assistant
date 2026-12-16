"""WOPI host (called by Collabora over loopback) and the login-protected proxy to Collabora (called by the browser)."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import parse_qs, quote, unquote, urlsplit

import httpx
import websockets
from fastapi import APIRouter, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from starlette.websockets import WebSocketDisconnect

from ..health import is_direct_loopback
from ..docs import DocError
from .blank import EXT, blank
from .library import APPS, REASONS, OfficeLibrary, split_name
from .storage import FILE_ID_RE, MAX_FILE_BYTES, OfficeFile, OfficeStorage, TooLarge
from .tokens import TokenStore

log = logging.getLogger("vision-voice.office")

TITLES = {"writer": ("文件", "Document"), "calc": ("試算表", "Spreadsheet"), "impress": ("簡報", "Presentation")}
NAMES = {"writer": "Writer", "calc": "Calc", "impress": "Impress"}
# Only the editor's static files and its page. Everything else Collabora serves (admin console, discovery,
# convert-to, metrics, downloads) is not reachable from outside.
_BROWSER_PATH = re.compile(r"^/office/browser/[0-9a-z]+/(?!.*(?:\.\.|//|/admin|%2e|%2f|%5c))[A-Za-z0-9_./@%+~-]+$", re.I)
_MAX_FORM = 16 * 1024            # POST cool.html: the access token and a few small fields
_MAX_WS_PER_USER = 8
_RENEW_S = 60
_SYNC_S = 4.0                    # the library copy of a linked document follows this long after its last stored change
_PASS_REQ = ("accept", "accept-language", "if-none-match", "if-modified-since", "content-type", "user-agent")
_PASS_RESP = ("content-type", "cache-control", "etag", "last-modified", "content-security-policy", "content-encoding",
              "content-length", "vary")


class OfficeService:
    def __init__(self, storage: Callable[[], OfficeStorage], app_port: int, port: int | None = None,
                 enabled: bool | None = None, library: OfficeLibrary | None = None):
        self.storage = storage            # looked up per request (tests swap the data folder)
        self.library = library
        self.on_open: Callable[[str, dict], dict] = lambda token, ev: ev    # set by the server: every opened card passes here
        self._sync: dict[tuple, asyncio.TimerHandle] = {}
        self._tasks: set[asyncio.Task] = set()
        self.enabled = os.environ.get("VV_OFFICE", "0") == "1" if enabled is None else enabled
        self.port = port or int(os.environ.get("VV_OFFICE_PORT", "9980"))
        self.tokens = TokenStore()
        self.wopi_base = f"http://127.0.0.1:{app_port}/wopi/files/"
        self._client: httpx.AsyncClient | None = None
        self._ws: dict[str, int] = {}
        # uploads seen per file: [explicit saves stored, failed uploads, was the last one stored]; for the card's "Saved"
        self._saves: dict[str, list] = {}

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(60, connect=3), follow_redirects=False, trust_env=False)
        return self._client

    async def editor_path(self) -> str | None:
        """/office/browser/<version>/cool.html from Collabora's discovery; None when it is not running."""
        try:
            r = await self.client.get(f"http://127.0.0.1:{self.port}/office/hosting/discovery", timeout=3)
            m = re.search(r"/office/browser/[0-9a-z]+/cool\.html", r.text) if r.status_code == 200 else None
            return m.group(0) if m else None
        except httpx.HTTPError:
            return None

    async def open_new(self, app: str, user: str, lang: str, origin: str) -> dict:
        """The chat event for a new blank document (its token goes to the browser only, never to a log)."""
        zh = lang == "zh"
        path = await self.editor_path() if self.enabled else None
        if path is None:
            return self._unavailable(app, zh)
        title = f"{TITLES[app][0 if zh else 1]} {time.strftime('%Y-%m-%d %H%M')}"
        f: OfficeFile = await asyncio.to_thread(self.storage().create, user, f"{title}.{EXT[app]}", blank(EXT[app]))
        return self._card(path, app, f, title, user, zh, origin, f"已打開 {NAMES[app]}。" if zh else f"Opening {NAMES[app]}.")

    async def open_doc(self, doc_id: str, user: str, lang: str, origin: str) -> dict:
        """The same event for a document of the library; DocError("not_found" | "bad_type")."""
        zh = lang == "zh"
        f = await asyncio.to_thread(self.library.open_copy, user, doc_id)
        doc = await asyncio.to_thread(self.library.docs().touch, user, doc_id)      # "print it" means this one now
        app, path = APPS[split_name(f.name)[1]], await self.editor_path() if self.enabled else None
        if path is None:
            return self._unavailable(app, zh)
        return self._card(path, app, f, doc.title, user, zh, origin,
                          f"用 {NAMES[app]} 打開『{doc.title}』。" if zh else f"Opening “{doc.title}” in {NAMES[app]}.")

    @staticmethod
    def _unavailable(app: str, zh: bool) -> dict:
        return {"type": "office", "app": app, "error": "unavailable",
                "say": "文書編輯器目前無法使用。" if zh else "The office editor isn't available right now."}

    def _card(self, path: str, app: str, f: OfficeFile, title: str, user: str, zh: bool, origin: str, say: str) -> dict:
        token, g = self.tokens.issue(user, f.id, origin)
        src = quote(self.wopi_base + f.id, safe="")
        return {"type": "office", "app": app, "title": title, "file_id": f.id,
                "action": f"{path}?WOPISrc={src}&lang={'zh-TW' if zh else 'en'}",
                # the real end of the token slides (TokenStore); the editor is told the hard end
                "access_token": token, "access_token_ttl": int(g.hard_end * 1000), "say": say}

    def _follow(self, user: str, file_id: str) -> None:
        """The library copy of a linked document follows every stored change, also an autosave or a closed browser tab."""
        if self.library is None:
            return
        loop, key = asyncio.get_running_loop(), (user, file_id)

        def start():
            self._sync.pop(key, None)
            t = loop.create_task(asyncio.to_thread(self.library.refresh, user, file_id))
            self._tasks.add(t)
            t.add_done_callback(self._tasks.discard)
        if old := self._sync.pop(key, None):
            old.cancel()
        self._sync[key] = loop.call_later(_SYNC_S, start)

    # ------------------------------------------------------------ routes
    def router(self, require_session, ws_user: Callable[[WebSocket], str | None],
               user_exists: Callable[[str], bool]) -> APIRouter:
        r = APIRouter()

        def grant(request: Request, file_id: str):
            if not self.enabled or not is_direct_loopback(request):
                raise HTTPException(404, "Not found.")
            g = self.tokens.check(request.query_params.get("access_token", ""), file_id)
            if g is None or not user_exists(g.user):
                raise HTTPException(401, "Invalid token.")
            return g

        def modified(f: OfficeFile) -> str:
            return datetime.fromtimestamp(f.mtime, timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")

        @r.get("/wopi/files/{file_id}")
        async def check_file_info(file_id: str, request: Request):
            g = grant(request, file_id)
            f = await asyncio.to_thread(self.storage().stat, g.user, file_id)
            if f is None:
                raise HTTPException(404, "Not found.")
            return {"BaseFileName": f.name, "Size": f.size, "OwnerId": g.user, "UserId": g.user,
                    "UserFriendlyName": g.user, "UserCanWrite": True, "UserCanNotWriteRelative": True,
                    "LastModifiedTime": modified(f), "PostMessageOrigin": g.origin,
                    # downloads are not proxied yet: hide what would not work
                    "HidePrintOption": True, "HideExportOption": True, "DisablePrint": True, "DisableExport": True}

        @r.get("/wopi/files/{file_id}/contents")
        async def get_file(file_id: str, request: Request):
            g = grant(request, file_id)
            try:
                data = await asyncio.to_thread(self.storage().read, g.user, file_id)
            except FileNotFoundError:
                raise HTTPException(404, "Not found.") from None
            return Response(data, media_type="application/octet-stream")

        @r.post("/wopi/files/{file_id}/contents")
        async def put_file(file_id: str, request: Request):
            count = self._saves.setdefault(file_id, [0, 0, True]) if FILE_ID_RE.match(file_id) and is_direct_loopback(request) \
                else [0, 0, True]
            try:
                out = await store(file_id, request)
            except BaseException:
                count[1] += 1
                count[2] = False
                raise
            count[2] = True
            if request.headers.get("x-cool-wopi-isautosave", "").lower() != "true":
                count[0] += 1
            return out

        @r.get("/api/office/saves/{file_id}")
        async def saves(file_id: str, request: Request):
            """The editor does not tell the page when an upload fails, so the card asks here before it says "Saved"."""
            user = require_session(request).user
            if not self.enabled or await asyncio.to_thread(self.storage().stat, user, file_id) is None:
                raise HTTPException(404, "Not found.")
            stored, failed, last_ok = self._saves.get(file_id, (0, 0, True))
            return {"stored": stored, "failed": failed, "last_ok": last_ok}

        def refused(e: DocError) -> JSONResponse:
            return JSONResponse({"error": REASONS.get(e.code, (0, e.message))[1], "code": e.code}, status_code=e.status)

        async def fields(request: Request) -> dict:
            try:
                b = await request.json()
            except ValueError:
                b = None
            if not self.enabled or self.library is None:
                raise HTTPException(404, "Not found.")
            if not isinstance(b, dict):
                raise HTTPException(400, "Bad request.")
            return b

        @r.post("/api/office/{file_id}/library")
        async def to_library(file_id: str, request: Request):
            """The stored file -> the user's documents library (the page has let the editor save before)."""
            user = require_session(request).user
            title = (await fields(request)).get("title")
            if title is not None and not isinstance(title, str):
                raise HTTPException(400, "Bad request.")
            lib, run = self.library, asyncio.to_thread
            try:
                if not (title or "").strip() and await run(lib.linked, user, file_id) is None:
                    return JSONResponse({"error": "Please give the document a name.", "code": "name_needed",
                                         "suggest": await run(lib.suggest, user, file_id),
                                         "blank": await run(lib.is_blank, user, file_id)}, status_code=409)
                return {"doc": (await run(lib.save, user, file_id, title)).to_dict()}
            except DocError as e:
                return refused(e)

        @r.post("/api/office/open")
        async def open_doc(request: Request):
            """A document of the library in an editor card."""
            s = require_session(request)
            b = await fields(request)
            try:
                return self.on_open(s.token, await self.open_doc(str(b.get("doc_id", "")), s.user, str(b.get("lang", "")),
                                                                 page_origin(request)))
            except DocError as e:
                return refused(e)

        async def store(file_id: str, request: Request):
            g = grant(request, file_id)
            data = await _body(request, MAX_FILE_BYTES)
            if not data:
                raise HTTPException(400, "Empty file.")
            try:
                f = await asyncio.to_thread(self.storage().write, g.user, file_id, data)
            except FileNotFoundError:
                raise HTTPException(404, "Not found.") from None
            except TooLarge:
                raise HTTPException(413, "Too large.") from None
            self._follow(g.user, file_id)
            return {"LastModifiedTime": modified(f)}

        @r.api_route("/office/browser/{rest:path}", methods=["GET", "POST"])
        async def editor_files(rest: str, request: Request):
            require_session(request)
            raw = request.scope.get("raw_path", b"").split(b"?")[0].decode("latin-1")
            if not self.enabled or not _BROWSER_PATH.match(raw):
                raise HTTPException(404, "Not found.")
            if request.method == "POST" and not raw.endswith("/cool.html"):
                raise HTTPException(405, "Not allowed.")
            body = await _body(request, _MAX_FORM) if request.method == "POST" else b""
            headers = {k: v for k in _PASS_REQ if (v := request.headers.get(k))}
            # no cookie is forwarded; accept-encoding must match the browser's because the bytes are passed as they are
            headers["accept-encoding"] = request.headers.get("accept-encoding", "identity")
            headers["host"] = _public_host(request)
            q = request.scope.get("query_string", b"").decode("latin-1")
            url = httpx.URL(f"http://127.0.0.1:{self.port}").copy_with(raw_path=(raw + (f"?{q}" if q else "")).encode())
            try:
                up = await self.client.send(self.client.build_request(request.method, url, headers=headers, content=body or None),
                                            stream=True)
            except httpx.HTTPError:
                return JSONResponse({"error": "The editor is not running."}, status_code=502)
            return StreamingResponse(up.aiter_raw(), status_code=up.status_code,
                                     headers={k: v for k in _PASS_RESP if (v := up.headers.get(k))},
                                     background=BackgroundTask(up.aclose))

        @r.websocket("/office/cool/{rest:path}")
        async def editor_ws(ws: WebSocket, rest: str):
            user = ws_user(ws)
            file_id = self.ws_file(ws)
            if (not self.enabled or user is None or file_id is None or self._ws.get(user, 0) >= _MAX_WS_PER_USER
                    or await asyncio.to_thread(self.storage().stat, user, file_id) is None):
                await ws.close(code=1008)
                return
            self._ws[user] = self._ws.get(user, 0) + 1
            try:
                await self._relay(ws, user, file_id)
            finally:
                self._ws[user] -= 1
                if not self._ws[user]:
                    del self._ws[user]

        return r

    def ws_file(self, ws: WebSocket) -> str | None:
        """File id of an editor socket, or None when it is not exactly one document of this app. Two address forms:
        /office/cool/ws?WOPISrc=<src>&access_token=... (CODE 26.04) and /office/cool/<src?access_token=...>/ws."""
        raw = ws.scope.get("raw_path", b"").split(b"?")[0].decode("latin-1")
        m = re.match(r"^/office/cool/(?:([^/]+)/)?ws$", raw)
        if not m:
            return None
        query = parse_qs(ws.scope.get("query_string", b"").decode("latin-1"), keep_blank_values=True)
        sources = ([unquote(m.group(1))] if m.group(1) else []) + [v for k, vs in query.items() if k.lower() == "wopisrc" for v in vs]
        ids = {m.group(1) if (m := re.match(re.escape(self.wopi_base) + r"([0-9a-f]{16})(?:\?|$)", s)) else None
               for s in sources}
        return ids.pop() if len(ids) == 1 else None      # several different sources: refused

    async def _relay(self, ws: WebSocket, user: str, file_id: str) -> None:
        raw = ws.scope["raw_path"].split(b"?")[0].decode("latin-1")
        q = ws.scope.get("query_string", b"").decode("latin-1")
        origin = ws.headers.get("origin", "")
        try:
            up = await websockets.connect(f"ws://127.0.0.1:{self.port}{raw}" + (f"?{q}" if q else ""), max_size=None,
                                          origin=origin or None, open_timeout=10, proxy=None, compression=None)
        except (OSError, websockets.WebSocketException, asyncio.TimeoutError) as e:
            log.warning("editor connection failed: %s", type(e).__name__)   # no URL: it holds the token
            await ws.close(code=1011)
            return
        await ws.accept()

        async def to_editor():
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    return
                data = msg.get("text") if msg.get("text") is not None else msg.get("bytes")
                if data is not None:
                    await up.send(data)

        async def to_browser():
            async for data in up:
                await (ws.send_text(data) if isinstance(data, str) else ws.send_bytes(data))

        async def keep_token():
            while True:
                self.tokens.renew(user, file_id)
                await asyncio.sleep(_RENEW_S)
                if ws_user_gone():
                    return

        def ws_user_gone() -> bool:
            return self._session_ok is not None and not self._session_ok(ws)

        tasks = [asyncio.create_task(c()) for c in (to_editor, to_browser, keep_token)]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await up.close()
            try:
                await ws.close()
            except (RuntimeError, WebSocketDisconnect):      # already closed by the browser
                pass

    _session_ok: Callable[[WebSocket], bool] | None = None   # set by the server: closes the editor after logout

    async def close(self) -> None:
        # Collabora stops first and stores the open documents: their library copies must not wait for the next start
        for key, timer in list(self._sync.items()):
            timer.cancel()
            await asyncio.to_thread(self.library.refresh, *key)
        self._sync.clear()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._client is not None:
            await self._client.aclose()
            self._client = None


def page_origin(request: Request) -> str:
    """The only origin the editor exchanges postMessages with."""
    return request.headers.get("origin") or str(request.base_url).rstrip("/")


def _public_host(request: Request) -> str:
    """Collabora builds its WebSocket address from Host. Behind a proxy the Origin (checked by the server's
    middleware on POST) is the address the browser really uses."""
    o = urlsplit(request.headers.get("origin", "")).netloc
    return o or request.headers.get("host", "localhost")


async def _body(request: Request, limit: int) -> bytes:
    out = bytearray()
    async for chunk in request.stream():
        out += chunk
        if len(out) > limit:
            raise HTTPException(413, "Too large.")
    return bytes(out)
