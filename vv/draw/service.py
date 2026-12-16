"""DrawService: turns a sentence into a page event of the drawing pad plus one short spoken line (contract C3/C4).

    svc = DrawService(saved=SavedDrawings(lambda: data_dir))
    cmd = svc.match(text, key=session.token, pad=…, lang="zh", kids=False)      # rules only (vv/draw/intent.py)
    res = svc.run(cmd, key=session.token, user=…, lang=…, can_save=True, kids=False)      # res.say, res.event

Kept per key (a login session), in memory only: the open offer (90 s), the drawings shown last, the last lines said.
Logs: op names and counts only.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field

from .intent import COLORS, DrawCommand, Pad, parse
from .library import Drawing, Library
from .saved import SavedDrawings

log = logging.getLogger("vv.draw")

OFFER_TTL = 90.0
SEEN = 24           # drawings remembered per key
MAX_KEYS = 500

SAY = {
    "en": {
        "show": ["Here you go, {x}!", "Look, {x}!", "Ta-da! {X}!"],
        "how": ["Watch me draw {x}!", "Look, this is how I draw {x}!"],
        "add": ["Okay, and {x}!", "Look, {x} too!", "I added {x}!"],
        "another": ["How about this one?", "Look, a different one!", "Here is another one!"],
        "random": ["How about {x}?", "Surprise! {X}!", "I know! {X}!"],
        "invite": ["Now you can colour it in!", "What colour shall we use?", "Tap a colour and paint it!"],
        "paint": ["The {c} paint is ready.", "I picked {c} for you."],
        "also_missing": ["I can't draw {m} yet."],
        "missing": ["I can't draw {m} yet. Shall I draw {o}?", "{M} is too hard for me. How about {o}?"],
        "unknown": ["I can't draw that yet. Shall I draw {o}?", "I don't know that one yet. How about {o}?"],
        "blocked": ["Let's draw something else! How about {o}?", "Let's draw something else! Shall I draw {o}?"],
        "more": ["Okay! How about {o}?", "Then how about {o}?"],
        "decline": ["Okay! What would you like to draw?", "No problem! Pick something you like."],
        "again": ["Watch, here it comes again!", "Once more! Watch closely."],
        "undo": ["Okay, one step back.", "Okay, that's gone."],
        "redo": ["Okay, it's back!", "There it is again."],
        "clear": ["A new page! What shall we draw?", "All clean! What shall we draw now?"],
        "color": ["{C}! Good choice.", "Okay, {c}!", "{C} is ready."],
        "eraser": ["Here is the eraser.", "Okay, the eraser."],
        "brush": ["Here is the brush.", "Okay, the brush."],
        "pen": ["Here is the pen.", "Okay, the pen."],
        "fill": ["Tap a spot and I'll fill it.", "Okay, tap where you want the colour."],
        "thicker": ["Okay, thicker!", "Now it's thicker."],
        "thinner": ["Okay, thinner!", "Now it's thinner."],
        "save": ["Okay, I'm saving it.", "I'll keep it for you!"],
        "save_off": ["Saving is off. Ask your mum or dad."],
        "open": ["Let's draw! What would you like?", "Let's draw! What shall I draw for you?"],
        "close": ["Okay, the drawing pad is closed.", "Okay, see you next time!"],
        "locked": ["Ask your mum or dad to unlock."],
        "done": ["Wow, well done! What shall we draw next?", "That looks great! Shall we draw something else?"],
        "picker": ["Pick one! What shall we draw?", "I can draw all of these. Which one do you like?"],
        "gallery": ["Here are your drawings.", "Look, your drawings!"],
        "empty": ["What shall we draw?", "Tell me what to draw!"],
        "broken": ["I can't draw right now, sorry."],
    },
    "zh": {
        "show": ["{x}來囉！", "你看，{x}！", "噹噹！{x}！"],
        "how": ["看我畫{x}喔！", "你看，{x}這樣畫！"],
        "add": ["好，再加{x}！", "{x}也來囉！"],
        "another": ["這個怎麼樣？", "換這一個！", "你看，不一樣的喔！"],
        "random": ["我們來畫{x}吧！", "猜猜看……是{x}！"],
        "invite": ["來塗顏色吧！", "你想塗什麼顏色呢？", "選一個顏色塗塗看！"],
        "paint": ["{c}準備好囉！", "幫你選好{c}了！"],
        "also_missing": ["{m}我還不會畫喔。"],
        "missing": ["我還不會畫{m}耶。要不要畫{o}？", "{m}好難喔，我還不會。畫{o}好不好？"],
        "unknown": ["這個我還不會畫耶。要不要畫{o}？", "這個我還沒學會。畫{o}好不好？"],
        "blocked": ["我們畫別的吧！要不要畫{o}？", "我們畫別的吧！畫{o}好不好？"],
        "more": ["好！那{o}呢？", "那畫{o}好不好？"],
        "decline": ["好！那你想畫什麼呢？", "沒關係！選一個你喜歡的吧。"],
        "again": ["再看一次喔！", "仔細看喔！"],
        "undo": ["好，回到上一步。", "好，拿掉囉。"],
        "redo": ["好，變回來囉！", "好，又回來了！"],
        "clear": ["新的一張紙！要畫什麼呢？", "擦乾淨囉！接下來畫什麼呢？"],
        "color": ["好，用{c}！", "{c}來囉！", "{c}，好漂亮！"],
        "eraser": ["橡皮擦來囉！", "好，用橡皮擦。"],
        "brush": ["筆刷來囉！", "好，用筆刷。"],
        "pen": ["畫筆來囉！", "好，用筆畫。"],
        "fill": ["點一下，就會塗滿喔！", "好，點你想塗的地方。"],
        "thicker": ["好，變粗囉！", "粗一點囉！"],
        "thinner": ["好，變細囉！", "細一點囉！"],
        "save": ["好，幫你存起來！", "好，我幫你收好。"],
        "save_off": ["現在不能存喔，請爸爸媽媽幫忙。"],
        "open": ["我們來畫畫吧！你想畫什麼呢？", "來畫畫囉！要畫什麼呢？"],
        "close": ["好，畫圖板關起來囉。", "好，下次再來畫！"],
        "locked": ["請爸爸媽媽幫你解鎖喔。"],
        "done": ["哇，畫得好棒！接下來要畫什麼呢？", "好漂亮喔！還想畫什麼呢？"],
        "picker": ["選一個吧！你想畫什麼？", "這些我都會畫喔！你喜歡哪一個？"],
        "gallery": ["這些是你的畫！", "你看，你的畫都在這裡！"],
        "empty": ["要畫什麼呢？", "告訴我，你想畫什麼？"],
        "broken": ["對不起，我現在沒辦法畫畫。"],
    },
}


@dataclass
class DrawResult:
    op: str
    say: str
    event: dict


@dataclass
class _Memory:
    offer: tuple[str, ...] = ()
    until: float = 0.0
    seen: deque = field(default_factory=lambda: deque(maxlen=SEEN))     # (word, id), newest first
    said: dict = field(default_factory=dict)


class DrawService:
    def __init__(self, library: Library | None = None, vocab=None, saved: SavedDrawings | None = None,
                 rng: random.Random | None = None, clock=time.monotonic):
        self.library = library or Library()
        self.saved = saved
        self.rng = rng or random.Random()
        self.clock = clock
        self._vocab = vocab
        self._mem: OrderedDict[str, _Memory] = OrderedDict()
        self._lock = threading.RLock()
        self._words: dict | None = None
        self._noted: set[str] = set()

    @property
    def vocab(self):
        if self._vocab is None:
            with self._lock:
                if self._vocab is None:
                    from .vocab import Vocab
                    self._vocab = Vocab(available=self.library.words())
        return self._vocab

    def warm(self) -> None:
        """Load the drawings and compile the rules (call it in a thread at start: the first sentence is then fast too)."""
        self.match("畫一隻貓", key="")
        self.match("draw a cat", key="")
        self.words()
        self.forget("")

    # ---------------------------------------------------------------- sentences
    def match(self, text: str, key: str = "", pad: dict | None = None, lang: str = "", kids: bool = False) -> DrawCommand | None:
        """The drawing command in a sentence, or None (then it belongs to someone else)."""
        with self._lock:
            mem = self._memory(key)
            offer = mem.offer if mem.until > self.clock() else ()
            cmd = parse(text, self.vocab, Pad.of(pad), offer)
            if cmd is not None or not _is_noise(text):
                mem.offer = ()                     # answered, or the talk went on to something else
            return cmd

    def knows(self, text: str, key: str = "", pad: dict | None = None) -> bool:
        """Would match() find a command? Changes nothing (to choose between two recognition results)."""
        with self._lock:
            mem = self._mem.get(key)
            offer = mem.offer if mem and mem.until > self.clock() else ()
            return parse(text, self.vocab, Pad.of(pad), offer) is not None

    def forget(self, key: str) -> None:
        """Drop an open offer (the child tapped a card, or Kids mode changed)."""
        with self._lock:
            if key in self._mem:
                self._mem[key].offer = ()

    def run(self, cmd: DrawCommand, key: str = "", user: str = "", lang: str = "en", can_save: bool = True,
            kids: bool = False) -> DrawResult:
        lang = "zh" if lang in ("zh", "nan") else "en"
        with self._lock:
            mem = self._memory(key)
            op, say, data = self._run(cmd, mem, lang, can_save, kids)
        log.info("draw: op=%s items=%d options=%d", op, len(data.get("items", ())), len(data.get("options", ())))
        return DrawResult(op, say, {"type": "draw", "op": op, "say": say, **data})

    def _run(self, cmd: DrawCommand, mem: _Memory, lang: str, can_save: bool, kids: bool) -> tuple[str, str, dict]:
        def line(kind: str, **kw) -> str:
            return self._line(mem, lang, kind, **kw)

        op = cmd.op
        if not self.library.words():
            self._note("the doodle library is empty")
            if op in ("show", "add", "another", "random", "missing", "unknown", "blocked", "more"):
                return "none", line("broken"), {}
        words, kind = list(cmd.words), op
        if op == "another" and not words:
            op, kind = "random", "random"
        if op == "random":
            pool = [w for w in (words or self.vocab.picks()) if w not in cmd.avoid] or self.vocab.picks()
            words = [self.rng.choice(pool)] if pool else []
        if op in ("show", "add", "another", "random"):
            items = [i for w in words if (i := self._item(w, mem, cmd.avoid)) is not None]
            if not items:
                self._note("a word without drawings")
                return self._offer("unknown", self._random_words(cmd.avoid), mem, lang)
            names = self._join([i["word"] for i in items], lang)
            out = {"items": items}
            say = line("how" if cmd.how else kind, x=names)
            if cmd.missing:
                say += (" " if lang == "en" else "") + line("also_missing", m=self._name(cmd.missing, lang))
            elif cmd.color in COLORS:
                out["color"] = COLORS[cmd.color][0]
                say += (" " if lang == "en" else "") + line("paint", c=self._color(cmd.color, lang))
            elif op != "add" and self.rng.random() < (0.6 if kids else 0.35):
                say += (" " if lang == "en" else "") + line("invite")
            return "add" if op == "add" else "show", say, out
        if op == "missing":
            alts = list(self.vocab.alts(cmd.missing))[:3] or self._random_words()
            return self._offer("missing", alts, mem, lang, m=self._name(cmd.missing, lang))
        if op in ("unknown", "blocked", "more"):
            return self._offer(op, self._random_words(cmd.avoid), mem, lang)
        if op == "save":
            return ("save", line("save"), {}) if can_save else ("none", line("save_off"), {})
        if op == "close":
            return ("none", line("locked"), {}) if kids else ("close", line("close"), {})
        if op == "done":
            return ("none", line("done"), {}) if kids else ("close", line("close"), {})
        if op == "decline":
            return "picker", line("decline"), {}
        if op == "color":
            return "color", line("color", c=self._color(cmd.color, lang)), {"color": COLORS[cmd.color][0], "name": cmd.color,
                                                                           **({"tool": cmd.tool} if cmd.tool else {})}
        if op == "tool":
            return "tool", line(cmd.tool), {"tool": cmd.tool}
        if op == "size":
            return "size", line("thicker" if cmd.delta > 0 else "thinner"), {"delta": 1 if cmd.delta > 0 else -1}
        if op in ("again", "undo", "redo", "clear", "open", "picker", "gallery"):
            return op, line(op), {}
        return "none", line("empty"), {}

    # ---------------------------------------------------------------- for the routes
    def words(self) -> dict:
        """The tap picker: {"groups": [{"id", "label", "words": [{"word", "label", "strokes"}]}]}."""
        if self._words is None:
            groups = []
            for g in self.vocab.groups():
                ws = [c for w in g["words"] if (c := self._card(w)) is not None]
                if ws:
                    groups.append({"id": g["id"], "label": g["label"], "words": ws})
            self._words = {"groups": groups}
        return self._words

    def item(self, word: str, key: str = "", avoid: str = "") -> dict | None:
        """A drawing for a tap (contract C3 Item); word "*" = any picker word. Ends an open offer."""
        with self._lock:
            mem = self._memory(key)
            mem.offer = ()
            if word == "*":
                ws = self._random_words()
                word = ws[0] if ws else ""
            return self._item(word, mem, (avoid,) if avoid else ())

    # ---------------------------------------------------------------- helpers
    def _memory(self, key: str) -> _Memory:
        mem = self._mem.setdefault(key, _Memory())
        self._mem.move_to_end(key)
        while len(self._mem) > MAX_KEYS:
            self._mem.popitem(last=False)
        return mem

    def _item(self, word: str, mem: _Memory, avoid=()) -> dict | None:
        seen = [*avoid, *(i for w, i in mem.seen if w == word)]
        d: Drawing | None = self.library.pick(word, seen, self.rng)
        if d is None:
            return None
        mem.seen.appendleft((word, d.id))
        return {"word": word, "label": self.vocab.label(word), "id": d.id, "variant": d.variant, "variants": d.variants, "strokes": d.strokes}

    def _card(self, word: str) -> dict | None:
        d = self.library.first(word) if hasattr(self.library, "first") else self.library.pick(word, (), random.Random(0))
        return {"word": word, "label": self.vocab.label(word), "strokes": d.strokes} if d else None

    def _random_words(self, avoid=(), n: int = 3) -> list[str]:
        pool = [w for w in self.vocab.picks() if w not in avoid]
        return self.rng.sample(pool, min(n, len(pool)))

    def _offer(self, kind: str, words, mem: _Memory, lang: str, **kw) -> tuple[str, str, dict]:
        cards = [c for w in words if (c := self._card(w)) is not None][:3]
        if not cards:
            return "picker", self._line(mem, lang, "decline"), {}
        mem.offer, mem.until = tuple(c["word"] for c in cards), self.clock() + OFFER_TTL
        return "offer", self._line(mem, lang, kind, o=self._join(mem.offer, lang, "or"), **kw), {"options": cards}

    def _line(self, mem: _Memory, lang: str, kind: str, **kw) -> str:
        options = SAY[lang][kind]
        fresh = [s for s in options if s != mem.said.get(kind)] or options
        s = mem.said[kind] = self.rng.choice(fresh)
        return s.format(**kw, **{k.upper(): v[:1].upper() + v[1:] for k, v in kw.items()})

    def _join(self, words, lang: str, last: str = "and") -> str:
        names: list[str] = []
        for w in dict.fromkeys(words):
            n, phrase = list(words).count(w), self.vocab.phrase(w, lang)
            if n > 1 and lang == "zh":
                phrase = ("兩" if n == 2 else "三") + phrase[1:] if phrase.startswith("一") else phrase
            elif n > 1:
                phrase = f"{'two' if n == 2 else 'three'} {_plural(self.vocab.label(w)['en'])}"
            names.append(phrase)
        if len(names) < 2:
            return "".join(names)
        if lang == "zh":
            return "、".join(names[:-1]) + ("和" if last == "and" else "，還是") + names[-1]
        return ", ".join(names[:-1]) + f" {last} " + names[-1]

    def _name(self, key: str, lang: str) -> str:
        return self.vocab.label(key)["zh"] if lang == "zh" else self.vocab.phrase(key, "en")

    @staticmethod
    def _color(name: str, lang: str) -> str:
        return COLORS[name][2 if lang == "zh" else 1]

    def _note(self, what: str) -> None:
        if what not in self._noted:
            self._noted.add(what)
            log.warning("draw: %s", what)


def _plural(label: str) -> str:
    from .vocab import plurals
    try:
        return sorted(plurals(label), key=len)[0]
    except Exception:  # noqa: BLE001 - only a word in a spoken line
        return label + "s"


def _is_noise(text: str) -> bool:
    """Nothing but "um", "hmm", 「嗯」: an open offer stays."""
    s = "".join(c for c in (text or "").lower() if c.isalnum())
    return not s.strip("uhmeraoh嗯呃啊喔哦欸ㄟ")
