"""GPU-free smoke test of vv/server.py with a fake Assistant (after logging in): every branch of
/api/turn (voice in each language, typed text, image, errors), /api/health and /api/reset.
Run: .venv/bin/python -m pytest -q tests/
"""
from __future__ import annotations

import json

from conftest import jpeg_bytes, login, wav_bytes


def events(resp) -> list[dict]:
    assert resp.status_code == 200, resp.text
    return [json.loads(l) for l in resp.text.splitlines() if l.strip()]


def test_all_branches(app_client):
    c, fake = app_client, app_client.fake
    assert login(c).status_code == 200
    h = c.get("/api/health").json()
    assert h["ready"] and h["taigi"] and h["user"] == "alice", h
    assert "Content-Security-Policy" in c.get("/").headers
    for lang, heard in (("zh", "你好"), ("en", "hello"), ("nan", "汝好"), ("", "hello")):
        ev = events(c.post("/api/turn", data={"lang": lang, "speak": "1"},
                           files={"audio": ("a.wav", wav_bytes(), "audio/wav"),
                                  "image": ("f.jpg", jpeg_bytes(), "image/jpeg")}))
        kinds = [e["type"] for e in ev]
        assert ev[0] == {"type": "transcript", "text": heard, "language": lang or "en"}, ev[0]
        assert "audio" in kinds and kinds[-1] == "done", kinds
        assert fake.calls[-1]["language"] == (lang or "en") and fake.calls[-1]["image"]
    ev = events(c.post("/api/turn", data={"text": "What is this?", "speak": "0"}))
    assert [e["type"] for e in ev] == ["delta", "done"] and fake.calls[-1]["language"] == "en"
    events(c.post("/api/turn", data={"text": "這是什麼？"}))
    assert fake.calls[-1]["language"] == "zh"
    assert fake.calls[-1]["history"] > 0  # history kept in the login session
    assert c.post("/api/reset").json() == {"ok": True}
    events(c.post("/api/turn", data={"text": "hi"}))
    assert fake.calls[-1]["history"] == 0
    # errors
    assert c.post("/api/turn", data={}).status_code == 400
    assert c.post("/api/turn", data={"text": "x", "lang": "fr"}).status_code == 400
    assert c.post("/api/turn", data={"text": "x"}, files={"image": ("f.jpg", b"notanimage", "image/jpeg")}).status_code == 400
    assert c.post("/api/turn", files={"audio": ("a.wav", wav_bytes(0.1), "audio/wav")}).status_code == 400
    fake.asr.taigi_available = False
    assert c.post("/api/turn", data={"lang": "nan"}, files={"audio": ("a.wav", wav_bytes(), "audio/wav")}).status_code == 400
