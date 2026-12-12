"""API routes for the Conversations (history) and Memory tabs. Every route acts on the logged-in user only;
there is no route that takes a user name (no admin or cross-user access).

Mounted from vv/server.py (docs/handoff/data-history.md):
    app.include_router(make_history_router(require_session, lambda: data_dir_for(S.users.path)))
"""
from __future__ import annotations

from typing import Callable

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from .history import CONTINUE_TURNS, HistoryStore, valid_conv_id
from .memory import MAX_CHARS, MAX_ITEMS, MemoryStore


def make_history_router(get_session: Callable, get_data_dir: Callable) -> APIRouter:
    r = APIRouter()

    def hs() -> HistoryStore:
        return HistoryStore(get_data_dir())

    def ms() -> MemoryStore:
        return MemoryStore(get_data_dir())

    async def body(request: Request) -> dict:
        try:
            b = await request.json()
        except ValueError:
            raise HTTPException(400, "Bad request.")
        if not isinstance(b, dict):
            raise HTTPException(400, "Bad request.")
        return b

    # ------------------------------------------------------------ history
    @r.get("/api/history")
    async def history_list(request: Request, limit: int = 50, before: str = "", q: str = ""):
        s = get_session(request)
        st = hs()
        return {"settings": st.get_settings(s.user),
                "conversations": st.list_conversations(s.user, limit, before or None, q[:100] or None)}

    @r.get("/api/history/export")
    async def history_export(request: Request):
        s = get_session(request)
        return JSONResponse({"version": 1, "messages": hs().export(s.user)},
                            headers={"Content-Disposition": 'attachment; filename="history.json"'})

    @r.post("/api/history/settings")
    async def history_settings(request: Request):
        s = get_session(request)
        b = await body(request)
        en, days = b.get("enabled"), b.get("retention_days")
        if en is not None and not isinstance(en, bool):
            raise HTTPException(400, "enabled must be true or false.")
        try:
            return hs().set_settings(s.user, en, days)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @r.post("/api/history/{conv_id}/continue")
    async def history_continue(request: Request, conv_id: str):
        """Load the last turns of a stored conversation into this login session's in-memory history."""
        s = get_session(request)
        if not valid_conv_id(conv_id):
            raise HTTPException(404, "Not found.")
        turns = hs().last_turns(s.user, conv_id, CONTINUE_TURNS)
        if not turns:
            raise HTTPException(404, "Not found.")
        from .llm import Turn  # local import keeps this module light for tests
        s.history[:] = [Turn(role, text) for role, text in turns]
        s.conv_id = conv_id
        return {"ok": True, "turns": len(turns)}

    @r.get("/api/history/{conv_id}")
    async def history_get(request: Request, conv_id: str):
        s = get_session(request)
        rows = hs().get_conversation(s.user, conv_id)
        if not rows:
            raise HTTPException(404, "Not found.")
        return {"id": conv_id, "messages": rows}

    @r.delete("/api/history/{conv_id}")
    async def history_delete(request: Request, conv_id: str):
        s = get_session(request)
        return {"ok": True, "deleted": hs().delete_conversation(s.user, conv_id)}

    @r.delete("/api/history")
    async def history_delete_all(request: Request):
        s = get_session(request)
        return {"ok": True, "deleted_files": hs().delete_all(s.user)}

    # ------------------------------------------------------------ memory
    @r.get("/api/memory")
    async def memory_get(request: Request):
        s = get_session(request)
        return {**ms().get(s.user), "max_items": MAX_ITEMS, "max_chars": MAX_CHARS}

    @r.post("/api/memory/settings")
    async def memory_settings(request: Request):
        s = get_session(request)
        b = await body(request)
        if not isinstance(b.get("enabled"), bool):
            raise HTTPException(400, "enabled must be true or false.")
        return ms().set_enabled(s.user, b["enabled"])

    @r.post("/api/memory")
    async def memory_add(request: Request):
        s = get_session(request)
        b = await body(request)
        text = b.get("text")
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(400, "Enter something to remember.")
        if len(text.strip()) > MAX_CHARS:
            raise HTTPException(400, f"At most {MAX_CHARS} characters.")
        try:
            return ms().add(s.user, text, source="manual")
        except OverflowError:
            raise HTTPException(409, f"Memory is full ({MAX_ITEMS} items).")

    @r.patch("/api/memory/{item_id}")
    async def memory_edit(request: Request, item_id: str):
        s = get_session(request)
        b = await body(request)
        text = b.get("text")
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > MAX_CHARS:
            raise HTTPException(400, f"Enter 1 to {MAX_CHARS} characters.")
        it = ms().edit(s.user, item_id, text)
        if it is None:
            raise HTTPException(404, "Not found.")
        return it

    @r.delete("/api/memory/{item_id}")
    async def memory_delete(request: Request, item_id: str):
        s = get_session(request)
        if not ms().delete(s.user, item_id):
            raise HTTPException(404, "Not found.")
        return {"ok": True}

    @r.delete("/api/memory")
    async def memory_delete_all(request: Request):
        s = get_session(request)
        return {"ok": True, "deleted": ms().delete_all(s.user)}

    return r
