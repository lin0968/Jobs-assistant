"""Speech recognition on the GPU (faster-whisper / CTranslate2).

- 國語 (zh), English (en), Spanish (es) and Hindi (hi): Whisper large-v3-turbo, fp16.
- 台語 (nan): MediaTek Breeze-ASR-26 (Whisper large-v2 fine-tune), which hears Taiwanese Hokkien and writes
  Mandarin characters. Optional (VV_TAIGI=1).
Chinese output is converted to Traditional Chinese with Taiwan usage (OpenCC s2twp).
Audio is processed in memory only; nothing is written to disk.
"""
from __future__ import annotations

import gc
import io
import re
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .config import CONFIG, Config
from .textnorm import to_taiwan

SAMPLE_RATE = 16000
ZH_PROMPT = "以下是繁體中文的對話，使用台灣用語。"
# Short commands ("畫一隻貓", half a second of speech) are often misheard without a context. While the drawing pad is open and in
# Kids mode Whisper gets these example sentences instead of the general prompt (transcribe(..., hint="draw")).
HINTS = {"draw": {
    "zh": "小朋友對著畫圖板說話，使用台灣用語：畫一隻貓。畫兔子。畫恐龍。幫我畫一台車子。再畫一個。塗成紅色。上一步。全部擦掉。第一個。"
          "離開兒童模式。天空為什麼是藍色的？",
    "en": "A child talks to a drawing pad: Draw a cat. Draw a red car. Draw a rainbow. Another one. Make it red. Undo. Start over. "
          "The first one. Exit Kids mode. Why is the sky blue?"}}
SURE = 0.6   # auto mode: below this probability the language of a clip is a guess
LANGUAGES = ("zh", "en", "nan", "es", "hi")
# Languages Whisper large-v3-turbo transcribes directly (as a manual choice or picked by auto-detection).
WHISPER_LANGUAGES = ("zh", "en", "es", "hi")
# Breeze-ASR-26 separates phrases with spaces; remove spaces between CJK characters/punctuation.
_CJK_SPACE = re.compile(r"(?<=[\u3000-\u303f\u3400-\u9fff\uff00-\uffef])\s+(?=[\u3000-\u303f\u3400-\u9fff\uff00-\uffef])")


def preload_cuda12_libs() -> str | None:
    """CTranslate2 (faster-whisper) dlopens libcublas.so.12 / libcublasLt.so.12. Load the copies from the
    pip package nvidia-cublas-cu12 first, so the venv does not depend on a system CUDA 12 toolkit (a fresh
    RunPod pod or a CUDA-13-only host may not have one). Returns the directory used, or None."""
    import ctypes
    import importlib.util
    spec = importlib.util.find_spec("nvidia.cublas")
    if spec is None or not spec.submodule_search_locations:
        return None
    lib = Path(list(spec.submodule_search_locations)[0]) / "lib"
    try:
        for name in ("libcublasLt.so.12", "libcublas.so.12"):
            ctypes.CDLL(str(lib / name), mode=ctypes.RTLD_GLOBAL)
    except OSError:
        return None
    return str(lib)


def pick_language(probs: dict[str, float], zh_min: float, extra: tuple[str, ...] = (),
                  extra_min: float = 0.5) -> str:
    """Auto mode: Mandarin, English or one of `extra` (e.g. ("es", "hi")) from Whisper's language probabilities,
    English when unclear.
    The Chinese score is zh + yue (Whisper often labels Taiwan Mandarin as Cantonese); "zh" only if that score
    reaches zh_min and is higher than English (unchanged rule). Otherwise an extra language only if its own
    probability reaches extra_min and beats English and Chinese; anything else is "en"."""
    chinese = probs.get("zh", 0.0) + probs.get("yue", 0.0)
    english = probs.get("en", 0.0)
    if chinese >= zh_min and chinese > english:
        return "zh"
    best = max(extra, key=lambda k: probs.get(k, 0.0), default=None)
    if best is not None:
        p = probs.get(best, 0.0)
        if p >= extra_min and p > english and p > chinese:
            return best
    return "en"


