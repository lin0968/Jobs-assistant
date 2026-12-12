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
from .metrics import WAKE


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

    # ------------------------------------------------------------ content-free wake metrics from the page
    @r.post("/api/metrics/wake")
    async def wake_metric(request: Request):
        """{"event": "stop"} when the user stops/cancels right after a wake detection (counted as a quick stop if
        within 2 s), {"event": "detection"} for detections made in the browser (server-side ones are counted in
        /api/wake). Only counts and times are kept, in memory, keyed by the session (never logged)."""
        s = get_session(request)
        b = await body(request)
        ev = b.get("event")
        if ev == "detection":
            WAKE.detection(id(s))
            return {"ok": True}
        if ev == "stop":
            return {"ok": True, "quick": WAKE.stop(id(s))}
        raise HTTPException(400, "Unknown event.")

    return r


# ---------------------------------------------------------------- turn-path hooks (called from vv/server.py)
# Small wrappers so the server patch stays a few lines. They never log text; a storage error only logs its type.
import logging  # noqa: E402

from .history import reset_conv, session_conv_id  # noqa: E402,F401  (reset_conv: re-exported for /api/reset)
from .memory import parse_command, run_command  # noqa: E402

log = logging.getLogger("vv.history")


def memory_command_reply(data_dir, user: str, text: str) -> tuple[str, str] | None:
    """(spoken reply, "zh"|"en") when `text` is an explicit memory command, else None."""
    cmd = parse_command(text)
    if cmd is None:
        return None
    try:
        return run_command(MemoryStore(data_dir), user, cmd), cmd.lang
    except Exception as e:  # noqa: BLE001
        log.warning("memory command failed (%s)", type(e).__name__)
        return ("記憶功能暫時無法使用。" if cmd.lang == "zh" else "Memory is not available right now."), cmd.lang


def memory_prompt(data_dir, user: str) -> str:
    """The capped "Things the user asked you to remember" block, or "" (memory off, empty or unreadable)."""
    try:
        return MemoryStore(data_dir).prompt_block(user)
    except Exception as e:  # noqa: BLE001
        log.warning("memory prompt failed (%s)", type(e).__name__)
        return ""


def record_turn(data_dir, sess, user_text: str, reply: str, lang: str, image: bool) -> bool:
    """Store a finished turn in the user's history when they opted in (music turns and errors are not passed)."""
    try:
        return HistoryStore(data_dir).append_turn(sess.user, session_conv_id(sess), user_text, reply, lang, image)
    except Exception as e:  # noqa: BLE001
        log.warning("history write failed (%s)", type(e).__name__)
        return False
