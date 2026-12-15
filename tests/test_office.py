"""office-collabora: WOPI access control, tokens, commands, proxy rules (no Collabora needed)."""
from __future__ import annotations

import io
import json
import zipfile

import pytest
from conftest import login
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import vv.server as server
from vv.commands import parse as parse_command
from vv.office import service as service_mod
from vv.office.blank import blank
from vv.office.intent import parse_office
from vv.office.service import OfficeService
from vv.office.storage import FolderStorage, TooLarge
from vv.office.tokens import IDLE_S, MAX_S, TokenStore


@pytest.mark.parametrize("text,app", [
    ("打開 Writer", "writer"), ("打開 Calc", "calc"), ("打開Impress。", "impress"), ("請幫我開啟 writer", "writer"),
    ("open Writer", "writer"), ("Open Calc.", "calc"), ("please open LibreOffice Impress", "impress"),
    ("Can you open a new Writer document, please?", "writer"),
])
def test_commands(text, app):
    assert parse_office(text) == app
    assert parse_command(text) is None      # no clash with the existing commands


@pytest.mark.parametrize("text", ["", "open the door", "what is Writer?", "打開窗戶", "open writer and calc", "play Writer",
                                  "open calculator", "who is the best writer"])
def test_not_commands(text):
    assert parse_office(text) is None


def test_tokens_expire_and_are_bound_to_one_file():
    t = [1000.0]
    ts = TokenStore(clock=lambda: t[0])
    tok, _ = ts.issue("amy", "f1")
    assert ts.check(tok, "f1").user == "amy"
    assert ts.check(tok, "f2") is None and ts.check("", "f1") is None and ts.check("x", "f1") is None
    t[0] += IDLE_S - 1
    ts.renew("bob", "f1")                   # somebody else's editor does not renew it
    ts.renew("amy", "f1")
    t[0] += IDLE_S - 1
    assert ts.check(tok, "f1")
    t[0] += 2
    assert ts.check(tok, "f1") is None
    ts.renew("amy", "f1")                   # an expired token stays expired
    assert ts.check(tok, "f1") is None
    tok, _ = ts.issue("amy", "f1")
    for _ in range(int(MAX_S / 60) + 1):
        t[0] += 60
        ts.renew("amy", "f1")
    assert ts.check(tok, "f1") is None      # absolute limit


def test_storage_is_per_user(tmp_path, monkeypatch):
    st = FolderStorage(tmp_path)
    f = st.create("amy", "a/../b.odt", b"1")
    assert "/" not in f.name and st.read("amy", f.id) == b"1" and st.stat("bob", f.id) is None
    for bad in ("../amy", "amy/..", ""):
        with pytest.raises(FileNotFoundError):
            st.read(bad, f.id)
    for bad in ("*", "../x", f.id + "/..", f.id[:15] + "?"):
        assert st.stat("amy", bad) is None
    monkeypatch.setattr("vv.office.storage.MAX_FILE_BYTES", 3)
    with pytest.raises(TooLarge):
        st.write("amy", f.id, b"1234")
    assert st.read("amy", f.id) == b"1" and len(list((tmp_path / "amy").iterdir())) == 1


@pytest.mark.parametrize("ext,kind", [("odt", "text"), ("ods", "spreadsheet"), ("odp", "presentation")])
def test_blank_documents(ext, kind):
    z = zipfile.ZipFile(io.BytesIO(blank(ext)))
    assert z.infolist()[0].filename == "mimetype" and z.read("mimetype").decode().endswith(kind)


@pytest.fixture
def wopi(tmp_path):
    st, users = FolderStorage(tmp_path), {"amy", "bob"}
    svc = OfficeService(lambda: st, 7881, 1, enabled=True)
    app = FastAPI()

    def no_session(_):
        raise HTTPException(401)
    app.include_router(svc.router(no_session, lambda ws: "amy", lambda u: u in users))
    f = st.create("amy", "x.odt", b"hello")
    c = TestClient(app, client=("127.0.0.1", 5))
    c.svc, c.st, c.users, c.f, c.app_ = svc, st, users, f, app
    c.tok = svc.tokens.issue("amy", f.id, "https://page")[0]
    return c


