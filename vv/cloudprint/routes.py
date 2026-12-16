"""HTTP API of the 7-ELEVEN printing helper (contract C1): /api/cloudprint/*, the logged-in user only.

Mounted from vv/server.py: app.include_router(make_cloudprint_router(require_session, lambda: S.cloudprint))
Errors are {"error", "code"}. The size gate for the QR picture is in vv/limits.py.
"""
from __future__ import annotations

import json
from typing import Callable

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.routing import APIRoute

from ..docs.routes import _disposition
from .errors import CloudPrintError
from .service import MAX_QR_BYTES, CloudPrint

MAX_JSON = 8 * 1024


class _Route(APIRoute):
    """CloudPrintError -> {"error", "code"} for every route."""

    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()

        async def wrapped(request: Request):
            try:
                return await handler(request)
            except CloudPrintError as e:
                return JSONResponse({"error": e.message, "code": e.code}, status_code=e.status)
        return wrapped


async def _body(request: Request) -> dict:
    raw = b""
    async for chunk in request.stream():        # bounded here too: the size gate looks at POST only
        raw += chunk
        if len(raw) > MAX_JSON:
            raise CloudPrintError("too_large", "The request is too large.")
    try:
        b = json.loads(raw)
    except ValueError:
        b = None
    if not isinstance(b, dict):
        raise CloudPrintError("bad_request", "Bad request.")
    return b


def _found(x):
    if x is None or x is False:
        raise CloudPrintError("not_found", "Not found.")
    return x


def make_cloudprint_router(get_session: Callable, get_cloudprint: Callable[[], CloudPrint]) -> APIRouter:
    r = APIRouter(prefix="/api/cloudprint", route_class=_Route)

    @r.get("/info")
    async def info(request: Request):
        user, cp = get_session(request).user, get_cloudprint()
        return {"facts": cp.facts(), "consent": await run_in_threadpool(cp.has_consent, user)}

    @r.post("/consent")
    async def consent(request: Request):
        user, b = get_session(request).user, await _body(request)
        if b.get("agree") is not True:
            raise CloudPrintError("bad_request", "Consent needs agree: true.")
        await run_in_threadpool(get_cloudprint().give_consent, user)
        return {"consent": True}

    @r.post("/jobs")
    async def prepare(request: Request):
        user, cp, b = get_session(request).user, get_cloudprint(), await _body(request)
        if not await run_in_threadpool(cp.has_consent, user):
            raise CloudPrintError("consent_needed", "Please agree first that the file goes to 7-ELEVEN.")
        job = await run_in_threadpool(cp.prepare, user, str(b.get("doc_id") or ""), color=b.get("color"),
                                      copies=b.get("copies", 1), pages=b.get("pages") or "")
        return {"job": job}

    @r.get("/jobs/{job_id}/files/{n}")
    async def job_file(job_id: str, n: int, request: Request):
        path, name = _found(await run_in_threadpool(get_cloudprint().file, get_session(request).user, job_id, n))
        return FileResponse(path, media_type="application/pdf",
                            headers={"Content-Disposition": _disposition("attachment", name)})

    @r.post("/jobs/{job_id}/opened")
    async def opened(job_id: str, request: Request):
        _found(await run_in_threadpool(get_cloudprint().opened, get_session(request).user, job_id))
        return {"ok": True}

    @r.get("/codes")
    async def codes(request: Request):
        return {"codes": await run_in_threadpool(get_cloudprint().codes, get_session(request).user)}

    @r.post("/codes")
    async def add_code(request: Request):
        user, b = get_session(request).user, await _body(request)
        job_id = b.get("job_id")
        return {"code": await run_in_threadpool(get_cloudprint().add_code, user, str(b.get("code") or ""),
                                                str(job_id) if job_id else None, part=b.get("part"))}

    @r.patch("/codes/{code_id}")
    async def change_code(code_id: str, request: Request):
        user, b = get_session(request).user, await _body(request)
        return {"code": await run_in_threadpool(get_cloudprint().change_code, user, code_id, str(b.get("code") or ""))}

    @r.delete("/codes/{code_id}")
    async def delete_code(code_id: str, request: Request):
        _found(await run_in_threadpool(get_cloudprint().delete_code, get_session(request).user, code_id))
        return {"ok": True}

    @r.post("/codes/{code_id}/qr")
    async def set_qr(code_id: str, request: Request):
        user = get_session(request).user
        f = (await request.form()).get("file")
        if not hasattr(f, "read"):
            raise CloudPrintError("bad_request", "No file.")
        data = await f.read(MAX_QR_BYTES + 1)
        return {"code": await run_in_threadpool(get_cloudprint().set_qr, user, code_id, data)}

    @r.get("/codes/{code_id}/qr")
    async def get_qr(code_id: str, request: Request):
        path = _found(await run_in_threadpool(get_cloudprint().qr_path, get_session(request).user, code_id))
        return FileResponse(path, media_type="image/png", headers={"Content-Disposition": "inline"})

    @r.post("/codes/{code_id}/reminded")
    async def reminded(code_id: str, request: Request):
        user, b = get_session(request).user, await _body(request)
        return {"first": await run_in_threadpool(get_cloudprint().mark_reminded, user, code_id, b.get("mark"))}

    return r
