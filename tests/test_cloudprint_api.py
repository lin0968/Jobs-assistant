"""/api/cloudprint through the real app (vv/server.py wiring, session, size gate). No 7-ELEVEN contact."""
from __future__ import annotations

import io
from urllib.parse import unquote

import pytest
from PIL import Image
from pypdf import PdfReader

import vv.auth as auth
import vv.server as server
from conftest import login
from test_cloudprint_prepare import dump, text_pdf
from test_limits import Exploding
from vv import limits
from vv.cloudprint.service import MAX_QR_BYTES

A = "/api/cloudprint"
X = "0" * 16


def png(size=(90, 90)) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", size, "black").save(b, "PNG")
    return b.getvalue()


def upload(c, name="季報.pdf", pages=3) -> str:
    r = c.post("/api/docs", files={"file": (name, dump(text_pdf(pages)), "application/pdf")})
    assert r.status_code == 200
    return r.json()["doc"]["id"]


def agree(c):
    assert c.post(f"{A}/consent", json={"agree": True}).json() == {"consent": True}


def prepared(c, **opts) -> dict:
    agree(c)
    r = c.post(f"{A}/jobs", json={"doc_id": upload(c), **opts})
    assert r.status_code == 200, r.text
    return r.json()["job"]


def add_code(c, code="1234567890", job_id=None) -> dict:
    r = c.post(f"{A}/codes", json={"code": code, "job_id": job_id})
    assert r.status_code == 200, r.text
    return r.json()["code"]


def is_error(r, status: int, code: str) -> bool:
    b = r.json()
    return r.status_code == status and b["code"] == code and isinstance(b["error"], str) and b["error"] != ""


@pytest.mark.parametrize("method,path", [
    ("GET", "/info"), ("POST", "/consent"), ("POST", "/jobs"), ("GET", f"/jobs/{X}/files/1"), ("POST", f"/jobs/{X}/opened"), ("GET", "/codes"),
    ("POST", "/codes"), ("PATCH", f"/codes/{X}"), ("DELETE", f"/codes/{X}"), ("POST", f"/codes/{X}/qr"), ("GET", f"/codes/{X}/qr"),
    ("POST", f"/codes/{X}/reminded")])
def test_anonymous_access_is_refused(app_client, method, path):
    r = app_client.request(method, A + path, json={"code": "1234567890", "agree": True} if method in ("POST", "PATCH") else None)
    assert r.status_code == 401 and "facts" not in r.text


def test_anonymous_qr_upload_is_refused_before_the_body(app_client):
    body = Exploding(3 * 1024 * 1024)
    r = app_client.post(f"{A}/codes/{X}/qr", content=body, headers={"Content-Type": "multipart/form-data; boundary=x", "Content-Length": str(body.n)})
    assert r.status_code == 401 and body.read == 0


def test_size_limits(app_client):
    assert limits.max_body_bytes(f"{A}/codes/{X}/qr") == MAX_QR_BYTES + limits.MULTIPART_SLACK == 4 * 1024 * 1024 + limits.MULTIPART_SLACK
    for path in ("/codes", "/jobs", "/consent", f"/codes/{X}/reminded", f"/codes/{X}/qr/x", "/codes//qr"):
        assert limits.max_body_bytes(A + path) == limits.DEFAULT_MAX_BYTES, path
    login(app_client)
    body = Exploding(MAX_QR_BYTES + limits.MULTIPART_SLACK + 1)
    r = app_client.post(f"{A}/codes/{X}/qr", content=body, headers={"Content-Type": "multipart/form-data; boundary=x", "Content-Length": str(body.n)})
    assert r.status_code == 413 and body.read == 0
    assert is_error(app_client.patch(f"{A}/codes/{X}", json={"code": "1" * 20_000}), 413, "too_large")


