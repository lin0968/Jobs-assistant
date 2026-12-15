"""C5 HTTP routes on a minimal FastAPI app with a fake store, a fake session and a fake LLM."""
from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from vv.docqa.routes import make_docqa_router
from tests.test_docqa_qa import ID_EN, ID_SCAN, ID_ZH, FakeLLM, FakeStore, _docs


def _app(llm=None, ready=True):
    store = FakeStore(_docs())
    llm = llm or FakeLLM("Answer.")

    def require_session(request: Request):
        user = request.headers.get("x-user")
        if not user:
            raise HTTPException(401, "Please log in.")
        return SimpleNamespace(user=user)

    app = FastAPI()
    router = make_docqa_router(require_session, lambda: store, lambda: (llm if ready else None))
    app.include_router(router)
    return TestClient(app), store, llm, router


A = {"x-user": "alice"}


def test_summary_and_ask():
    c, store, llm, router = _app()
    r = c.post(f"/api/docs/{ID_ZH}/summary", headers=A)
    assert r.status_code == 200 and r.json() == {"summary": "Answer."}
    assert "Traditional Chinese" in llm.calls[-1][0]  # default zh
    r = c.post(f"/api/docs/{ID_EN}/summary", headers=A, json={"lang": "en"})
    assert r.status_code == 200 and "Write in English" in llm.calls[-1][0]
    r = c.post(f"/api/docs/{ID_EN}/ask", headers=A, json={"question": "What was Q3 revenue?"})
    assert r.status_code == 200 and r.json() == {"answer": "Answer."}
    assert "Write in English" in llm.calls[-1][0]  # language from the question
    assert router.docqa is not None


def test_auth_and_validation():
    c, *_ = _app()
    assert c.post(f"/api/docs/{ID_ZH}/summary").status_code == 401
    assert c.post(f"/api/docs/{ID_ZH}/ask", json={"question": "x"}).status_code == 401
    assert c.post(f"/api/docs/{ID_ZH}/ask", headers=A, json={}).status_code == 400
    assert c.post(f"/api/docs/{ID_ZH}/ask", headers=A, json={"question": "  "}).status_code == 400
    assert c.post(f"/api/docs/{ID_ZH}/ask", headers=A, json={"question": "x" * 501}).status_code == 400
    assert c.post(f"/api/docs/{ID_ZH}/ask", headers=A, content=b"[1]").status_code == 400
    assert c.post("/api/docs/not-an-id/summary", headers=A).status_code == 404


def test_other_users_doc_is_404():
    c, store, llm, _ = _app()
    assert c.post("/api/docs/" + "e" * 16 + "/summary", headers=A).status_code == 404
    assert c.post(f"/api/docs/{ID_ZH}/summary", headers={"x-user": "bob"}).status_code == 404
    r = c.post(f"/api/docs/{ID_ZH}/ask", headers={"x-user": "bob"}, json={"question": "付款期限"})
    assert r.status_code == 404
    assert llm.calls == [] and store.touched == []


def test_no_text_doc_route():
    c, _, llm, _ = _app()
    r = c.post(f"/api/docs/{ID_SCAN}/summary", headers=A, json={"lang": "en"})
    assert r.status_code == 200 and "no text layer" in r.json()["summary"] and llm.calls == []


def test_llm_not_ready_and_failure():
    c, *_ = _app(ready=False)
    assert c.post(f"/api/docs/{ID_ZH}/summary", headers=A).status_code == 503

    async def boom(system, user, max_tokens):
        raise RuntimeError("x")

    c, *_ = _app(llm=boom)
    r = c.post(f"/api/docs/{ID_ZH}/ask", headers=A, json={"question": "付款期限"})
    assert r.status_code == 502 and "失敗" in r.json()["detail"]


def test_llm_getter_may_return_an_object_with_complete():
    llm = FakeLLM("ok")
    c, *_ = _app(llm=SimpleNamespace(complete=llm))
    assert c.post(f"/api/docs/{ID_EN}/summary", headers=A).json() == {"summary": "ok"}
    assert len(llm.calls) == 1