def test_wopi_roundtrip(wopi):
    u, q = f"/wopi/files/{wopi.f.id}", {"access_token": wopi.tok}
    info = wopi.get(u, params=q).json()
    assert info["BaseFileName"] == "x.odt" and info["Size"] == 5 and info["PostMessageOrigin"] == "https://page"
    assert wopi.get(u + "/contents", params=q).content == b"hello"
    assert wopi.post(u + "/contents", params=q, content=b"new").status_code == 200
    assert wopi.st.read("amy", wopi.f.id) == b"new"


def test_wopi_access_control(wopi, monkeypatch):
    u, q = f"/wopi/files/{wopi.f.id}", {"access_token": wopi.tok}
    other = wopi.st.create("bob", "y.odt", b"secret")
    bob = wopi.svc.tokens.issue("bob", wopi.f.id)[0]
    for path, params, code in ((u, {}, 401), (u, {"access_token": "x"}, 401),
                               (f"/wopi/files/{other.id}", q, 401),        # amy's token, bob's file
                               (u, {"access_token": bob}, 404)):           # bob's token never reaches amy's folder
        assert wopi.get(path, params=params).status_code == code
        assert wopi.get(path + "/contents", params=params).status_code == code
        assert wopi.post(path + "/contents", params=params, content=b"z").status_code == code
    # only Collabora on this machine: not from another address, not through a proxy
    assert wopi.get(u, params=q, headers={"x-forwarded-for": "1.2.3.4"}).status_code == 404
    assert TestClient(wopi.app_, client=("10.0.0.9", 5)).get(u, params=q).status_code == 404
    monkeypatch.setattr(service_mod, "MAX_FILE_BYTES", 4)
    assert wopi.post(u + "/contents", params=q, content=b"12345").status_code == 413
    wopi.users.discard("amy")
    assert wopi.get(u, params=q).status_code == 401
    assert wopi.st.read("amy", wopi.f.id) == b"hello"


def test_editor_socket_only_for_own_documents(wopi):
    from urllib.parse import quote
    other = wopi.st.create("bob", "y.odt", b"secret")
    for src in (f"http://127.0.0.1:7881/wopi/files/{other.id}?access_token=x", "http://evil.test/wopi/files/" + "0" * 16,
                f"http://127.0.0.1:78810/wopi/files/{wopi.f.id}"):
        with pytest.raises(WebSocketDisconnect):
            with wopi.websocket_connect(f"/office/cool/{quote(src, safe='')}/ws"):
                pass
    own, foreign = (quote(f"http://127.0.0.1:7881/wopi/files/{i}", safe="") for i in (wopi.f.id, other.id))
    for path in ("/office/cool/adminws", "/office/cool/adminws/ws", "/office/cool/ws", f"/office/cool/ws?WOPISrc={foreign}",
                 f"/office/cool/ws?WOPISrc={own}&WOPISrc={foreign}", f"/office/cool/{foreign}/ws?WOPISrc={own}"):
        with pytest.raises(WebSocketDisconnect):
            with wopi.websocket_connect(path):
                pass


def test_own_document_socket_reaches_the_relay(wopi, monkeypatch):
    from urllib.parse import quote
    seen = []

    async def relay(ws, user, file_id):
        seen.append((user, file_id))
        await ws.accept()
        await ws.close()
    monkeypatch.setattr(wopi.svc, "_relay", relay)
    src = quote(f"http://127.0.0.1:7881/wopi/files/{wopi.f.id}", safe="")
    tail = quote("?access_token=x", safe="")
    for path in (f"/office/cool/ws?WOPISrc={src}&access_token=x", f"/office/cool/{src}{tail}/ws?WOPISrc={src}&compat=/ws"):
        with wopi.websocket_connect(path):
            pass
    assert seen == [("amy", wopi.f.id)] * 2


@pytest.fixture
def office_on(app_client, monkeypatch):
    monkeypatch.setattr(server.S.office, "enabled", True)
    return app_client