def test_info_and_consent(app_client):
    login(app_client)
    r = app_client.get(f"{A}/info").json()
    assert set(r) == {"facts", "consent"} and r["consent"] is False and r["facts"]["upload_url"].startswith("https://print.ibon.com.tw/")
    doc = upload(app_client)
    assert is_error(app_client.post(f"{A}/jobs", json={"doc_id": doc}), 403, "consent_needed")
    for b in ({"agree": False}, {"agree": "yes"}, {"agree": 1}, {}):
        assert is_error(app_client.post(f"{A}/consent", json=b), 400, "bad_request")
    assert app_client.get(f"{A}/info").json()["consent"] is False
    agree(app_client)
    assert app_client.get(f"{A}/info").json()["consent"] is True
    assert app_client.post(f"{A}/jobs", json={"doc_id": doc}).status_code == 200


def test_the_guided_flow(app_client):
    login(app_client)
    job = prepared(app_client, color=False, copies=2, pages="1,3")
    assert (job["title"], job["pages"], job["copies"], job["color"], job["cost"]["bw"]) == ("季報", 2, 2, False, 12)
    r = app_client.get(job["files"][0]["url"])
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and len(r.content) == job["files"][0]["size"]
    cd = r.headers["content-disposition"]
    assert cd.startswith("attachment; filename=\"") and unquote(cd.split("filename*=UTF-8''")[1]) == "季報.pdf" and r.headers["cache-control"] == "no-store"
    assert [p.extract_text().strip() for p in PdfReader(io.BytesIO(r.content)).pages] == ["Page 1", "Page 3"]
    assert app_client.post(f"{A}/jobs/{job['id']}/opened").json() == {"ok": True}               # no body needed (sendBeacon)
    c = add_code(app_client, "123 456-7890", job["id"])
    assert c["code"] == "1234567890" and c["title"] == "季報" and c["source"] == "typed" and abs(c["expires"] - job["created"] - 72 * 3600) < 60
    assert app_client.get(f"{A}/codes").json() == {"codes": [c]}
    assert app_client.patch(f"{A}/codes/{c['id']}", json={"code": "0987654321"}).json()["code"]["code"] == "0987654321"
    assert [app_client.post(f"{A}/codes/{c['id']}/reminded", json={"mark": "12h"}).json() for _ in range(2)] == [{"first": True}, {"first": False}]
    assert app_client.get(c["qr_url"]).status_code == 404
    r = app_client.post(f"{A}/codes/{c['id']}/qr", files={"file": ("qr.png", png(), "image/png")})
    assert r.status_code == 200 and r.json()["code"]["has_qr"] is True
    q = app_client.get(c["qr_url"])
    assert q.status_code == 200 and q.headers["content-type"] == "image/png" and Image.open(io.BytesIO(q.content)).size == (90, 90)
    assert app_client.delete(f"{A}/codes/{c['id']}").json() == {"ok": True}
    assert is_error(app_client.delete(f"{A}/codes/{c['id']}"), 404, "not_found") and app_client.get(f"{A}/codes").json() == {"codes": []}
    assert app_client.get(c["qr_url"]).status_code == 404


def test_errors_have_a_code(app_client):
    login(app_client)
    agree(app_client)
    doc = upload(app_client)
    post = lambda path, b: app_client.post(A + path, json=b)      # noqa: E731
    assert is_error(post("/jobs", {"doc_id": X}), 404, "not_found") and is_error(post("/jobs", {}), 404, "not_found")
    assert is_error(post("/jobs", {"doc_id": ["x"]}), 404, "not_found")
    for bad in ({"copies": 0}, {"copies": "many"}, {"copies": None}, {"color": 1}, {"pages": "8"}, {"pages": [1]}):
        assert is_error(post("/jobs", {"doc_id": doc, **bad}), 400, "bad_request"), bad
    for code in ("12", "", None, 5, {"a": 1}, "x" * 4000):
        assert is_error(post("/codes", {"code": code}), 400, "bad_code"), code
    assert is_error(post("/codes", {"code": "1234567890", "job_id": X}), 404, "not_found")
    assert is_error(post("/codes", {"code": "1234567890", "job_id": {"a": 1}}), 404, "not_found")
    assert is_error(post(f"/jobs/{X}/opened", {}), 404, "not_found") and is_error(post(f"/codes/{X}/reminded", {"mark": "2h"}), 404, "not_found")
    assert is_error(post(f"/codes/{X}/reminded", {"mark": ["2h"]}), 400, "bad_request")
    assert is_error(app_client.get(f"{A}/jobs/{X}/files/1"), 404, "not_found")
    for raw in (b"", b"[]", b"{", b"\xff", b"null"):
        assert is_error(app_client.post(f"{A}/codes", content=raw, headers={"Content-Type": "application/json"}), 400, "bad_request"), raw
    c = add_code(app_client)
    up = lambda data: app_client.post(f"{A}/codes/{c['id']}/qr", files={"file": ("q.png", data, "image/png")})    # noqa: E731
    assert is_error(up(b"GIF89a not a png"), 415, "bad_image") and is_error(up(png() + b"\0" * MAX_QR_BYTES), 413, "too_large")
    assert is_error(app_client.post(f"{A}/codes/{c['id']}/qr", data={"file": "text"}), 400, "bad_request")
    for path in (f"/jobs/..%2F..%2Fusers.json/files/1", "/codes/..%2F..%2Fusers.json/qr"):
        assert app_client.get(A + path).status_code == 404


