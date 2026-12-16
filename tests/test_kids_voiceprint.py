"""Voiceprint for Kids mode (vv/kids/voiceprint.py).

Most tests use a fake embedding (band energies of tones) and need no model. The last ones use the real model and
Kokoro voices when both files are in VV_MODELS_DIR (download_models.py voiceprint, tts); nothing is written to disk.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from vv.config import CONFIG  # noqa: E402
from vv.kids import voiceprint as V  # noqa: E402

SR = V.SAMPLE_RATE


def tone(freq: float, seconds: float = 2.0, level: float = 0.2) -> np.ndarray:
    return (level * np.sin(2 * np.pi * freq * np.arange(int(seconds * SR)) / SR)).astype(np.float32)


def quiet(seconds: float, level: float = 0.0) -> np.ndarray:
    return np.random.default_rng(0).normal(0, level or 1e-5, int(seconds * SR)).astype(np.float32)


class Fake(V.VoicePrints):
    """'Voice' = share of the energy in 16 bands of 100 Hz."""
    calls = 0

    @property
    def available(self) -> bool:
        return True

    def _compute(self, speech):
        self.calls += 1
        p = np.abs(np.fft.rfft(speech, SR))[:1600] ** 2
        return np.sqrt(p.reshape(16, 100).sum(axis=1) / p.sum())


@pytest.fixture
def prints(tmp_path):
    return Fake(tmp_path)


# ------------------------------------------------------------------------------------------ speech, embed
def test_speech_only_drops_silence_and_needs_enough_speech():
    s = V.speech_only(np.concatenate([quiet(2), tone(300, 1.5), quiet(3)]))
    assert 1.5 <= s.size / SR <= 1.8
    assert V.speech_only(np.concatenate([quiet(2), tone(300, 0.8), quiet(3)])) is None
    for bad in (quiet(5), np.zeros(0), np.zeros(5 * SR), tone(300, 2, level=0.001), np.full(3 * SR, np.nan)):
        assert V.speech_only(bad) is None
    assert V.speech_only(tone(300, 30)).size == V.MAX_SPEECH_S * SR


def test_speech_only_copes_with_noise_clicks_and_int16():
    noise = quiet(6, 0.02)
    noise[SR:SR + int(1.5 * SR)] += tone(300, 1.5)
    assert 1.4 <= V.speech_only(noise).size / SR <= 2.2            # steady noise is not speech
    click = np.concatenate([tone(300, 1.5, 0.05), quiet(1)])
    click[-SR // 2] = 1.0                                          # one loud click does not hide the speech
    assert V.speech_only(click) is not None
    a, b = V.speech_only(tone(300)), V.speech_only((tone(300) * 32767).astype(np.int16))
    assert np.allclose(a, b, atol=1e-3)


def test_embed_is_a_unit_float32_vector(prints):
    v = prints.embed(tone(300))
    assert v.dtype == np.float32 and v.shape == (16,) and abs(np.linalg.norm(v) - 1) < 1e-5
    assert prints.embed(tone(300, 0.5)) is None


# ------------------------------------------------------------------------------------------ enrol, match
def test_enroll_averages_three_clips(prints):
    v = prints.enroll([tone(300), tone(310), tone(320)])
    assert abs(np.linalg.norm(v) - 1) < 1e-5 and v.dtype == np.float32
    assert json.loads(json.dumps(v.tolist()))                      # storable as it is


@pytest.mark.parametrize("clips, code, clip", [
    ([tone(300)] * 2, "clips", None), ([], "clips", None), ([tone(300)] * 4, "clips", None),
    ([tone(300), tone(300, 0.4), tone(300)], "short", 1), ([tone(300), tone(300), quiet(3)], "short", 2),
    ([tone(300), tone(300), tone(900)], "different", None)])
def test_enroll_refuses_bad_clips_with_a_reason(prints, clips, code, clip):
    with pytest.raises(ValueError) as e:                           # EnrollError is a ValueError
        prints.enroll(clips)
    assert (e.value.code, e.value.clip) == (code, clip)
    assert str(e.value) == V._MESSAGES[code] and any("一" <= c <= "鿿" for c in str(e.value))


def test_match_best_child_over_the_threshold(prints):
    kids = {"emma": prints.enroll([tone(300)] * 3).tolist(), "leo": prints.enroll([tone(900)] * 3)}   # list or array
    assert prints.match(tone(305), kids) == ("emma", 1.0)
    assert prints.match(tone(905), kids)[0] == "leo"
    assert prints.match(tone(1500), kids) is None                  # somebody else
    assert prints.match(tone(300, 0.6), kids) is None              # too short


def test_match_needs_a_clear_lead_over_the_second_child(prints):
    both = tone(300) + tone(900)
    kids = {"emma": prints.embed(tone(300)), "leo": prints.embed(tone(900))}
    assert prints.match(both, {"emma": kids["emma"]})[0] == "emma"
    assert prints.match(both, kids) is None


def test_match_ignores_missing_and_foreign_vectors(prints):
    assert prints.match(tone(300), {}) is None and prints.match(tone(300), {"a": None, "b": [], "c": [0.0] * 16}) is None
    assert prints.calls == 0                                       # nobody enrolled: no work at all
    assert prints.match(tone(300), {"old": [1.0] * 8}) is None     # vector of another model
    assert prints.match(tone(300), {"old": [1.0] * 8, "nan": [float("nan")] * 16, "emma": prints.embed(tone(300))})[0] == "emma"


# ------------------------------------------------------------------------------------------ model file
def test_without_the_model_everything_stays_quiet(tmp_path):
    vp = V.VoicePrints(tmp_path)
    assert vp.available is False and vp.embed(tone(300)) is None
    assert vp.match(tone(300), {"emma": [1.0] * 192}) is None
    with pytest.raises(V.EnrollError) as e:
        vp.enroll([tone(300)] * 3)
    assert e.value.code == "unavailable"
    vp.path.parent.mkdir()
    vp.path.write_bytes(b"half a download")                        # not the pinned size
    assert vp.available is False


def test_a_model_that_cannot_be_loaded_switches_the_feature_off(tmp_path, monkeypatch):
    vp = V.VoicePrints(tmp_path)
    vp.path.parent.mkdir()
    with open(vp.path, "wb") as f:
        f.truncate(V.MODEL_SIZE)
    monkeypatch.setitem(sys.modules, "sherpa_onnx", None)          # import fails
    assert vp.available is True
    assert vp.match(tone(300), {"emma": [1.0] * 192}) is None and vp.available is False
    vp._broken = False
    with pytest.raises(V.EnrollError) as e:
        vp.enroll([tone(300)] * 3)
    assert e.value.code == "unavailable"


def test_download_entry_matches_the_module_and_is_optional(tmp_path):
    import download_models as dm
    assert dm.voiceprint_path() == V.VoicePrints(CONFIG.models_dir).path
    assert dm.VOICEPRINT_SIZE == V.MODEL_SIZE and len(dm.VOICEPRINT_SHA256) == 64

    def check(*which):
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "download_models.py"), "--check", *which], timeout=60,
                              env={**os.environ, "VV_MODELS_DIR": str(tmp_path)}, capture_output=True, text=True)
    r = check("voiceprint")
    assert r.returncode == 1 and r.stdout.strip() == "models missing: voiceprint"
    assert "voiceprint" not in check().stdout                      # not in the default set
    p = tmp_path / "voiceprint" / V.MODEL
    p.parent.mkdir()
    with open(p, "wb") as f:
        f.truncate(V.MODEL_SIZE)
    assert check("voiceprint").returncode == 0


# ------------------------------------------------------------------------------------------ real model
@pytest.fixture(scope="module")
def voices(tmp_path_factory):
    """(VoicePrints, speak(voice, text, f)); f > 1 = child-like: pitch and formants up by f, same tempo."""
    vp = V.VoicePrints(CONFIG.models_dir)
    if not vp.available or not (CONFIG.tts_kokoro_path / "model.onnx").is_file():
        pytest.skip("voiceprint or Kokoro model missing (set VV_MODELS_DIR)")
    pytest.importorskip("sherpa_onnx")
    import wake_measure
    tts = wake_measure.load_kokoro(tmp_path_factory.mktemp("kokoro"), threads=2)

    def speak(voice: int, text: str, f: float = 1.0) -> np.ndarray:
        a = tts.generate(text, sid=voice, speed=1 / f)
        x = np.asarray(a.samples, dtype=np.float32)
        return np.interp(np.arange(0, x.size, f * a.sample_rate / SR), np.arange(x.size), x).astype(np.float32)
    return vp, speak


def test_real_model_recognises_the_child_and_not_the_adult(voices):
    vp, speak = voices
    say = ["你好，我想画一只可爱的小猫咪。", "我最喜欢画画，也喜欢唱歌。", "今天天气很好，我们一起去公园玩吧。"]
    emma = vp.enroll([speak(6, s, 1.3) for s in say])
    assert emma.shape == (192,)
    test = "我想要画一只大恐龙和一棵树。"
    child, adult = speak(6, test, 1.3), speak(6, test)             # the adult has the same voice, only lower
    assert vp.match(child, {"emma": emma})[0] == "emma"
    assert vp.match(adult, {"emma": emma}) is None
    assert vp.match(speak(60, test), {"emma": emma}) is None
    with pytest.raises(V.EnrollError) as e:
        vp.enroll([child, adult, speak(60, test)])
    assert e.value.code == "different"

    out: list = []                                                 # several threads share one extractor
    ts = [threading.Thread(target=lambda: out.append(vp.embed(child))) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(out) == 4 and all(np.allclose(v, out[0], atol=1e-5) for v in out)
