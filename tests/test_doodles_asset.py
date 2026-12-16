"""The packaged Quick, Draw! selection (vv/draw/assets/doodles.json.gz): format, licence text, no unsuitable pictures."""
import gzip
import json
from pathlib import Path

import pytest

ASSET = Path(__file__).resolve().parent.parent / "vv" / "draw" / "assets" / "doodles.json.gz"
MIN_CATEGORIES = 300  # before the visual review; the review may drop categories that nobody can draw well
MAX_PER_CATEGORY = 20
EXCLUDED = {
    "rifle", "cannon", "sword", "knife", "axe", "syringe", "skull", "jail", "wine bottle", "wine glass", "lighter",
    "matches", "underwear", "animal migration", "camouflage", "squiggle", "stitches", "line", "goatee"}


@pytest.fixture(scope="module")
def pack():
    return json.loads(gzip.decompress(ASSET.read_bytes()))


def test_header_names_the_source_and_the_licence(pack):
    assert pack["version"] == 1
    assert "Google" in pack["source"] and "CC BY 4.0" in pack["source"]
    assert "https://github.com/googlecreativelab/quickdraw-dataset" in pack["source"]


def test_file_is_small_and_reproducible():
    raw = ASSET.read_bytes()
    assert len(raw) < 6_000_000
    assert raw[4:8] == b"\0\0\0\0"  # no time stamp in the gzip header


def test_categories(pack):
    cats = pack["categories"]
    assert len(cats) >= MIN_CATEGORIES
    assert not EXCLUDED & set(cats)


def test_every_drawing_is_valid(pack):
    for cat, drawings in pack["categories"].items():
        assert 1 <= len(drawings) <= MAX_PER_CATEGORY, cat
        ids = [d["id"] for d in drawings]
        assert len(set(ids)) == len(ids), f"{cat}: the same drawing twice"
        for d in drawings:
            assert isinstance(d["id"], str) and d["id"].isdigit(), cat
            assert d["strokes"], (cat, d["id"])
            points = 0
            for stroke in d["strokes"]:
                x, y = stroke
                assert len(x) == len(y) >= 1, (cat, d["id"])
                assert all(type(v) is int and 0 <= v <= 255 for v in (*x, *y)), (cat, d["id"])
                points += len(x)
            assert points >= 2, (cat, d["id"])


@pytest.mark.parametrize("cat", ["cat", "dog", "house", "car", "flower", "sun", "fish", "star", "tree", "apple"])
def test_favourites_have_a_choice(pack, cat):
    assert len(pack["categories"][cat]) >= 10
