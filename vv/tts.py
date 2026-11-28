"""Text-to-speech: MeloTTS zh_en (MIT) via sherpa-onnx, on the CPU (no GPU memory).

Speaks Mandarin and English, including mixed sentences. MeloTTS has a single (mainland-accent) female voice.
Replies are split into sentences so the first sentence can play while the rest is still being made.
"""
from __future__ import annotations

import io
import re

import numpy as np

from .config import CONFIG, Config
from .textnorm import to_simplified

# Sentence ends: Chinese and Latin punctuation (a Latin period must be followed by a space / end).
_SENT_END = re.compile(r"([。！？；!?;]+|\.(?=\s|$))")


def split_sentences(text: str) -> list[str]:
    parts, buf = [], ""
    for piece in _SENT_END.split(text):
        buf += piece
        if _SENT_END.fullmatch(piece or "x"):
            if buf.strip():
                parts.append(buf.strip())
            buf = ""
    if buf.strip():
        parts.append(buf.strip())
    return parts


def clean_for_speech(text: str) -> str:
    text = re.sub(r"[*#`_>\[\]]", "", text)  # stray markdown
    text = re.sub(r"[「」『』“”\"《》〈〉（）()]", "", text)  # quotes/brackets the MeloTTS lexicon lacks
    text = re.sub(r"[：:、]", "，", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF☀-➿]", "", text)  # emoji
    return text.strip()


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen " \
    "sixteen seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_CJK = re.compile(r"[\u3400-\u9fff]")


def _num_words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if n < 1000:
        return _ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + _num_words(n % 100))
    if n < 1_000_000:
        return _num_words(n // 1000) + " thousand" + ("" if n % 1000 == 0 else " " + _num_words(n % 1000))
    return " ".join(_ONES[int(d)] for d in str(n))


def _time_words(m: re.Match) -> str:
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        return m.group(0)
    tail = "o'clock" if mi == 0 else (f"oh {_ONES[mi]}" if mi < 10 else _num_words(mi))
    return f"{_num_words(h)} {tail}"


def spell_english_numbers(text: str) -> str:
    """MeloTTS reads digits in English sentences poorly; spell out times (14:25) and integers.
    Sentences containing Chinese characters are left alone (MeloTTS's Chinese number rules handle those)."""
    if _CJK.search(text):
        return text
    text = re.sub(r"\b(\d{1,2}):(\d{2})\b", _time_words, text)
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    text = re.sub(r"\b\d+\.\d+\b", lambda m: m.group(0).replace(".", " point "), text)
    return re.sub(r"\d+", lambda m: _num_words(int(m.group(0))), text)


class SpeechSynthesizer:
    def __init__(self, cfg: Config = CONFIG):
        self.cfg = cfg
        self._tts = None

    def start(self) -> None:
        import sherpa_onnx
        d = self.cfg.tts_melo_path
        vits = sherpa_onnx.OfflineTtsVitsModelConfig(
            model=str(d / "model.onnx"), lexicon=str(d / "lexicon.txt"),
            tokens=str(d / "tokens.txt"), dict_dir=str(d / "dict"),
        )
        model = sherpa_onnx.OfflineTtsModelConfig(vits=vits, num_threads=self.cfg.tts_threads, provider="cpu")
        fsts = ",".join(str(d / f) for f in ("phone.fst", "date.fst", "number.fst", "new_heteronym.fst"))
        self._tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=model, rule_fsts=fsts))

    def shutdown(self) -> None:
        self._tts = None

    @property
    def sample_rate(self) -> int:
        return self._tts.sample_rate

    def synth(self, text: str) -> np.ndarray:
        """Return float32 mono samples. Traditional Chinese is converted to Simplified internally only,
        because the MeloTTS front-end (word segmentation, polyphones) is built for Simplified text."""
        assert self._tts is not None, "call start() first"
        text = spell_english_numbers(clean_for_speech(to_simplified(text)))
        if not text:
            return np.zeros(0, dtype=np.float32)
        audio = self._tts.generate(text, sid=0, speed=self.cfg.tts_speed)
        return np.asarray(audio.samples, dtype=np.float32)


def to_wav_bytes(samples: np.ndarray, sample_rate: int) -> bytes:
    import soundfile as sf
    buf = io.BytesIO()
    sf.write(buf, samples, sample_rate, format="WAV", subtype="PCM_16")
    return buf.getvalue()
