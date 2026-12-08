"""Server-side wake-word spotting (sherpa-onnx KeywordSpotter, CPU only).

While the assistant is busy (music playing or the reply being spoken) the page streams 16 kHz mono int16 PCM
over a WebSocket; each binary frame goes to WakeSession.accept(), which returns the detected phrases.

Privacy: audio is decoded in memory and dropped immediately. Nothing is stored or logged (no audio, no
transcripts; at most counters). Per-session memory is bounded (one sherpa stream, no audio buffer).

Async use: accept() is synchronous CPU work (~a few ms per 100 ms chunk with 1 thread). From an async
WebSocket handler call it via ``await asyncio.to_thread(session.accept, frame)`` and do not call one
session from two threads at the same time (each session is meant for one WebSocket).

Protocol helpers: parse_control() validates the JSON text messages, MAX_FRAME_BYTES bounds binary frames.
"""
from __future__ import annotations

import json
import re
import tempfile
import threading
import unicodedata
from pathlib import Path

import numpy as np

from vv.config import CONFIG

SAMPLE_RATE = 16000
MAX_FRAME_BYTES = 32000          # 1 s of 16 kHz int16 mono; the page sends ~100 ms (3200 bytes) per frame
MAX_PHRASES = 5
MAX_PHRASE_CHARS = 30
STREAM_MAX_S = 300               # rebuild the sherpa stream after this much audio: bounds its internal state
DEFAULT_WAKE_WORDS = ["Hey Jarvis", "嘿 賈維斯", "賈維斯"]

_INITIALS = ("zh", "ch", "sh", "b", "p", "m", "f", "d", "t", "n", "l", "g", "k", "h", "j", "q", "x", "r",
             "z", "c", "s", "y", "w")
_TONE_MARKS = {"a": "āáǎà", "e": "ēéěè", "i": "īíǐì", "o": "ōóǒò", "u": "ūúǔù", "ü": "ǖǘǚǜ"}
_LEADING = {"hey", "hi", "ok", "okay", "嘿", "嗨", "喂"}
_HAN = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
_WORD = re.compile(r"[A-Za-z']+|[㐀-䶿一-鿿豈-﫿]+")


