"""Music over HTTP (UI v3, docs/UI_V3_CONTRACTS.md): POST /api/music/search and the "music" event in the
/api/turn stream, with the fake provider (no network). GPU-free.

PENDING on the lead's wiring in vv/server.py: every test here is skipped until POST /api/music/search exists
(the same change adds the /api/turn music branch, S.music and the /api/health "music" flag).
"""
import dataclasses
import json
import logging

import numpy as np
import pytest
from conftest import FakeAssistant, login, wav_bytes

import vv.server as server
from vv.asr import Transcript
from vv.config import CONFIG
from vv.pipeline import Event

music = pytest.importorskip("vv.music")
MusicService, FakeProvider = music.MusicService, music.FakeProvider

pytestmark = pytest.mark.skipif(
    not any(getattr(r, "path", "") == "/api/music/search" for r in server.app.routes),
    reason="PENDING: /api/music/search and the /api/turn music branch are not wired in vv/server.py yet")

PLAY = "play Yellow by Coldplay"
SEARCH_PREFIX = "https://www.youtube.com/results?search_query="
RESULT_KEYS = {"id", "title", "channel", "duration_s", "thumb", "url"}


class MusicFake(FakeAssistant):
    """conftest's fake plus say() and complete(), as in vv.pipeline.Assistant."""

    def __init__(self, heard="hello"):
        super().__init__()
        self.heard = heard
        self.said: list[tuple[str, str]] = []
        self.completions = 0

    async def transcribe(self, pcm, language=None):
        return Transcript(self.heard, language or "en", len(pcm) / 16000, 0.01)

    async def say(self, text, language, speak=True, t0=None):
        self.said.append((text, language))
        yield Event("text", text=text)
        if speak:
            yield Event("audio", audio=np.zeros(2400, np.float32), sample_rate=24000)
        yield Event("done", text=text, timings={"first_token_s": 0.01, "total_s": 0.02})

    async def complete(self, system, user, max_tokens=32):
        self.completions += 1
        return '{"music": false, "query": ""}'


@pytest.fixture
def mc(app_client, monkeypatch):
    """app_client with the music fake assistant and a fake-provider music service; logged in as alice."""
    fake = MusicFake()
    monkeypatch.setattr(server.S, "assistant", fake)
    monkeypatch.setattr(server.S, "music", MusicService(FakeProvider()), raising=False)
    app_client.fake = fake
    login(app_client)
    return app_client


def events(resp):
    assert resp.status_code == 200, resp.text
    return [json.loads(line) for line in resp.text.splitlines() if line.strip()]


def check_shape(obj, status):
    assert obj["status"] == status, obj
    assert obj["search_url"].startswith(SEARCH_PREFIX)
    assert obj["lang"] in ("en", "zh")
    assert isinstance(obj["query"], str) and obj["query"]
    if status != "ok":
        assert obj["results"] == []
        return
    assert 1 <= len(obj["results"]) <= 3
    for r in obj["results"]:
        assert set(r) == RESULT_KEYS, r
        assert len(r["id"]) == 11
        assert r["thumb"].startswith(f"https://i.ytimg.com/vi/{r['id']}/")
        assert r["url"] == f"https://www.youtube.com/watch?v={r['id']}"
        assert r["duration_s"] is None or isinstance(r["duration_s"], int)


# ---------------------------------------------------------------- POST /api/music/search

