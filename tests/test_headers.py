"""Security headers on every response (public, private, error and redirect)."""
from __future__ import annotations

import pytest

COMMON = {
    "x-content-type-options": "nosniff",
    "strict-transport-security": "max-age=31536000; includeSubDomains",
    "x-robots-tag": "noindex, nofollow",
    "x-frame-options": "DENY",
}


@pytest.mark.parametrize("path", ["/login", "/healthz", "/robots.txt", "/api/health", "/static/style.css",
                                  "/static/nope.js", "/"])
def test_security_headers(app_client, path):
    r = app_client.get(path, follow_redirects=False)
    for k, v in COMMON.items():
        assert r.headers[k] == v, (path, k)
    assert "default-src 'self'" in r.headers["content-security-policy"]
    # "/" embeds the YouTube player, which needs a referrer; everything else sends none
    want = "strict-origin-when-cross-origin" if path == "/" else "no-referrer"
    assert r.headers["referrer-policy"] == want
