"""Proxy support (RunPod): bind address, X-Forwarded-For trust, Origin (CSRF) check. GPU-free.
Run: .venv/bin/python -m pytest -q tests/test_proxy.py
"""
from __future__ import annotations

import dataclasses
import importlib

import pytest

import vv.config as config_mod
import vv.server as server
from conftest import PASSWORDS, login

POD = "abc123xyz"
OWN = f"https://{POD}-7870.proxy.runpod.net"
OTHER = "https://evil999-7870.proxy.runpod.net"


@pytest.fixture
def cfg(monkeypatch):
    """Replace the server's CONFIG with modified copies: cfg(trust_proxy=True, ...)."""
    def set_cfg(**kw):
        monkeypatch.setattr(server, "CONFIG", dataclasses.replace(config_mod.CONFIG, **kw))
    return set_cfg


def test_bind_default_and_override(monkeypatch):
    for k in ("VV_BIND", "VV_HOST", "VV_TRUST_PROXY", "VV_PUBLIC_ORIGIN", "RUNPOD_POD_ID"):
        monkeypatch.delenv(k, raising=False)
    c = importlib.reload(config_mod).CONFIG
    assert c.host == "127.0.0.1" and not c.trust_proxy and c.allowed_origins == set()
    monkeypatch.setenv("VV_BIND", "0.0.0.0")
    monkeypatch.setenv("VV_TRUST_PROXY", "1")
    monkeypatch.setenv("RUNPOD_POD_ID", POD)
    c = importlib.reload(config_mod).CONFIG
    assert c.host == "0.0.0.0" and c.trust_proxy and c.allowed_origins == {OWN}
    monkeypatch.setenv("VV_PUBLIC_ORIGIN", "https://Example.org/")
    c = importlib.reload(config_mod).CONFIG
    assert c.allowed_origins == {OWN, "https://example.org"}
    for k in ("VV_BIND", "VV_TRUST_PROXY", "VV_PUBLIC_ORIGIN", "RUNPOD_POD_ID"):
        monkeypatch.delenv(k, raising=False)
    importlib.reload(config_mod)


def _ip_for(app_client, headers) -> str:
    """Which IP the rate limiter would use: fail once and look at the limiter keys."""
    lim = server.S.limiter
    lim._f.clear()
    app_client.post("/api/login", json={"username": "alice", "password": "wrong-pw-1"}, headers=headers)
    keys = [k for k in lim._f if k.startswith("ip:")]
    assert len(keys) == 1, keys
    return keys[0][3:]


def test_xff_ignored_without_trust(app_client, cfg):
    cfg(trust_proxy=False)
    assert _ip_for(app_client, {"x-forwarded-for": "81.2.69.160"}) == "testclient"


def test_xff_rightmost_public_with_trust(app_client, cfg):
    cfg(trust_proxy=True)
    # the client pretends to be 1.2.3.4; the proxy appends the real address; private hops are skipped
    assert _ip_for(app_client, {"x-forwarded-for": "1.2.3.4, 81.2.69.160, 10.0.0.5"}) == "81.2.69.160"
    assert _ip_for(app_client, {"x-forwarded-for": "garbage, 77.88.8.8"}) == "77.88.8.8"
    assert _ip_for(app_client, {"x-forwarded-for": "10.0.0.5, 192.168.1.2"}) == "testclient"  # no public
    assert _ip_for(app_client, {}) == "testclient"


def test_spoofed_xff_does_not_escape_rate_limit(app_client, cfg):
    cfg(trust_proxy=True)
    server.S.limiter._f.clear()
    for i in range(5):  # attacker rotates the left-most (client-controlled) entry (and the username)
        app_client.post("/api/login", json={"username": f"user{i}", "password": "wrong-pw-1"},
                        headers={"x-forwarded-for": f"1.1.1.{i}, 81.2.69.160"})
    r = app_client.post("/api/login", json={"username": "bob", "password": PASSWORDS["bob"]},
                        headers={"x-forwarded-for": "9.9.9.9, 81.2.69.160"})
    assert r.status_code == 429


def _post_reset(app_client, origin, extra=None):
    h = {"origin": origin}
    h.update(extra or {})
    return app_client.post("/api/reset", headers=h).status_code


def test_origin_rules_default(app_client, cfg):
    cfg(trust_proxy=False, runpod_pod_id="", public_origin="", allow_any_runpod_origin=False)
    login(app_client)
    assert _post_reset(app_client, "https://testserver") == 200          # same host
    assert _post_reset(app_client, OWN) == 403                           # not configured here
    assert _post_reset(app_client, "https://x.example", {"x-forwarded-host": "x.example"}) == 403  # no trust


def test_origin_rules_runpod(app_client, cfg):
    cfg(trust_proxy=True, runpod_pod_id=POD, public_origin="", allow_any_runpod_origin=False)
    login(app_client)
    assert _post_reset(app_client, OWN) == 200                           # this pod
    assert _post_reset(app_client, OTHER) == 403                         # another pod: refused
    assert _post_reset(app_client, f"http://{POD}-7870.proxy.runpod.net") == 403   # wrong scheme
    assert _post_reset(app_client, f"https://{POD}-8888.proxy.runpod.net") == 403  # wrong port
    assert _post_reset(app_client, "https://pub.example", {"x-forwarded-host": "pub.example"}) == 200
    r = app_client.post("/api/login", json={"username": "alice", "password": PASSWORDS["alice"]},
                        headers={"origin": OTHER})
    assert r.status_code == 403                                          # login CSRF from another pod


def test_origin_public_override_and_wildcard(app_client, cfg):
    cfg(trust_proxy=True, runpod_pod_id="", public_origin="https://vv.example.org", allow_any_runpod_origin=False)
    login(app_client)
    assert _post_reset(app_client, "https://vv.example.org") == 200
    assert _post_reset(app_client, OTHER) == 403
    cfg(trust_proxy=True, runpod_pod_id=POD, public_origin="", allow_any_runpod_origin=True)
    assert _post_reset(app_client, OTHER) == 200                         # only with the explicit flag
    assert _post_reset(app_client, "https://evil.example") == 403


def test_main_uses_bind_address(monkeypatch, cfg):
    cfg(host="0.0.0.0", port=7870)
    seen = {}
    import uvicorn
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(kw))
    server.main()
    assert seen["host"] == "0.0.0.0" and seen["port"] == 7870


def test_cf_connecting_ip_with_trust(app_client, cfg):
    cfg(trust_proxy=True)
    # Cloudflare sets CF-Connecting-IP to the real client (it overwrites a client-supplied one)
    assert _ip_for(app_client, {"cf-connecting-ip": "81.2.69.160",
                                "x-forwarded-for": "104.23.1.1, 172.69.2.2"}) == "81.2.69.160"
    # missing, private or garbage: the X-Forwarded-For rule applies
    assert _ip_for(app_client, {"cf-connecting-ip": "10.0.0.1", "x-forwarded-for": "77.88.8.8"}) == "77.88.8.8"
    assert _ip_for(app_client, {"cf-connecting-ip": "nope", "x-forwarded-for": "77.88.8.8"}) == "77.88.8.8"
    assert _ip_for(app_client, {"cf-connecting-ip": "2a00:1450:4001::1"}) == "2a00:1450:4001::1"


def test_cf_connecting_ip_ignored_without_trust(app_client, cfg):
    cfg(trust_proxy=False)
    assert _ip_for(app_client, {"cf-connecting-ip": "81.2.69.160"}) == "testclient"
