"""BM25 keyword retrieval over document chunks (pure Python, no new model).

Tokens: lowercase English words and numbers (a few stop words dropped), and for Chinese runs character
unigrams plus bigrams. Traditional and Simplified are folded to one script (OpenCC t2s when available,
otherwise as-is), so 「付款期限」 matches 「付款期限」 in either script.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Sequence

from .chunk import Chunk

K1 = 1.5
B = 0.75

_WORD = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)*|[㐀-䶿一-鿿豈-﫿]+")
_CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
_STOP_EN = frozenset(
    "a an the of to in on at for and or is are was were be been what when where which who whom how why "
    "does do did this that these those it its with by from as about there their they he she we you i me my "
    "your our can could would should will shall may might than then".split())
# Common Chinese function characters and question words; their unigrams carry little meaning.
_STOP_ZH = frozenset("的了是在有和與及或嗎呢吧啊什麼么时時候哪裡里誰谁如何怎樣样這这那個个請请問问一")


def _fold(text: str) -> str:
    try:
        from ..textnorm import to_simplified
        return to_simplified(text)
    except Exception:  # OpenCC missing: keep the script as-is
        return text


def tokenize(text: str) -> list[str]:
    toks: list[str] = []
    for m in _WORD.finditer(_fold(text.lower())):
        w = m.group(0)
        if _CJK.match(w):
            toks.extend(c for c in w if c not in _STOP_ZH)
            toks.extend(w[i:i + 2] for i in range(len(w) - 1))
        elif w not in _STOP_EN:
            toks.append(w.replace(",", ""))
    return toks


def bm25_scores(chunks: Sequence[Chunk], query: str) -> list[float]:
    docs = [Counter(tokenize(c.text)) for c in chunks]
    q = set(tokenize(query))
    if not docs or not q:
        return [0.0] * len(docs)
    n = len(docs)
    lens = [sum(d.values()) for d in docs]
    avg = (sum(lens) / n) or 1.0
    df = {t: sum(1 for d in docs if t in d) for t in q}
    scores = []
    for d, dl in zip(docs, lens):
        s = 0.0
        for t in q:
            f = d.get(t, 0)
            if not f:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            s += idf * f * (K1 + 1) / (f + K1 * (1 - B + B * dl / avg))
        scores.append(s)
    return scores


def retrieve(chunks: Sequence[Chunk], question: str, k: int = 4) -> list[Chunk]:
    """The top-k chunks with a positive BM25 score, best first; ties keep document order. [] when nothing matches."""
    scores = bm25_scores(chunks, question)
    ranked = sorted(range(len(chunks)), key=lambda i: (-scores[i], i))
    return [chunks[i] for i in ranked[:k] if scores[i] > 0]
