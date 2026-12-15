# Handoff: docs-qa (team D5) -> coordinator

Branch `docs-qa`. New package `vv/docqa/` (contract C5), tests `tests/test_docqa_*.py`, sample texts
`tests/docs_data/`, real-model check `scripts/docs_qa_check.py`, docs `docs/DOCUMENTS_QA.md`.
`vv/server.py` is NOT edited; apply the wiring below when merging (after docs-library and docs-commands).

## 1. vv/server.py: one shared DocQA, the router, and the executor's qa

Add next to the other router imports:

```python
from .docqa.routes import make_docqa, make_docqa_router  # docs-qa
```

After the docs-library router is mounted (it needs the same store; D1 builds it per request from
`data_dir_for(S.users.path)`), add:

```python
# docs-qa: summaries and questions about the user's documents (vv/docqa, contract C5).
# One DocQA instance: one summary cache (LRU 32) and one per-user LLM lock shared by HTTP and voice commands.
def _docs_store():
    return DocStore(data_dir_for(S.users.path))          # or the cached store the docs-library wiring uses


def _docs_llm():
    return S.assistant if S.ready else None               # Assistant.complete(system, user, max_tokens)


DOCQA = make_docqa(_docs_store, _docs_llm)
app.include_router(make_docqa_router(require_session, _docs_store, _docs_llm, qa=DOCQA))
```

(`from .docs import DocStore` is already imported by the docs-library wiring; if D1's handoff caches one
store object, return that from `_docs_store` instead.)

Where docs-commands creates the executor, pass the same instance:

```python
DocsExecutor(store, qa=DOCQA)        # instead of qa=None
```

`make_docqa` resolves the store and the LLM on every call, so tests that swap `S.users` / `S.assistant` keep
working and nothing touches the LLM before startup. While the models load, the routes answer 503.

## 2. Small suggested change in vv/commands/docs.py (docs-commands), optional

`DocQA.summarize/ask` raise `vv.docqa.DocQAError(code, message)` with `code` in `not_found | timeout | failed`
and a speakable `message` already in the user's language. The executor currently catches every exception
and says "I couldn't read …"; to keep the more precise line for timeouts:

```python
from vv.docqa import DocQAError
...
            except DocQAError as e:
                say = e.message
            except Exception:  # noqa: BLE001
                say = self._z(lang, f"沒辦法讀取『{title}』的內容。", f"I couldn't read “{title}”.")
```

The executor also calls `store.touch` before calling qa; DocQA touches too (harmless, last_used = now twice).

## 3. Language

`lang` is the turn language (zh, en, nan, es, hi). zh/nan answers are Traditional Chinese (Taiwan usage, OpenCC
s2twp on the output), en is English; es/hi get the normal reply-language hint but fixed lines (no text layer,
not found) fall back to English. The HTTP routes take `{"lang": …}` in the body; without it zh when the
question has Chinese characters, en when it is Latin only, else zh.

## 4. Real-model check (coordinator, GPU lock)

```bash
cd /workspace/vv-d5     # or the merged tree; run under the coordinator GPU lock
source scripts/runpod_env.sh
.venv/bin/python scripts/docs_qa_check.py          # 3 summaries + 4 questions
.venv/bin/python scripts/docs_qa_check.py --quick  # skip the long document
```

Use the reduced-memory env vars of the scratch-instance rule when the live app keeps the GPU. Expect 1 call per
short summary, 4 calls (3 sections + reduce) for the 43k-character document, 1 call per question. It prints
each answer next to the expected fact; exit code 1 only when a call fails or returns empty text.

## 5. Tests

`tests/test_docqa_chunk_retrieve.py`, `tests/test_docqa_qa.py`, `tests/test_docqa_routes.py`,
`tests/test_docqa_check_script.py`: fake store + fake LLM, no GPU, no network, no ports.
