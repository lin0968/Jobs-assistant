"""Account endpoints for the settings panel (v4): display name, password change, feedback/problem reports.

    GET  /api/me              -> {"user", "display_name"}
    POST /api/me/profile      {"display_name"}            -> {"ok": true, "display_name"}
    POST /api/me/password     {"old", "new", "new2"}      -> {"ok": true}
    POST /api/report          {"kind", "text", "turns"?, "page_lang"?} -> {"ok": true, "id"}

All endpoints need a login session (401). POSTs are already Origin-checked by the server middleware.
Errors are {"error": "<English. 中文>"} with 400/401/403/413/429.

Files (all 0600, written atomically under an exclusive fcntl.flock):
- <data_dir>/profiles.json    {"version": 1, "users": {"alice": {"display_name": "Alice"}}}
- <data_dir>/reports/<UTC yyyymmdd-HHMMSS>-<user>-<6 hex>.json  (read with scripts/list_reports.py)
- the users file (password change; same rules, lock and backup as scripts/users_cli.py)
data_dir = $VV_DATA_DIR, else the users file's directory. Nothing is sent anywhere.
Logs contain user names, ids and sizes only: never display names, report text, passwords or hashes.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import threading
import unicodedata
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request

from . import auth
from .userfile import (MAX_PASSWORD_BYTES, MIN_PASSWORD, atomic_write_json, hash_password, load_users, locked,
                       password_problem, save_users)

log = logging.getLogger("vision-voice.account")

MAX_BODY_BYTES = 64 * 1024
MAX_DISPLAY_NAME = 40
MAX_REPORT_TEXT = 4000
MAX_TURNS = 5
MAX_TURN_TEXT = 2000
MAX_USER_AGENT = 200
REPORTS_PER_HOUR = 20
REPORT_KINDS = ("feedback", "problem")
_LANG_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})?$")
# Bidirectional-text controls (spoofing) are refused along with control characters.
_BIDI = set("‪‫‬‭‮⁦⁧⁨⁩‎‏")


# ---------------------------------------------------------------- paths and profiles

def data_dir_for(users_file: Path | str) -> Path:
    env = os.environ.get("VV_DATA_DIR", "").strip()
    return Path(env) if env else Path(users_file).resolve().parent


def _profiles_path(data_dir: Path) -> Path:
    return Path(data_dir) / "profiles.json"


def _load_profiles(data_dir: Path) -> dict:
    p = _profiles_path(data_dir)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("users"), dict):
            return data
        log.error("profiles file %s has an unexpected shape; starting empty", p)
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        log.error("profiles file %s could not be read; starting empty", p)
    return {"version": 1, "users": {}}


def get_display_name(user: str, data_dir: Path) -> str:
    rec = _load_profiles(data_dir)["users"].get(user)
    name = rec.get("display_name", "") if isinstance(rec, dict) else ""
    return name if isinstance(name, str) else ""


def set_display_name(user: str, name: str, data_dir: Path) -> None:
    p = _profiles_path(data_dir)
    with locked(p):
        data = _load_profiles(data_dir)
        rec = data["users"].get(user)
        rec = dict(rec) if isinstance(rec, dict) else {}
        if name:
            rec["display_name"] = name
        else:
            rec.pop("display_name", None)
        if rec:
            data["users"][user] = rec
        else:
            data["users"].pop(user, None)
        data["version"] = 1
        atomic_write_json(p, data, prefix=".profiles.")


def display_name_problem(name: str) -> str | None:
    if len(name) > MAX_DISPLAY_NAME:
        return f"The display name can have at most {MAX_DISPLAY_NAME} characters. 顯示名稱最多 {MAX_DISPLAY_NAME} 個字。"
    for ch in name:
        if unicodedata.category(ch) in ("Cc", "Cs", "Zl", "Zp") or ch in _BIDI:
            return "The display name contains characters that are not allowed. 顯示名稱含有不允許的字元。"
    return None


# ---------------------------------------------------------------- helpers

def _err(msg: str, status: int = 400) -> HTTPException:
    return HTTPException(status_code=status, detail=msg)


BAD_REQUEST = "Bad request. 請求格式錯誤。"


async def _json_body(request: Request) -> dict:
    try:
        declared = int(request.headers.get("content-length") or 0)
    except ValueError:
        declared = 0
    if declared > MAX_BODY_BYTES:
        raise _err("Request too large. 內容太大。", 413)
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_BODY_BYTES:
            raise _err("Request too large. 內容太大。", 413)
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise _err(BAD_REQUEST) from None
    if not isinstance(body, dict):
        raise _err(BAD_REQUEST)
    return body


def _resolve(x: Any) -> Any:
    """Stores may be given directly or as zero-argument getters (so tests can swap them at run time)."""
    return x() if callable(x) and not isinstance(x, (auth.UserStore, auth.SessionStore, auth.RateLimiter)) else x


class _ReportLimiter:
    """At most `limit` stored reports per key within `window_s` (memory only)."""

    def __init__(self, limit: int, window_s: int = 3600):
        self.limit, self.window_s = limit, window_s
        self._q: dict[tuple, deque] = {}
        self._lock = threading.Lock()

    def take(self, key: tuple) -> bool:
        t = auth.now()
        with self._lock:
            q = self._q.setdefault(key, deque())
            while q and t - q[0] > self.window_s:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(t)
            if len(self._q) > 10000:  # bound memory
                for k in list(self._q)[:5000]:
                    del self._q[k]
            return True


def _change_password(users_file: Path, user: str, new: str) -> bool:
    """Rewrite the user's hash under the users-file lock. False if the user no longer exists."""
    h = hash_password(new.encode("utf-8"))
    with locked(users_file):
        data = load_users(users_file)
        if user not in data["users"]:
            return False
        rec = data["users"][user]
        rec = dict(rec) if isinstance(rec, dict) else {}
        rec["hash"] = h
        data["users"][user] = rec
        save_users(users_file, data)
    return True