# ----------------------------------------------------------------------------------------------- tokenization
class _Lexicons:
    """tokens.txt inventory, English phone lexicon (en.phone) and the Melo pinyin lexicon (lazy, cached)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.tokens: set[str] | None = None
        self.en: dict[str, list[str]] = {}
        self.zh: dict[str, list[tuple[str, str, int]]] = {}   # word -> [(initial, final, tone)]

    def load(self) -> None:
        with self._lock:
            if self.tokens is not None:
                return
            kws = CONFIG.kws_path
            tokens = {ln.split()[0] for ln in (kws / "tokens.txt").read_text(encoding="utf-8").splitlines()
                      if ln.strip()}
            en: dict[str, list[str]] = {}
            for ln in (kws / "en.phone").read_text(encoding="utf-8").splitlines():
                p = ln.split()
                if len(p) >= 2 and p[0].upper() not in en:
                    en[p[0].upper()] = p[1:]
            zh: dict[str, list[tuple[str, str, int]]] = {}
            lex = CONFIG.tts_melo_path / "lexicon.txt"
            for ln in lex.read_text(encoding="utf-8").splitlines():
                p = ln.split()
                if len(p) < 3 or not _HAN.match(p[0]) or p[0] in zh:
                    continue
                syl = _melo_syllables(p[1:])
                if syl is not None and len(syl) == len(p[0]):
                    zh[p[0]] = syl
            self.en, self.zh, self.tokens = en, zh, tokens


def _melo_syllables(fields: list[str]) -> list[tuple[str, str, int]] | None:
    """Melo lexicon fields ("j ia w ei 3 3 2 2"-style: phones then one tone per phone) -> syllables."""
    phones = [f for f in fields if not f.isdigit()]
    tones = [int(f) for f in fields if f.isdigit()]
    if len(phones) % 2 or len(tones) != len(phones):
        return None
    out = []
    for i in range(0, len(phones), 2):
        ini, fin = phones[i], phones[i + 1]
        if ini in ("AA", "EE", "OO"):
            ini = ""
        tone = tones[i + 1]
        fin = {"i0": "i", "ir": "i", "E": "e", "En": "an"}.get(fin, fin)
        if fin.startswith("v"):  # ü finals: written "u" after j/q/x/y, "ü" after n/l
            fin = ("ü" if ini in ("n", "l") else "u") + fin[1:]
        out.append((ini, fin, tone))
    return out


def _mark(final: str, tone: int) -> str:
    """Pinyin final + tone digit (1-4, 5/0 = neutral) -> final with tone mark (model token)."""
    if tone not in (1, 2, 3, 4):
        return final
    if "a" in final:
        v = final.index("a")
    elif "e" in final:
        v = final.index("e")
    elif "ou" in final:
        v = final.index("o")
    else:
        v = max(i for i, ch in enumerate(final) if ch in "iouü")
    return final[:v] + _TONE_MARKS[final[v]][tone - 1] + final[v + 1:]


_LEX = _Lexicons()


def tokenize(phrase: str) -> list[str]:
    """Phrase (English words, Chinese characters, or both) -> model tokens for a sherpa keyword line.

    English words go through en.phone (ARPAbet), Chinese characters through the Melo lexicon (pinyin, both
    traditional and simplified). Raises ValueError with a short message for unknown words or characters.
    """
    _LEX.load()
    phrase = unicodedata.normalize("NFKC", phrase or "").strip()
    rest = _WORD.sub(" ", phrase)
    if re.search(r"[^\s,.!?;:，。！？、；：\-]", rest):
        raise ValueError(f"unsupported characters in {phrase!r}")
    out: list[str] = []
    for w in _WORD.findall(phrase):
        if _HAN.match(w):
            out += _han_tokens(w)
        else:
            ph = _LEX.en.get(w.upper())
            if not ph:
                raise ValueError(f"unknown English word {w!r}")
            out += ph
    if not out:
        raise ValueError("empty phrase")
    missing = [t for t in out if t not in _LEX.tokens]
    if missing:
        raise ValueError(f"tokens not in the model: {' '.join(sorted(set(missing)))}")
    return out


def _han_tokens(word: str) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(word):  # greedy longest match (multi-character words carry better tones, e.g. 一 sandhi)
        for j in range(min(len(word), i + 4), i, -1):
            syl = _LEX.zh.get(word[i:j])
            if syl:
                break
        else:
            raise ValueError(f"unknown character {word[i]!r}")
        for ini, fin, tone in syl:
            tok = _mark(fin, tone)
            if tok not in _LEX.tokens and tone not in (1, 2, 3, 4):
                tok = _mark(fin, 1)  # no neutral-tone token for this final: closest available
            if ini:
                out.append(ini)
            out.append(tok)
        i = j
    return out


# ----------------------------------------------------------------------------------------------- protocol
def validate_phrases(phrases) -> list[str]:
    """List of 1..MAX_PHRASES non-empty phrases of at most MAX_PHRASE_CHARS characters, tokenizable."""
    if not isinstance(phrases, list) or not phrases:
        raise ValueError("phrases must be a non-empty list")
    if len(phrases) > MAX_PHRASES:
        raise ValueError(f"at most {MAX_PHRASES} phrases")
    out: list[str] = []
    for p in phrases:
        if not isinstance(p, str) or not p.strip():
            raise ValueError("phrases must be non-empty strings")
        p = p.strip()
        if len(p) > MAX_PHRASE_CHARS:
            raise ValueError(f"phrase longer than {MAX_PHRASE_CHARS} characters")
        tokenize(p)
        if p not in out:
            out.append(p)
    return out


def parse_control(text: str) -> dict:
    """Validate one WebSocket text message. Returns one of
        {"type": "start", "phrases": [str, ...], "busy": bool}   (phrases default: DEFAULT_WAKE_WORDS)
        {"type": "busy", "busy": bool}
        {"type": "stop"}
    Raises ValueError (short message, safe to send back) for anything else."""
    if not isinstance(text, str) or len(text) > 2000:
        raise ValueError("bad message")
    try:
        msg = json.loads(text)
    except ValueError:
        raise ValueError("bad JSON") from None
    if not isinstance(msg, dict):
        raise ValueError("bad message")
    kind = msg.get("type")
    if kind == "start":
        busy = msg.get("busy", True)
        if not isinstance(busy, bool):
            raise ValueError("busy must be true or false")
        phrases = msg.get("phrases")
        phrases = DEFAULT_WAKE_WORDS[:] if phrases is None else validate_phrases(phrases)
        return {"type": "start", "phrases": phrases, "busy": busy}
    if kind == "busy":
        if not isinstance(msg.get("busy"), bool):
            raise ValueError("busy must be true or false")
        return {"type": "busy", "busy": msg["busy"]}
    if kind == "stop":
        return {"type": "stop"}
    raise ValueError("unknown message type")


# ----------------------------------------------------------------------------------------------- spotting
class WakeSpotter:
    """One shared sherpa-onnx KeywordSpotter (CPU). Keywords are per session (per stream)."""

    def __init__(self, threshold: float | None = None, threshold_busy: float | None = None,
                 score: float | None = None) -> None:
        self.threshold = CONFIG.wake_threshold if threshold is None else threshold
        self.threshold_busy = CONFIG.wake_threshold_busy if threshold_busy is None else threshold_busy
        self.score = CONFIG.wake_keywords_score if score is None else score
        self._kws = None
        self._lock = threading.Lock()
        self._error: str | None = None

    @property
    def available(self) -> bool:
        """True if the model files exist (or the spotter is loaded)."""
        if self._kws is not None:
            return True
        return CONFIG.wake_enabled and all(p.is_file() for p in self._files().values())

    @staticmethod
    def _files() -> dict[str, Path]:
        d, c = CONFIG.kws_path, CONFIG.kws_chunk
        q = ".int8" if CONFIG.kws_int8 else ""
        base = f"epoch-13-avg-2-chunk-{c}-left-64"
        return {"tokens": d / "tokens.txt", "encoder": d / f"encoder-{base}{q}.onnx",
                "decoder": d / f"decoder-{base}.onnx", "joiner": d / f"joiner-{base}{q}.onnx",
                "en": d / "en.phone", "lexicon": CONFIG.tts_melo_path / "lexicon.txt"}

    def load(self):
        """Load the model once (thread-safe, ~0.2 s, ~30 MB RAM). Raises RuntimeError if unavailable."""
        if self._kws is not None:
            return self._kws
        with self._lock:
            if self._kws is None:
                if not self.available:
                    raise RuntimeError("wake-word model not available")
                import sherpa_onnx
                f = self._files()
                _LEX.load()
                # Keywords come per stream; the constructor needs a keywords file, so give it an empty one.
                with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as kf:
                    empty = kf.name
                try:
                    self._kws = sherpa_onnx.KeywordSpotter(
                        tokens=str(f["tokens"]), encoder=str(f["encoder"]), decoder=str(f["decoder"]),
                        joiner=str(f["joiner"]), keywords_file=empty, num_threads=CONFIG.kws_threads,
                        sample_rate=SAMPLE_RATE, provider="cpu", keywords_score=self.score,
                        keywords_threshold=self.threshold)
                finally:
                    Path(empty).unlink(missing_ok=True)
        return self._kws

    def make_session(self, phrases: list[str] | None = None, busy: bool = True) -> "WakeSession":
        """New session for one WebSocket. phrases default to DEFAULT_WAKE_WORDS. Raises ValueError for bad
        phrases, RuntimeError if the model is unavailable."""
        phrases = validate_phrases(DEFAULT_WAKE_WORDS[:] if phrases is None else phrases)
        return WakeSession(self, self.load(), phrases, busy)


class WakeSession:
    """Keyword stream of one client. Not thread-safe: one caller at a time."""

    def __init__(self, spotter: WakeSpotter, kws, phrases: list[str], busy: bool) -> None:
        self._spotter, self._kws, self.phrases = spotter, kws, phrases
        # Keyword lines: each phrase, plus a variant without a leading "hey"/"hi"/"嘿" (measured: some voices
        # blend "hey" into "Jarvis" and the full phrase is missed). Both map to the original phrase text.
        self._lines: list[tuple[str, int]] = []
        for i, p in enumerate(phrases):
            self._lines.append((" ".join(tokenize(p)), i))
            words = _WORD.findall(unicodedata.normalize("NFKC", p))
            if len(words) > 1 and words[0].lower() in _LEADING:
                self._lines.append((" ".join(tokenize(" ".join(words[1:]))), i))
        self.busy = busy
        self.detections = 0
        self._stream = None
        self._build()

    def _build(self) -> None:
        th = self._spotter.threshold_busy if self.busy else self._spotter.threshold
        seen: set[str] = set()
        parts = []
        for t, i in self._lines:
            if t not in seen:
                seen.add(t)
                parts.append(f"{t} :{self._spotter.score:g} #{th:g} @k{i}")
        kw = "/".join(parts)
        self._stream_keywords = kw
        self._stream = self._kws.create_stream(kw)
        self._samples = 0

    def accept(self, pcm: bytes) -> list[str]:
        """Feed int16 little-endian 16 kHz mono PCM; returns the phrases detected in it (original text).
        CPU work: call through asyncio.to_thread from async code. The audio is not kept."""
        if self._stream is None:
            raise RuntimeError("session closed")
        if not pcm:
            return []
        if len(pcm) > MAX_FRAME_BYTES or len(pcm) % 2:
            raise ValueError("bad audio frame")
        if self._samples > STREAM_MAX_S * SAMPLE_RATE:
            self._build()
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        self._samples += samples.size
        self._stream.accept_waveform(SAMPLE_RATE, samples)
        del samples
        found: list[str] = []
        while self._kws.is_ready(self._stream):
            self._kws.decode_stream(self._stream)
            r = self._kws.get_result(self._stream)
            if r:
                self._kws.reset_stream(self._stream)  # as in the sherpa examples: start fresh after a hit
                self._samples = 0
                self.detections += 1
                try:
                    name = self.phrases[int(r.strip().lstrip("k"))]
                except (ValueError, IndexError):
                    continue
                if name not in found:
                    found.append(name)
        return found

    def set_busy(self, busy: bool) -> None:
        """Switch threshold (busy = stricter). Rebuilds the stream (drops the few buffered frames)."""
        if self._stream is None:
            raise RuntimeError("session closed")
        if bool(busy) != self.busy:
            self.busy = bool(busy)
            self._build()

    def reset(self) -> None:
        """Forget all buffered audio state (e.g. after the client paused streaming)."""
        if self._stream is None:
            raise RuntimeError("session closed")
        self._build()

    def close(self) -> None:
        self._stream = None
