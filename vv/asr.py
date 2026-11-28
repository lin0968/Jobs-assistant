"""Speech recognition: faster-whisper large-v3-turbo on the GPU (fp16), Mandarin + English.

Chinese output is converted to Traditional Chinese with Taiwan usage (OpenCC s2twp).
Audio is processed in memory only; nothing is written to disk.
"""
from __future__ import annotations

import io
import time
from dataclasses import dataclass

import numpy as np

from .config import CONFIG, Config
from .textnorm import to_taiwan

SAMPLE_RATE = 16000
ZH_PROMPT = "以下是繁體中文的對話，使用台灣用語。"


@dataclass
class Transcript:
    text: str
    language: str  # "zh" | "en"
    seconds_audio: float
    seconds_asr: float


class SpeechRecognizer:
    def __init__(self, cfg: Config = CONFIG):
        self.cfg = cfg
        self._model = None

    def start(self) -> None:
        from faster_whisper import WhisperModel
        self._model = WhisperModel(str(self.cfg.asr_path), device="cuda", compute_type="float16")

    def shutdown(self) -> None:
        self._model = None  # CTranslate2 frees GPU memory when the model is garbage-collected
        import gc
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

    def transcribe(self, audio: np.ndarray) -> Transcript:
        assert self._model is not None, "call start() first"
        t0 = time.perf_counter()
        # Restrict language to Mandarin or English: pick whichever of the two is more likely.
        _, _, probs = self._model.detect_language(audio)
        p = dict(probs)
        lang = "zh" if p.get("zh", 0.0) >= p.get("en", 0.0) else "en"
        segments, _ = self._model.transcribe(
            audio, language=lang, beam_size=5, vad_filter=True,
            initial_prompt=ZH_PROMPT if lang == "zh" else None,
            condition_on_previous_text=False,
        )
        text = "".join(s.text for s in segments).strip()
        if lang == "zh":
            text = to_taiwan(text)
        return Transcript(text, lang, len(audio) / SAMPLE_RATE, time.perf_counter() - t0)
