"""/api/wake WebSocket (UI v4 wake word): login session and Origin required, control messages, frame limits,
detections forwarded, audio not kept. Uses a fake spotter (the real model is covered by tests/test_wake.py).
Run: .venv/bin/python -m pytest -q tests/test_wake_ws.py
"""
from __future__ import annotations

import pytest
from starlette.websockets import WebSocketDisconnect

import vv.server as server
from conftest import login

ORIGIN = {"origin": "https://testserver"}


def hdrs(c, **extra):
    """The test client's WebSocket URL is ws:// so the Secure session cookie is not sent by itself."""
    tok = c.cookies.get(server.COOKIE)
    h = {"cookie": f"{server.COOKIE}={tok}"} if tok else {}
    h.update(extra)
    return h


class FakeSession:
    def __init__(self, phrases, busy):
        self.phrases, self.busy, self.frames, self.closed = phrases, busy, 0, False

    def accept(self, pcm: bytes):
        self.frames += 1
        return [self.phrases[0]] if pcm[:4] == b"WAKE" else []

    def set_busy(self, busy):
        self.busy = busy

    def close(self):
        self.closed = True


class FakeSpotter:
    available = True

    def __init__(self):
        self.sessions = []

    def make_session(self, phrases, busy=True):
        s = FakeSession(phrases, busy)
        self.sessions.append(s)
        return s


@pytest.fixture
def spot(monkeypatch):
    f = FakeSpotter()
    monkeypatch.setattr(server.S, "wake", f)
    monkeypatch.setattr(server, "parse_control", _parse_no_tokenize)
    return f


def _parse_no_tokenize(text):
    import json
    m = json.loads(text)
    if m.get("type") == "start":
        return {"type": "start", "phrases": m.get("phrases") or ["Hey Jarvis"], "busy": m.get("busy", True)}
    if m.get("type") in ("busy", "stop"):
        return m
    raise ValueError("unknown message type")


def test_requires_login(app_client, spot):
    with pytest.raises(WebSocketDisconnect) as e:
        with app_client.websocket_connect("/api/wake", headers=hdrs(app_client, **ORIGIN)) as ws:
            ws.receive_json()
    assert e.value.code == 1008


def test_requires_same_origin(app_client, spot):
    assert login(app_client).status_code == 200
    for headers in ({"origin": "https://evil.example"}, {}):
        with pytest.raises(WebSocketDisconnect) as e:
            with app_client.websocket_connect("/api/wake", headers=hdrs(app_client, **headers)) as ws:
                ws.receive_json()
        assert e.value.code == 1008


def test_detection_flow(app_client, spot):
    assert login(app_client).status_code == 200
    assert app_client.get("/api/health").json()["wake"] is True
    with app_client.websocket_connect("/api/wake", headers=hdrs(app_client, **ORIGIN)) as ws:
        ws.send_bytes(b"\0" * 10)  # audio before start: refused
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == 1003
    with app_client.websocket_connect("/api/wake", headers=hdrs(app_client, **ORIGIN)) as ws:
        ws.send_json({"type": "start", "phrases": ["Hey Jarvis", "賈維斯"], "busy": True})
        assert ws.receive_json() == {"type": "ready", "phrases": ["Hey Jarvis", "賈維斯"]}
        ws.send_bytes(b"\0" * 3200)
        ws.send_bytes(b"WAKE" + b"\0" * 3196)
        assert ws.receive_json() == {"type": "wake", "phrase": "Hey Jarvis"}
        ws.send_json({"type": "busy", "busy": False})
        ws.send_json({"type": "nope"})
        assert ws.receive_json()["type"] == "error"
        ws.send_bytes(b"\0" * (server.WAKE_MAX_FRAME + 2))  # oversized frame: closed
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == 1003
    s = spot.sessions[-1]
    assert s.frames == 2 and s.busy is False and s.closed
    assert server.S.wake_conns == 0


