"""The words of the drawing pad (words.json): names, synonyms, common words without a drawing, words we do not draw.

    v = Vocab(available=library.words())
    v.find("draw two kitties and a dinosaur", "en")   # [Hit("word", "cat", ..), Hit("missing", "dinosaur", ..)]
    v.phrase("cat", "zh")                             # "一隻貓"

words.json is edited by hand, one line per word. "art" = English article when a / an is wrong ("a pair of", "some", "");
"guard" = longer words that contain a known word but mean something else (馬上 is not a horse): they only hide the shorter word.
"""
from __future__ import annotations

import json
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
_CJK = re.compile(r"[㐀-鿿]")
_EDGE = " \t\r\n.,!?;:~。，！？、；：～…「」\"'"
_IRREGULAR = {"mouse": "mice", "foot": "feet", "tooth": "teeth", "goose": "geese", "child": "children", "person": "people",
              "ox": "oxen", "cactus": "cacti", "octopus": "octopi", "sheep": "sheep", "fish": "fish", "deer": "deer",
              "leaf": "leaves", "wolf": "wolves", "knife": "knives", "scarf": "scarves", "elf": "elves", "calf": "calves",
              "half": "halves", "loaf": "loaves", "shelf": "shelves", "thief": "thieves", "dwarf": "dwarves"}
# Words that are also verbs or colours: only a thing after "a", "the", a number or an adjective ("the cat I saw").
_WEAK = {"saw", "watch", "orange", "fly", "ring", "rose", "matches", "lighter", "light", "park", "kill", "hose", "slide", "swing", "tie"}
_BEFORE_WEAK = set("a an the my your his her our their some one two three four five six another more any big small little tiny huge giant "
                   "new old pretty cute funny nice cool red yellow green blue purple pink brown black white gray grey gold golden and or "
                   "draw paint sketch me us".split())
_NOT_AFTER_WEAK = set("a an the it this that them him her me my your i you we one ones".split())


def plurals(word: str) -> set[str]:
    """Plural forms of the last word of a term, with the usual spelling mistakes of children and speech recognition."""
    head, _, last = word.rpartition(" ")
    if last in _IRREGULAR:
        forms = {_IRREGULAR[last], last + "s" if last[-1] not in "shx" else last + "es"}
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
    """Length-preserving folding: lower case, full-width letters, and Traditional -> Simplified for every character we know."""
    from ..textnorm import to_simplified
    chars = sorted({c for t in terms for c in t if _CJK.match(c)} | set("臺檯裏麵鐘鍾"))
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
        self._order = {g["id"]: i for i, g in enumerate(self._groups)}
        self._compile(data)

    # ---------- matching ----------

    def _compile(self, data: dict) -> None:
        terms: list[tuple[str, str, str]] = []          # (kind, key, term), in order of priority
        for key, w in self._words.items():
            kind = "word" if key in self._avail else "missing"
            terms += [(kind, key, t) for t in (w["en"], w["zh"], *w["syn_en"], *w["syn_zh"])]
        for key, w in self._missing.items():
            terms += [("missing", key, t) for t in (w["en"], w["zh"], *w["syn_en"], *w["syn_zh"])]
        for lang in ("en", "zh"):
            terms += [("blocked", t, t) for t in data["blocked"][lang]]
            terms += [("guard", t, t) for t in data.get("guard", {}).get(lang, ())]
        self._table = _char_map(t for _, _, t in terms)
        en: dict[str, tuple[str, str]] = {}
        zh: dict[str, tuple[str, str]] = {}
        for kind, key, term in terms:
            norm = term.translate(self._table)
            if _CJK.search(norm):
                zh.setdefault(norm, (kind, key))
            else:
                en.setdefault(" ".join(_TOKEN.findall(norm)), (kind, key))
        self._plural: set[str] = set()
        for term, value in list(en.items()):            # generated forms never replace a written one
            for form in plurals(term) if value[0] != "guard" else ():
                if form not in en:
                    en[form] = value
                    self._plural.add(form)
        for term, value in list(en.items()):            # "hotdog", "icecream"
            parts = term.split(" ")
            if len(parts) == 2 and min(map(len, parts)) >= 3 and value[0] != "guard":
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
        found = self._find_en(norm) + self._find_zh(norm)
        found.sort(key=lambda h: (h.start - h.end, h.start))
        taken: list[Hit] = []
        for h in found:
            if all(h.end <= t.start or h.start >= t.end for t in taken):
                taken.append(h)
        taken.sort(key=lambda h: h.start)
        return self._heads(norm, [h for h in taken if h.kind != "guard"])

    def _find_en(self, norm: str) -> list[Hit]:
        toks = [(m.group(), m.start(), m.end()) for m in _TOKEN.finditer(norm)]
        plain = [t[:-2] if t.endswith("'s") else t for t, _, _ in toks]
        out: list[Hit] = []
        for i, word in enumerate(plain):
            for n in range(min(self._en_first.get(word, 0), len(plain) - i), 0, -1):
                term = " ".join(plain[i:i + n])
                hit = self._en.get(term)
                if hit and not (n == 1 and term in _WEAK and not self._strong(plain, i)):
                    out.append(Hit(*hit, toks[i][1], toks[i + n - 1][2]))
            if i + 1 < len(plain) and len(word) >= 3 and len(plain[i + 1]) >= 3:      # "snow man", "butter fly"
                hit = self._en.get(word + plain[i + 1])
                if hit and norm[toks[i][2]:toks[i + 1][1]] in (" ", "-"):
                    out.append(Hit(*hit, toks[i][1], toks[i + 1][2]))
        return out

    @staticmethod
    def _strong(plain: list[str], i: int) -> bool:
        if i + 1 < len(plain) and plain[i + 1] in _NOT_AFTER_WEAK:
            return False
        if plain[i] == "orange":                        # alone it is the colour
            return i > 0 and plain[i - 1] in ("a", "an", "one", "another", "big", "little", "small")
        return i == 0 or plain[i - 1] in _BEFORE_WEAK

    def _find_zh(self, norm: str) -> list[Hit]:
        out: list[Hit] = []
        for i, c in enumerate(norm):
            for n in self._zh_first.get(c, ()):
                hit = self._zh.get(norm[i:i + n])
                if hit and i + n <= len(norm):
                    out.append(Hit(*hit, i, i + n))
        return out

    def _heads(self, norm: str, hits: list[Hit]) -> list[Hit]:
        """"apple tree", "mom's car", "a bowl of noodles", 「爸爸的車」「蘋果樹」: only the thing itself, not the word that describes it."""
        out = []
        for h, nxt in zip(hits, hits[1:] + [None]):
            if nxt is not None and h.kind != "blocked":
                word, gap = norm[h.start:h.end], norm[h.end:nxt.start]
                if _CJK.search(word):
                    drop = gap in ("的", "的小", "的大") or (not gap and norm[nxt.start:nxt.end] in ("树", "车"))
                else:
                    drop = gap == " of " or (gap in (" ", "-") and (word.endswith("'s") or word not in self._plural))
                if drop:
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
        """1-3 things that we can draw instead of this one, the closest first."""
        if key in self._missing:
            alts = [a for a in self._missing[key]["alts"] if a in self._avail]
            if alts:
                return alts
            group = next((self._words[a]["group"] for a in self._missing[key]["alts"]), None)
        elif key in self._words:
            group = self._words[key]["group"]
        else:
            return []
        picks = self.picks()
        return ([k for k in picks if k != key and self._words[k]["group"] == group] or [k for k in picks if k != key])[:3]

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
