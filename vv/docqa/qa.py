"""Summaries and questions about a user's document, under the 8k context of Qwen3.5-2B.

- summarize: one LLM call when the text fits the input budget; otherwise map-reduce: the chunks are merged into
  at most MAX_SECTIONS sections (each within the budget; a very long document keeps evenly spaced chunks of each
  section), one short summary per section, then one combining call. Results are cached per (user, doc, text
  hash, language) in a small LRU.
- ask: BM25 picks the chunks (the whole text when it fits), and the prompt allows answers ONLY from those
  excerpts, with page numbers when known; otherwise a fixed "the document doesn't say" line.
- Output is short, plain, speakable text in the user's language (zh = Traditional Chinese, Taiwan usage).
- One LLM call at a time per user (asyncio lock) and an overall timeout per request.
- Logs: document ids, call counts and timings only, never content.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
import time
from collections import OrderedDict
from typing import Awaitable, Callable

from .chunk import Chunk, chunk_text
from .retrieve import retrieve

log = logging.getLogger("vv.docqa")

LLMComplete = Callable[[str, str, int], Awaitable[str]]

CONTEXT_TOKENS = 8192          # Qwen3.5-2B max_model_len (VV_LLM_MAX_LEN)
INPUT_BUDGET = 5000            # estimated tokens of document text per call
MAX_SECTIONS = 8               # map calls at most (plus one reduce call)
TOP_K = 4
SUMMARY_TOKENS = 260
SECTION_TOKENS = 180
ANSWER_TOKENS = 200
CACHE_SIZE = 32
TIMEOUT_S = 180.0
MAX_QUESTION_CHARS = 500

_CJK = re.compile(r"[　-〿㐀-䶿一-鿿豈-﫿＀-￯]")


def estimate_tokens(text: str) -> int:
    """Rough token count: each CJK character ~1 token, other text ~3.5 characters per token (a bit above the
    usual 4 for English, to stay on the safe side with numbers and punctuation)."""
    cjk = len(_CJK.findall(text))
    return cjk + math.ceil((len(text) - cjk) / 3.5)


def _is_zh(lang: str | None) -> bool:
    return (lang or "").lower().startswith(("zh", "nan", "taigi", "cmn"))


LINES = {
    "no_text": {
        "zh": "這份文件沒有文字層（可能是掃描檔或圖片），目前還不能辨識文字，所以沒辦法摘要或回答問題。",
        "en": "This document has no text layer (it may be a scan or an image), and text recognition isn't "
              "available yet, so I can't summarize it or answer questions about it.",
    },
    "not_found": {"zh": "文件裡沒有提到。", "en": "The document doesn't say."},
    "missing": {"zh": "找不到這份文件。", "en": "I can't find that document."},
    "timeout": {"zh": "文件處理太久了，請稍後再試。", "en": "Working on the document took too long. Please try again later."},
    "failed": {"zh": "文件處理失敗，請稍後再試。", "en": "Something went wrong with the document. Please try again later."},
}


def line(key: str, lang: str | None) -> str:
    return LINES[key]["zh" if _is_zh(lang) else "en"]


class DocQAError(Exception):
    """code: not_found (no such document for this user) | timeout | failed. message: speakable, in the user's language."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _lang_rule(lang: str | None) -> str:
    if _is_zh(lang):
        return ("Write in Traditional Chinese with Taiwan usage (繁體中文、台灣用語), even when the document is in "
                "another language.")
    try:
        from ..llm import reply_language_instruction
        hint = reply_language_instruction(lang).strip()
    except Exception:
        hint = ""
    if (lang or "en") == "en" or not hint:
        return "Write in English, even when the document is in another language."
    return hint


def _length_rule(lang: str | None) -> str:
    return ("At most 200 Chinese characters." if _is_zh(lang) else "At most 120 words.")


_SPEAK = ("Plain spoken text for reading aloud: no markdown, no lists, no headings, no emojis, no tables.")


def _excerpts(chunks: list[Chunk]) -> str:
    parts = []
    for c in chunks:
        label = f"[Page {c.page}]" if c.page else f"[Excerpt {c.index + 1}]"
        parts.append(f"{label}\n{c.text}")
    return "\n\n".join(parts)


_MD = re.compile(r"(\*\*|__|`|^#{1,6}\s*|^\s*[-*•]\s+|^\s*\d+[.)]\s+)", re.MULTILINE)


