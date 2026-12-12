"""Input bounds before auth and before the body is read (vv/limits.py, wired in the server's header middleware)."""
from __future__ import annotations

import pytest

import vv.server as server
from vv import limits

from conftest import login


class Exploding:
    """A body that must never be read: anonymous/oversized requests are refused before parsing."""
    def __init__(self, n: int):
        self.n = n
        self.read = 0

    def __iter__(self):
        while self.read < self.n:
            chunk = b"x" * min(65536, self.n - self.read)
            self.read += len(chunk)
            yield chunk


@pytest.mark.parametrize("path", ["/api/turn", "/api/reset", "/api/music/search", "/api/me/profile", "/api/report"])
def test_anonymous_post_refused_before_body(app_client, path):
    r = app_client.post(path, files={"audio": ("a.webm", b"\0" * 2048, "audio/webm")})
    assert r.status_code == 401 and r.json() == {"error": "Please log in."}
    assert app_client.fake.calls == []


def test_login_body_bounded(app_client):
    r = app_client.post("/api/login", content=b"{" + b" " * (limits.LOGIN_MAX_BYTES + 10) + b"}",
                        headers={"Content-Type": "application/json"})
    assert r.status_code == 413
    assert login(app_client).status_code == 200


def test_oversized_turn_refused_by_content_length(app_client):
    assert login(app_client).status_code == 200
    r = app_client.post("/api/turn", content=b"",
                        headers={"Content-Length": str(limits.TURN_MAX_BYTES + 1),
                                 "Content-Type": "multipart/form-data; boundary=x"})
    assert r.status_code == 413


def test_chunked_body_without_length_refused(app_client):
    assert login(app_client).status_code == 200
    body = Exploding(1024)
    r = app_client.post("/api/reset", content=body, headers={"Content-Type": "application/json"})
    assert r.status_code == 411


def test_bad_content_length(app_client):
    assert login(app_client).status_code == 200
    r = app_client.post("/api/reset", content=b"", headers={"Content-Length": "abc"})
    assert r.status_code in (400, 411)


def test_normal_requests_unaffected(app_client):
    assert login(app_client).status_code == 200
    assert app_client.post("/api/turn", data={"text": "hello", "speak": "0"}).status_code == 200
    assert app_client.get("/healthz").status_code == 200


def test_limits_table():
    assert limits.max_body_bytes("/api/login") == limits.LOGIN_MAX_BYTES
    assert limits.max_body_bytes("/api/turn") >= server.MAX_AUDIO_BYTES + limits.MAX_IMAGE_BYTES
    assert limits.max_body_bytes("/api/me/profile") == limits.DEFAULT_MAX_BYTES
