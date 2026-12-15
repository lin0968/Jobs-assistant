"""HTTP routes for document summaries and questions (contract C5). Every route acts on the logged-in user's own
documents only; another user's document id is a 404 like a missing one.

    POST /api/docs/{id}/summary  {"lang"?}               -> {"summary": str}
    POST /api/docs/{id}/ask      {"question": str, "lang"?} -> {"answer": str}

lang: "zh" | "en" (others are passed to the reply-language hint). When it is missing: zh when the question has
Chinese characters, en when it has only Latin text, else zh (the default user language).
Mounted from vv/server.py (docs/handoff/docs-qa.md).
"""
from __future__ import annotations

import re
from typing import Callable

from fastapi import APIRouter, HTTPException, Request

from .qa import MAX_QUESTION_CHARS, DocQA, DocQAError

_ID = re.compile(r"^[0-9a-f]{16}$")
_HAN = re.compile(r"[一-鿿]")
_LATIN = re.compile(r"[A-Za-z]")
_LANGS = {"zh", "en", "nan", "es", "hi"}
_STATUS = {"not_found": 404, "timeout": 504, "failed": 502}


class _LazyStore:
    """Resolves the store per call (server tests swap the users file / data dir)."""

    def __init__(self, getter: Callable):
        self._g = getter

    def __getattr__(self, name):
        return getattr(self._g(), name)


def _llm_complete(getter: Callable):
    """getter() returns the LLM complete coroutine function, or an object with .complete (Assistant / LLM),
    or None while the models are loading."""
    async def complete(system: str, user: str, max_tokens: int) -> str:
        llm = getter()
        if llm is None:
            raise RuntimeError("LLM not ready")
        fn = getattr(llm, "complete", llm)
        return await fn(system, user, max_tokens)
    return complete


def make_docqa(store_getter: Callable, llm_getter: Callable) -> DocQA:
    """One DocQA (one summary cache, per-user locks) shared by the HTTP routes and the voice commands."""
    return DocQA(_LazyStore(store_getter), _llm_complete(llm_getter))


def _pick_lang(body: dict, question: str = "") -> str:
    lang = body.get("lang")
    if isinstance(lang, str) and lang in _LANGS:
        return lang
    if _HAN.search(question):
        return "zh"
    if _LATIN.search(question):
        return "en"
    return "zh"


def make_docqa_router(require_session: Callable, store_getter: Callable, llm_getter: Callable,
                      qa: DocQA | None = None) -> APIRouter:
    r = APIRouter()
    r.docqa = qa = qa or make_docqa(store_getter, llm_getter)  # type: ignore[attr-defined]

    async def body(request: Request) -> dict:
        raw = await request.body()
        if not raw.strip():
            return {}
        try:
            b = await request.json()
        except ValueError:
            raise HTTPException(400, "Bad request.")
        if not isinstance(b, dict):
            raise HTTPException(400, "Bad request.")
        return b

    def check_id(doc_id: str) -> None:
        if not _ID.match(doc_id):
            raise HTTPException(404, "Not found.")

    def ready() -> None:
        if llm_getter() is None:
            raise HTTPException(503, "The assistant is still starting.")

    @r.post("/api/docs/{doc_id}/summary")
    async def doc_summary(doc_id: str, request: Request):
        s = require_session(request)
        check_id(doc_id)
        b = await body(request)
        ready()
        try:
            return {"summary": await qa.summarize(s.user, doc_id, _pick_lang(b))}
        except DocQAError as e:
            raise HTTPException(_STATUS.get(e.code, 500), e.message)

    @r.post("/api/docs/{doc_id}/ask")
    async def doc_ask(doc_id: str, request: Request):
        s = require_session(request)
        check_id(doc_id)
        b = await body(request)
        q = b.get("question")
        if not isinstance(q, str) or not q.strip():
            raise HTTPException(400, "question is required.")
        if len(q) > MAX_QUESTION_CHARS:
            raise HTTPException(400, f"question is too long (max {MAX_QUESTION_CHARS} characters).")
        ready()
        try:
            return {"answer": await qa.ask(s.user, doc_id, q, _pick_lang(b, q))}
        except DocQAError as e:
            raise HTTPException(_STATUS.get(e.code, 500), e.message)

    return r
