"""/healthz, /internal/smoke and /robots.txt: no session needed; smoke only from direct loopback."""
from __future__ import annotations

import numpy as np
import pytest
from fastapi.testclient import TestClient

import vv.server as server
from vv.pipeline import Event


@pytest.fixture
def local_client(app_client):
    """Same app as app_client, but the client socket address is 127.0.0.1 (the real check is unchanged)."""
    with TestClient(server.app, base_url="http://127.0.0.1:7870", client=("127.0.0.1", 50000)) as c:
        c.fake = app_client.fake
        yield c


def test_healthz_ready_and_not_ready(app_client, monkeypatch):
    r = app_client.get("/healthz")
    assert r.status_code == 200 and r.json() == {"ok": True}
    monkeypatch.setattr(server.S, "ready", False)
    r = app_client.get("/healthz")
    assert r.status_code == 503 and r.json() == {"ok": False}
    monkeypatch.setattr(server.S, "ready", True)
    monkeypatch.setattr(server.S, "assistant", None)
    assert app_client.get("/healthz").status_code == 503


def test_smoke_ok_from_loopback(local_client):
    r = local_client.get("/internal/smoke")
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] is True and set(j) == {"ok", "llm_ms", "tts_ms"}
    assert isinstance(j["llm_ms"], int) and isinstance(j["tts_ms"], int)
    assert local_client.fake.calls[-1] == {"say": "OK.", "language": "en"}


def test_smoke_ipv6_loopback(app_client):
    with TestClient(server.app, client=("::1", 50000)) as c:
        assert c.get("/internal/smoke").status_code == 200


@pytest.mark.parametrize("hdr", [{"X-Forwarded-For": "127.0.0.1"}, {"Forwarded": "for=127.0.0.1"},
                                 {"X-Real-IP": "127.0.0.1"}])
def test_smoke_refused_when_proxied(local_client, hdr):
    r = local_client.get("/internal/smoke", headers=hdr)
    assert r.status_code == 403 and r.json()["ok"] is False


def test_smoke_refused_from_non_loopback(app_client):
    # default TestClient host is "testclient"
    assert app_client.get("/internal/smoke").status_code == 403
    with TestClient(server.app, client=("10.0.0.5", 50000)) as c:
        assert c.get("/internal/smoke").status_code == 403


def test_smoke_failure_and_not_ready(local_client, monkeypatch):
    async def boom(system, user, max_tokens=32):
        raise TimeoutError("x")
    monkeypatch.setattr(local_client.fake, "complete", boom)
    r = local_client.get("/internal/smoke")
    assert r.status_code == 503 and r.json() == {"ok": False, "error": "TimeoutError"}

    async def silent(text, language, speak=True, t0=None):
        yield Event("audio", audio=np.zeros(0, np.float32), sample_rate=24000)
        yield Event("done", text=text)
    monkeypatch.setattr(local_client.fake, "complete", lambda *a, **k: _ok())
    monkeypatch.setattr(local_client.fake, "say", silent)
    r = local_client.get("/internal/smoke")
    assert r.status_code == 503 and r.json() == {"ok": False, "error": "RuntimeError"}

    monkeypatch.setattr(server.S, "ready", False)
    r = local_client.get("/internal/smoke")
    assert r.status_code == 503 and r.json() == {"ok": False, "error": "NotReady"}


async def _ok():
    return "OK"


def test_robots_txt(app_client):
    r = app_client.get("/robots.txt")
    assert r.status_code == 200 and r.text == "User-agent: *\nDisallow: /\n"
    assert r.headers["content-type"].startswith("text/plain")
