#!/usr/bin/env python3
"""Real-model check for document summaries and questions (vv.docqa). Uses the GPU: run it only on a scratch
setup, with the live app stopped or with enough free GPU memory (the coordinator runs it under the GPU lock).

Loads the LLM through the app's normal factory (vv.llm.make_llm(CONFIG), so VV_LLM_BACKEND / VV_PROFILE /
memory env vars apply), summarises two small sample documents (tests/docs_data: a zh contract and an en
quarterly report) and, unless --quick, the ~40k-character synthetic document (map-reduce path), then asks four
questions. Prints answers and timings. No files are written; the sample documents are fake.

    source scripts/runpod_env.sh   # caches under /workspace/vision-voice (pod)
    .venv/bin/python scripts/docs_qa_check.py [--quick] [--json]

Exit code 0 when every call returned non-empty text, 1 otherwise. The printed expectations are hints for a
human reader (the 2B model's wording varies); only emptiness and errors fail the run.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DATA = ROOT / "tests" / "docs_data"

DOCS = {"0000000000000001": "contract_zh.txt", "0000000000000002": "report_en.txt",
        "0000000000000003": "long_en.txt"}
QUESTIONS = [
    ("0000000000000001", "這份合約的付款期限是什麼時候？", "zh", "驗收合格後三十日內 (page 2)"),
    ("0000000000000001", "保固多久？", "zh", "兩年 (page 2)"),
    ("0000000000000002", "What was Q3 revenue?", "en", "$12.4 million, up 18%"),
    ("0000000000000002", "Who is the CEO?", "en", "The document doesn't say."),
]


class SampleStore:
    """Read-only store over tests/docs_data for one fake user."""

    def get(self, user, doc_id):
        return SimpleNamespace(id=doc_id) if doc_id in DOCS else None

    def text(self, user, doc_id):
        return (DATA / DOCS[doc_id]).read_text(encoding="utf-8")

    def touch(self, user, doc_id):
        pass


async def main_async(quick: bool) -> list[dict]:
    from vv.config import CONFIG
    from vv.docqa import DocQA
    from vv.llm import make_llm

    t0 = time.perf_counter()
    llm = make_llm(CONFIG)
    llm.start()  # inside the loop: the local vLLM engine binds to the running event loop
    load_s = time.perf_counter() - t0
    print(f"LLM ready in {load_s:.1f}s (backend={getattr(CONFIG, 'llm_backend', 'local')})", flush=True)
    calls: list[float] = []

    async def complete(system, user, max_tokens):
        t = time.perf_counter()
        try:
            return await llm.complete(system, user, max_tokens)
        finally:
            calls.append(time.perf_counter() - t)

    qa = DocQA(SampleStore(), complete)
    results: list[dict] = []
    jobs = [("summary", d, None, lang, "") for d, lang in
            [("0000000000000001", "zh"), ("0000000000000002", "en")] + ([] if quick else [("0000000000000003", "en")])]
    jobs += [("ask", d, q, lang, exp) for d, q, lang, exp in QUESTIONS]
    try:
        for kind, doc_id, q, lang, exp in jobs:
            n0 = len(calls)
            t = time.perf_counter()
            try:
                out = (await qa.summarize("check", doc_id, lang) if kind == "summary"
                       else await qa.ask("check", doc_id, q, lang))
                err = None
            except Exception as e:  # report and keep going
                out, err = "", f"{type(e).__name__}: {e}"
            r = {"kind": kind, "doc": DOCS[doc_id], "lang": lang, "question": q, "expect": exp or None,
                 "answer": out, "error": err, "llm_calls": len(calls) - n0,
                 "seconds": round(time.perf_counter() - t, 2)}
            results.append(r)
            print(f"\n[{kind}] {DOCS[doc_id]} ({lang}) calls={r['llm_calls']} {r['seconds']}s"
                  + (f"\n  Q: {q}" if q else "") + (f"\n  expect: {exp}" if exp else "")
                  + f"\n  A: {out or err}", flush=True)
    finally:
        llm.shutdown()
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true", help="skip the long map-reduce document")
    ap.add_argument("--json", action="store_true", help="also print all results as JSON at the end")
    a = ap.parse_args()
    results = asyncio.run(main_async(a.quick))
    ok = all(r["answer"] and not r["error"] for r in results)
    total = sum(r["seconds"] for r in results)
    print(f"\n{'OK' if ok else 'FAILED'}: {len(results)} requests, {total:.1f}s total")
    if a.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
