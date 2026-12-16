"""HTTP API of the drawing pad (vv/draw/routes.py) and the saved drawings on disk (vv/draw/saved.py)."""
from __future__ import annotations

import base64
import io
import json
import os
import stat
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from PIL import Image, PngImagePlugin

from vv.draw import DrawService, SavedDrawings, make_draw_router
from vv.draw import saved as saved_mod

EVIL = ["../../etc/passwd", "..%2f..%2fusers", "0123456789abcde", "0123456789abcdefg", "0123456789ABCDEF", "....", "a/b", "%00", "index",
        "0123456789abcdef.json", "..", "0123456789abcde%0a"]


def png(size=(60, 40), color=(200, 30, 30, 255), mode="RGBA", **kw) -> str:
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, "PNG", **kw)
    return base64.b64encode(buf.getvalue()).decode()


DOC = {"page": {"w": 1000, "h": 1400}, "ops": [{"t": "fill", "x": 5, "y": 6, "color": "#e53935", "spans": [1, 2, 3]}]}


@pytest.fixture
def app(tmp_path):
    app, state = FastAPI(), SimpleNamespace(can_save=True, child=None)

    def session(request: Request):
        user = request.headers.get("x-user")
        if not user:
            raise HTTPException(401, "Please log in.")
        return SimpleNamespace(user=user, token="t-" + user)

    @app.exception_handler(HTTPException)
    async def _(request, exc):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    svc = DrawService(saved=SavedDrawings(lambda: tmp_path))
    app.include_router(make_draw_router(session, svc, can_save=lambda s: state.can_save, child_of=lambda s: state.child))
    c = TestClient(app, headers={"x-user": "alice"})
    c.state, c.svc, c.dir = state, svc, tmp_path / "drawings"
    return c


def save(c, title="My cat", user="alice", **kw):
    r = c.post("/api/draw/saved", json={"title": title, "word": "cat", "doc": DOC, "png": png(), **kw}, headers={"x-user": user})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_every_route_needs_a_session(app):
    for method, path in [("GET", "/api/draw/words"), ("GET", "/api/draw/doodle?word=cat"), ("GET", "/api/draw/saved"),
                         ("POST", "/api/draw/saved"), ("GET", "/api/draw/saved/" + "a" * 16), ("GET", f"/api/draw/saved/{'a' * 16}/png"),
                         ("DELETE", "/api/draw/saved/" + "a" * 16)]:
        assert app.request(method, path, headers={"x-user": ""}).status_code == 401, path


def test_words(app):
    g = app.get("/api/draw/words").json()["groups"]
    assert [x["id"] for x in g][:2] == ["animals", "food"] and g[0]["label"]["zh"] == "動物"
    words = [w for x in g for w in x["words"]]
    assert len(words) > 50 and all(w["strokes"] and w["label"]["en"] and w["word"] in app.svc.library.words() for w in words)


def test_doodle(app):
    a = app.get("/api/draw/doodle", params={"word": "cat"}).json()
    assert set(a) == {"word", "label", "id", "variant", "variants", "strokes"} and a["word"] == "cat"
    seen = {a["id"]}
    for _ in range(10):
        b = app.get("/api/draw/doodle", params={"word": "cat", "not": a["id"]}).json()
        assert b["id"] not in seen
        seen.add(b["id"])
    assert app.get("/api/draw/doodle", params={"word": "*"}).json()["word"] in app.svc.vocab.picks()
    for word in ("", "dinosaur", "../x", "x" * 5000, "gun"):
        r = app.get("/api/draw/doodle", params={"word": word})
        assert r.status_code == 404 and "找不到" in r.json()["error"]


def test_a_tap_ends_the_open_offer(app):
    app.svc.run(app.svc.match("draw a dinosaur", key="t-alice"), key="t-alice")
    app.get("/api/draw/doodle", params={"word": "dragon"})
    assert app.svc.match("yes", key="t-alice") is None


