"""Kids mode endpoints (docs/KIDS_MODE.md). All need a login session; in Kids mode only GET /api/kids and leave answer.

    GET  /api/kids                         normal: {"active": null, "pin_set", "voice_available", "profiles", "avatars", "max_profiles"}
                                           Kids mode: {"active": {"id", "name", "avatar", "lang", "music", "save"}} and nothing else
    POST /api/kids/pin                     {"password", "pin"}                          set or change the parent PIN
    POST /api/kids/profiles                {"id"?, "name", "avatar", "lang", "music", "save"}   create, or change the given fields
    POST /api/kids/profiles/delete         {"id"}
    POST /api/kids/profiles/voice          multipart: id, clip1..clip3 (at most 10 s each, never stored)
    POST /api/kids/profiles/voice/delete   {"id"}
    POST /api/kids/enter                   {"profile"}    sets the device lock cookie; 409 without a PIN
    POST /api/kids/leave                   {"pin"} or {"password"}    403 wrong, 429 {"error", "retry_s"}

Errors are {"error": "<English. 中文>"}. Logs: operation names and counts only.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import math
import threading
from functools import lru_cache
from typing import Any, Callable

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, Response

from .. import auth
from ..account import BAD_REQUEST, _json_body
from .guard import active, refusal
from .store import AVATARS, MAX_PROFILES, KidsError, KidsStore, clean_pin, pin_problem

log = logging.getLogger("vision-voice.kids")

COOKIE = "__Host-vv_kids"
COOKIE_AGE_S = 365 * 24 * 3600
PUBLIC_FIELDS = ("id", "name", "avatar", "lang", "music", "save")
MAX_CLIPS = 3
MAX_CLIP_BYTES = 2 * 1024 * 1024
MAX_CLIP_S = 10.0
WRONG_PASSWORD = "The account password is wrong. 帳號密碼不對。"
VOICE_MAX_BYTES = MAX_CLIPS * MAX_CLIP_BYTES + 256 * 1024   # for vv/limits.py: the whole multipart body


class PinLimiter:
    """Wrong tries per user, whatever the session or device: 5 free ones, then a growing wait. The PIN and the account
    password are counted apart, so a child who plays with the PIN pad cannot keep a parent out who knows the password.
    A try is counted before it is checked: parallel requests do not get more tries. A right answer clears the count."""

    FREE = 5
    WAITS = {"pin": (30, 60, 120, 300), "password": (30, 60, 120, 300, 900)}   # seconds; the last one repeats
    FORGET_S = 24 * 3600

    def __init__(self):
        self._d: dict[tuple[str, str], tuple[int, float]] = {}   # (kind, user) -> (tries, time of the last one)
        self._lock = threading.Lock()

    def _wait(self, kind: str, n: int, last: float, t: float) -> int:
        if n < self.FREE:
            return 0
        waits = self.WAITS[kind]
        return max(0, math.ceil(waits[min(n - self.FREE, len(waits) - 1)] - (t - last)))

    def take(self, kind: str, user: str) -> int:
        """0 = go ahead (counted as a wrong try until clear()), else the seconds to wait."""
        t, key = auth.now(), (kind, user.lower())
        with self._lock:
            n, last = self._d.get(key, (0, t))
            if t - last > self.FORGET_S:
                n = 0
            wait = self._wait(kind, n, last, t)
            if wait == 0:
                self._d[key] = (n + 1, t)
            return wait

    def retry_s(self, kind: str, user: str) -> int:
        """Seconds until the next try (0 = now)."""
        t = auth.now()
        with self._lock:
            n, last = self._d.get((kind, user.lower()), (0, t))
        return self._wait(kind, n, last, t)

    def clear(self, kind: str, user: str) -> None:
        with self._lock:
            self._d.pop((kind, user.lower()), None)


def public(child: dict) -> dict:
    """The active child's own fields: for GET /api/kids and for data-child in index.html."""
    return {k: child[k] for k in PUBLIC_FIELDS}


def set_lock_cookie(resp: Response, token: str) -> None:
    resp.set_cookie(COOKIE, token, max_age=COOKIE_AGE_S, path="/", secure=True, httponly=True, samesite="strict")


def clear_lock_cookie(resp: Response) -> None:
    resp.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")


def _err(msg: str, status: int = 400, **extra: Any) -> JSONResponse:
    return JSONResponse({"error": msg, **extra}, status_code=status)


def _wait_text(kind: str, s: int) -> str:
    en, zh = (f"{s} seconds", f"{s} 秒") if s <= 60 else (f"{math.ceil(s / 60)} minutes", f"{math.ceil(s / 60)} 分鐘")
    if kind == "pin":
        return f"Too many wrong tries. Please wait {en}, or use your account password. 錯太多次了，請等 {zh}再試，或改用帳號密碼。"
    return f"Too many wrong tries. Please wait {en}. 錯太多次了，請等 {zh}再試。"