@dataclass
class Transcript:
    text: str
    language: str  # "zh" | "en" | "nan" | "es" | "hi"
    seconds_audio: float
    seconds_asr: float
    sure: bool = True      # False: the language was guessed (auto mode, short or unclear speech)
    score: float = 0.0     # mean log probability of the words, to compare two attempts


class SpeechRecognizer:
    def __init__(self, cfg: Config = CONFIG):
        self.cfg = cfg
        self._model = None
        self._taigi = None

    @property
    def taigi_available(self) -> bool:
        return self._taigi is not None

    def start(self) -> None:
        preload_cuda12_libs()
        from faster_whisper import WhisperModel
        self._model = WhisperModel(str(self.cfg.asr_path), device="cuda", compute_type=self.cfg.asr_compute)
        if self.cfg.taigi_enabled:
            self._taigi = WhisperModel(str(self.cfg.taigi_path), device="cuda", compute_type=self.cfg.taigi_compute)

    def shutdown(self) -> None:
        self._model = None  # CTranslate2 frees GPU memory when the model is garbage-collected
        self._taigi = None
        gc.collect()

    @staticmethod
    def decode(data: bytes) -> np.ndarray:
        """Decode any browser/container audio (webm/opus, ogg, wav, mp4) to 16 kHz mono float32."""
        # Own PyAV loop (faster_whisper.decode_audio passes an argument newer PyAV no longer accepts).
        import av
        resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
        chunks: list[np.ndarray] = []
        with av.open(io.BytesIO(data), mode="r") as container:
            stream = container.streams.audio[0]
            for frame in container.decode(stream):
                for out in resampler.resample(frame):
                    chunks.append(out.to_ndarray().reshape(-1))
            for out in resampler.resample(None):  # flush
                chunks.append(out.to_ndarray().reshape(-1))
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(chunks).astype(np.float32) / 32768.0

    def transcribe(self, audio: np.ndarray, language: str | None = None, hint: str = "") -> Transcript:
        """language: "zh" (國語), "en", "es", "hi", "nan" (台語) or None (auto: Mandarin, English, or a language
        in cfg.lang_auto_extra such as Spanish/Hindi; English when unclear). hint: a key of HINTS."""
        assert self._model is not None, "call start() first"
        t0 = time.perf_counter()
        if language == "nan":
            return self._transcribe_taigi(audio, t0)
        sure = True
        if language in WHISPER_LANGUAGES:
            lang = language
        else:  # auto: English unless another allowed language is clearly more likely (pick_language)
            _, _, probs = self._model.detect_language(audio)
            lang = pick_language(dict(probs), self.cfg.lang_zh_min, self.cfg.lang_auto_extra,
                                 self.cfg.lang_extra_min)
            p = dict(probs)
            sure = max(p.get("zh", 0.0) + p.get("yue", 0.0), *(p.get(k, 0.0) for k in ("en", *self.cfg.lang_auto_extra))) >= SURE
        segments, _ = self._model.transcribe(
            audio, language=lang, beam_size=5, vad_filter=True,
            initial_prompt=HINTS.get(hint, {}).get(lang) or (ZH_PROMPT if lang == "zh" else None),
            condition_on_previous_text=False,
        )
        segments = list(segments)
        # Always convert: even with English selected, Mandarin speech may come out as (Simplified) Chinese.
        # (OpenCC leaves Latin and Devanagari text untouched.)
        text = to_taiwan("".join(s.text for s in segments).strip())
        score = sum(getattr(s, "avg_logprob", 0.0) for s in segments) / len(segments) if segments else -9.0
        return Transcript(text, lang, len(audio) / SAMPLE_RATE, time.perf_counter() - t0, sure, score)

    def _transcribe_taigi(self, audio: np.ndarray, t0: float) -> Transcript:
        if self._taigi is None:
            raise RuntimeError("台語 recognition is not enabled (VV_TAIGI=0)")
        # Breeze-ASR-26 has no Taigi language token; it was fine-tuned to write Mandarin characters ("zh").
        segments, _ = self._taigi.transcribe(
            audio, language="zh", beam_size=5, vad_filter=True, condition_on_previous_text=False)
        text = _CJK_SPACE.sub("", to_taiwan("".join(s.text for s in segments).strip()))
        return Transcript(text, "nan", len(audio) / SAMPLE_RATE, time.perf_counter() - t0)
