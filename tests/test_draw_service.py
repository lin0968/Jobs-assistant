"""DrawService (vv/draw/service.py) and the doodle library: events, lines, offers, variants, missing assets."""
from __future__ import annotations

import gzip
import json
import random
import re

import pytest

from vv.draw import DrawService, Library
from vv.draw.intent import COLORS
from vv.draw.service import SAY
from vv.draw.vocab import Vocab

STROKES = [[[0, 100, 255], [0, 50, 255]], [[10, 20], [30, 40]]]


def write_pack(path, words, n=4):
    cats = {w: [{"id": f"{w}-{i}", "strokes": STROKES} for i in range(n)] for w in words}
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump({"version": 1, "source": "test", "categories": cats}, f)
    return path


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def svc(clock):
    return DrawService(rng=random.Random(5), clock=clock)


def turn(svc, text, pad=None, key="k", lang="en", **kw):
    cmd = svc.match(text, key=key, pad=pad, lang=lang, kids=kw.get("kids", False))
    return None if cmd is None else svc.run(cmd, key=key, user="alice", lang=lang, **kw)


def pad(res):
    it = res.event["items"]
    return {"open": True, "word": it[0]["word"], "id": it[0]["id"], "words": [i["word"] for i in it]}


def test_show(svc):
    r = turn(svc, "draw a cat")
    assert (r.op, r.event["type"], r.event["op"], r.event["say"]) == ("show", "draw", "show", r.say)
    (item,) = r.event["items"]
    assert item["word"] == "cat" and item["label"] == {"en": "cat", "zh": "貓"} and "a cat" in r.say.lower()
    assert item["strokes"] == svc.library.get("cat", item["id"]).strokes and 0 <= item["variant"] < item["variants"]
    assert "color" not in r.event
    json.dumps(r.event)
    assert "一隻貓" in turn(svc, "畫一隻貓", lang="zh").say


def test_several_items_and_colour(svc):
    r = turn(svc, "draw a cat and a dog")
    assert [i["word"] for i in r.event["items"]] == ["cat", "dog"] and "a cat and a dog" in r.say.lower()
    r = turn(svc, "畫一隻貓和一隻狗", lang="zh")
    assert "一隻貓和一隻狗" in r.say
    r = turn(svc, "draw two cats")
    assert len({i["id"] for i in r.event["items"]}) == 2 and "two cats" in r.say.lower()
    assert "兩隻貓" in turn(svc, "畫兩隻貓", lang="zh").say
    r = turn(svc, "draw a red car")
    assert r.event["color"] == COLORS["red"][0] and "red" in r.say.lower()
    assert len(turn(svc, "draw a cat, a dog, a bird and a fish").event["items"]) == 3


def test_another_one_never_repeats_what_was_just_seen(svc):
    r = turn(svc, "draw a cat")
    seen = [r.event["items"][0]["id"]]
    for _ in range(15):
        r = turn(svc, "another one", pad(r))
        assert r.op == "show" and r.event["items"][0]["word"] == "cat"
        seen.append(r.event["items"][0]["id"])
    assert len(set(seen)) == len(seen)
    for _ in range(30):                                  # all seen: the oldest come back, never the one on the pad
        last = r.event["items"][0]["id"]
        r = turn(svc, "再一個", pad(r), lang="zh")
        assert r.event["items"][0]["id"] != last


def test_another_key_and_empty_pad(svc):
    r = turn(svc, "another one", {"open": True})
    assert r.op == "show" and r.event["items"][0]["word"] in svc.vocab.picks()


def test_add_random_and_how(svc):
    r = turn(svc, "draw a cat")
    r2 = turn(svc, "再加一個太陽", pad(r), lang="zh")
    assert r2.op == "add" and r2.event["items"][0]["word"] == "sun" and "太陽" in r2.say
    r = turn(svc, "draw something")
    assert r.op == "show" and r.event["items"][0]["word"] in svc.vocab.picks()
    animals = {w for w in svc.library.words() if svc.vocab.group(w) == "animals"}
    assert turn(svc, "畫一隻動物", lang="zh").event["items"][0]["word"] in animals
    assert "fish" in turn(svc, "how do you draw a fish").say