@lru_cache(maxsize=1)
def _default_voice():
    from ..config import CONFIG
    from .voiceprint import VoicePrints
    return VoicePrints(CONFIG.models_dir)


async def _call(fn: Callable | None, *args: Any) -> None:
    result = fn(*args) if fn is not None else None
    if inspect.isawaitable(result):
        await result


def make_kids_router(get_session: Callable[[Request], Any], store: KidsStore | Callable[[], KidsStore],
                     verify_password: Callable[[str, str], bool],
                     on_enter: Callable[[Any, str], Any] | None = None, on_leave: Callable[[Any], Any] | None = None,
                     limiter: PinLimiter | None = None, on_delete: Callable[[str, str], Any] | None = None,
                     voice: Callable[[], Any] = _default_voice) -> APIRouter:
    """The router itself sets session.kids; on_enter(session, pid) clears the conversation, on_leave(session) too.
    on_delete(user, pid) may remove the child's drawings. verify_password runs in a thread. limiter: never the
    login limiter (a PinLimiter by default). voice() -> VoicePrints."""
    router = APIRouter()
    lim = limiter or PinLimiter()

    def kids() -> KidsStore:
        return store if isinstance(store, KidsStore) else store()

    def voiceprints():
        """VoicePrints, or None when it is not installed."""
        try:
            vp = voice()
            return vp if vp is not None and vp.available else None
        except Exception:  # noqa: BLE001 - optional feature
            log.info("kids: voiceprint not available")
            return None

    def parent(request: Request):
        """(session, None) in normal mode, (None, refusal) in Kids mode; 401 without a session."""
        s = get_session(request)
        return (s, None) if getattr(s, "kids", None) is None else (None, refusal())

    async def checked(user: str, kind: str, check: Callable[[], bool], wrong: str) -> JSONResponse | None:
        """None when `check` (bcrypt, in a thread) is true. kind: "pin" | "password", each with its own count."""
        wait = lim.take(kind, user)
        if wait == 0:
            if await asyncio.to_thread(check):
                lim.clear("pin", user)
                if kind == "password":   # a PIN never clears the password's count: who only knows the PIN could guess on
                    lim.clear("password", user)
                return None
            log.info("kids: wrong %s", kind)
            wait = lim.retry_s(kind, user)
            if wait == 0:
                return _err(wrong, 403)
        log.info("kids: too many wrong tries (%s)", kind)
        return _err(_wait_text(kind, wait), 429, retry_s=wait)

    @router.get("/api/kids")
    async def kids_state(request: Request):
        s = get_session(request)
        child = active(s, kids())
        if child is not None:
            resp = JSONResponse({"active": public(child)})
            token = getattr(s, "kids_lock", None)
            if token and request.cookies.get(COOKIE) != token:   # the answer to enter got lost, or the cookie did
                set_lock_cookie(resp, token)
            return resp
        st = kids()
        return {"active": None, "pin_set": st.pin_set(s.user), "voice_available": voiceprints() is not None,
                "profiles": st.profiles(s.user), "avatars": list(AVATARS), "max_profiles": MAX_PROFILES}

    @router.post("/api/kids/pin")
    async def kids_pin(request: Request):
        s, no = parent(request)
        if no:
            return no
        body = await _json_body(request)
        password, pin = body.get("password"), body.get("pin")
        if not isinstance(password, str) or not isinstance(pin, str):
            return _err(BAD_REQUEST)
        if problem := pin_problem(clean_pin(pin)):
            return _err(problem)
        bad = await checked(s.user, "password", lambda: verify_password(s.user, password), WRONG_PASSWORD)
        if bad:
            return bad
        await asyncio.to_thread(kids().set_pin, s.user, pin)
        log.info("kids: pin set")
        return {"ok": True}

    @router.post("/api/kids/profiles")
    async def kids_profile(request: Request):
        s, no = parent(request)
        if no:
            return no
        body = await _json_body(request)
        if body.get("id") is not None and not isinstance(body["id"], str):
            return _err(BAD_REQUEST)
        try:
            p = await asyncio.to_thread(kids().save_profile, s.user, body)
        except KidsError as e:
            return _err(str(e), e.status)
        log.info("kids: profile %s", "changed" if body.get("id") else "created")
        return {"ok": True, "profile": p, "profiles": kids().profiles(s.user)}

    @router.post("/api/kids/profiles/delete")
    async def kids_profile_delete(request: Request):
        s, no = parent(request)
        if no:
            return no
        pid = (await _json_body(request)).get("id")
        if not isinstance(pid, str) or not await asyncio.to_thread(kids().delete_profile, s.user, pid):
            return _err("This profile no longer exists. 這個孩子的設定已經不存在。", 404)
        await _call(on_delete, s.user, pid)
        log.info("kids: profile deleted")
        return {"ok": True, "profiles": kids().profiles(s.user)}

    @router.post("/api/kids/profiles/voice")
    async def kids_voice(request: Request, id: str = Form(""), clip1: UploadFile | None = File(None),
                         clip2: UploadFile | None = File(None), clip3: UploadFile | None = File(None)):
        s, no = parent(request)
        if no:
            return no
        vp = voiceprints()
        if vp is None:
            return _err("Voice recognition is not installed on this server. 這台伺服器沒有安裝聲音辨識。", 503)
        if kids().profile(s.user, id) is None:
            return _err("This profile no longer exists. 這個孩子的設定已經不存在。", 404)
        clips = []
        for f in (clip1, clip2, clip3):
            data = await f.read(MAX_CLIP_BYTES + 1) if f is not None else b""
            if len(data) > MAX_CLIP_BYTES:
                return _err("The recording is too large. 錄音檔太大。", 413)
            if data:
                clips.append(data)
        if not clips:
            return _err("Please record the voice first. 請先錄下聲音。")
        try:
            vector = await asyncio.to_thread(_enroll, vp, clips)
        except KidsError as e:
            return _err(str(e), e.status)
        except ValueError as e:   # voiceprint.EnrollError: a bilingual message
            return _err(str(e), 503 if getattr(e, "code", "") == "unavailable" else 400)
        try:
            await asyncio.to_thread(kids().set_voice, s.user, id, vector)
        except KidsError as e:   # deleted meanwhile
            return _err(str(e), e.status)
        log.info("kids: voiceprint stored (clips=%d)", len(clips))
        return {"ok": True, "profiles": kids().profiles(s.user)}

    @router.post("/api/kids/profiles/voice/delete")
    async def kids_voice_delete(request: Request):
        s, no = parent(request)
        if no:
            return no
        pid = (await _json_body(request)).get("id")
        if not isinstance(pid, str):
            return _err(BAD_REQUEST)
        await asyncio.to_thread(kids().delete_voice, s.user, pid)
        log.info("kids: voiceprint deleted")
        return {"ok": True, "profiles": kids().profiles(s.user)}

    @router.post("/api/kids/enter")
    async def kids_enter(request: Request):
        s = get_session(request)
        pid = (await _json_body(request)).get("profile")
        child, st = active(s, kids()), kids()
        if child is not None:   # already on: never a way to another child's permissions
            return {"ok": True, "active": public(child)} if pid == child["id"] else refusal()
        child = st.profile(s.user, pid) if isinstance(pid, str) else None
        if child is None:
            return _err("Please choose a child first. 請先選一個孩子。", 404)
        if not st.pin_set(s.user):
            return _err("Please set a parent PIN first; it is needed to leave Kids mode. 請先設定家長密碼，離開兒童模式時需要它。",
                        409, pin_set=False)
        await asyncio.to_thread(st.unlock_device, s.user, request.cookies.get(COOKIE))   # an old lock of this device
        token = s.kids_lock = await asyncio.to_thread(st.lock_device, s.user, pid)
        s.kids = pid
        await _call(on_enter, s, pid)
        log.info("kids: enter")
        resp = JSONResponse({"ok": True, "active": public(child)})
        set_lock_cookie(resp, token)
        return resp

    @router.post("/api/kids/leave")
    async def kids_leave(request: Request):
        s = get_session(request)
        if getattr(s, "kids", None) is not None:
            body = await _json_body(request)
            pin, password = body.get("pin"), body.get("password")
            if isinstance(password, str):
                bad = await checked(s.user, "password", lambda: verify_password(s.user, password), WRONG_PASSWORD)
            elif isinstance(pin, str):
                bad = await checked(s.user, "pin", lambda: kids().check_pin(s.user, pin), "Wrong PIN. 家長密碼不對。")
            else:
                return _err(BAD_REQUEST)
            if bad:
                return bad
        for token in {request.cookies.get(COOKIE), getattr(s, "kids_lock", None)}:
            await asyncio.to_thread(kids().unlock_device, s.user, token)
        s.kids = s.kids_lock = None
        await _call(on_leave, s)
        log.info("kids: leave")
        resp = JSONResponse({"ok": True})
        clear_lock_cookie(resp)
        return resp

    return router


def _enroll(vp, clips: list[bytes]):
    """Decoded in memory with the decoder of /api/turn; the audio is dropped when this returns."""
    from ..asr import SpeechRecognizer
    pcms = []
    for data in clips:
        try:
            pcm = SpeechRecognizer.decode(data)
        except Exception:  # noqa: BLE001
            raise KidsError("Could not read the recording. 無法讀取錄音。") from None
        if len(pcm) > 16000 * (MAX_CLIP_S + 0.5):   # recorders stop a moment late
            raise KidsError("Each recording can be at most 10 seconds long. 每段錄音最長 10 秒。")
        pcms.append(pcm)
    vector = vp.enroll(pcms)
    if vector is None:
        raise KidsError("The voice was not clear enough. Please record it again. 聲音不夠清楚，請再錄一次。")
    return vector
