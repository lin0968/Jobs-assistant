"""HTTP API of the document library (contract C1). Every route acts on the logged-in user only, except
GET /api/docs/print/{token}, which serves one PDF once for a valid signed token (no cookie: the desktop app's
main process downloads it).

Mounted from vv/server.py:
    app.include_router(make_docs_router(require_session, lambda: data_dir_for(S.users.path)))
The request-size gate (vv/limits.py) allows VV_DOCS_MAX_MB + multipart overhead for POST /api/docs and refuses
anonymous POSTs before the body is read.
"""
from __future__ import annotations

import logging
from typing import Callable
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse

from . import printjobs
from .errors import DocError
from .store import DocStore, max_bytes

log = logging.getLogger("vv.docs")

_MEDIA = {"pdf": "application/pdf", "txt": "text/plain; charset=utf-8", "png": "image/png", "jpg": "image/jpeg",
          "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
          "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}


def _err(e: DocError) -> JSONResponse:
    return JSONResponse({"error": e.message, "code": e.code}, status_code=e.status)


def _disposition(kind: str, name: str) -> str:
    ascii_name = "".join(c if 32 <= ord(c) < 127 and c not in '"\\;' else "_" for c in name) or "document"
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name, safe='')}"


def make_docs_router(get_session: Callable, get_data_dir: Callable,
                     on_job: Callable | None = None) -> APIRouter:
    """on_job(user): called after a print job is issued from the page (clears a pending voice confirmation)."""
    r = APIRouter()

    def st() -> DocStore:
        return DocStore(get_data_dir())

    async def body(request: Request) -> dict:
        try:
            b = await request.json()
        except ValueError:
            raise HTTPException(400, "Bad request.")
        if not isinstance(b, dict):
            raise HTTPException(400, "Bad request.")
        return b

    def meta_or_404(store: DocStore, user: str, doc_id: str):
        m = store.get(user, doc_id)
        if m is None:
            raise HTTPException(404, "Document not found.")
        return m

    @r.post("/api/docs")
    async def upload(request: Request):
        s = get_session(request)
        form = await request.form()
        f = form.get("file")
        if not isinstance(f, UploadFile) and not hasattr(f, "read"):
            raise HTTPException(400, "No file.")
        limit = max_bytes()
        data = await f.read(limit + 1)
        if len(data) > limit:
            return _err(DocError("too_large", f"The file is larger than {limit // (1024 * 1024)} MB."))
        try:
            m = await run_in_threadpool(st().add, s.user, f.filename or "document", data)
        except DocError as e:
            log.info("docs: upload refused code=%s size=%d", e.code, len(data))
            return _err(e)
        return {"doc": m.to_dict()}

    @r.get("/api/docs")
    async def list_docs(request: Request, q: str = "", sort: str = "recent"):
        s = get_session(request)
        store = st()
        docs = store.list(s.user)
        q = q.strip().casefold()[:100]
        if q:
            docs = [m for m in docs if q in m.title.casefold() or q in m.name.casefold()]
        if sort == "name":
            docs.sort(key=lambda m: m.title.casefold())
        else:
            docs.sort(key=lambda m: (m.last_used, m.uploaded), reverse=True)
        used, limit = store.usage(s.user)
        return {"docs": [m.to_dict() for m in docs], "used": used, "limit": limit}

    @r.delete("/api/docs")
    async def delete_all(request: Request):
        s = get_session(request)
        b = await body(request)
        if b.get("confirm") is not True:
            raise HTTPException(400, "Confirmation required.")
        return {"deleted": st().delete_all(s.user)}

    @r.get("/api/docs/print/{token}")
    async def print_download(token: str):
        got = printjobs.redeem(token)
        if got is None:
            raise HTTPException(410, "This print link has expired or was already used.")
        user, doc_id = got
        p = st().pdf_path(user, doc_id)
        if p is None:
            raise HTTPException(410, "This print link has expired or was already used.")
        log.info("docs: print download id=%s", doc_id)
        return FileResponse(p, media_type="application/pdf", headers={"Content-Disposition": "inline"})

    @r.get("/api/docs/{doc_id}")
    async def get_doc(doc_id: str, request: Request):
        s = get_session(request)
        return meta_or_404(st(), s.user, doc_id).to_dict()

    @r.patch("/api/docs/{doc_id}")
    async def rename(doc_id: str, request: Request):
        s = get_session(request)
        b = await body(request)
        t = b.get("title")
        if not isinstance(t, str) or not t.strip():
            raise HTTPException(400, "title must be a non-empty string.")
        try:
            return st().rename(s.user, doc_id, t).to_dict()
        except DocError:
            raise HTTPException(404, "Document not found.")
        except ValueError:
            raise HTTPException(400, "title must be a non-empty string.")

    @r.delete("/api/docs/{doc_id}")
    async def delete(doc_id: str, request: Request):
        s = get_session(request)
        if not st().delete(s.user, doc_id):
            raise HTTPException(404, "Document not found.")
        return {"ok": True}

    @r.get("/api/docs/{doc_id}/pdf")
    async def pdf(doc_id: str, request: Request):
        s = get_session(request)
        store = st()
        meta_or_404(store, s.user, doc_id)
        p = store.pdf_path(s.user, doc_id)
        if p is None:
            raise HTTPException(404, "Document not found.")
        store.touch(s.user, doc_id)
        return FileResponse(p, media_type="application/pdf", headers={"Content-Disposition": "inline"})

    @r.get("/api/docs/{doc_id}/original")
    async def original(doc_id: str, request: Request):
        s = get_session(request)
        store = st()
        m = meta_or_404(store, s.user, doc_id)
        p = store.original_path(s.user, doc_id)
        if p is None:
            raise HTTPException(404, "Document not found.")
        return FileResponse(p, media_type=_MEDIA.get(m.type, "application/octet-stream"),
                            headers={"Content-Disposition": _disposition("attachment", m.name)})

    @r.post("/api/docs/{doc_id}/print-job")
    async def print_job(doc_id: str, request: Request):
        s = get_session(request)
        b = await body(request)
        try:
            job = printjobs.make_job(st(), s.user, doc_id, b)
        except DocError:
            raise HTTPException(404, "Document not found.")
        except ValueError as e:
            raise HTTPException(400, str(e))
        log.info("docs: print job id=%s copies=%d", doc_id, job["copies"])
        if on_job is not None:
            on_job(s.user)
        return {"job": job}

    return r
