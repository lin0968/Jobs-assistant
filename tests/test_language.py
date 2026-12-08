"""Spoken-language defaults (UI v3): auto speech recognition picks English unless Chinese is clearly more
likely, and the LLM system prompt asks for English when the language is unknown. GPU-free: no models load."""
from __future__ import annotations

import asyncio
import dataclasses
import sys
import types

import pytest

from vv.asr import pick_language
from vv.config import CONFIG
from vv.llm import LANGUAGE_HINT, SYSTEM_PROMPT, UNKNOWN_LANGUAGE_HINT, VisionLLM
import vv.clock as vv_clock  # settings-v4: the prompt ends with the (frozen) Taiwan time context
from datetime import datetime, timezone


@pytest.fixture(autouse=True)
def _frozen_clock(monkeypatch):
    monkeypatch.setattr(vv_clock, "_now", lambda: datetime(2026, 12, 8, 1, 15, tzinfo=timezone.utc))


@pytest.mark.parametrize("probs, zh_min, want", [
    ({"zh": 0.9, "en": 0.05}, 0.5, "zh"),                   # clear Mandarin
    ({"en": 0.9, "zh": 0.05}, 0.5, "en"),                   # clear English
    ({"zh": 0.3, "yue": 0.3, "en": 0.2}, 0.5, "zh"),        # Cantonese label counts as Chinese
    ({"yue": 0.6, "en": 0.1}, 0.5, "zh"),
    ({"zh": 0.3, "en": 0.2, "ja": 0.4}, 0.5, "en"),         # both low -> English
    ({"zh": 0.45, "en": 0.45}, 0.4, "en"),                  # tie -> English
    ({"zh": 0.5, "en": 0.1}, 0.5, "zh"),                    # exactly at the threshold
    ({"zh": 0.5, "en": 0.1}, 0.6, "en"),                    # threshold raised
    ({}, 0.5, "en"),
])
def test_pick_language(probs, zh_min, want):
    assert pick_language(probs, zh_min) == want


def test_threshold_default_in_config():
    field = {f.name: f for f in dataclasses.fields(CONFIG)}["lang_zh_min"]
    assert 0.0 < CONFIG.lang_zh_min <= 1.0 and field.type in (float, "float")


def test_recognizer_auto_mode_uses_config_threshold(monkeypatch):
    """SpeechRecognizer.transcribe (auto) passes Whisper's probabilities and cfg.lang_zh_min to pick_language."""
    import numpy as np

    from vv import asr

    class FakeWhisper:
        def __init__(self, probs):
            self.probs, self.used = probs, None

        def detect_language(self, audio):
            return "zh", 0.0, list(self.probs.items())

        def transcribe(self, audio, language=None, **kw):
            self.used = language
            return [types.SimpleNamespace(text="hi")], None

    monkeypatch.setattr(asr, "to_taiwan", lambda s: s)
    audio = np.zeros(16000, np.float32)
    for zh_min, want in ((0.5, "zh"), (0.9, "en")):
        rec = asr.SpeechRecognizer(dataclasses.replace(CONFIG, lang_zh_min=zh_min))
        rec._model = FakeWhisper({"zh": 0.6, "en": 0.3})
        assert rec.transcribe(audio).language == want
        assert rec._model.used == want


class FakeProcessor:
    """Records the chat messages instead of applying a real template."""

    def __init__(self):
        self.calls: list[tuple[list[dict], dict]] = []

    def apply_chat_template(self, msgs, **kw):
        self.calls.append((msgs, kw))
        return msgs[0]["content"][0]["text"]


def make_llm() -> tuple[VisionLLM, FakeProcessor]:
    llm = VisionLLM(CONFIG)
    llm._processor = FakeProcessor()
    return llm, llm._processor


@pytest.mark.parametrize("language", [None, "", "xx"])
def test_unknown_language_prompt_says_english_if_unclear(language):
    llm, _ = make_llm()
    system = llm.build_prompt("hi", [], False, language)
    assert system == SYSTEM_PROMPT + UNKNOWN_LANGUAGE_HINT + vv_clock.time_context()
    assert "reply in the user's language" in system.lower()
    assert "if the language is unclear, reply in English" in system
    assert "Traditional Chinese" in system and "台灣用語" in system  # the Chinese rule stays


def test_known_language_prompts():
    llm, _ = make_llm()
    en = llm.build_prompt("hi", [], False, "en")
    assert en.endswith(LANGUAGE_HINT["en"] + vv_clock.time_context()) and "reply in English" in en and UNKNOWN_LANGUAGE_HINT not in en
    zh = llm.build_prompt("你好", [], True, "zh")
    assert zh.endswith(LANGUAGE_HINT["zh"] + vv_clock.time_context()) and "Traditional Chinese (Taiwan usage)" in zh
    nan = llm.build_prompt("汝好", [], False, "nan")
    assert nan.endswith(LANGUAGE_HINT["nan"] + vv_clock.time_context()) and "Reply in Mandarin" in nan
    assert UNKNOWN_LANGUAGE_HINT not in zh + nan


def test_complete_is_text_only_greedy_and_without_thinking(monkeypatch):
    llm, proc = make_llm()
    seen = {}

    class FakeParams:
        def __init__(self, **kw):
            seen["params"] = kw

    class FakeEngine:
        async def generate(self, prompt, params, request_id):
            seen["prompt"] = prompt
            for text in ("  mu", "  music\n"):
                yield types.SimpleNamespace(outputs=[types.SimpleNamespace(text=text)])

    monkeypatch.setitem(sys.modules, "vllm", types.SimpleNamespace(SamplingParams=FakeParams))
    llm._engine = FakeEngine()
    out = asyncio.run(llm.complete("Classify.", "play yellow", max_tokens=8))
    assert out == "music"
    assert seen["params"]["temperature"] == 0 and seen["params"]["max_tokens"] == 8
    assert set(seen["prompt"]) == {"prompt"}  # no multi_modal_data
    msgs, kw = proc.calls[-1]
    assert [m["role"] for m in msgs] == ["system", "user"]
    assert msgs[1]["content"] == [{"type": "text", "text": "play yellow"}]
    assert kw["enable_thinking"] is False and kw["add_generation_prompt"] is True
