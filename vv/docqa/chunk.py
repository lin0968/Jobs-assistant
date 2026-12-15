"""Split a document's text layer into chunks for retrieval and map-reduce summaries.

Pages are separated by "\f" (form feed) in the text layer (vv.docs text extraction). Within a page the text is
split into blocks at blank lines and at heading lines, blocks are packed into chunks of at most max_chars, and a
block that is longer than max_chars is cut at sentence ends (hard cut as a last resort) with a small overlap.
A chunk never spans two pages, so every chunk keeps its page number (None when the text has no page breaks).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

DEFAULT_MAX_CHARS = 1500
DEFAULT_OVERLAP = 150

# Heading lines: markdown headings, "第三條", "第 3 章", "1. Title" / "2.3 Title", "Section 4", short ALL-CAPS lines.
_HEADING = re.compile(
    r"^\s*(#{1,6}\s+\S"
    r"|第\s*[0-9一二三四五六七八九十百零〇]+\s*[條章節款項]"
    r"|[0-9]{1,2}(\.[0-9]{1,2})*\.?\s+[A-Z一-鿿]"
    r"|(section|chapter|part|article)\s+[0-9ivx]+\b"
    r"|[A-Z][A-Z0-9 &/\-]{2,60}$)",
    re.IGNORECASE)
_SENT_END = re.compile(r"(?<=[。！？!?；;.])(?=\s|[^\x00-\x7f])|(?<=[。！？；])")


@dataclass
class Chunk:
    index: int            # position in the document (0-based), used for tie-breaking
    page: int | None      # 1-based page number, None when the text has no "\f" page breaks
    text: str


def _is_heading(line: str) -> bool:
    s = line.strip()
    return 0 < len(s) <= 80 and bool(_HEADING.match(s))


def _blocks(page_text: str) -> list[str]:
    """Paragraph blocks: split at blank lines, and start a new block at every heading line."""
    blocks: list[str] = []
    cur: list[str] = []
    for line in page_text.splitlines():
        if not line.strip():
            if cur:
                blocks.append("\n".join(cur))
                cur = []
            continue
        if _is_heading(line) and cur:
            blocks.append("\n".join(cur))
            cur = []
        cur.append(line.rstrip())
    if cur:
        blocks.append("\n".join(cur))
    return [b.strip() for b in blocks if b.strip()]


def _split_long(block: str, max_chars: int, overlap: int) -> list[str]:
    """Cut a block longer than max_chars at sentence ends; each piece after the first starts with the last
    `overlap` characters of the previous piece. Sentences longer than the room left are hard-cut."""
    overlap = max(0, min(overlap, max_chars // 4))
    sents = [s for s in _SENT_END.split(block) if s]
    pieces: list[str] = []
    cur, fresh = "", False   # fresh: cur holds text beyond the overlap seed
    for s in sents:
        while s:
            room = max_chars - len(cur)
            if len(s) <= room:
                cur, s, fresh = cur + s, "", True
                continue
            if fresh and len(cur) > overlap:
                pieces.append(cur)
                cur, fresh = (cur[-overlap:] if overlap else ""), False
                continue
            cur, s = cur + s[:room], s[room:]
            pieces.append(cur)
            cur, fresh = (cur[-overlap:] if overlap else ""), False
    if fresh and cur.strip():
        pieces.append(cur)
    return [p.strip() for p in pieces if p.strip()]


def chunk_text(text: str, max_chars: int = DEFAULT_MAX_CHARS, overlap: int = DEFAULT_OVERLAP) -> list[Chunk]:
    """Chunks of at most max_chars characters; page numbers kept when "\f" page breaks exist."""
    if not text or not text.strip():
        return []
    pages = text.split("\f")
    paged = len(pages) > 1
    chunks: list[Chunk] = []
    for pno, page in enumerate(pages, start=1):
        cur = ""
        for block in _blocks(page):
            parts = [block] if len(block) <= max_chars else _split_long(block, max_chars, overlap)
            for part in parts:
                if cur and len(cur) + 2 + len(part) > max_chars:
                    chunks.append(Chunk(len(chunks), pno if paged else None, cur))
                    cur = ""
                cur = f"{cur}\n\n{part}" if cur else part
        if cur:
            chunks.append(Chunk(len(chunks), pno if paged else None, cur))
    return chunks
