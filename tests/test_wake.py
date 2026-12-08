"""Wake-word spotter (vv/wake.py): tokenization, WS control messages, detection on synthesized clips.

Needs the KWS model (scripts/download_models.py kws) and the Melo lexicon; detection tests also need Kokoro
(clips are synthesized in memory, never written). Skips cleanly when a model is missing.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from vv.config import CONFIG  # noqa: E402

pytestmark = pytest.mark.skipif(
    not (CONFIG.kws_path / "tokens.txt").is_file() or not (CONFIG.tts_melo_path / "lexicon.txt").is_file(),
    reason="wake-word model or Melo lexicon missing (set VV_MODELS_DIR)")

from vv import wake  # noqa: E402


def test_tokenize_english():
    assert wake.tokenize("Hey Jarvis") == ["HH", "EY1", "JH", "AA1", "R", "V", "AH0", "S"]
    assert wake.tokenize("hey jarvis, next song")[-3:] == ["S", "AO1", "NG"]


def test_tokenize_chinese_traditional_and_simplified():
    toks = ["j", "iǎ", "w", "éi", "s", "ī"]
    assert wake.tokenize("賈維斯") == toks
    assert wake.tokenize("贾维斯") == toks
    assert wake.tokenize("嘿 賈維斯") == ["h", "ēi"] + toks
    # model's own keyword examples
    assert wake.tokenize("周望军") == "zh ōu w àng j ūn".split()
    assert wake.tokenize("蒋友伯") == "j iǎng y ǒu b ó".split()
    assert wake.tokenize("女兒") == ["n", "ǚ", "ér"]
    assert wake.tokenize("假的") == ["j", "iǎ", "d", "e"]   # neutral tone


def test_tokenize_mixed_and_unknown():
    assert wake.tokenize("Hey 賈維斯")[:2] == ["HH", "EY1"]
    for bad in ["Xqzzyv", "賈維斯 😀", "", "   ", "<script>"]:
        with pytest.raises(ValueError):
            wake.tokenize(bad)


def test_parse_control():
    m = wake.parse_control(json.dumps({"type": "start", "phrases": ["Hey Jarvis"], "busy": True}))
    assert m == {"type": "start", "phrases": ["Hey Jarvis"], "busy": True}
    assert wake.parse_control('{"type":"start"}')["phrases"] == wake.DEFAULT_WAKE_WORDS
    assert wake.parse_control('{"type":"busy","busy":false}') == {"type": "busy", "busy": False}
    assert wake.parse_control('{"type":"stop"}') == {"type": "stop"}
    bad = ["not json", "[]", '{"type":"x"}', '{"type":"busy"}', '{"type":"busy","busy":"yes"}',
           '{"type":"start","busy":1}', '{"type":"start","phrases":[]}', '{"type":"start","phrases":"Hey"}',
           json.dumps({"type": "start", "phrases": ["Hey Jarvis"] * 6}),
           json.dumps({"type": "start", "phrases": ["hey " * 10]}),
           json.dumps({"type": "start", "phrases": ["Qqqzzx"]}), "x" * 3000]
    for b in bad:
        with pytest.raises(ValueError):
            wake.parse_control(b)
    assert wake.MAX_FRAME_BYTES == 32000


def test_session_basics():
    sp = wake.WakeSpotter()
    assert sp.available
    s = sp.make_session(busy=True)
    assert s.accept(b"") == []
    assert s.accept(bytes(3200)) == []
    with pytest.raises(ValueError):
        s.accept(bytes(wake.MAX_FRAME_BYTES + 2))
    with pytest.raises(ValueError):
        s.accept(bytes(3))
    s.set_busy(False)
    s.reset()
    s.close()
    with pytest.raises(RuntimeError):
        s.accept(bytes(3200))
    with pytest.raises(ValueError):
        sp.make_session(["Hey Jarvis"] * 6)


# ----------------------------------------------------------------------------------------------- detection
@pytest.fixture(scope="module")
def tts(tmp_path_factory):
    if not (CONFIG.tts_kokoro_path / "model.onnx").is_file():
        pytest.skip("Kokoro model missing")
    import wake_measure
    return wake_measure.load_kokoro(tmp_path_factory.mktemp("kokoro"), threads=4)


def _detect(tts, text, sid, busy=False, threshold=None, music_db=None):
    import wake_measure as wm
    x = wm.speak(tts, text, sid)
    music = wm.synth_music(len(x) / wm.SR + 2) if music_db is not None else None
    sp = wake.WakeSpotter() if threshold is None else wake.WakeSpotter(threshold, threshold)
    return wm.run_clip(sp.make_session(busy=busy), wm.mix(x, music, music_db))


def test_detects_hey_jarvis_english(tts):
    assert _detect(tts, "Hey Jarvis", 0)
    assert _detect(tts, "Hey Jarvis, next song.", 0, busy=True)


def test_detects_jarvis_chinese(tts):
    assert _detect(tts, "贾维斯", 3)
    assert _detect(tts, "嘿，贾维斯", 60)


def test_normal_speech_not_detected(tts):
    for text, sid in [("The customer service team will call you back tomorrow.", 0),
                      ("Travis said the jazz band plays on Friday night.", 1),
                      ("这是假的，你不要相信。", 3), ("我们要维持现在的速度。", 60)]:
        assert _detect(tts, text, sid) == [], text
        assert _detect(tts, text, sid, busy=True, music_db=5.0) == [], text


def test_busy_threshold_is_stricter(tts):
    assert CONFIG.wake_threshold_busy > CONFIG.wake_threshold
    sp = wake.WakeSpotter()
    s = sp.make_session(busy=False)
    assert "#%g" % CONFIG.wake_threshold in s._stream_keywords
    s.set_busy(True)
    assert "#%g" % CONFIG.wake_threshold_busy in s._stream_keywords
    # an extreme threshold rejects even a clean wake word that the normal threshold accepts
    assert _detect(tts, "Hey Jarvis", 2)
    assert not _detect(tts, "Hey Jarvis", 2, threshold=0.99)
