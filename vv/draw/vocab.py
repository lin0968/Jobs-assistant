"""The words of the drawing pad (words.json): names, synonyms, common words without a drawing, words we do not draw.

    v = Vocab(available=library.words())
    v.find("draw two kitties and a dinosaur", "en")   # [Hit("word", "cat", ..), Hit("missing", "dinosaur", ..)]
    v.phrase("cat", "zh")                             # "一隻貓"

words.json is edited by hand, one entry per line:
- words: one entry per category of the dataset. "mw" = measure word, "art" = English article when a / an is wrong ("a pair of",
  "some", ""), "pick" = in the tap picker, "alts" = what to offer when the drawing is not in the library.
- any: a kind of thing ("an animal", 「水果」): the child gets one of "of".
- missing: words children ask for that have no drawing, with 1-3 "alts".
- blocked: not for children. guard: longer words that contain a known word but mean something else (馬上 is not a horse).
Synonyms: plurals are made here. "a>son" = "son" only after "a" (the hit is "son"); "^人$" = only when it is the whole text.
"""
from __future__ import annotations

import json
import random
import re
from functools import lru_cache
from pathlib import Path
from typing import Iterable, NamedTuple

WORDS_FILE = Path(__file__).with_name("words.json")


class Hit(NamedTuple):
    kind: str   # "word" | "missing" | "blocked"
    key: str    # key of words / missing; for "blocked" the blocked term
    start: int
    end: int


_TOKEN = re.compile(r"[a-zé0-9]+(?:'[a-z]+)?")
_CJK = re.compile(r"[ㄅ-ㄩ㐀-鿿]")
_EDGE = " \t\r\n.,!?;:~。，！？、；：～…「」\"'"
_IRREGULAR = {"mouse": "mice", "foot": "feet", "tooth": "teeth", "goose": "geese", "child": "children", "person": "people",
              "ox": "oxen", "cactus": "cacti", "octopus": "octopi", "sheep": "sheep", "fish": "fish", "deer": "deer",
              "leaf": "leaves", "wolf": "wolves", "knife": "knives", "scarf": "scarves", "elf": "elves", "calf": "calves",
              "half": "halves", "loaf": "loaves", "shelf": "shelves", "thief": "thieves", "dwarf": "dwarves"}
# Also verbs, colours or small words: a thing only after "a", "the", a number or an adjective ("the cat I saw").
_WEAK = set("saw watch orange fly ring rose matches lighter light park hose slide swing tie pair iron stamp tape cook pie space".split())
_BEFORE_WEAK = set("a an the my your his her our their some one two three four five six another more any big small little tiny huge giant "
                   "new old pretty cute funny nice cool red yellow green blue purple pink brown black white gray grey gold golden and or "
                   "draw paint sketch me us of".split())
_NOT_AFTER_WEAK = set("a an the it this that them him her me my your i you we one ones".split())
_BODY = set("arm ear elbow eye face finger foot hand knee leg mouth nose toe tooth".split())
_ARTICLES = ("a", "an", "one", "another", "big", "little", "small")
# "a dog in the forest": a place, not one more thing to draw
_PLACE_EN = re.compile(r"\b(?:in|on|at|into|under|over|from|through|to|inside|near|by|behind|across|beside|around)(?: (?:the|a|an|my|his|her|its|their|some))?(?: \w+)? $")
_PLACE_ZH = re.compile(r"[在到去从](?:一[一-鿿])?$")
_INSIDE_ZH = re.compile(r"(?:里|上|下|中|边|旁)(?:面|边)?的?")
# body parts belong to the thing before them ("a cat with big eyes", 「鱷魚有大牙齒」), except in a list
_LIST = re.compile(r"[ ,，、]*(?:(?:and|or|plus|then|also|&)\b|和|跟|还有|与|加)?[ ,，]*(?:(?:a|an|the|one|two|some) )?(?:[一两二三]?[只个张颗条双])?")
_VERB_ZH = "戴穿拿抱骑吃坐有背开玩踢打喝咬喷会在着著正"      # 「戴帽子的貓」


