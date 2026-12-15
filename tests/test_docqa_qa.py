"""vv.docqa.DocQA with a fake store and a fake LLM: budgets, map-reduce, cache, no-text docs, isolation."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from vv.docqa import DocQA, DocQAError, estimate_tokens
from vv.docqa.qa import CONTEXT_TOKENS, MAX_SECTIONS

DATA = Path(__file__).resolve().parent / "docs_data"
ID_ZH, ID_EN, ID_LONG, ID_SCAN = "a" * 16, "b" * 16, "c" * 16, "d" * 16


class FakeStore:
    def __init__(self, docs: dict[str, dict[str, str]]):
        self.docs = docs          # user -> {doc_id: text}
        self.touched: list[tuple[str, str]] = []

    def get(self, user, doc_id):
        if doc_id in self.docs.get(user, {}):
            return SimpleNamespace(id=doc_id, has_text=bool(self.docs[user][doc_id]))
        return None

    def text(self, user, doc_id):
        return self.docs[user][doc_id]

    def touch(self, user, doc_id):
        self.touched.append((user, doc_id))


class FakeLLM:
    def __init__(self, reply="摘要：這是一份合約。", delay=0.0):
        self.calls: list[tuple[str, str, int]] = []
        self.reply, self.delay = reply, delay
        self.active = 0
        self.max_active = 0

    async def __call__(self, system, user, max_tokens):
        self.calls.append((system, user, max_tokens))
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            return self.reply(system, user) if callable(self.reply) else self.reply
        finally:
            self.active -= 1


def _docs():
    return {"alice": {ID_ZH: (DATA / "contract_zh.txt").read_text(encoding="utf-8"),
                      ID_EN: (DATA / "report_en.txt").read_text(encoding="utf-8"),
                      ID_LONG: (DATA / "long_en.txt").read_text(encoding="utf-8"),
                      ID_SCAN: ""},
            "bob": {"e" * 16: "Bob's private memo about salaries."}}


def run(coro):
    return asyncio.run(coro)


def _assert_under_budget(llm: FakeLLM):
    for system, user, max_tokens in llm.calls:
        assert estimate_tokens(system) + estimate_tokens(user) + 50 + max_tokens < CONTEXT_TOKENS


def test_short_doc_one_call_and_cache_and_touch():
    store, llm = FakeStore(_docs()), FakeLLM()
    qa = DocQA(store, llm)
    out = run(qa.summarize("alice", ID_ZH, "zh"))
    assert out == "摘要：這是一份合約。"
    assert len(llm.calls) == 1 and "付款期限" in llm.calls[0][1]
    assert "Traditional Chinese" in llm.calls[0][0]
    assert ("alice", ID_ZH) in store.touched
    assert run(qa.summarize("alice", ID_ZH, "zh")) == out and len(llm.calls) == 1  # cached
    run(qa.summarize("alice", ID_ZH, "en"))
    assert len(llm.calls) == 2  # other language: new call
    assert "Write in English" in llm.calls[1][0]


def test_cache_is_lru_bounded():
    store, llm = FakeStore({"alice": {f"{i:016x}": f"Doc {i} text." for i in range(5)}}), FakeLLM("ok")
    qa = DocQA(store, llm, cache_size=2)
    for i in range(5):
        run(qa.summarize("alice", f"{i:016x}", "en"))
    assert len(qa._cache) == 2
    run(qa.summarize("alice", f"{4:016x}", "en"))
    assert len(llm.calls) == 5


def test_cache_invalidates_when_text_changes():
    docs = _docs()
    store, llm = FakeStore(docs), FakeLLM("ok")
    qa = DocQA(store, llm)
    run(qa.summarize("alice", ID_EN, "en"))
    docs["alice"][ID_EN] = "A different text."
    run(qa.summarize("alice", ID_EN, "en"))
    assert len(llm.calls) == 2


def test_long_doc_map_reduce_under_budget():
    store, llm = FakeStore(_docs()), FakeLLM("Section facts here.")
    qa = DocQA(store, llm)
    assert estimate_tokens(store.text("alice", ID_LONG)) > qa.input_budget
    out = run(qa.summarize("alice", ID_LONG, "en"))
    assert out == "Section facts here."
    n = len(llm.calls)
    assert 3 <= n <= MAX_SECTIONS + 1
    assert all(c[1].startswith("Section ") for c in llm.calls[:-1])
    assert llm.calls[-1][1].startswith("Section notes:")
    _assert_under_budget(llm)
    # the map covers the whole document (no chunk dropped when it fits into 8 sections)
    seen = "".join(c[1] for c in llm.calls[:-1])
    for p in (1, 10, 20):
        assert f"Key fact for chapter {p}:" in seen


def test_very_long_doc_bounded_calls_and_prompts():
    base = (DATA / "long_en.txt").read_text(encoding="utf-8")
    huge = "\f".join([base] * 6)  # ~260k chars, ~70k tokens
    store, llm = FakeStore({"alice": {ID_LONG: huge}}), FakeLLM("Notes. " * 200)  # long, chatty map output
    qa = DocQA(store, llm)
    run(qa.summarize("alice", ID_LONG, "en"))
    assert len(llm.calls) == MAX_SECTIONS + 1
    _assert_under_budget(llm)
    for system, user, _ in llm.calls[:-1]:
        assert estimate_tokens(user) <= qa.input_budget + 400


def test_zh_long_doc_budget():
    text = "\f".join(f"第{i}條 付款與交貨\n" + "甲方應依約付款，乙方應依約交貨並負保固責任。" * 60 for i in range(1, 30))
    store, llm = FakeStore({"alice": {ID_ZH: text}}), FakeLLM("重點。")
    run(DocQA(store, llm).summarize("alice", ID_ZH, "zh"))
    assert 2 < len(llm.calls) <= MAX_SECTIONS + 1
    _assert_under_budget(llm)


def test_output_is_speakable_and_taiwan():
    store = FakeStore(_docs())
    llm = FakeLLM("## 摘要\n- **付款**：验收后三十日内付清。\n- 保固两年。")
    out = run(DocQA(store, llm).summarize("alice", ID_ZH, "zh"))
    assert "#" not in out and "*" not in out and "\n" not in out
    assert "驗收" in out and "兩年" in out
    long = FakeLLM("This is a sentence. " * 100)
    out = run(DocQA(store, long).summarize("alice", ID_EN, "en"))
    assert len(out.split()) <= 140


def test_no_text_doc():
    store, llm = FakeStore(_docs()), FakeLLM()
    qa = DocQA(store, llm)
    assert "文字層" in run(qa.summarize("alice", ID_SCAN, "zh"))
    assert "no text layer" in run(qa.ask("alice", ID_SCAN, "What is it?", "en"))
    assert llm.calls == []


def test_ask_short_doc_uses_whole_text_with_pages():
    store, llm = FakeStore(_docs()), FakeLLM("第2頁：驗收合格後三十日內付款。")
    out = run(DocQA(store, llm).ask("alice", ID_ZH, "這份合約的付款期限是什麼時候？", "zh"))
    assert "三十日" in out
    system, user, _ = llm.calls[0]
    assert "ONLY" in system and "文件裡沒有提到" in system
    assert "[Page 2]" in user and "付款期限" in user and "Question: 這份合約的付款期限是什麼時候？" in user


def test_ask_long_doc_retrieves_top_chunks():
    store, llm = FakeStore(_docs()), FakeLLM("Page 7: 49 million dollars.")
    run(DocQA(store, llm).ask("alice", ID_LONG, "What is the budget of programme 1007?", "en"))
    system, user, _ = llm.calls[0]
    assert "Key fact for chapter 7:" in user
    assert user.count("[Page ") <= 4
    _assert_under_budget(llm)
    assert "The document doesn't say." in system


def test_ask_long_doc_no_match_says_so_without_llm():
    store, llm = FakeStore(_docs()), FakeLLM()
    out = run(DocQA(store, llm).ask("alice", ID_LONG, "火星的首都是哪裡", "zh"))
    assert out == "文件裡沒有提到。" and llm.calls == []


def test_other_users_doc_is_not_found():
    store, llm = FakeStore(_docs()), FakeLLM()
    qa = DocQA(store, llm)
    with pytest.raises(DocQAError) as e:
        run(qa.summarize("alice", "e" * 16, "en"))
    assert e.value.code == "not_found"
    with pytest.raises(DocQAError):
        run(qa.ask("bob", ID_ZH, "付款期限", "zh"))
    assert llm.calls == [] and store.touched == []


def test_cache_is_per_user():
    docs = {"alice": {ID_EN: "Same text."}, "bob": {ID_EN: "Same text."}}
    store, llm = FakeStore(docs), FakeLLM("ok")
    qa = DocQA(store, llm)
    run(qa.summarize("alice", ID_EN, "en"))
    run(qa.summarize("bob", ID_EN, "en"))
    assert len(llm.calls) == 2


def test_one_call_at_a_time_per_user():
    docs = {"alice": {f"{i:016x}": f"Doc {i}." for i in range(3)}, "bob": {"f" * 16: "Bob doc."}}
    store, llm = FakeStore(docs), FakeLLM("ok", delay=0.05)
    qa = DocQA(store, llm)

    async def same_user():
        await asyncio.gather(*(qa.ask("alice", f"{i:016x}", "doc", "en") for i in range(3)))

    run(same_user())
    assert llm.max_active == 1
    llm.max_active = 0

    async def two_users():
        await asyncio.gather(qa.ask("alice", f"{0:016x}", "doc", "en"), qa.ask("bob", "f" * 16, "doc", "en"))

    run(two_users())
    assert llm.max_active == 2


def test_timeout_and_failure():
    store = FakeStore(_docs())
    qa = DocQA(store, FakeLLM("ok", delay=1.0), timeout_s=0.05)
    with pytest.raises(DocQAError) as e:
        run(qa.summarize("alice", ID_EN, "en"))
    assert e.value.code == "timeout" and "too long" in e.value.message

    async def boom(system, user, max_tokens):
        raise RuntimeError("engine died")

    with pytest.raises(DocQAError) as e:
        run(DocQA(store, boom).ask("alice", ID_ZH, "付款期限", "zh"))
    assert e.value.code == "failed" and "失敗" in e.value.message