def test_save_list_read(app):
    first, second = save(app, "My cat"), save(app, "  Tab\tand‮ bidi\n ")
    items = app.get("/api/draw/saved").json()
    assert items["can_save"] is True and [i["id"] for i in items["items"]] == [second, first]
    assert items["items"][0]["title"] == "Tab and bidi" and items["items"][1]["word"] == "cat" and items["items"][1]["created"] > 1e9
    d = app.get(f"/api/draw/saved/{first}").json()
    assert d["doc"] == DOC and d["title"] == "My cat"
    r = app.get(f"/api/draw/saved/{first}/png")
    assert r.headers["content-type"] == "image/png"
    im = Image.open(io.BytesIO(r.content))
    assert im.size == (60, 40) and im.mode == "RGB" and im.getpixel((5, 5)) == (200, 30, 30)
    files = [p for p in (app.dir / "alice" / "_me").iterdir()]
    assert {p.suffix for p in files} >= {".json", ".png"} and not [p for p in files if p.suffix == ".tmp"]
    if os.stat(app.dir).st_uid == os.getuid():
        assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in files if p.suffix in (".json", ".png"))


def test_png_is_reencoded_without_metadata(app):
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Comment", "secret-note")
    i = save(app, png=png(pnginfo=meta))
    assert b"secret-note" not in app.get(f"/api/draw/saved/{i}/png").content
    i = save(app, png="data:image/png;base64," + png((10, 10), (0, 0, 0, 0)))      # transparent = white paper
    assert Image.open(io.BytesIO(app.get(f"/api/draw/saved/{i}/png").content)).getpixel((3, 3)) == (255, 255, 255)


def jpeg() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (20, 20)).save(buf, "JPEG")
    return base64.b64encode(buf.getvalue()).decode()


def nest(n):
    d: dict = {}
    for _ in range(n):
        d = {"a": [d]}
    return d


@pytest.mark.parametrize("change,status", [
    ({"png": "!!!"}, 400), ({"png": None}, 400), ({"png": base64.b64encode(b"\x89PNG\r\n\x1a\nbroken").decode()}, 400), ({"png": jpeg()}, 400),
    ({"png": png((3000, 100))}, 400), ({"png": png((2600, 2600), 1, "1")}, 400), ({"png": "A" * (3 * 1024 * 1024)}, 413),
    ({"doc": None}, 400), ({"doc": [1, 2]}, 400), ({"doc": "x"}, 400), ({"doc": nest(20)}, 400), ({"doc": {"a": "x" * (2 * 1024 * 1024)}}, 413)])
def test_bad_drawings_are_refused(app, change, status):
    r = app.post("/api/draw/saved", json={"title": "t", "word": "cat", "doc": DOC, "png": png(), **change})
    assert r.status_code == status and r.json()["error"] and app.get("/api/draw/saved").json()["items"] == []


@pytest.mark.parametrize("body,status", [(b"", 400), (b"[]", 400), (b"{", 400), (b'{"doc": NaN}', 400), (b"\xff\xfe", 400), (b"[" * 100000, 400),
                                         (b" " * (saved_mod.MAX_POST + 1), 413)])
def test_bad_bodies(app, body, status):
    assert app.post("/api/draw/saved", content=body).status_code == status


def test_odd_titles_and_words(app):
    i = save(app, title=None, word="../../x")
    assert app.get(f"/api/draw/saved/{i}").json()["word"] == "" and len(app.get(f"/api/draw/saved/{save(app, 'x' * 500)}").json()["title"]) == 80


def test_saving_off(app):
    app.state.can_save = False
    r = app.post("/api/draw/saved", json={"title": "t", "word": "cat", "doc": DOC, "png": png()})
    assert r.status_code == 403 and "爸爸媽媽" in r.json()["error"] and app.get("/api/draw/saved").json() == {"can_save": False, "items": []}


def test_delete(app):
    a, b = save(app), save(app)
    assert app.delete(f"/api/draw/saved/{a}").json() == {"ok": True}
    assert app.delete(f"/api/draw/saved/{a}").status_code == 404 and app.get(f"/api/draw/saved/{a}").status_code == 404
    assert [i["id"] for i in app.get("/api/draw/saved").json()["items"]] == [b]
    assert not list((app.dir / "alice" / "_me").glob(a + "*"))


