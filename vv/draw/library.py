"""The source of drawings. `Library` serves the doodles of assets/doodles.json.gz (Quick, Draw!, see docs/DRAWING.md).

DrawService needs only these three methods, so another source (an image model later) can replace or extend it:
    words() -> set[str]                          names it can draw (dataset category names)
    pick(word, avoid, rng) -> Drawing | None     one drawing, not one of the ids in `avoid` when there is a choice
    get(word, id) -> Drawing | None              that exact drawing
"""
from __future__ import annotations

import gzip
import json
import logging
import random
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("vv.draw")

ASSET = Path(__file__).resolve().parent / "assets" / "doodles.json.gz"


@dataclass(frozen=True)
class Drawing:
    id: str
    strokes: list            # [[[x…], [y…]], …], 0–255, top-left origin
    variant: int = 0         # position in the word's list
    variants: int = 1


class Library:
    """Doodles from a gzipped JSON file (contract C1), read on first use; a missing or broken file = no words."""

    def __init__(self, path: Path | str | None = None):
        self._path = Path(path) if path else ASSET
        self._lock = threading.Lock()
        self._cats: dict[str, list[Drawing]] | None = None

    def _load(self) -> dict[str, list[Drawing]]:
        if self._cats is not None:
            return self._cats
        with self._lock:
            if self._cats is None:
                try:
                    self._cats = self._read()
                    log.info("doodles: %d words, %d drawings", len(self._cats), sum(map(len, self._cats.values())))
                except (OSError, EOFError, ValueError, AttributeError) as e:
                    log.error("doodles: %s could not be read (%s); nothing can be drawn", self._path.name, type(e).__name__)
                    self._cats = {}
        return self._cats

    def _read(self) -> dict[str, list[Drawing]]:
        with gzip.open(self._path, "rt", encoding="utf-8") as f:
            cats = json.load(f)["categories"] if self._path.suffix == ".gz" else {}
        out = {}
        for word, items in cats.items():
            good = [d for d in items if isinstance(d, dict) and d.get("id") and d.get("strokes")]
            if good:
                out[word] = [Drawing(str(d["id"]), d["strokes"], i, len(good)) for i, d in enumerate(good)]
        return out

    def words(self) -> set[str]:
        return set(self._load())

    def pick(self, word: str, avoid: Sequence[str] = (), rng: random.Random | None = None) -> Drawing | None:
        """A random drawing. `avoid`: ids seen before, most recent first; when all were seen, the oldest may return."""
        items = self._load().get(word)
        if not items:
            return None
        avoid = [str(a) for a in avoid]
        for n in range(len(avoid), -1, -1):
            free = [d for d in items if d.id not in avoid[:n]]
            if free:
                return (rng or random).choice(free)
        return items[0]

    def first(self, word: str) -> Drawing | None:
        items = self._load().get(word)
        return items[0] if items else None

    def get(self, word: str, drawing_id: str) -> Drawing | None:
        return next((d for d in self._load().get(word, ()) if d.id == str(drawing_id)), None)
