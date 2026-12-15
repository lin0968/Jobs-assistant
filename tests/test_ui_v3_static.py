"""UI v3 static files and CSP: the YouTube embed and thumbnails are the only new outside origins (frame-src and
img-src only, never script-src or connect-src); the new page files need a session except i18n.js (the login page
uses it); section modules are served only from the allowlist; the page references the new files."""
import re

from conftest import login

import vv.server as server

YT_EMBED = "https://www.youtube-nocookie.com"
YT_THUMB = "https://i.ytimg.com"
NEW_PRIVATE = ("music.js", "music.css", "sections.js", "sections.css")
SECTIONS = ("cloud_camera.js", "cloud_drive.js", "documents.js", "smart_butler.js")


def csp_directives(app_client, path="/login") -> dict[str, list[str]]:
    csp = app_client.get(path).headers["content-security-policy"]
    out = {}
    for part in csp.split(";"):
        words = part.split()
        if words:
            assert words[0] not in out, f"directive {words[0]} twice"
            out[words[0]] = words[1:]
    return out


def test_csp_youtube_only_in_frame_and_img(app_client):
    d = csp_directives(app_client)
    assert d["frame-src"] == ["'self'", YT_EMBED]   # integrate-docs: same-origin PDF frame for browser printing
    assert d["img-src"] == ["'self'", "blob:", "data:", YT_THUMB]
    assert d["script-src"] == ["'self'", "'wasm-unsafe-eval'"]
    assert d["connect-src"] == ["'self'"]
    assert d["default-src"] == ["'self'"] and d["style-src"] == ["'self'"]
    assert d["object-src"] == ["'none'"] and d["frame-ancestors"] == ["'none'"] and d["base-uri"] == ["'none'"]
    for name, srcs in d.items():
        assert "'unsafe-inline'" not in srcs and "'unsafe-eval'" not in srcs, name
        if name not in ("frame-src", "img-src"):
            assert not any("youtube" in s or "ytimg" in s for s in srcs), name
    login(app_client)
    assert csp_directives(app_client, "/") == d  # same header on the page itself


def test_page_not_framable_and_no_referrer_policy_override(app_client):
    r = app_client.get("/login")
    assert r.headers["x-frame-options"] == "DENY"
    login(app_client)
    r = app_client.get("/")
    # the embedded player needs the browser's default referrer (origin only, cross-site)
    assert r.status_code == 200 and r.headers["referrer-policy"] == "strict-origin-when-cross-origin"


def test_new_static_files_need_session(app_client):
    for name in NEW_PRIVATE:
        assert app_client.get(f"/static/{name}").status_code == 401, name
    for name in SECTIONS:
        assert app_client.get(f"/static/sections/{name}").status_code == 401, name
    r = app_client.get("/static/i18n.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]
    login(app_client)
    for name in NEW_PRIVATE:
        r = app_client.get(f"/static/{name}")
        assert r.status_code == 200, name
        want = "text/css" if name.endswith(".css") else "javascript"
        assert want in r.headers["content-type"], (name, r.headers["content-type"])
    for name in SECTIONS:
        r = app_client.get(f"/static/sections/{name}")
        assert r.status_code == 200, name
        assert r.headers["content-type"].startswith("text/javascript"), name


def test_section_allowlist_and_no_traversal(app_client):
    assert app_client.get("/static/sections/nope.js").status_code == 401  # session checked first
    login(app_client)
    for bad in ("nope.js", "cloud_camera.JS", "..%2Fapp.js", "%2E%2E%2Fapp.js", "..%2F..%2Fvv%2Fconfig.py",
                "cloud_camera.js%00", ".%2Fcloud_camera.js"):
        r = app_client.get(f"/static/sections/{bad}")
        assert r.status_code == 404, (bad, r.status_code)
    for bad in ("..%2Fvv%2Fconfig.py", "nope.js", "fake_yt_player.html"):
        assert app_client.get(f"/static/{bad}").status_code == 404, bad
    # a literal "../" is resolved by the client before sending: it becomes /static/app.js (allowed, not traversal)
    app_js = (server.STATIC / "app.js").read_text()
    r = app_client.get("/static/sections/../app.js")
    assert r.status_code == 200 and r.text == app_js and str(r.url).endswith("/static/app.js")


def test_allowlists_match_files():
    for name in server.PRIVATE_STATIC | server.PUBLIC_STATIC:
        assert (server.STATIC / name).is_file(), name
    for name in server.SECTION_STATIC:
        assert (server.STATIC / "sections" / name).is_file(), name
    assert set(SECTIONS) <= server.SECTION_STATIC
    assert "i18n.js" in server.PUBLIC_STATIC and not set(NEW_PRIVATE) & server.PUBLIC_STATIC


def test_index_references_new_files(app_client):
    login(app_client)
    html = app_client.get("/").text
    for src in ("/static/i18n.js", "/static/core.js", "/static/music.js", "/static/sections.js",
                *(f"/static/sections/{n}" for n in SECTIONS), "/static/app.js"):
        assert f'src="{src}"' in html, src
    for href in ("/static/sections.css", "/static/music.css"):
        assert f'href="{href}"' in html, href
    # order: i18n before core, modules before app.js
    pos = {s: html.index(f'src="/static/{s}"') for s in ("i18n.js", "core.js", "music.js", "sections.js", "app.js")}
    assert pos["i18n.js"] < pos["core.js"] < pos["app.js"]
    assert pos["music.js"] < pos["app.js"] and pos["sections.js"] < pos["app.js"]
    for mount in ('id="home"', 'id="sectionsRoot"', 'id="sectionsBtn"', 'id="nowPlaying"', 'id="log"'):
        assert mount in html, mount
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html), "inline script"
    assert "http://" not in html and "youtube" not in html.lower()  # no CDN; the embed is created by music.js
