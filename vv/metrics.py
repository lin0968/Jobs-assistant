"""Content-free metrics: extra turn-log fields and wake-word counters.

Nothing here sees or logs text, audio or images: only durations, formats, a client kind and counts.
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque

CLIENTS = ("web", "desktop", "mobile")
_AUDIO_FMTS = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/wav": "wav", "audio/x-wav": "wav",
               "audio/wave": "wav", "audio/mp4": "mp4", "audio/m4a": "mp4", "audio/x-m4a": "mp4",
               "audio/aac": "aac", "audio/mpeg": "mp3"}


def audio_fmt(content_type: str | None, data: bytes | None = None) -> str:
    """Short container name of an upload ("webm", "wav", …; "none" without audio, "other" if unknown)."""
    if not data and not content_type:
        return "none"
    if data:
        if data[:4] == b"RIFF":
            return "wav"
        if data[:4] == b"\x1aE\xdf\xa3":
            return "webm"
        if data[:4] == b"OggS":
            return "ogg"
        if data[4:8] == b"ftyp":
            return "mp4"
    ct = (content_type or "").split(";")[0].strip().lower()
    return _AUDIO_FMTS.get(ct, "other")


def client_kind(user_agent: str | None, header: str | None = None) -> str:
    """"desktop" for the Electron app, "mobile" for phone/tablet browsers, else "web".
    An explicit X-VV-Client header (web/desktop/mobile) wins."""
    h = (header or "").strip().lower()
    if h in CLIENTS:
        return h
    ua = user_agent or ""
    if "Electron" in ua or "VisionVoiceDesktop" in ua:
        return "desktop"
    if re.search(r"Mobile|Android|iPhone|iPad", ua):
        return "mobile"
    return "web"


def turn_fields(timings: dict, asr_s: float | None, fmt: str, client: str, music: bool) -> dict:
    """The extra key=value fields for the turn log line (content-free)."""
    # TTS share of the first audio: first audio minus first token (the gap in 04 A2), unless given directly.
    tts = timings.get("tts_first_s")
    fa, ft = timings.get("first_audio_s"), timings.get("first_token_s")
    if tts is None and isinstance(fa, (int, float)) and isinstance(ft, (int, float)):
        tts = max(0.0, fa - ft)
    return {"asr_s": None if asr_s is None else round(float(asr_s), 2),
            "tts_first_s": None if not isinstance(tts, (int, float)) else round(float(tts), 2),
            "audio_fmt": fmt, "client": client if client in CLIENTS else "web", "music": 1 if music else 0}


def format_fields(fields: dict) -> str:
    return " ".join(f"{k}={'-' if v is None else v}" for k, v in fields.items())


class WakeCounters:
    """Detections per hour and likely false triggers ("stop" within 2 s after a detection), per process.

    Only timestamps and counts are kept (no user names, no audio). snapshot() is suitable for a log line.
    """
    STOP_WINDOW_S = 2.0
    KEEP_S = 24 * 3600

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._detections: deque[float] = deque()
        self._quick_stops: deque[float] = deque()
        self._last_detection: dict = {}   # per key (connection or session, in memory only) -> last time
        self.next_utterance_s: deque[float] = deque(maxlen=200)

    def _trim(self, t: float) -> None:
        for q in (self._detections, self._quick_stops):
            while q and t - q[0] > self.KEEP_S:
                q.popleft()

    def detection(self, conn=0) -> None:
        with self._lock:
            t = self._clock()
            self._detections.append(t)
            self._last_detection[conn] = t
            self._trim(t)

    def stop(self, conn=0) -> bool:
        """A stop/cancel arrived; returns True when it counts as a quick stop (likely false trigger)."""
        with self._lock:
            t = self._clock()
            last = self._last_detection.pop(conn, None)
            if last is not None and t - last <= self.STOP_WINDOW_S:
                self._quick_stops.append(t)
                return True
            return False

    def utterance(self, conn=0) -> None:
        """The user's next utterance after a detection (time from detection to speech)."""
        with self._lock:
            last = self._last_detection.pop(conn, None)
            if last is not None:
                self.next_utterance_s.append(self._clock() - last)

    def forget(self, conn) -> None:
        with self._lock:
            self._last_detection.pop(conn, None)

    def snapshot(self) -> dict:
        with self._lock:
            t = self._clock()
            self._trim(t)
            hour = sum(1 for x in self._detections if t - x <= 3600)
            quick = sum(1 for x in self._quick_stops if t - x <= 3600)
            nu = sorted(self.next_utterance_s)
            med = round(nu[len(nu) // 2], 2) if nu else None
            return {"detections_1h": hour, "detections_24h": len(self._detections),
                    "quick_stops_1h": quick, "quick_stops_24h": len(self._quick_stops),
                    "to_utterance_p50_s": med}


WAKE = WakeCounters()
