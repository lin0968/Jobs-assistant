"""One-time signed print links (contract C1).

make_job(store, user, doc_id, opts) validates the options and returns a job dict whose url
"/api/docs/print/<token>" serves the document's PDF exactly once within JOB_TTL seconds, without a cookie.
token = base64url(json payload) + "." + base64url(HMAC-SHA256(secret, payload)); the secret is VV_DOCS_SECRET
or a random per-process value (links then die with a restart, which is fine for 5-minute links). Pending jobs are
also kept in memory, so a token works once even if it was signed correctly.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time

from .errors import DocError

JOB_TTL = 300
MAX_COPIES = 20
DUPLEX = ("simplex", "long", "short")
_PAGES_RE = re.compile(r"^\d+(-\d+)?(,\d+(-\d+)?)*$")

_SECRET = (os.environ.get("VV_DOCS_SECRET") or "").encode() or secrets.token_bytes(32)
_LOCK = threading.Lock()
_PENDING: dict[str, float] = {}       # job id -> expiry


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def normalize_pages(pages: str, total: int = 0) -> str:
    """"1-3, 5" -> "1-3,5"; "" -> "" (all pages). ValueError when malformed or outside 1..total."""
    p = (pages or "").replace(" ", "").replace("，", ",").replace("–", "-")
    if not p:
        return ""
    if len(p) > 100 or not _PAGES_RE.match(p):
        raise ValueError("pages must look like 1-3,5")
    for part in p.split(","):
        a, _, b = part.partition("-")
        lo, hi = int(a), int(b or a)
        if lo < 1 or hi < lo or (total and hi > total):
            raise ValueError("page range outside the document")
    return p


def validate_opts(opts: dict | None, total: int = 0) -> dict:
    o = opts or {}
    copies = o.get("copies", 1)
    if isinstance(copies, bool) or not isinstance(copies, int) or not 1 <= copies <= MAX_COPIES:
        raise ValueError(f"copies must be 1-{MAX_COPIES}")
    duplex = o.get("duplex") or ""   # "" = the printer's default (desktop settings)
    if duplex and duplex not in DUPLEX:
        raise ValueError("duplex must be simplex, long or short")
    color = o.get("color")           # None = the printer's default (desktop settings)
    if color is not None and not isinstance(color, bool):
        raise ValueError("color must be true or false")
    pages = o.get("pages") or ""
    if not isinstance(pages, str):
        raise ValueError("pages must be a string")
    return {"copies": copies, "pages": normalize_pages(pages, total), "duplex": duplex, "color": color}


def _prune(now: float) -> None:
    for k in [k for k, exp in _PENDING.items() if exp < now]:
        del _PENDING[k]


def make_job(store, user: str, doc_id: str, opts: dict | None = None) -> dict:
    """A print job for the user's document. DocError("not_found") / ValueError (bad options)."""
    m = store.get(user, doc_id)
    if m is None or store.pdf_path(user, doc_id) is None:
        raise DocError("not_found", "Document not found.")
    o = validate_opts(opts, m.pages)
    now = time.time()
    jid = secrets.token_hex(8)
    exp = int(now + JOB_TTL)
    payload = json.dumps({"j": jid, "u": user, "d": doc_id, "e": exp}, separators=(",", ":")).encode()
    token = _b64(payload) + "." + _b64(hmac.new(_SECRET, payload, hashlib.sha256).digest())
    with _LOCK:
        _prune(now)
        _PENDING[jid] = exp
    store.touch(user, doc_id)
    return {"id": jid, "doc_id": doc_id, "title": m.title, "pages_total": m.pages,
            "url": f"/api/docs/print/{token}", "expires": exp, **o}


def redeem(token: str) -> tuple[str, str] | None:
    """(user, doc_id) for a valid, unused, unexpired token (marks it used), else None."""
    try:
        p64, s64 = (token or "").split(".", 1)
        payload = _unb64(p64)
        if not hmac.compare_digest(_unb64(s64), hmac.new(_SECRET, payload, hashlib.sha256).digest()):
            return None
        d = json.loads(payload)
        jid, user, doc_id, exp = d["j"], d["u"], d["d"], float(d["e"])
    except (ValueError, KeyError, TypeError):
        return None
    now = time.time()
    with _LOCK:
        if exp < now or _PENDING.pop(jid, None) is None:
            _prune(now)
            return None
    return user, doc_id
