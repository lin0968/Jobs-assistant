"""Health and smoke endpoints for supervisors and the deploy script (no session needed).

- GET /healthz: 200 {"ok": true} when the models are loaded, else 503 {"ok": false}. No other details.
- GET /internal/smoke: loopback only and never through a proxy. Runs a tiny LLM generation (max 4 tokens) and a
  one-word TTS with the loaded models; 200 {"ok": true, "llm_ms": <int>, "tts_ms": <int>} or
  503 {"ok": false, "error": "<exception class name>"}.
"""
from __future__ import annotations

import logging
import time
from typing import Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

log = logging.getLogger("vision-voice.health")

LOOPBACK = {"127.0.0.1", "::1"}
# Any of these means the request came through a reverse proxy (Caddy, RunPod), even if the socket is loopback.
PROXY_HEADERS = ("x-forwarded-for", "forwarded", "x-real-ip")


def is_direct_loopback(request: Request) -> bool:
    host = request.client.host if request.client else ""
    return host in LOOPBACK and not any(h in request.headers for h in PROXY_HEADERS)


def make_health_router(get_state: Callable[[], object]) -> APIRouter:
    """get_state() returns the server state (attributes: ready, assistant); looked up per request."""
    router = APIRouter()

    @router.get("/healthz")
    async def healthz():
        st = get_state()
        ok = bool(st.ready and st.assistant is not None)
        return JSONResponse({"ok": ok}, status_code=200 if ok else 503)

    @router.get("/internal/smoke")
    async def smoke(request: Request):
        if not is_direct_loopback(request):
            return JSONResponse({"ok": False, "error": "Forbidden"}, status_code=403)
        st = get_state()
        a = st.assistant
        if not st.ready or a is None:
            return JSONResponse({"ok": False, "error": "NotReady"}, status_code=503)
        try:
            t0 = time.perf_counter()
            await a.complete("Reply with one word.", "Say OK.", max_tokens=4)
            t1 = time.perf_counter()
            audio = 0
            async for ev in a.say("OK.", "en", speak=True):  # same TTS path (worker thread) as the turns
                if ev.kind == "audio" and ev.audio is not None:
                    audio += len(ev.audio)
            t2 = time.perf_counter()
            if not audio:
                raise RuntimeError("no audio")
        except Exception as e:  # noqa: BLE001
            log.warning("smoke test failed: %s", type(e).__name__)
            return JSONResponse({"ok": False, "error": type(e).__name__}, status_code=503)
        return {"ok": True, "llm_ms": round((t1 - t0) * 1000), "tts_ms": round((t2 - t1) * 1000)}

    return router
