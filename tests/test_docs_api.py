"""/api/docs through the real app (vv/server.py wiring, session, size gate) with a temp users file."""
from __future__ import annotations

import io

from PIL import Image

from vv import limits

from conftest import login
from test_limits import Exploding


def png(color="red") -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (40, 30), color).save(b, "PNG")
    return b.getvalue()


def up(c, name="Photo.png", data=None, ctype="image/png"):
    return c.post("/api/docs", files={"file": (name, data if data is not None else png(), ctype)})


def test_anonymous_upload_refused_before_body(app_client):
    body = Exploding(30 * 1024 * 1024)
    r = app_client.post("/api/docs", content=body, headers={"Content-Type": "multipart/form-data; boundary=x",
                                                           "Content-Length": str(body.n)})
    assert r.status_code == 401 and body.read == 0
    assert app_client.get("/api/docs").status_code == 401
    assert up(app_client).status_code == 401


def test_size_gate_allows_25mb_only_for_uploads():
    assert limits.max_body_bytes("/api/docs") == 25 * 1024 * 1024 + limits.MULTIPART_SLACK
    assert limits.max_body_bytes("/api/docs/0123456789abcdef/print-job") == limits.DEFAULT_MAX_BYTES
    assert limits.max_body_bytes("/api/reset") == limits.DEFAULT_MAX_BYTES


def test_oversized_upload_refused_by_length(app_client):
    login(app_client)
    body = Exploding(26 * 1024 * 1024 + limits.MULTIPART_SLACK)
    r = app_client.post("/api/docs", content=body, headers={"Content-Type": "multipart/form-data; boundary=x",
                                                           "Content-Length": str(body.n)})
    assert r.status_code == 413 and body.read == 0


def test_upload_list_get_rename_pdf_original_delete(app_client):
    login(app_client)
    r = up(app_client)
    assert r.status_code == 200
    doc = r.json()["doc"]
    assert doc["type"] == "png" and doc["title"] == "Photo" and doc["pages"] == 1
    assert up(app_client).json()["doc"]["id"] == doc["id"]              # dedup
    lst = app_client.get("/api/docs").json()
    assert [d["id"] for d in lst["docs"]] == [doc["id"]] and lst["used"] > 0 and lst["limit"] == 1024 ** 3
    assert app_client.get("/api/docs?q=phot").json()["docs"] and not app_client.get("/api/docs?q=zzz").json()["docs"]
    up(app_client, "apple.png", png("blue"))
    assert [d["title"] for d in app_client.get("/api/docs?sort=name").json()["docs"]] == ["apple", "Photo"]
    assert app_client.get(f"/api/docs/{doc['id']}").json()["id"] == doc["id"]
    assert app_client.patch(f"/api/docs/{doc['id']}", json={"title": "季報 2026"}).json()["title"] == "季報 2026"
    assert app_client.patch(f"/api/docs/{doc['id']}", json={"title": ""}).status_code == 400
    p = app_client.get(f"/api/docs/{doc['id']}/pdf")
    assert p.status_code == 200 and p.headers["content-type"] == "application/pdf" and p.content.startswith(b"%PDF-")
    assert p.headers["content-disposition"] == "inline"
    o = app_client.get(f"/api/docs/{doc['id']}/original")
    assert o.content == png() and "attachment" in o.headers["content-disposition"]
    assert app_client.delete(f"/api/docs/{doc['id']}").json() == {"ok": True}
    assert app_client.get(f"/api/docs/{doc['id']}").status_code == 404
    assert app_client.request("DELETE", "/api/docs", json={}).status_code == 400
    assert app_client.request("DELETE", "/api/docs", json={"confirm": True}).json() == {"deleted": 1}


def test_type_errors_and_isolation(app_client):
    login(app_client)
    assert up(app_client, "evil.pdf", b"MZ" + b"\0" * 100, "application/pdf").status_code == 415
    assert up(app_client, "x.txt", b"a\0b", "text/plain").json()["code"] == "bad_type"
    doc = up(app_client).json()["doc"]
    app_client.post("/api/logout")
    app_client.cookies.clear()
    login(app_client, "bob")
    assert app_client.get("/api/docs").json()["docs"] == []
    assert app_client.get(f"/api/docs/{doc['id']}").status_code == 404
    assert app_client.get(f"/api/docs/{doc['id']}/pdf").status_code == 404
    assert app_client.delete(f"/api/docs/{doc['id']}").status_code == 404
    assert app_client.post(f"/api/docs/{doc['id']}/print-job", json={}).status_code == 404
    assert app_client.get("/api/docs/..%2F..%2Fusers.json").status_code == 404


def test_print_job_and_token_download(app_client):
    login(app_client)
    doc = up(app_client).json()["doc"]
    assert app_client.post(f"/api/docs/{doc['id']}/print-job", json={"copies": 99}).status_code == 400
    r = app_client.post(f"/api/docs/{doc['id']}/print-job",
                        json={"copies": 1, "pages": "", "duplex": "simplex", "color": True})
    job = r.json()["job"]
    assert set(job) == {"id", "doc_id", "title", "pages_total", "url", "expires", "copies", "pages", "duplex",
                        "color"}
    app_client.cookies.clear()                                           # token only, no cookie
    d = app_client.get(job["url"])
    assert d.status_code == 200 and d.content.startswith(b"%PDF-")
    assert app_client.get(job["url"]).status_code == 410                 # one-time
    assert app_client.get("/api/docs/print/garbage.token").status_code == 410


def test_logs_are_content_free(app_client, caplog):
    login(app_client)
    caplog.set_level("INFO", logger="vv.docs")
    up(app_client, "secret-salary-list.png")
    assert caplog.records and "secret-salary" not in caplog.text


def test_large_upload_through_form_parser(app_client):
    import os
    login(app_client)
    b = io.BytesIO()
    Image.frombytes("RGB", (1100, 1000), os.urandom(3_300_000)).save(b, "PNG")   # > 3 MB, incompressible
    assert len(b.getvalue()) > 3_000_000
    r = up(app_client, "big.png", b.getvalue())
    assert r.status_code == 200 and r.json()["doc"]["size"] == len(b.getvalue())
