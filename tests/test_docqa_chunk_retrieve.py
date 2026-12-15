"""vv.docqa chunking and BM25 retrieval (no model)."""
from __future__ import annotations

from pathlib import Path

from vv.docqa import chunk_text, retrieve, tokenize

DATA = Path(__file__).resolve().parent / "docs_data"


def _read(name: str) -> str:
    return (DATA / name).read_text(encoding="utf-8")


def test_chunks_keep_page_numbers():
    chunks = chunk_text(_read("contract_zh.txt"))
    assert [c.page for c in chunks] == [1, 2, 3]
    assert "付款期限" in chunks[1].text


def test_no_page_breaks_means_no_page():
    chunks = chunk_text("Title\n\nfirst paragraph.\n\nsecond paragraph.")
    assert chunks and all(c.page is None for c in chunks)


def test_empty_text():
    assert chunk_text("") == [] and chunk_text(" \n\f \n") == []


def test_max_size_and_order_long_doc():
    text = _read("long_en.txt")
    chunks = chunk_text(text, max_chars=1500)
    assert len(chunks) > 20
    assert all(len(c.text) <= 1500 for c in chunks)
    assert [c.index for c in chunks] == list(range(len(chunks)))
    pages = [c.page for c in chunks]
    assert pages == sorted(pages) and pages[0] == 1 and pages[-1] == 20


def test_long_paragraph_is_split_with_overlap():
    para = " ".join(f"Sentence number {i} says something." for i in range(200))
    chunks = chunk_text(para, max_chars=500, overlap=60)
    assert len(chunks) > 5 and all(len(c.text) <= 500 for c in chunks)
    joined = " ".join(c.text for c in chunks)
    for i in (0, 77, 199):
        assert f"Sentence number {i} says" in joined
    assert chunks[1].text[:20] in chunks[0].text  # overlap


def test_cjk_without_spaces_is_split():
    text = "甲方應付款。" * 600  # 3600 chars, no whitespace
    chunks = chunk_text(text, max_chars=1000)
    assert len(chunks) >= 4 and all(len(c.text) <= 1000 for c in chunks)
    unbroken = "這是一段沒有標點的很長的中文" * 200
    chunks = chunk_text(unbroken, max_chars=700)
    assert all(len(c.text) <= 700 for c in chunks) and len(chunks) >= 4


def test_headings_start_new_blocks():
    text = "第一條 標的\n乙方出售印表機。\n第二條 交貨\n乙方三月交貨。"
    chunks = chunk_text(text, max_chars=20)
    assert chunks[0].text.startswith("第一條") and any(c.text.startswith("第二條") for c in chunks)


def test_tokenize():
    toks = tokenize("Q3 revenue was $12.4 million. 付款期限")
    assert "q3" in toks and "revenue" in toks and "12.4" in toks and "was" not in toks
    assert "付款" in toks and "期限" in toks and "款期" in toks


def test_simplified_query_matches_traditional_text():
    chunks = chunk_text(_read("contract_zh.txt"), max_chars=200)
    top = retrieve(chunks, "付款期限是什么时候")
    assert "付款期限" in top[0].text


def test_bm25_payment_deadline_first():
    chunks = chunk_text(_read("contract_zh.txt"), max_chars=100)
    assert len(chunks) >= 7
    top = retrieve(chunks, "付款期限", k=4)
    assert top[0].text.startswith("第四條") and top[0].page == 2
    top = retrieve(chunks, "這份合約的付款期限是什麼時候？")
    assert top[0].text.startswith("第四條")


def test_bm25_revenue_first():
    chunks = chunk_text(_read("report_en.txt"), max_chars=300)
    assert len(chunks) >= 4
    top = retrieve(chunks, "What was Q3 revenue?", k=4)
    assert "Q3 revenue was $12.4 million" in top[0].text
    assert len(top) <= 4


def test_retrieve_no_match_and_ties():
    chunks = chunk_text("alpha beta\n\nalpha gamma\n\nalpha delta", max_chars=12)
    assert retrieve(chunks, "zebra") == []
    top = retrieve(chunks, "alpha")
    assert [c.index for c in top] == [0, 1, 2]  # equal scores keep document order
