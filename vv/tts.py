"""Text-to-speech via sherpa-onnx, on the CPU (no GPU memory).

- Chinese and mixed Chinese/English sentences: MeloTTS zh_en (MIT), single female voice (mainland accent).
- English replies: Kokoro v1.1 (Apache-2.0), female voice chosen to match MeloTTS (see config).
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


def has_chinese(text: str) -> bool:
    return bool(_CJK.search(text))


class SpeechSynthesizer:
    """synth(text, english=...) -> (samples, sample_rate). The two engines have different sample rates
    (MeloTTS 44.1 kHz, Kokoro 24 kHz); each chunk carries its own rate."""

    def __init__(self, cfg: Config = CONFIG):
        self.cfg = cfg
        self._tts = None
        self._en = None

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
        k = self.cfg.tts_kokoro_path
        kok = sherpa_onnx.OfflineTtsKokoroModelConfig(
            model=str(k / "model.onnx"), voices=str(k / "voices.bin"), tokens=str(k / "tokens.txt"),
            lexicon=f"{k / 'lexicon-us-en.txt'},{k / 'lexicon-zh.txt'}",
            data_dir=str(k / "espeak-ng-data"), dict_dir=str(k / "dict"),
        )
        self._en = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(kokoro=kok, num_threads=self.cfg.tts_threads, provider="cpu")))

    def shutdown(self) -> None:
        self._tts = None
        self._en = None

    def synth(self, text: str, english: bool = False) -> tuple[np.ndarray, int]:
        """Return (float32 mono samples, sample rate).

        english=True uses the Kokoro English voice, unless the sentence contains Chinese characters
        (Kokoro's English voice cannot say them), in which case MeloTTS is used.
        Traditional Chinese is converted to Simplified internally only, because the MeloTTS front-end
        (word segmentation, polyphones) is built for Simplified text."""
        assert self._tts is not None, "call start() first"
        text = clean_for_speech(text)
        if english and not has_chinese(text):
            if not text:
                return np.zeros(0, dtype=np.float32), self._en.sample_rate
            # Kokoro's lexicon has no digits (they are silently dropped): spell numbers out first.
            audio = self._en.generate(spell_english_numbers(text), sid=self.cfg.tts_english_voice,
                                      speed=self.cfg.tts_speed)
            return np.asarray(audio.samples, dtype=np.float32), audio.sample_rate
        text = spell_english_numbers(to_simplified(text))
        if not text:
            return np.zeros(0, dtype=np.float32), self._tts.sample_rate
        audio = self._tts.generate(text, sid=0, speed=self.cfg.tts_speed)
        return np.asarray(audio.samples, dtype=np.float32), audio.sample_rate


def to_wav_bytes(samples: np.ndarray, sample_rate: int) -> bytes:
    import soundfile as sf
    buf = io.BytesIO()
    sf.write(buf, samples, sample_rate, format="WAV", subtype="PCM_16")
    return buf.getvalue()
