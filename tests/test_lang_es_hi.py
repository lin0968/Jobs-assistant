"""Spanish (es) and Hindi (hi): ASR language choice, reply-language instruction, voice selection / text-only
fallback. Fake models only."""
from __future__ import annotations

import dataclasses
import sys
import types
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vv import asr, tts  # noqa: E402
from vv.asr import pick_language  # noqa: E402
from vv.config import CONFIG  # noqa: E402
from vv.llm import LANGUAGE_HINT, UNKNOWN_LANGUAGE_HINT, reply_language_instruction  # noqa: E402

EXTRA = ("es", "hi")


@pytest.mark.parametrize("probs,want", [
    ({"es": 0.9, "en": 0.05}, "es"),
    ({"hi": 0.8, "en": 0.1, "ur": 0.05}, "hi"),
    ({"es": 0.4, "en": 0.3, "pt": 0.3}, "en"),       # unclear -> English
    ({"hi": 0.45, "ur": 0.45}, "en"),                 # below extra_min -> English
    ({"zh": 0.6, "en": 0.3}, "zh"),                   # Mandarin rule unchanged
    ({"zh": 0.3, "yue": 0.3, "es": 0.35}, "zh"),      # zh+yue reaches zh_min first
    ({"en": 0.9}, "en"),
    ({"es": 0.55, "en": 0.6}, "en"),                  # must beat English
])
def test_pick_language_with_extra(probs, want):
    assert pick_language(probs, 0.5, EXTRA, 0.5) == want


def test_pick_language_without_extra_is_old_behaviour():
    assert pick_language({"es": 0.99}, 0.5) == "en"
    assert pick_language({"hi": 0.99}, 0.5, (), 0.5) == "en"


def test_config_defaults():
    assert CONFIG.lang_auto_extra == ("es", "hi") and 0 < CONFIG.lang_extra_min <= 1
    assert CONFIG.tts_es_voice == -1 and CONFIG.tts_hi_voice == -1  # text-only unless configured
    assert set(asr.LANGUAGES) >= {"zh", "en", "nan", "es", "hi"}


class FakeWhisper:
    def __init__(self, probs):
        self.probs, self.used, self.prompt = probs, None, "unset"

    def detect_language(self, audio):
        return "x", 0.0, list(self.probs.items())

    def transcribe(self, audio, language=None, initial_prompt=None, **kw):
        self.used, self.prompt = language, initial_prompt
        return [types.SimpleNamespace(text="hola")], None


@pytest.mark.parametrize("manual", ["es", "hi"])
def test_manual_es_hi_skip_detection(manual):
    rec = asr.SpeechRecognizer(CONFIG)
    rec._model = FakeWhisper({"en": 1.0})
    tr = rec.transcribe(np.zeros(16000, np.float32), manual)
    assert tr.language == manual and rec._model.used == manual and rec._model.prompt is None


def test_auto_detects_es_and_respects_config():
    audio = np.zeros(16000, np.float32)
    rec = asr.SpeechRecognizer(CONFIG)
    rec._model = FakeWhisper({"es": 0.9, "en": 0.05})
    assert rec.transcribe(audio).language == "es"
    off = asr.SpeechRecognizer(dataclasses.replace(CONFIG, lang_auto_extra=()))
    off._model = FakeWhisper({"es": 0.9, "en": 0.05})
    assert off.transcribe(audio).language == "en"


def test_reply_language_instruction():
    assert "Spanish" in reply_language_instruction("es")
    assert "Hindi" in reply_language_instruction("hi") and "Devanagari" in reply_language_instruction("hi")
    for lang in ("en", "zh", "nan"):
        assert reply_language_instruction(lang) == LANGUAGE_HINT[lang]
    assert reply_language_instruction(None) == UNKNOWN_LANGUAGE_HINT
    assert reply_language_instruction("xx") == UNKNOWN_LANGUAGE_HINT


def test_build_prompt_uses_instruction():
    from vv.llm import VisionLLM

    llm = VisionLLM(CONFIG)
    llm._processor = types.SimpleNamespace(apply_chat_template=lambda msgs, **kw: msgs[0]["content"][0]["text"])
    assert LANGUAGE_HINT["hi"] in llm.build_prompt("नमस्ते", [], False, "hi")
    assert LANGUAGE_HINT["es"] in llm.build_prompt("hola", [], False, "es")


def test_voice_for():
    assert tts.voice_for("en") == "en" and tts.voice_for("zh") == "zh" and tts.voice_for("nan") == "zh"
    assert tts.voice_for(None) == "auto"
    assert tts.voice_for("es") is None and tts.voice_for("hi") is None  # no voice installed -> text only
    cfg = dataclasses.replace(CONFIG, tts_es_voice=28, tts_hi_voice=31)
    assert tts.voice_for("es", cfg, multilang_loaded=True) == "es"
    assert tts.voice_for("hi", cfg, multilang_loaded=False) is None


class FakeEngine:
    sample_rate = 24000

    def __init__(self):
        self.calls = []

    def generate(self, text, sid=0, speed=1.0):
        self.calls.append((text, sid))
        return types.SimpleNamespace(samples=[0.1] * 10, sample_rate=self.sample_rate)


def make_synth(cfg=CONFIG, ml=False):
    s = tts.SpeechSynthesizer(cfg)
    s._tts, s._en = FakeEngine(), FakeEngine()
    s._ml = FakeEngine() if ml else None
    return s


def test_text_only_fallback_without_voice():
    s = make_synth()
    assert not s.can_speak("es") and not s.can_speak("hi") and s.can_speak("en") and s.can_speak("zh")
    for text, lang in (("Hola, ¿qué tal?", "es"), ("नमस्ते, आप कैसे हैं?", "hi"), ("नमस्ते", None)):
        samples, _ = s.synth(text, english=True, language=lang)
        assert len(samples) == 0
    assert not s._tts.calls and not s._en.calls


def test_multilang_voice_when_configured():
    s = make_synth(dataclasses.replace(CONFIG, tts_es_voice=28, tts_hi_voice=31), ml=True)
    assert s.synth("Hola amigo.", language="es")[0].size == 10
    assert s.synth("नमस्ते।", language="hi")[0].size == 10
    assert [sid for _, sid in s._ml.calls] == [28, 31]


def test_english_and_chinese_voice_unchanged():
    s = make_synth()
    s.synth("Hello there.", english=True)
    s.synth("你好。", english=False)
    assert len(s._en.calls) == 1 and len(s._tts.calls) == 1
