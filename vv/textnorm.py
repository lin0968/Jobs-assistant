"""Chinese script normalisation: Simplified -> Traditional with Taiwan phrasing (OpenCC s2twp)."""
from __future__ import annotations

from functools import lru_cache


@lru_cache(maxsize=1)
def _s2twp():
    import opencc
    return opencc.OpenCC("s2twp")


@lru_cache(maxsize=1)
def _t2s():
    import opencc
    return opencc.OpenCC("t2s")


def to_taiwan(text: str) -> str:
    """Convert any Simplified Chinese in `text` to Traditional (Taiwan usage). Latin text is untouched."""
    return _s2twp().convert(text) if text else text


def to_simplified(text: str) -> str:
    """Used only internally (e.g. TTS front-ends that expect Simplified input)."""
    return _t2s().convert(text) if text else text