def _tokens(norm: str) -> list[str]:
    return [t[:-2] if t.endswith("'s") else t for t in _TOKEN.findall(norm)]


def plurals(term: str) -> set[str]:
    """Plural forms of an English term, with the usual spelling variants."""
    head, _, last = term.rpartition(" ")
    if last in _IRREGULAR:
        forms = {_IRREGULAR[last], last + ("es" if last[-1] in "shx" else "s")}
    elif last.endswith("man") and last not in ("human", "roman", "german"):
        forms = {last[:-3] + "men", last + "s"}
    elif re.search(r"[^aeiou]y$", last):
        forms = {last[:-1] + "ies"}
    elif re.search(r"(?:s|x|z|ch|sh)$", last):
        forms = {last + "es"}
    elif last.endswith("o"):
        forms = {last + "s", last + "es"}
    else:
        forms = {last + "s"}
    return {f"{head} {f}" if head else f for f in forms}


@lru_cache(maxsize=1)
def _load() -> dict:
    return json.loads(WORDS_FILE.read_text(encoding="utf-8"))


def _char_map(terms: Iterable[str]) -> dict[int, str]:
    """Folding that keeps the length: lower case, full-width letters, Traditional -> Simplified for every character we know."""
    from ..textnorm import to_simplified
    chars = sorted({c for t in terms for c in t if _CJK.match(c)} | set("臺檯裏麵鐘鍾從"))
    table = {ord(c): s for c, s in zip(chars, map(to_simplified, chars)) if len(s) == 1 and s != c}
    for i in range(26):
        table[ord("A") + i] = table[0xFF21 + i] = table[0xFF41 + i] = chr(ord("a") + i)
    table.update({0x2019: "'", 0x2018: "'", 0xFF07: "'"})
    return table


