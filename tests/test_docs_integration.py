"""integrate-docs: wiring between the document store, voice commands, Q&A routes and the page."""
import re

from vv import server


def test_pdf_route_framable_same_origin_only():
    assert server.DOC_PDF_PATH.match("/api/docs/0123456789abcdef/pdf")
    assert not server.DOC_PDF_PATH.match("/api/docs/0123456789abcdef/original")
    assert "frame-src 'self'" in server.CSP and "frame-ancestors 'none'" in server.CSP


def test_pdf_frame_headers_print_defaults_and_pending_clear(app_client):
    from conftest import login
    from test_docs_api import up
    login(app_client)
    doc = up(app_client).json()["doc"]
    r = app_client.get(f"/api/docs/{doc['id']}/pdf")
    assert r.status_code == 200 and r.headers["x-frame-options"] == "SAMEORIGIN"
    assert "frame-ancestors 'self'" in r.headers["content-security-policy"]
    assert app_client.get("/api/docs").headers["x-frame-options"] == "DENY"
    ex = server._docs_executor()
    assert ex is not None and ex.qa is server.DOCQA
    ex._set_pending("alice", kind="print", doc={}, opts={})
    job = app_client.post(f"/api/docs/{doc['id']}/print-job", json={"copies": 1}).json()["job"]
    assert job["duplex"] == "" and job["color"] is None          # printer defaults (desktop settings)
    assert not ex.has_pending("alice")                           # a tap on Print ends the voice confirmation
    ex._set_pending("alice", kind="print", doc={}, opts={})
    assert app_client.delete("/api/docs/pending").json() == {"ok": True}
    assert not ex.has_pending("alice")                           # Cancel on the card
    assert app_client.delete("/api/docs/pending").status_code == 200


def test_clear_pending():
    from vv.commands.docs import DocsExecutor
    ex = DocsExecutor(store=None)
    ex._set_pending("u", kind="print", doc={}, opts={})
    assert ex.has_pending("u")
    ex.clear_pending("u")
    assert not ex.has_pending("u")
    assert re.search("docqa", str(server.DOCQA.__class__).lower())


def test_pdfjs_route_and_csrf_on_delete(app_client):
    from conftest import login
    assert app_client.get("/static/vendor/pdfjs/pdf.min.mjs").status_code == 401
    login(app_client)
    r = app_client.get("/static/vendor/pdfjs/pdf.worker.min.mjs")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/javascript")
    assert app_client.get("/static/vendor/pdfjs/LICENSE").status_code == 404
    assert app_client.get("/static/docs.js").status_code == 200
    r = app_client.request("DELETE", "/api/docs", json={"confirm": True}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
