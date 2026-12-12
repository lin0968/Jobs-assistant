"""vv/metrics.py: content-free turn-log fields and wake counters."""
from __future__ import annotations

from vv import metrics as X


def test_audio_fmt():
    assert X.audio_fmt(None, None) == "none"
    assert X.audio_fmt("audio/webm;codecs=opus", b"\x1aE\xdf\xa3....") == "webm"
    assert X.audio_fmt("application/octet-stream", b"RIFF....WAVE") == "wav"
    assert X.audio_fmt("audio/mp4", b"\x00\x00\x00\x18ftypmp42") == "mp4"
    assert X.audio_fmt("audio/ogg", b"zzzz") == "ogg"
    assert X.audio_fmt("text/plain", b"zzzz") == "other"


def test_client_kind():
    assert X.client_kind("Mozilla/5.0 (X11; Linux x86_64) Chrome/120") == "web"
    assert X.client_kind("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) Mobile/15E148") == "mobile"
    assert X.client_kind("Mozilla/5.0 Chrome/120 Electron/30.0.0") == "desktop"
    assert X.client_kind("anything", "Mobile") == "mobile"
    assert X.client_kind(None, "evil") == "web"


def test_turn_fields_and_format():
    f = X.turn_fields({"first_token_s": 0.5, "first_audio_s": 1.234}, 0.456, "webm", "web", True)
    assert f == {"asr_s": 0.46, "tts_first_s": 0.73, "audio_fmt": "webm", "client": "web", "music": 1}
    assert X.turn_fields({"tts_first_s": 0.3}, 0.1, "wav", "mobile", False)["tts_first_s"] == 0.3
    g = X.turn_fields({}, None, "none", "bogus", False)
    assert X.format_fields(g) == "asr_s=- tts_first_s=- audio_fmt=none client=web music=0"


def test_wake_counters():
    t = [1000.0]
    w = X.WakeCounters(clock=lambda: t[0])
    w.detection(1)
    t[0] += 1.0
    assert w.stop(1) is True            # stop within 2 s: likely false trigger
    w.detection(1)
    t[0] += 5.0
    assert w.stop(1) is False
    w.detection(2)
    t[0] += 1.5
    w.utterance(2)
    snap = w.snapshot()
    assert snap == {"detections_1h": 3, "detections_24h": 3, "quick_stops_1h": 1, "quick_stops_24h": 1,
                    "to_utterance_p50_s": 1.5}
    t[0] += 2 * 3600
    assert w.snapshot()["detections_1h"] == 0 and w.snapshot()["detections_24h"] == 3
    t[0] += 25 * 3600
    assert w.snapshot()["detections_24h"] == 0