def test_missing_word_offer_and_answers(svc, clock):
    r = turn(svc, "draw a dinosaur")
    words = [o["word"] for o in r.event["options"]]
    assert r.op == "offer" and 2 <= len(words) <= 3 and all(o["strokes"] and o["label"]["zh"] for o in r.event["options"])
    assert "dinosaur" in r.say and all(svc.vocab.phrase(w, "en") in r.say for w in words)
    r = turn(svc, "the second one")
    assert r.op == "show" and r.event["items"][0]["word"] == words[1]
    assert turn(svc, "the first one") is None            # answered: the offer is gone

    turn(svc, "畫恐龍", lang="zh")
    assert turn(svc, "好", lang="zh").event["items"][0]["word"] == words[0]

    turn(svc, "draw a dinosaur")
    assert turn(svc, "yes", key="somebody else") is None
    assert svc.match("um", key="k") is None              # a filler does not end the question
    clock.t += 89
    assert turn(svc, "yes").op == "show"

    turn(svc, "draw a dinosaur")
    clock.t += 91
    assert turn(svc, "yes") is None

    turn(svc, "draw a dinosaur")
    assert svc.match("what is a dragon?", key="k") is None
    assert turn(svc, "yes") is None                      # the talk went on

    turn(svc, "draw a dinosaur")
    svc.forget("k")
    assert turn(svc, "yes") is None

    turn(svc, "draw a dinosaur")
    assert turn(svc, "draw a cat").event["items"][0]["word"] == "cat"
    assert turn(svc, "yes") is None

    turn(svc, "draw a dinosaur")
    assert turn(svc, "no").op == "picker"
    turn(svc, "draw a dinosaur")
    assert turn(svc, "something else").op == "offer"


def test_unknown_and_blocked(svc):
    r = turn(svc, "draw a flibber")
    assert r.op == "offer" and len(r.event["options"]) == 3 and "flibber" not in r.say
    r = turn(svc, "draw a gun")
    assert r.op == "offer" and "something else" in r.say and "gun" not in json.dumps([o["word"] for o in r.event["options"]])
    assert "我們畫別的吧" in turn(svc, "畫一把槍", lang="zh").say


def test_missing_word_next_to_a_known_one(svc):
    r = turn(svc, "draw a cat and a dinosaur")
    assert r.op == "show" and [i["word"] for i in r.event["items"]] == ["cat"] and "dinosaur" in r.say


@pytest.mark.parametrize("text,op,extra", [
    ("make it blue", "color", {"color": COLORS["blue"][0], "name": "blue"}), ("the eraser", "tool", {"tool": "eraser"}),
    ("bigger", "size", {"delta": 1}), ("thinner", "size", {"delta": -1}), ("undo", "undo", {}), ("redo", "redo", {}),
    ("start over", "clear", {}), ("again", "again", {}), ("what can you draw", "picker", {}), ("my drawings", "gallery", {}),
    ("let's draw", "open", {})])
def test_simple_ops(svc, text, op, extra):
    for lang in ("en", "zh"):
        r = turn(svc, text, {"open": True, "word": "cat", "words": ["cat"]}, lang=lang)
        assert r.event == {"type": "draw", "op": op, "say": r.say, **extra} and r.say


def test_save_close_done(svc):
    p = {"open": True, "word": "cat", "words": ["cat"]}
    assert turn(svc, "save it", p).op == "save"
    r = turn(svc, "save it", p, can_save=False)
    assert (r.op, r.say) == ("none", "Saving is off. Ask your mum or dad.")
    r = turn(svc, "存起來", p, lang="zh", can_save=False)
    assert (r.op, r.say) == ("none", "現在不能存喔，請爸爸媽媽幫忙。")
    assert turn(svc, "close the pad", p).op == "close"
    r = turn(svc, "close the pad", p, kids=True)
    assert (r.op, r.say) == ("none", "Ask your mum or dad to unlock.")
    assert turn(svc, "I'm done", p).op == "close" and turn(svc, "I'm done", p, kids=True).op == "none"