def test_search_needs_session_and_same_origin(app_client, monkeypatch):
    monkeypatch.setattr(server.S, "music", MusicService(FakeProvider()), raising=False)
    assert app_client.post("/api/music/search", json={"query": "yellow coldplay", "lang": "en"}).status_code == 401
    login(app_client)
    r = app_client.post("/api/music/search", json={"query": "yellow coldplay", "lang": "en"},
                        headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_search_ok_shape(mc):
    r = mc.post("/api/music/search", json={"query": "yellow coldplay", "lang": "en"})
    assert r.status_code == 200, r.text
    body = r.json()
    check_shape(body, "ok")
    assert "say" not in body
    assert "coldplay" in body["query"].lower()


@pytest.mark.parametrize("body", [{"query": "", "lang": "en"}, {"query": "   ", "lang": "en"}, {"lang": "en"},
                                  {"query": "x" * 300, "lang": "en"}, {"query": 5, "lang": "en"}])
def test_search_validates_query(mc, body):
    assert mc.post("/api/music/search", json=body).status_code == 400


def test_search_bad_json(mc):
    r = mc.post("/api/music/search", content=b"not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 400


def test_search_no_key(mc, monkeypatch):
    monkeypatch.setattr(server.S, "music", MusicService(None))
    r = mc.post("/api/music/search", json={"query": "yellow coldplay", "lang": "en"})
    assert r.status_code == 200, r.text
    check_shape(r.json(), "no_key")


def test_search_rate_limited(mc, monkeypatch):
    cfg = dataclasses.replace(CONFIG, music_rate_per_hour=1)
    monkeypatch.setattr(server.S, "music", MusicService(FakeProvider(), cfg))
    assert mc.post("/api/music/search", json={"query": "yellow coldplay", "lang": "en"}).json()["status"] == "ok"
    body = mc.post("/api/music/search", json={"query": "fix you coldplay", "lang": "en"}).json()
    check_shape(body, "rate_limited")


def test_search_does_not_log_query(mc, caplog):
    caplog.set_level(logging.DEBUG)
    mc.post("/api/music/search", json={"query": "zebra-lullaby-xyz", "lang": "en"})
    assert "zebra" not in caplog.text.lower()


# ---------------------------------------------------------------- /api/turn

def test_turn_typed_music_request(mc):
    ev = events(mc.post("/api/turn", data={"text": PLAY, "speak": "1"}))
    kinds = [e["type"] for e in ev]
    assert kinds[0] == "music", kinds
    m = ev[0]
    check_shape(m, "ok")
    assert m["lang"] == "en" and m["say"]
    assert "".join(e["text"] for e in ev if e["type"] == "delta") == m["say"]
    assert "audio" in kinds and kinds[-1] == "done" and ev[-1]["text"] == m["say"]
    assert "error" not in kinds
    assert mc.fake.calls == []  # the vision LLM was not asked
    assert mc.fake.said == [(m["say"], "en")]


def test_turn_chinese_music_request(mc):
    ev = events(mc.post("/api/turn", data={"text": "播放周杰倫的晴天", "speak": "0"}))
    assert ev[0]["type"] == "music" and ev[0]["lang"] == "zh", ev[0]
    assert ev[-1]["type"] == "done" and ev[-1]["text"] == ev[0]["say"]


def test_turn_non_music_text(mc):
    ev = events(mc.post("/api/turn", data={"text": "what do you see?", "speak": "0"}))
    kinds = [e["type"] for e in ev]
    assert "music" not in kinds and kinds[-1] == "done"
    assert len(mc.fake.calls) == 1 and mc.fake.said == []


def test_turn_voice_music_request(mc):
    mc.fake.heard = "Play Yellow by Coldplay"
    ev = events(mc.post("/api/turn", data={"lang": "en", "speak": "0"},
                        files={"audio": ("a.wav", wav_bytes(), "audio/wav")}))
    assert [e["type"] for e in ev[:2]] == ["transcript", "music"], ev[:2]
    assert ev[1]["status"] == "ok" and ev[-1]["text"] == ev[1]["say"]


def test_turn_no_key(mc, monkeypatch):
    monkeypatch.setattr(server.S, "music", MusicService(None))
    ev = events(mc.post("/api/turn", data={"text": PLAY, "speak": "0"}))
    check_shape(ev[0], "no_key")
    assert ev[0]["say"] and ev[-1]["type"] == "done" and ev[-1]["text"] == ev[0]["say"]


def test_turn_rate_limited(mc, monkeypatch):
    cfg = dataclasses.replace(CONFIG, music_rate_per_hour=1)
    monkeypatch.setattr(server.S, "music", MusicService(FakeProvider(), cfg))
    assert events(mc.post("/api/turn", data={"text": PLAY, "speak": "0"}))[0]["status"] == "ok"
    ev = events(mc.post("/api/turn", data={"text": "play Fix You by Coldplay", "speak": "0"}))
    check_shape(ev[0], "rate_limited")
    assert ev[-1]["text"] == ev[0]["say"]


# ---------------------------------------------------------------- /api/health

def test_health_has_music_flag(mc, monkeypatch):
    h = mc.get("/api/health").json()
    assert h["music"] is True
    monkeypatch.setattr(server.S, "music", MusicService(None))
    assert isinstance(mc.get("/api/health").json()["music"], bool)