def test_kids_mode_sees_only_that_child(app):
    mine = save(app, "parent")
    app.state.child = "c1a2"
    kid = save(app, "kid")
    assert [i["id"] for i in app.get("/api/draw/saved").json()["items"]] == [kid]
    assert app.get(f"/api/draw/saved/{mine}").status_code == 404 == app.get(f"/api/draw/saved/{mine}/png").status_code
    for path in ("/api/draw/saved?child=other", f"/api/draw/saved/{mine}?child=_me", f"/api/draw/saved/{mine}/png?child=", "/api/draw/saved?child=.."):
        assert app.get(path).status_code == 403, path
    assert app.get("/api/draw/saved?child=c1a2").status_code == 200
    assert app.delete(f"/api/draw/saved/{kid}").status_code == 403 == app.delete(f"/api/draw/saved/{kid}?child=c1a2").status_code
    app.state.child = None                                # the parents' tab
    assert [i["title"] for i in app.get("/api/draw/saved").json()["items"]] == ["parent"]
    assert [i["title"] for i in app.get("/api/draw/saved?child=c1a2").json()["items"]] == ["kid"]
    assert app.get(f"/api/draw/saved/{kid}").status_code == 404 and app.get(f"/api/draw/saved/{kid}?child=c1a2").json()["title"] == "kid"
    assert app.delete(f"/api/draw/saved/{kid}?child=c1a2").status_code == 200


def test_users_never_see_each_other(app):
    i = save(app)
    bob = {"x-user": "bob"}
    assert app.get("/api/draw/saved", headers=bob).json()["items"] == []
    for q in ("", "?child=_me", "?child=alice", "?child=..", "?child=../alice"):
        assert app.get(f"/api/draw/saved/{i}{q}", headers=bob).status_code == 404 == app.get(f"/api/draw/saved/{i}/png{q}", headers=bob).status_code
        assert app.delete(f"/api/draw/saved/{i}{q}", headers=bob).status_code == 404
    assert app.get(f"/api/draw/saved/{i}").status_code == 200


def test_no_path_leaves_the_folder(app, tmp_path):
    save(app)
    (tmp_path / "users.json").write_text('{"doc": {"secret": 1}}')
    for evil in EVIL:
        for path in (f"/api/draw/saved/{evil}", f"/api/draw/saved/{evil}/png"):
            r = app.get(path)
            assert r.status_code == 404 and "secret" not in r.text, path
        assert app.delete(f"/api/draw/saved/{evil}").status_code in (404, 405)
        assert app.get("/api/draw/saved", params={"child": evil}).status_code in (200, 404)
        assert app.svc.saved.get("alice", None, evil) is None is app.svc.saved.png("alice", None, evil)
        assert app.svc.saved.delete("alice", None, evil) is False
    for child in ("..", "../bob", "a/b", "_me", "", ".", "a\x00b", "x" * 65):
        assert app.svc.saved.list("alice", child) == [] and not saved_mod.valid_child(child)
        with pytest.raises(ValueError):
            app.svc.saved.add("alice", child, title="t", word="cat", doc=DOC, png=png())
    for user in ("..", "../x", "", "a/b", ".hidden"):
        with pytest.raises(ValueError):
            app.svc.saved.add(user, None, title="t", word="cat", doc=DOC, png=png())
    assert {p.name for p in tmp_path.iterdir()} <= {"users.json", "drawings"}


def test_at_most_200_per_child(app, monkeypatch):
    monkeypatch.setattr(saved_mod, "MAX_ITEMS", 2)
    save(app), save(app)
    r = app.post("/api/draw/saved", json={"title": "t", "word": "cat", "doc": DOC, "png": png()})
    assert r.status_code == 409 and "滿" in r.json()["error"]
    app.state.child = "c1"
    save(app)                                              # counted per child


def test_damaged_index_is_rebuilt(app):
    i = save(app, "kept")
    d = app.dir / "alice" / "_me"
    for broken in ("{", "[]", '{"items": 5}'):
        (d / "index.json").write_text(broken)
        assert [(x["id"], x["title"]) for x in app.get("/api/draw/saved").json()["items"]] == [(i, "kept")]
    (d / "index.json").unlink()
    j = save(app, "new")
    assert {x["id"] for x in app.get("/api/draw/saved").json()["items"]} == {i, j}
    (d / f"{i}.json").write_text("{")
    assert app.get(f"/api/draw/saved/{i}").status_code == 404
    assert json.loads((d / "index.json").read_text())["version"] == 1
