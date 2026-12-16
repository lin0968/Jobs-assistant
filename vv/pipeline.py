"""One voice turn: audio (+ optional current frame) -> transcript -> LLM reply -> spoken audio.

Yields events as they become available, so the page can show the transcript and start playing the first
sentence while the rest of the reply is still being generated. Nothing is stored; the caller owns history.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import AsyncIterator

import numpy as np
from PIL import Image

from .asr import SpeechRecognizer
from .config import CONFIG, Config
from .llm import Turn, make_llm
from .tts import SpeechSynthesizer, has_chinese, split_sentences


@dataclass
class Event:
    kind: str  # "transcript" | "text" | "audio" | "done" | "error"
    text: str = ""
    audio: np.ndarray | None = None
    sample_rate: int = 0
    timings: dict = field(default_factory=dict)


class Assistant:
    def __init__(self, cfg: Config = CONFIG):
        self.cfg = cfg
        self.asr = SpeechRecognizer(cfg)
        self.llm = make_llm(cfg)  # local vLLM or a remote OpenAI-compatible server
        self.tts = SpeechSynthesizer(cfg)
        # One GPU, one user at a time for ASR (CTranslate2 model is not shared across threads here).
        self._asr_lock = asyncio.Lock()

    def start(self) -> None:
        self.llm.start()
        self.asr.start()
        self.tts.start()

    def shutdown(self) -> None:
        self.tts.shutdown()
        self.asr.shutdown()
        self.llm.shutdown()

    async def transcribe(self, audio: np.ndarray, language: str | None = None, hint: str = ""):
        async with self._asr_lock:
            return await asyncio.to_thread(self.asr.transcribe, audio, language, hint)

    async def reply(self, text: str, image: Image.Image | None, history: list[Turn],
                    speak: bool = True, t0: float | None = None,
                    language: str | None = None, memory: str = "") -> AsyncIterator[Event]:
        """Stream the LLM reply; synthesize each finished sentence while generation continues."""
        t0 = t0 or time.perf_counter()
        timings: dict = {}
        full, pending = "", ""
        tts_tasks: list[asyncio.Task] = []
        next_to_emit = 0
        # Voice for the whole reply: English (Kokoro) when the user spoke English; Chinese/mixed (MeloTTS)
        # when they spoke Mandarin; for typed input, decided by the first sentence of the reply.
        english: bool | None = {"en": True, "zh": False, "nan": False}.get(language or "")
        voice_ok = self._can_speak(language)  # no es/hi voice installed -> text-only reply


        def speak_sentence(sent: str) -> None:
            nonlocal english
            if not voice_ok:
                return
            if english is None:
                english = not has_chinese(sent)
            tts_tasks.append(asyncio.create_task(asyncio.to_thread(self._synth, sent, english, language)))

        async def drain(block: bool):
            nonlocal next_to_emit
            while next_to_emit < len(tts_tasks):
                task = tts_tasks[next_to_emit]
                if not block and not task.done():
                    return
                samples, sr = await task
                next_to_emit += 1
                if "first_audio_s" not in timings:
                    timings["first_audio_s"] = time.perf_counter() - t0
                yield Event("audio", audio=samples, sample_rate=sr)

        async for delta in self.llm.stream(text, image, history, language,
                                           **({"memory": memory} if memory else {})):
            if "first_token_s" not in timings:
                timings["first_token_s"] = time.perf_counter() - t0
            full += delta
            pending += delta
            yield Event("text", text=delta)
            if speak:
                sents = split_sentences(pending)
                # all but the last piece are complete sentences (the last may still be growing)
                if len(sents) > 1:
                    for s in sents[:-1]:
                        speak_sentence(s)
                    pending = sents[-1]
                async for ev in drain(block=False):
                    yield ev
        timings["llm_done_s"] = time.perf_counter() - t0
        if speak and pending.strip():
            speak_sentence(pending)
        if speak:
            async for ev in drain(block=True):
                yield ev
        timings["total_s"] = time.perf_counter() - t0
        yield Event("done", text=full.strip(), timings=timings)

    def _can_speak(self, language: str | None) -> bool:
        """False when no voice exists for the language (es/hi without a Kokoro v1.0 voice): text only."""
        can = getattr(self.tts, "can_speak", None)
        return True if can is None else bool(can(language))

    def _synth(self, sent: str, english: bool, language: str | None):
        """tts.synth with the language when the TTS supports it (fake TTS in tests may not)."""
        if language in ("es", "hi"):
            return self.tts.synth(sent, english, language)
        return self.tts.synth(sent, english)

    async def complete(self, system: str, user: str, max_tokens: int = 32) -> str:
        """Short text-only LLM call (temperature 0), e.g. the music-intent check for unclear requests."""
        return await self.llm.complete(system, user, max_tokens)

    async def say(self, text: str, language: str, speak: bool = True, t0: float | None = None) -> AsyncIterator[Event]:
        """Speak a fixed line (no LLM), e.g. "Playing Yellow on YouTube.": the same events as reply()."""
        t0 = t0 or time.perf_counter()
        yield Event("text", text=text)
        timings: dict = {"first_token_s": time.perf_counter() - t0}
        if speak and self._can_speak(language):
            english = language == "en"
            for sent in split_sentences(text):
                samples, sr = await asyncio.to_thread(self._synth, sent, english, language)
                timings.setdefault("first_audio_s", time.perf_counter() - t0)
                yield Event("audio", audio=samples, sample_rate=sr)
        timings["total_s"] = time.perf_counter() - t0
        yield Event("done", text=text, timings=timings)

    async def voice_turn(self, audio: np.ndarray, image: Image.Image | None,
                         history: list[Turn], language: str | None = None) -> AsyncIterator[Event]:
        """language: "zh" | "en" | "nan" (台語, replies in Mandarin) | "es" | "hi" | None (auto Mandarin/English)."""
        t0 = time.perf_counter()
        tr = await self.transcribe(audio, language)
        yield Event("transcript", text=tr.text, timings={"asr_s": tr.seconds_asr, "language": tr.language,
                                                         "audio_s": tr.seconds_audio})
        if not tr.text:
            yield Event("error", text="no speech detected")
            return
        async for ev in self.reply(tr.text, image, history, speak=True, t0=t0, language=tr.language):
            if ev.kind == "done":
                ev.timings["asr_s"] = tr.seconds_asr
            yield ev