def test_proxy_needs_login_and_allows_only_the_editor(office_on, monkeypatch):
    c, page = office_on, "/office/browser/abc123/cool.html"
    assert c.get(page).status_code == 401 and c.post(page).status_code == 401
    assert login(c).status_code == 200
    monkeypatch.setattr(server.S.office, "port", 1)         # nothing listens there
    assert c.get(page).status_code == 502
    for p in ("/office/hosting/discovery", "/office/cool/convert-to", "/office/browser/abc/admin/admin.html",
              "/office/browser/abc/%2e%2e/%2e%2e/cool/getMetrics", "/office/browser/abc/..%2f..%2fcool"):
        assert c.get(p).status_code == 404, p
    assert c.post("/office/browser/abc/other.js").status_code == 405
    assert c.post(page, headers={"origin": "https://evil.test"}).status_code == 403


def test_turn_opens_a_document_for_this_user(office_on, monkeypatch):
    c = office_on
    assert login(c).status_code == 200
    events = lambda r: [json.loads(x) for x in r.text.splitlines() if x.strip()]  # noqa: E731
    monkeypatch.setattr(server.S.office, "port", 1)
    ev = events(c.post("/api/turn", data={"text": "open Writer", "speak": "0"}))
    assert ev[0]["type"] == "office" and ev[0]["error"] == "unavailable" and ev[-1]["type"] == "done"

    async def path():
        return "/office/browser/abc/cool.html"
    monkeypatch.setattr(server.S.office, "editor_path", path)
    ev = events(c.post("/api/turn", data={"text": "打開 Calc", "speak": "0"}))
    e = ev[0]
    g = server.S.office.tokens.check(e["access_token"], e["file_id"])
    assert e["app"] == "calc" and e["access_token"] not in e["action"] and g is not None
    f = server.S.office.storage().stat(g.user, e["file_id"])
    assert f.name.endswith(".ods")


def test_save_counters_for_the_card(office_on):
    c = office_on
    office = server.S.office
    assert c.get("/api/office/saves/" + "0" * 16).status_code == 401
    assert login(c).status_code == 200
    user = next(iter(server.S.sessions._sessions.values())).user if hasattr(server.S.sessions, "_sessions") else None
    user = user or server.S.users.names()[0]
    f, other = office.storage().create(user, "a.odt", b"1"), office.storage().create("somebody", "b.odt", b"1")
    url, tok = f"/api/office/saves/{f.id}", office.tokens.issue(user, f.id)[0]
    assert c.get(url).json() == {"stored": 0, "failed": 0, "last_ok": True}
    assert c.get(f"/api/office/saves/{other.id}").status_code == 404
    host = TestClient(server.app, client=("127.0.0.1", 5))      # no lifespan: not used as a context manager
    put = lambda t, **h: host.post(f"/wopi/files/{f.id}/contents", params={"access_token": t}, content=b"2", headers=h)  # noqa: E731
    assert put(tok, **{"x-cool-wopi-isautosave": "true"}).status_code == 200
    assert c.get(url).json()["stored"] == 0                     # an autosave does not confirm the user's save
    assert put(tok).status_code == 200 and c.get(url).json() == {"stored": 1, "failed": 0, "last_ok": True}
    assert put("bad").status_code == 401 and c.get(url).json() == {"stored": 1, "failed": 1, "last_ok": False}


def test_office_and_document_commands_side_by_side(office_on, monkeypatch):
    """"open Writer" opens the editor; document commands still work; with the feature off nothing is an office event."""
    c = office_on
    assert login(c).status_code == 200
    monkeypatch.setattr(server.S.office, "port", 1)
    kinds = lambda t: [json.loads(x)["type"] for x in c.post("/api/turn", data={"text": t, "speak": "0"}).text.splitlines() if x]  # noqa: E731
    assert kinds("open Writer")[0] == "office"
    docs = kinds("list my documents")
    assert "command" in docs and "office" not in docs
    monkeypatch.setattr(server.S.office, "enabled", False)
    assert "office" not in kinds("open Writer")


def test_office_is_off_by_default(monkeypatch):
    monkeypatch.delenv("VV_OFFICE", raising=False)
    assert OfficeService(lambda: None, 7881).enabled is False