def test_lines_are_complete_short_and_vary(svc):
    assert SAY["en"].keys() == SAY["zh"].keys()
    for lang, lines in SAY.items():
        for kind, options in lines.items():
            assert options and all(len(s) < (80 if lang == "en" else 40) for s in options), kind
            assert all((re.search(r"[一-鿿]", s) is not None) == (lang == "zh") for s in options), kind
            fields = [set(re.findall(r"{(\w)}", s.lower())) for s in options]
            assert kind in ("another",) or all(f == fields[0] for f in fields), kind
    said = [turn(svc, "undo", {"open": True}).say for _ in range(6)]
    assert all(a != b for a, b in zip(said, said[1:]))


def test_a_word_or_the_asset_is_missing(tmp_path, caplog):
    lib = Library(write_pack(tmp_path / "p.json.gz", ["cat", "dog", "dragon"]))
    svc = DrawService(library=lib, rng=random.Random(1))
    r = turn(svc, "draw a fish")                         # a word of the list without drawings in this pack
    assert r.op == "offer" and {o["word"] for o in r.event["options"]} <= {"cat", "dog", "dragon"}
    svc = DrawService(library=Library(tmp_path / "nothing.json.gz"))
    for _ in range(3):
        r = turn(svc, "draw a cat")
        assert r.op == "none" and r.say and "items" not in r.event
    assert turn(svc, "let's draw").op == "open" and svc.words() == {"groups": []} and svc.item("cat") is None
    assert sum("library is empty" in m for m in caplog.messages) == 1
    (tmp_path / "bad.json.gz").write_bytes(b"not gzip")
    assert Library(tmp_path / "bad.json.gz").words() == set()


def test_library(tmp_path):
    lib = Library(write_pack(tmp_path / "p.json.gz", ["cat"], n=3))
    rng = random.Random(3)
    assert lib.words() == {"cat"} and lib.pick("dog") is None and lib.get("cat", "nope") is None
    assert lib.pick("cat", ["cat-0", "cat-1"], rng).id == "cat-2"
    assert lib.pick("cat", ["cat-2", "cat-1", "cat-0"], rng).id == "cat-0"      # all seen: the oldest again
    assert {lib.pick("cat", (), rng).id for _ in range(40)} == {"cat-0", "cat-1", "cat-2"}
    assert (lib.get("cat", "cat-1").variant, lib.get("cat", "cat-1").variants) == (1, 3)


def test_another_source_can_be_plugged_in():
    class Robot:                                         # an image model later: words(), pick(), get()
        def words(self):
            return {"cat"}

        def pick(self, word, avoid=(), rng=None):
            from vv.draw import Drawing
            return Drawing("new", STROKES) if word == "cat" else None

        def get(self, word, drawing_id):
            return self.pick(word)

    svc = DrawService(library=Robot())
    assert turn(svc, "draw a cat").event["items"][0]["id"] == "new" and len(svc.words()["groups"]) == 1


def test_memory_is_bounded(svc, monkeypatch):
    monkeypatch.setattr("vv.draw.service.MAX_KEYS", 5)
    for i in range(20):
        turn(svc, "draw a cat", key=f"k{i}")
    assert len(svc._mem) == 5


def test_vocabulary_phrases_fit_the_lines():
    v = Vocab(available=Library().words())
    assert v.phrase("cat", "zh") == "一隻貓" and v.phrase("scissors", "en").endswith("scissors")


def test_knows_has_no_side_effects():
    from vv.draw import DrawService
    s = DrawService()
    s.run(s.match("draw a dinosaur", key="k"), key="k")
    offer = s._mem["k"].offer
    assert offer and s.knows("yes", key="k") and not s.knows("what time is it", key="k") and not s.knows("yes", key="new")
    assert s._mem["k"].offer == offer and "new" not in s._mem