def _store_report(data_dir: Path, rec: dict) -> Path:
    d = Path(data_dir) / "reports"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    p = d / f"{rec['id']}.json"
    atomic_write_json(p, rec, prefix=".report.")
    return p


# ---------------------------------------------------------------- router

def make_router(get_session: Callable[[Request], auth.Session], users, sessions, limiter, users_file) -> APIRouter:
    """get_session(request) returns the session or raises HTTPException(401). users/sessions/limiter/users_file
    may be objects or zero-argument getters (resolved on every request)."""
    router = APIRouter()
    reports = _ReportLimiter(REPORTS_PER_HOUR)

    def ufile() -> Path:
        return Path(_resolve(users_file))

    @router.get("/api/me")
    async def me(request: Request):
        s = get_session(request)
        return {"user": s.user, "display_name": get_display_name(s.user, data_dir_for(ufile()))}

    @router.post("/api/me/profile")
    async def profile(request: Request):
        s = get_session(request)
        body = await _json_body(request)
        raw = body.get("display_name", "")
        if not isinstance(raw, str):
            raise _err(BAD_REQUEST)
        name = unicodedata.normalize("NFC", raw).strip()
        problem = display_name_problem(name)
        if problem:
            raise _err(problem)
        await asyncio.to_thread(set_display_name, s.user, name, data_dir_for(ufile()))
        log.info("display name %s user=%s (chars=%d)", "set" if name else "cleared", s.user, len(name))
        return {"ok": True, "display_name": name}

    @router.post("/api/me/password")
    async def password(request: Request):
        s = get_session(request)
        body = await _json_body(request)
        old, new, new2 = body.get("old"), body.get("new"), body.get("new2")
        if not all(isinstance(v, str) for v in (old, new, new2)):
            raise _err(BAD_REQUEST)
        lim, store = _resolve(limiter), _resolve(users)
        key = f"user:{s.user.lower()}"  # same key as the login rate limit
        wait = lim.blocked(key)
        if wait > 0:
            mins = max(1, round(wait / 60))
            raise _err(f"Too many attempts; try again in {mins} min. 嘗試次數過多，請 {mins} 分鐘後再試。", 429)
        if new != new2:
            raise _err("The new passwords do not match. 兩次輸入的新密碼不一致。")
        if password_problem(new.encode("utf-8")):  # the scripts/add_web_user.sh rules
            if len(new) < MIN_PASSWORD:
                raise _err(f"The new password must have at least {MIN_PASSWORD} characters. "
                           f"新密碼至少需要 {MIN_PASSWORD} 個字元。")
            raise _err(f"The new password is too long (at most {MAX_PASSWORD_BYTES} bytes). "
                       f"新密碼太長（最多 {MAX_PASSWORD_BYTES} 位元組）。")
        if new == old:
            raise _err("The new password must be different from the current one. 新密碼不能與目前的密碼相同。")
        ok = await asyncio.to_thread(store.verify, s.user, old)  # same code path as the login
        if not ok:
            lim.fail(key)
            log.info("password change refused: wrong current password user=%s", s.user)
            raise _err("The current password is wrong. 目前的密碼錯誤。", 403)
        if not await asyncio.to_thread(_change_password, ufile(), s.user, new):
            raise _err("Please log in. 請登入。", 401)
        lim.clear(key)
        ended = _resolve(sessions).delete_user(s.user, keep=s.token)
        log.info("password changed user=%s (other sessions ended: %d)", s.user, ended)
        return {"ok": True}

    @router.post("/api/report")
    async def report(request: Request):
        s = get_session(request)
        body = await _json_body(request)
        kind, text, turns = body.get("kind"), body.get("text"), body.get("turns", [])
        if kind not in REPORT_KINDS:
            raise _err("Unknown report type. 未知的回報類型。")
        if not isinstance(text, str) or not text.strip():
            raise _err("Please write a message. 請輸入內容。")
        text = text.strip()
        if len(text) > MAX_REPORT_TEXT:
            raise _err(f"The message can have at most {MAX_REPORT_TEXT} characters. 內容最多 {MAX_REPORT_TEXT} 個字。")
        if turns is None:
            turns = []
        if not isinstance(turns, list):
            raise _err(BAD_REQUEST)
        if len(turns) > MAX_TURNS:
            raise _err(f"At most {MAX_TURNS} conversation turns can be attached. 最多附上 {MAX_TURNS} 則對話。")
        clean_turns = []
        for t in turns:
            if not (isinstance(t, dict) and t.get("role") in ("user", "assistant") and isinstance(t.get("text"), str)):
                raise _err(BAD_REQUEST)
            if len(t["text"]) > MAX_TURN_TEXT:
                raise _err(f"An attached turn can have at most {MAX_TURN_TEXT} characters. "
                           f"附上的每則對話最多 {MAX_TURN_TEXT} 個字。")
            clean_turns.append({"role": t["role"], "text": t["text"]})
        lang = body.get("page_lang", body.get("lang", ""))
        lang = lang if isinstance(lang, str) and _LANG_RE.match(lang) else ""
        data_dir = data_dir_for(ufile())
        if not reports.take((str(data_dir), s.user)):
            raise _err("Too many reports; please try again later. 回報次數過多，請稍後再試。", 429)
        t = datetime.now(timezone.utc)
        rid = f"{t:%Y%m%d-%H%M%S}-{s.user}-{secrets.token_hex(3)}"
        rec = {"id": rid, "user": s.user, "kind": kind, "text": text, "turns": clean_turns,
               "created_utc": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
               "user_agent": request.headers.get("user-agent", "")[:MAX_USER_AGENT], "page_lang": lang}
        await asyncio.to_thread(_store_report, data_dir, rec)
        log.info("report stored id=%s kind=%s chars=%d turns=%d", rid, kind, len(text), len(clean_turns))
        return {"ok": True, "id": rid}

    return router
