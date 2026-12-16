"""HTTP API of the drawing pad (contract C4), mounted from vv/server.py:

    app.include_router(make_draw_router(require_session, DRAW, can_save=…, child_of=…))

can_save(session) -> bool; child_of(session) -> the active child's id, or None outside Kids mode. In Kids mode only that
child's drawings are visible and nothing can be deleted; otherwise ?child=<id> shows a child's drawings to the parent.
POST /api/draw/saved needs a larger body limit in vv/limits.py: vv.draw.saved.MAX_POST.
"""
from __future__ import annotations

import json
from typing import Callable

from fastapi import APIRouter, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from .saved import MAX_POST, SaveError, valid_child, valid_id

NOT_FOUND = "Drawing not found. 找不到這張圖。"
BAD = "Bad request. 請求格式錯誤。"
KIDS_OFF = "This is off in Kids mode. 兒童模式中無法使用。"
SAVE_OFF = "Saving is off. Ask your mum or dad. 現在不能存喔，請爸爸媽媽幫忙。"
TOO_LARGE = "This drawing is too large to save. 這張圖太大，無法儲存。"


def _err(msg: str, status: int, **extra) -> JSONResponse:
    return JSONResponse({"error": msg, **extra}, status_code=status)


def _no_constant(_):
    raise ValueError("NaN or Infinity")


async def _body(request: Request) -> dict:
    """The JSON object of the request; SaveError when it is too large (checked before parsing) or no object."""
    try:
        declared = int(request.headers.get("content-length") or 0)
    except ValueError:
        raise SaveError(BAD) from None
    raw = bytearray()
    if declared <= MAX_POST:
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_POST:
                break
    if declared > MAX_POST or len(raw) > MAX_POST:
        raise SaveError(TOO_LARGE, 413)
    try:
        b = await run_in_threadpool(json.loads, bytes(raw), parse_constant=_no_constant)
    except (ValueError, RecursionError):
        raise SaveError(BAD) from None
    if not isinstance(b, dict):
        raise SaveError(BAD)
    return b


def make_draw_router(get_session: Callable, svc, can_save: Callable = lambda s: True,
                     child_of: Callable = lambda s: None) -> APIRouter:
    r = APIRouter()

    def whose(request: Request, s) -> str | None:
        """The folder to show: the active child's, else the one in ?child= (parents), else the account's own."""
        active, asked = child_of(s), request.query_params.get("child")
        if asked is None or asked == active:
            return active
        if active is not None:
            raise SaveError(KIDS_OFF, 403)
        if not valid_child(asked):
            raise SaveError(NOT_FOUND, 404)
        return asked

    @r.get("/api/draw/words")
    async def words(request: Request):
        get_session(request)
        return await run_in_threadpool(svc.words)

    @r.get("/api/draw/doodle")
    async def doodle(request: Request, word: str = ""):
        s = get_session(request)
        avoid = request.query_params.get("not") or ""
        item = await run_in_threadpool(svc.item, word[:60], key=s.token, avoid=avoid[:40])
        return item if item is not None else _err(NOT_FOUND, 404)

    @r.get("/api/draw/saved")
    async def saved(request: Request):
        s = get_session(request)
        try:
            items = await run_in_threadpool(svc.saved.list, s.user, whose(request, s))
        except SaveError as e:
            return _err(e.message, e.status)
        return {"can_save": bool(can_save(s)), "items": items}

    @r.post("/api/draw/saved")
    async def save(request: Request):
        s = get_session(request)
        if not can_save(s):
            return _err(SAVE_OFF, 403)
        try:
            b = await _body(request)
            i = await run_in_threadpool(lambda: svc.saved.add(s.user, child_of(s), title=b.get("title"), word=b.get("word"),
                                                              doc=b.get("doc"), png=b.get("png")))
        except SaveError as e:
            return _err(e.message, e.status)
        return {"ok": True, "id": i}

    @r.get("/api/draw/saved/{drawing_id}")
    async def one(drawing_id: str, request: Request):
        s = get_session(request)
        try:
            d = await run_in_threadpool(svc.saved.get, s.user, whose(request, s), drawing_id)
        except SaveError as e:
            return _err(e.message, e.status)
        return d if d is not None else _err(NOT_FOUND, 404)

    @r.get("/api/draw/saved/{drawing_id}/png")
    async def png(drawing_id: str, request: Request):
        s = get_session(request)
        try:
            data = await run_in_threadpool(svc.saved.png, s.user, whose(request, s), drawing_id)
        except SaveError as e:
            return _err(e.message, e.status)
        return Response(data, media_type="image/png") if data is not None else _err(NOT_FOUND, 404)

    @r.delete("/api/draw/saved/{drawing_id}")
    async def delete(drawing_id: str, request: Request):
        s = get_session(request)
        if child_of(s) is not None:
            return _err(KIDS_OFF, 403)
        try:
            ok = valid_id(drawing_id) and await run_in_threadpool(svc.saved.delete, s.user, whose(request, s), drawing_id)
        except SaveError as e:
            return _err(e.message, e.status)
        return {"ok": True} if ok else _err(NOT_FOUND, 404)

    return r