def _speakable(text: str, lang: str | None, limit_zh: int = 220, limit_words: int = 140) -> str:
    """Remove markdown and thinking tags, join lines, convert to Taiwan Traditional for zh, and cut overly long
    output at a sentence end."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL)
    text = _MD.sub("", text)
    text = re.sub(r"\s*\n+\s*", " ", text).strip()
    if _is_zh(lang):
        try:
            from ..textnorm import to_taiwan
            text = to_taiwan(text)
        except Exception:
            pass
        text = re.sub(r"(?<=[一-鿿，。！？；：、]) (?=[一-鿿])", "", text)
        if len(text) > limit_zh:
            cut = text[:limit_zh]
            end = max(cut.rfind(p) for p in "。！？")
            text = cut[:end + 1] if end > limit_zh // 2 else cut.rstrip("，、；：") + "…"
    else:
        words = text.split()
        if len(words) > limit_words:
            cut = " ".join(words[:limit_words])
            end = max(cut.rfind(p) for p in ".!?")
            text = cut[:end + 1] if end > len(cut) // 2 else cut + "…"
    return text


def _sections(chunks: list[Chunk], budget: int, max_sections: int) -> list[list[Chunk]]:
    """Group consecutive chunks into at most max_sections sections of roughly equal size, each within budget.
    When a section is over budget (very long document) evenly spaced chunks of it are kept."""
    sizes = [estimate_tokens(c.text) for c in chunks]
    total = sum(sizes)
    n = min(max_sections, max(1, math.ceil(total / budget)), len(chunks))
    target = total / n
    groups: list[list[int]] = [[]]
    acc = 0.0
    for i, s in enumerate(sizes):
        left_chunks = len(chunks) - i
        left_groups = n - len(groups)
        if groups[-1] and left_groups > 0 and (acc + s > target * len(groups) or left_chunks <= left_groups):
            groups.append([])
        groups[-1].append(i)
        acc += s
    out: list[list[Chunk]] = []
    for g in groups:
        if sum(sizes[i] for i in g) > budget:
            avg = sum(sizes[i] for i in g) / len(g)
            want = max(1, int(budget // avg))
            spaced = sorted({g[(j * len(g)) // want] for j in range(want)})
            keep: list[int] = []
            used = 0
            for i in spaced:
                if used + sizes[i] <= budget:
                    keep.append(i)
                    used += sizes[i]
            g = keep or [g[0]]
        out.append([chunks[i] for i in g])
    return out


class DocQA:
    """store: vv.docs.DocStore-like (get, text, touch). llm_complete: async (system, user, max_tokens) -> str."""

    def __init__(self, store, llm_complete: LLMComplete, *, input_budget: int = INPUT_BUDGET,
                 max_sections: int = MAX_SECTIONS, timeout_s: float = TIMEOUT_S, cache_size: int = CACHE_SIZE):
        self.store = store
        self.llm_complete = llm_complete
        self.input_budget = input_budget
        self.max_sections = max_sections
        self.timeout_s = timeout_s
        self.cache_size = cache_size
        self._cache: OrderedDict[tuple, str] = OrderedDict()
        self._locks: dict[str, asyncio.Lock] = {}

    # ------------------------------------------------------------ helpers
    def _lock(self, user: str) -> asyncio.Lock:
        lk = self._locks.get(user)
        if lk is None:
            lk = self._locks[user] = asyncio.Lock()
        return lk

    def _load(self, user: str, doc_id: str, lang: str | None) -> str:
        if self.store.get(user, doc_id) is None:
            raise DocQAError("not_found", line("missing", lang))
        text = self.store.text(user, doc_id) or ""
        try:
            self.store.touch(user, doc_id)
        except Exception:  # touching is best effort
            log.warning("docqa touch failed doc=%s", doc_id)
        return text

    async def _call(self, system: str, user_msg: str, max_tokens: int) -> str:
        return await self.llm_complete(system, user_msg, max_tokens)

    async def _guarded(self, user: str, doc_id: str, op: str, lang: str | None, coro_fn):
        t0 = time.perf_counter()
        try:
            async with self._lock(user):
                return await asyncio.wait_for(coro_fn(), self.timeout_s)
        except asyncio.TimeoutError:
            log.warning("docqa %s timeout doc=%s after %.1fs", op, doc_id, time.perf_counter() - t0)
            raise DocQAError("timeout", line("timeout", lang))
        except DocQAError:
            raise
        except Exception as e:
            log.warning("docqa %s failed doc=%s (%s)", op, doc_id, type(e).__name__)
            raise DocQAError("failed", line("failed", lang))

    # ------------------------------------------------------------ summary
    def _summary_system(self, lang: str | None) -> str:
        return ("You summarize documents for a voice assistant. Summarize ONLY what the document text says; do not "
                "add facts. Give the main point first, then the most important details (dates, amounts, names, "
                f"obligations). {_length_rule(lang)} {_SPEAK} {_lang_rule(lang)}")

    def _section_system(self, lang: str | None) -> str:
        return ("You write notes on one section of a longer document. List the key facts of this section only "
                "(topics, dates, amounts, names, decisions) in a few short sentences. Use only the given text. "
                f"At most 80 words. {_lang_rule(lang)}")

    def _reduce_system(self, lang: str | None) -> str:
        return ("You combine notes on the sections of one document into one short summary of the whole document for "
                "a voice assistant. Use only the notes. Main point first, then the most important details. "
                f"{_length_rule(lang)} {_SPEAK} {_lang_rule(lang)}")

    async def summarize(self, user: str, doc_id: str, lang: str | None) -> str:
        text = self._load(user, doc_id, lang)
        if not text.strip():
            return line("no_text", lang)
        key = (user, doc_id, hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:16],
               "zh" if _is_zh(lang) else (lang or "en"))
        if key in self._cache:
            self._cache.move_to_end(key)
            log.info("docqa summary doc=%s cached", doc_id)
            return self._cache[key]
        t0 = time.perf_counter()
        calls = [0]

        async def run() -> str:
            if estimate_tokens(text) <= self.input_budget:
                calls[0] += 1
                return await self._call(self._summary_system(lang), f"Document:\n{text.strip()}\n\nSummary:",
                                        SUMMARY_TOKENS)
            sections = _sections(chunk_text(text), self.input_budget, self.max_sections)
            notes: list[str] = []
            for i, sec in enumerate(sections, start=1):
                calls[0] += 1
                note = await self._call(self._section_system(lang),
                                        f"Section {i} of {len(sections)}:\n{_excerpts(sec)}\n\nNotes:",
                                        SECTION_TOKENS)
                notes.append(f"Section {i}: {_speakable(note, lang, 400, 120)}")
            calls[0] += 1
            return await self._call(self._reduce_system(lang), "Section notes:\n" + "\n".join(notes) + "\n\nSummary:",
                                    SUMMARY_TOKENS)

        raw = await self._guarded(user, doc_id, "summary", lang, run)
        out = _speakable(raw, lang) or line("failed", lang)
        self._cache[key] = out
        while len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)
        log.info("docqa summary doc=%s calls=%d %.2fs", doc_id, calls[0], time.perf_counter() - t0)
        return out

    # ------------------------------------------------------------ questions
    def _ask_system(self, lang: str | None) -> str:
        nf = line("not_found", lang)
        return ("You answer questions about a document for a voice assistant. Answer ONLY from the excerpts given; "
                "never use outside knowledge and never guess. When the excerpts carry page labels like [Page 3], "
                "mention the page in your answer (e.g. \"page 3\" / 「第3頁」). If the excerpts do not contain the "
                f"answer, reply exactly: {nf} Keep the answer to one to three short sentences. {_SPEAK} "
                f"{_lang_rule(lang)}")

    def _pick(self, text: str, question: str) -> list[Chunk]:
        chunks = chunk_text(text)
        if estimate_tokens(text) <= self.input_budget:
            return chunks
        picked: list[Chunk] = []
        used = 0
        for c in retrieve(chunks, question, k=TOP_K):
            n = estimate_tokens(c.text) + 10
            if used + n > self.input_budget:
                break
            picked.append(c)
            used += n
        return sorted(picked, key=lambda c: c.index)

    async def ask(self, user: str, doc_id: str, question: str, lang: str | None) -> str:
        question = (question or "").strip()[:MAX_QUESTION_CHARS]
        text = self._load(user, doc_id, lang)
        if not text.strip():
            return line("no_text", lang)
        t0 = time.perf_counter()
        picked = self._pick(text, question)
        if not picked:
            log.info("docqa ask doc=%s no matching chunks", doc_id)
            return line("not_found", lang)

        async def run() -> str:
            return await self._call(self._ask_system(lang),
                                    f"Excerpts:\n{_excerpts(picked)}\n\nQuestion: {question}\nAnswer:",
                                    ANSWER_TOKENS)

        raw = await self._guarded(user, doc_id, "ask", lang, run)
        out = _speakable(raw, lang, 200, 90) or line("not_found", lang)
        log.info("docqa ask doc=%s chunks=%d %.2fs", doc_id, len(picked), time.perf_counter() - t0)
        return out
