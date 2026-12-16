"""Input bounds checked BEFORE a request body is read (security review M2/M3).

body_gate(request, has_session) runs in the HTTP middleware for every request:
- POST /api/* without a valid session (except /api/login) is refused with 401 before any body (multipart audio,
  images, JSON) is parsed: an anonymous client cannot make the server buffer or decode megabytes.
- POST /api/* must declare Content-Length (411 otherwise) within a per-path limit (413 above it). The HTTP
  server (h11) never delivers more bytes than the declared length, so the declared value bounds the body.
"""
from __future__ import annotations

import re
from typing import Callable

from fastapi import Request
from fastapi.responses import JSONResponse

from .images import MAX_IMAGE_BYTES

KB = 1024
MULTIPART_SLACK = 256 * KB          # form fields, part headers, boundaries
LOGIN_MAX_BYTES = 8 * KB            # {"username", "password"}: bcrypt uses at most 72 bytes anyway
DEFAULT_MAX_BYTES = 256 * KB        # JSON endpoints (account, report, music search, reset, logout)
# /api/turn: one recording (server.MAX_AUDIO_BYTES, 10 MiB) + one image + form fields
TURN_MAX_BYTES = 10 * 1024 * KB + MAX_IMAGE_BYTES + MULTIPART_SLACK

PUBLIC_POSTS = {"/api/login"}
CLOUDPRINT_QR_PATH = re.compile(r"^/api/cloudprint/codes/[^/]+/qr$")


def docs_max_body_bytes() -> int:
    """POST /api/docs (docs-library): one upload of VV_DOCS_MAX_MB (default 25) + multipart overhead."""
    from .docs.store import max_bytes
    return max_bytes() + MULTIPART_SLACK


def cloudprint_qr_max_body_bytes() -> int:
    """POST /api/cloudprint/codes/{id}/qr (cloudprint): one picture of the QR code + multipart overhead."""
    from .cloudprint.service import MAX_QR_BYTES
    return MAX_QR_BYTES + MULTIPART_SLACK


def max_body_bytes(path: str) -> int:
    if path == "/api/login":
        return LOGIN_MAX_BYTES
    if path == "/api/turn":
        return TURN_MAX_BYTES
    if path == "/api/docs":                     # docs-library upload
        return docs_max_body_bytes()
    if CLOUDPRINT_QR_PATH.match(path):          # cloudprint: QR picture
        return cloudprint_qr_max_body_bytes()
    return DEFAULT_MAX_BYTES


def body_gate(request: Request, has_session: Callable[[Request], bool]) -> JSONResponse | None:
    """A refusal response, or None to let the request through."""
    path = request.url.path
    if request.method != "POST" or not path.startswith("/api/"):
        return None
    if path not in PUBLIC_POSTS and not has_session(request):
        return JSONResponse({"error": "Please log in."}, status_code=401)
    raw = request.headers.get("content-length")
    if raw is None:
        if request.headers.get("transfer-encoding"):
            return JSONResponse({"error": "A Content-Length is required."}, status_code=411)
        return None                   # no body at all (e.g. POST /api/logout with nothing)
    try:
        n = int(raw)
    except ValueError:
        return JSONResponse({"error": "Bad Content-Length."}, status_code=400)
    if n < 0:
        return JSONResponse({"error": "Bad Content-Length."}, status_code=400)
    if n > max_body_bytes(path):
        return JSONResponse({"error": "The request is too large."}, status_code=413)
    return None