def test_unavailable_model(app_client, spot):
    assert login(app_client).status_code == 200
    spot.available = False
    with app_client.websocket_connect("/api/wake", headers=hdrs(app_client, **ORIGIN)) as ws:
        assert ws.receive_json()["type"] == "error"


def test_odd_frame_and_per_user_cap(app_client, spot):
    assert login(app_client).status_code == 200
    with app_client.websocket_connect("/api/wake", headers=hdrs(app_client, **ORIGIN)) as ws:
        ws.send_json({"type": "start"})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(b"\0" * 3)  # odd length: not int16 PCM
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == 1003
    h = hdrs(app_client, **ORIGIN)
    with app_client.websocket_connect("/api/wake", headers=h) as a, \
            app_client.websocket_connect("/api/wake", headers=h) as b, \
            app_client.websocket_connect("/api/wake", headers=h) as c:
        for w in (a, b, c):
            w.send_json({"type": "start"})
            assert w.receive_json()["type"] == "ready"
        with app_client.websocket_connect("/api/wake", headers=h) as d:  # 4th of the same user
            assert d.receive_json() == {"type": "error", "message": "wake word unavailable"}
    assert server.S.wake_conns == 0 and server.S.wake_users == {}


# ---- security review L2: limits

def test_new_start_closes_old_spotter(app_client, spot):
    assert login(app_client).status_code == 200
    with app_client.websocket_connect("/api/wake", headers=hdrs(app_client, **ORIGIN)) as ws:
        ws.send_json({"type": "start"})
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "start", "phrases": ["賈維斯"]})
        assert ws.receive_json()["type"] == "ready"
        first, second = spot.sessions
        assert first.closed and not second.closed
    assert second.closed


def test_start_messages_limited(app_client, spot):
    assert login(app_client).status_code == 200
    with app_client.websocket_connect("/api/wake", headers=hdrs(app_client, **ORIGIN)) as ws:
        for _ in range(server.WAKE_MAX_STARTS):
            ws.send_json({"type": "start"})
            assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "start"})
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == 1008
    assert all(s.closed for s in spot.sessions)
    assert server.S.wake_conns == 0


def test_audio_paced_to_1_5x_real_time(app_client, spot, monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(server, "_wake_clock", lambda: t[0])
    assert login(app_client).status_code == 200
    frame = 3200  # 0.1 s of audio
    with app_client.websocket_connect("/api/wake", headers=hdrs(app_client, **ORIGIN)) as ws:
        ws.send_json({"type": "start"})
        assert ws.receive_json()["type"] == "ready"
        allowance = (server.WAKE_BURST_S * server.WAKE_BYTES_PER_S * server.WAKE_PACE
                     - server.WAKE_TEXT_COST - len('{"type":"start"}'))
        for _ in range(100):  # 10 s of audio at once (the clock stands still)
            ws.send_bytes(b"\0" * frame)
        ws.send_bytes(b"WAKE" + b"\0" * (frame - 4))  # over the pace: dropped, so no detection
        t[0] += 10.0  # 10 s later: room for 15 s of audio again
        ws.send_bytes(b"WAKE" + b"\0" * (frame - 4))
        assert ws.receive_json() == {"type": "wake", "phrase": "Hey Jarvis"}
    s = spot.sessions[-1]
    assert s.frames == int(allowance // frame) + 1


def test_text_messages_count_against_budget(app_client, spot, monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(server, "_wake_clock", lambda: t[0])
    monkeypatch.setattr(server, "WAKE_MAX_SECONDS", 1)  # 32000 bytes: 10 text messages of 3200+
    assert login(app_client).status_code == 200
    with app_client.websocket_connect("/api/wake", headers=hdrs(app_client, **ORIGIN)) as ws:
        ws.send_json({"type": "start"})
        assert ws.receive_json()["type"] == "ready"
        for _ in range(20):
            t[0] += 1.0
            ws.send_json({"type": "busy", "busy": True})
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == 1000
    assert server.S.wake_conns == 0
