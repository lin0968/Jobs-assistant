"""Optional voiceprint of a child for Kids mode: speaker embedding with sherpa-onnx, CPU only, off by default.

It may only switch INTO Kids mode, never out of it: a recording of the child's voice must not unlock anything.
Privacy: audio is used in memory and dropped; only the vector from enroll() is stored (by vv.kids.store, after
the parent's consent, deletable). No audio, names or scores are logged.

CPU work, about 40 ms for 3 s of speech: from async code use ``await asyncio.to_thread(prints.match, pcm, vectors)``.
Model: scripts/download_models.py voiceprint. How the limits were measured: docs/handoff/kids-mode-voice.md.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Iterable, Mapping
from pathlib import Path

import numpy as np

log = logging.getLogger("vision-voice.kids")

SAMPLE_RATE = 16000
MODEL = "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
MODEL_SIZE = 28281165            # the limits below are only valid for exactly this model
MIN_SPEECH_S = 1.0               # loud frames only, so about 1.2 s of speech; less says too little about a voice
MAX_SPEECH_S = 6.0               # more hardly helps and costs time
CLIPS = 3                        # clips per enrolment
# Cosine limits, measured with 79 children (6-10 years) and 128 adults. Strict on purpose: an adult locked in Kids mode
# by mistake is the worst case, a child who is not recognised just stays in the normal mode.
THRESHOLD = 0.62
MARGIN = 0.08                    # lead over the second-best child
AGREE = 0.40                     # every pair of enrolment clips

_FRAME = SAMPLE_RATE // 50       # 20 ms
_AROUND = 5                      # frames kept around speech (100 ms)
_MESSAGES = {
    "clips": "Please record three sentences. 請錄三句話。",
    "short": "That recording is too short or too quiet. Please say the whole sentence again. 錄音太短或太小聲，請再說一次整句話。",
    "different": "The recordings do not sound like the same person. Please record all three again, only the child speaking. "
                 "三段錄音聽起來不像同一個人，請重新錄三段，只讓孩子說話。",
    "unavailable": "Voice recognition is not installed on this server. 這台伺服器沒有安裝聲音辨識。",
}


class EnrollError(ValueError):
    """str(e) is the bilingual message; code = clips | short | different | unavailable; clip = index of the clip to
    record again (None = all of them)."""

    def __init__(self, code: str, clip: int | None = None) -> None:
        super().__init__(_MESSAGES[code])
        self.code, self.clip = code, clip


def speech_only(pcm) -> np.ndarray | None:
    """Mono 16 kHz samples (float -1..1 or int16) without the quiet parts; None if there is too little speech."""
    x = np.asarray(pcm)
    x = (x.astype(np.float32) / 32768.0 if x.dtype == np.int16 else x.astype(np.float32)).reshape(-1)
    n = x.size // _FRAME
    if n * _FRAME < MIN_SPEECH_S * SAMPLE_RATE or not np.isfinite(x).all():
        return None
    frames = x[:n * _FRAME].reshape(n, _FRAME)
    level = np.sqrt(np.mean(frames * frames, axis=1))
    top = np.sort(level)[-min(n, 10)]                     # loud speech; a click is shorter than 10 frames
    noise = np.percentile(level, 10)
    loud = level > max(0.002, 0.08 * top, min(1.6 * noise, 0.25 * top))
    if loud.sum() * _FRAME < MIN_SPEECH_S * SAMPLE_RATE:
        return None
    keep = np.convolve(loud, np.ones(2 * _AROUND + 1), "same") > 0.5
    return frames[keep].reshape(-1)[:int(MAX_SPEECH_S * SAMPLE_RATE)]


def _unit(v) -> np.ndarray | None:
    v = np.asarray(v, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(v))
    return v / norm if np.isfinite(norm) and norm > 1e-6 else None


class VoicePrints:
    """One shared extractor, loaded on first use. All methods are thread-safe."""

    def __init__(self, models_dir: Path | str, threshold: float = THRESHOLD, margin: float = MARGIN) -> None:
        self.path = Path(models_dir) / "voiceprint" / MODEL
        self.threshold, self.margin = threshold, margin
        self._extractor = None
        self._broken = False
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        """The model file is there (a cheap file check, nothing is loaded)."""
        try:
            return self._extractor is not None or not self._broken and self.path.stat().st_size == MODEL_SIZE
        except OSError:
            return False

    def _compute(self, speech: np.ndarray):
        with self._lock:
            if self._extractor is None:
                try:
                    import sherpa_onnx
                    self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                        model=str(self.path), num_threads=1, provider="cpu"))   # 2 are not faster
                except Exception as e:  # an optional feature must never break a turn
                    log.warning("voiceprint model not usable, switched off: %s", type(e).__name__)
                    self._broken = True
                    return None
            s = self._extractor.create_stream()
            s.accept_waveform(SAMPLE_RATE, speech)
            s.input_finished()
            return self._extractor.compute(s) if self._extractor.is_ready(s) else None

    def embed(self, pcm) -> np.ndarray | None:
        """Unit vector (float32) of the voice; None without the model or with under about 1.2 s of speech."""
        speech = speech_only(pcm) if self.available else None
        v = None if speech is None else self._compute(speech)
        return None if v is None else _unit(v)

    def enroll(self, clips: Iterable) -> np.ndarray:
        """Voiceprint (unit vector) from three clips of the same person. Raises EnrollError."""
        clips = list(clips)
        if not self.available:
            raise EnrollError("unavailable")
        if len(clips) != CLIPS:
            raise EnrollError("clips")
        vs = []
        for i, c in enumerate(clips):
            v = self.embed(c)
            if v is None:
                raise EnrollError("short", i) if self.available else EnrollError("unavailable")
            vs.append(v)
        m = np.stack(vs)
        if (m @ m.T).min() < AGREE:
            raise EnrollError("different")
        return _unit(m.mean(axis=0))

    def match(self, pcm, vectors: Mapping[str, Iterable[float]]) -> tuple[str, float] | None:
        """(profile id, score) of the child who is speaking, or None when that is not clear enough."""
        known = [(pid, _unit(v)) for pid, v in vectors.items() if v is not None]
        known = [(pid, u) for pid, u in known if u is not None]
        v = self.embed(pcm) if known else None
        if v is None:
            return None
        scores = sorted(((float(u @ v), pid) for pid, u in known if u.size == v.size), reverse=True)
        if not scores or scores[0][0] < self.threshold:
            return None
        if len(scores) > 1 and scores[0][0] - scores[1][0] < self.margin:
            return None
        return scores[0][1], round(scores[0][0], 3)
