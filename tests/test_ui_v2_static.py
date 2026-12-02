"""UI v2 static files: vendored VAD files need a session and carry the right MIME types; the CSP allows
WebAssembly compilation only ('wasm-unsafe-eval'), nothing else changed."""
from conftest import login

import vv.server as server


def test_vendor_files_need_session_and_have_mime(app_client):
    assert app_client.get("/static/vendor/vad.bundle.min.js").status_code == 401
    assert app_client.get("/static/core.js").status_code == 401
    login(app_client)
    for name, mime in server.VENDOR_STATIC.items():
        r = app_client.get(f"/static/vendor/{name}")
        assert r.status_code == 200, name
        assert r.headers["content-type"].startswith(mime), (name, r.headers["content-type"])
    assert app_client.get("/static/core.js").status_code == 200
    assert app_client.get("/static/vendor/LICENSES.md").status_code == 404
    assert app_client.get("/static/vendor/..%2Fapp.js").status_code == 404


def test_csp_only_adds_wasm_unsafe_eval(app_client):
    csp = app_client.get("/login").headers["content-security-policy"]
    assert "script-src 'self' 'wasm-unsafe-eval';" in csp
    assert "'unsafe-eval'" not in csp.replace("'wasm-unsafe-eval'", "")
    assert "'unsafe-inline'" not in csp
    for d in ("default-src 'self'", "connect-src 'self'", "object-src 'none'", "frame-ancestors 'none'"):
        assert d in csp


def test_page_loads_vendor_scripts_from_self(app_client):
    login(app_client)
    html = app_client.get("/").text
    for src in ("/static/vendor/ort.wasm.min.js", "/static/vendor/vad.bundle.min.js", "/static/core.js", "/static/app.js"):
        assert f'src="{src}"' in html
    assert "http://" not in html and "https://" not in html  # no CDN