def test_two_users(app_client):
    login(app_client)
    job = prepared(app_client)
    c = add_code(app_client, job_id=job["id"])
    app_client.post(f"{A}/codes/{c['id']}/qr", files={"file": ("qr.png", png(), "image/png")})
    app_client.post("/api/logout")
    app_client.cookies.clear()
    login(app_client, "bob")
    assert app_client.get(f"{A}/info").json()["consent"] is False and app_client.get(f"{A}/codes").json() == {"codes": []}
    agree(app_client)
    for r in (app_client.get(job["files"][0]["url"]), app_client.get(c["qr_url"]), app_client.delete(f"{A}/codes/{c['id']}"),
              app_client.patch(f"{A}/codes/{c['id']}", json={"code": "1111111111"}), app_client.post(f"{A}/jobs/{job['id']}/opened"),
              app_client.post(f"{A}/jobs", json={"doc_id": job["doc_id"]}), app_client.post(f"{A}/codes", json={"code": "1111111111", "job_id": job["id"]}),
              app_client.post(f"{A}/codes/{c['id']}/reminded", json={"mark": "2h"}),
              app_client.post(f"{A}/codes/{c['id']}/qr", files={"file": ("qr.png", png(), "image/png")})):
        assert is_error(r, 404, "not_found"), r.request.url


def test_other_sites_cannot_post(app_client):
    login(app_client)
    for method, path, b in (("POST", "/consent", {"agree": True}), ("POST", "/codes", {"code": "1234567890"}), ("DELETE", f"/codes/{X}", None)):
        assert app_client.request(method, A + path, json=b, headers={"Origin": "https://evil.example"}).status_code == 403
    assert app_client.get(f"{A}/info").json()["consent"] is False


def test_storage_follows_the_current_users_file(app_client, tmp_path, monkeypatch):
    login(app_client)
    add_code(app_client)
    data = server.data_dir_for(server.S.users.path)
    assert (data / "cloudprint" / "alice" / "index.json").is_file()
    other = tmp_path / "other"
    other.mkdir()
    (other / "users.json").write_bytes(server.S.users.path.read_bytes())
    monkeypatch.setattr(server.S, "users", auth.UserStore(other / "users.json"))
    if server.data_dir_for(server.S.users.path) != data:               # VV_DATA_DIR overrides both
        assert app_client.get(f"{A}/codes").json() == {"codes": []}


def test_logs_are_content_free(app_client, caplog):
    login(app_client)
    caplog.set_level("DEBUG", logger="vv")
    agree(app_client)
    doc = upload(app_client, "薪資機密.pdf")
    job = app_client.post(f"{A}/jobs", json={"doc_id": doc}).json()["job"]
    assert job["warnings"] == ["confidential"]
    add_code(app_client, "5556667778", job["id"])
    app_client.post(f"{A}/codes", json={"code": "bad!!code"})
    text = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("vv"))
    assert "cloudprint: prepared" in text and "cloudprint: code added" in text
    assert not any(s in text for s in ("薪資", "5556667778", "bad!!code"))


def test_static_files_are_private():
    assert {"cloudprint.js", "cloudprint.css"} <= server.PRIVATE_STATIC