class Vocab:
    def __init__(self, available: Iterable[str] | None = None):
        data = _load()
        self._words: dict[str, dict] = data["words"]
        self._missing: dict[str, dict] = data["missing"]
        self._groups: list[dict] = data["groups"]
        self._avail = set(self._words) if available is None else set(available) & set(self._words)
        self._any = {"*" + k: [w for w in a["of"] if w in self._avail] for k, a in data["any"].items()}
        self._order = {g["id"]: i for i, g in enumerate(self._groups)}
        self._compile(data)

    # ---------- matching ----------

    def _compile(self, data: dict) -> None:
        terms: list[tuple[str, str, str]] = []          # (kind, key, term), in order of priority
        for key, w in self._words.items():
            kind = "word" if key in self._avail else "missing"
            terms += [(kind, key, t) for t in (w["en"], w["zh"], *w["syn_en"], *w["syn_zh"])]
        for key, a in data["any"].items():
            if self._any["*" + key]:
                terms += [("word", "*" + key, t) for t in (*a["syn_en"], *a["syn_zh"])]
        for key, w in self._missing.items():
            terms += [("missing", key, t) for t in (w["en"], w["zh"], *w["syn_en"], *w["syn_zh"])]
        for lang in ("en", "zh"):
            terms += [("blocked", t.split(">")[-1], t) for t in data["blocked"][lang]]
            terms += [("guard", t, t) for t in data["guard"][lang]]
        self._table = _char_map(t for _, _, t in terms)
        # term -> (kind, key, length of the context in front that is not part of the hit: tokens or characters)
        en: dict[str, tuple[str, str, int]] = {}
        zh: dict[str, tuple[str, str, int]] = {}
        self._exact: dict[str, tuple[str, str]] = {}
        for kind, key, term in terms:
            norm = term.translate(self._table)
            if norm[0] == "^":
                self._exact[norm.strip("^$")] = (kind, key)
                continue
            before, _, core = norm.rpartition(">")
            if _CJK.search(norm):
                zh.setdefault(before + core, (kind, key, len(before)))
            else:
                context = _tokens(before)
                en.setdefault(" ".join([*context, *_tokens(core)]), (kind, key, len(context)))
        self._plural: set[str] = set()
        for term, value in list(en.items()):            # generated forms never replace a written one
            if value[0] != "guard" and not value[2]:
                for form in plurals(term):
                    if form not in en:
                        en[form] = value
                        self._plural.add(form)
        for term, value in list(en.items()):            # "hotdog", "icecream"
            parts = term.split(" ")
            if len(parts) == 2 and min(map(len, parts)) >= 3 and value[0] != "guard" and not value[2]:
                if en.setdefault("".join(parts), value) is value and term in self._plural:
                    self._plural.add("".join(parts))
        self._en, self._zh = en, zh
        self._en_first: dict[str, int] = {}
        for term in en:
            first, n = term.split(" ", 1)[0], term.count(" ") + 1
            self._en_first[first] = max(n, self._en_first.get(first, 0))
        lengths: dict[str, set[int]] = {}
        for term in zh:
            lengths.setdefault(term[0], set()).add(len(term))
        self._zh_first = {c: tuple(sorted(ls, reverse=True)) for c, ls in lengths.items()}

    def find(self, text: str, lang: str = "zh") -> list[Hit]:
        """Known words in the text, in order of appearance; overlaps go to the longest. Both languages are always searched."""
        norm = (text or "").translate(self._table)
        whole = norm.strip(_EDGE)
        if hit := self._exact.get(whole):
            i = norm.index(whole)
            return [Hit(*hit, i, i + len(whole))]
        found = self._find_en(norm) + self._find_zh(norm)
        found.sort(key=lambda f: (f[0].start - f[0].end, -f[1], f[0].start))
        taken: list[Hit] = []
        for h, _ in found:
            if all(h.end <= t.start or h.start >= t.end for t in taken):
                taken.append(h)
        taken.sort(key=lambda h: h.start)
        hits = self._things(norm, [h for h in taken if h.kind != "guard"])
        return [h._replace(key=random.choice(self._any[h.key])) if h.key[0] == "*" else h for h in hits]

    def _find_en(self, norm: str) -> list[tuple[Hit, int]]:
        toks, plain = list(_TOKEN.finditer(norm)), _tokens(norm)
        out = []
        for i, word in enumerate(plain):
            for n in range(min(self._en_first.get(word, 0), len(plain) - i), 0, -1):
                term = " ".join(plain[i:i + n])
                hit = self._en.get(term)
                if hit and not (n == 1 and term in _WEAK and not self._strong(plain, i)):
                    kind, key, skip = hit
                    out.append((Hit(kind, key, toks[i + skip].start(), toks[i + n - 1].end()), skip))
            if i + 1 < len(plain) and len(word) >= 3 and len(plain[i + 1]) >= 3:      # "snow man", "butter fly"
                hit = self._en.get(word + plain[i + 1])
                if hit and not hit[2] and norm[toks[i].end():toks[i + 1].start()] in (" ", "-"):
                    out.append((Hit(*hit[:2], toks[i].start(), toks[i + 1].end()), 0))
        return out

    @staticmethod
    def _strong(plain: list[str], i: int) -> bool:
        if i + 1 < len(plain) and plain[i + 1] in _NOT_AFTER_WEAK:
            return False
        if plain[i] in ("orange", "lighter"):           # alone: a colour, "make it lighter"
            return i > 0 and plain[i - 1] in _ARTICLES
        return i == 0 or plain[i - 1] in _BEFORE_WEAK

    def _find_zh(self, norm: str) -> list[tuple[Hit, int]]:
        out = []
        for i, c in enumerate(norm):
            for n in self._zh_first.get(c, ()):
                if i + n <= len(norm) and (hit := self._zh.get(norm[i:i + n])):
                    out.append((Hit(hit[0], hit[1], i + hit[2], i + n), hit[2]))
        return out

    def _things(self, norm: str, hits: list[Hit]) -> list[Hit]:
        """One hit per thing. A word that only describes the next one becomes part of it: "robot dog", "mom's car", "a bowl of
        noodles", 「爸爸的車」「蘋果樹」; places and body parts are left out: "in the forest", "on his head"."""
        out: list[Hit] = []
        start = None                                    # start of the description in front of the next hit
        has_word = any(h.kind == "word" for h in hits)
        for h, nxt in zip(hits, [*hits[1:], None]):
            if start is not None:
                h, start = h._replace(start=start), None
            word, zh = norm[h.start:h.end], _CJK.search(norm, h.start, h.end) is not None
            if nxt is not None and h.kind != "blocked" and nxt.kind != "blocked":
                gap = norm[h.end:nxt.start]
                if word == "orange" and gap == " ":     # "an orange cat": the caller reads the colour
                    continue
                if zh:
                    part = gap in ("的", "的小", "的大") or not gap and (h.kind == "missing" or norm[nxt.start:nxt.end] in ("树", "车"))
                else:
                    part = gap == " of " or gap in (" ", "-") and (
                        word.endswith("'s") or word not in self._plural and (h.kind == "missing" or self.group(h.key) != self.group(nxt.key)))
                if part:
                    start = h.start
                    while zh and start > 0 and h.start - start < 3 and norm[start - 1] in _VERB_ZH:
                        start -= 1
                    continue
            before = norm[out[-1].end if out else 0:h.start]
            if out and h.key in _BODY and not _LIST.fullmatch(before):
                continue
            if has_word and h.kind == "missing":
                if _PLACE_ZH.search(before) or _INSIDE_ZH.match(norm, h.end) if zh else out and _PLACE_EN.search(before):
                    continue
            out.append(h)
        return out

    # ---------- names ----------

    def _entry(self, key: str) -> dict | None:
        return self._words.get(key) or self._missing.get(key)

    def label(self, key: str) -> dict[str, str]:
        e = self._entry(key)
        return {"en": e["en"], "zh": e["zh"]} if e else {"en": key, "zh": key}

    def phrase(self, key: str, lang: str) -> str:
        """With its article or measure word: "a cat", "an apple", "a pair of scissors", 「一隻貓」."""
        e = self._entry(key)
        if e is None:
            return key
        if lang == "zh":
            return f"一{e['mw']}{e['zh']}" if e["mw"] else e["zh"]
        art = e.get("art")
        if art is None:
            art = "an" if e["en"][0].lower() in "aeiou" else "a"
        return f"{art} {e['en']}".strip()

    def alts(self, key: str) -> list[str]:
        """1-3 things that we can draw instead of this one, the closest first. Every known word has an answer: the hand-picked
        "alts", otherwise the first picks of its group."""
        e = self._entry(key)
        if e is None:
            return []
        wanted = e.get("alts", [])
        alts = [a for a in wanted if a in self._avail and a != key]
        if alts:
            return alts[:3]
        group = e.get("group") or next((self._words[a]["group"] for a in wanted), None)
        picks = [k for k in self.picks() if k != key]
        return ([k for k in picks if self._words[k]["group"] == group] or picks)[:3]

    def group(self, key: str) -> str | None:
        return self._words[key]["group"] if key in self._words else None

    def groups(self) -> list[dict]:
        """The groups of the tap picker with their pick words (only words that have a drawing)."""
        picks = self.picks()
        out = [{"id": g["id"], "label": {"en": g["en"], "zh": g["zh"]}, "words": [k for k in picks if self._words[k]["group"] == g["id"]]}
               for g in self._groups]
        return [g for g in out if g["words"]]

    def picks(self) -> list[str]:
        ks = [k for k, w in self._words.items() if w.get("pick") and k in self._avail]
        return sorted(ks, key=lambda k: self._order[self._words[k]["group"]])
