"""Drawing commands in a spoken sentence (contract C4): pure rules, no model, well under 3 ms.

parse(text, vocab, pad, offer) -> DrawCommand | None. None = not for the drawing pad, the sentence goes on to the chat.
- Pad closed: only a clear request ("draw a cat", 「幫我畫一隻貓」, "open the drawing pad").
- Pad open: also short commands ("another one", 「上一步」, "make it blue") and bare nouns ("a dog!", 「小狗」). These must
  account for the WHOLE sentence: one unknown word ("my cat is called Momo", 「貓吃什麼」) and it is ordinary talk.
- offer: the words shown as cards after "I can't draw that yet"; then "yes", "the second one", 「第一個」 choose one.

How it works: the sentence is normalised (Traditional Chinese, lower case, commas as the only separators); fillers and
polite openers are taken off one by one, and after each step the rest is tried against the command patterns and the noun
phrase parser (_En.nouns, _Zh.nouns), which uses Vocab.find for the words.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace

from ..textnorm import to_taiwan

MAX_CHARS = 160
MAX_ITEMS = 3

# name -> (value, English, Chinese): the palette of static/pad.js, plus white
COLORS = {
    "red": ("#e53935", "red", "紅色"), "orange": ("#fb8c00", "orange", "橘色"), "yellow": ("#fdd835", "yellow", "黃色"),
    "green": ("#4caf50", "green", "綠色"), "lightblue": ("#4fc3f7", "light blue", "淺藍色"), "blue": ("#1e70e5", "blue", "藍色"),
    "purple": ("#8e44cc", "purple", "紫色"), "pink": ("#f48fb1", "pink", "粉紅色"), "peach": ("#ffcba4", "peach", "膚色"),
    "brown": ("#8d5a3b", "brown", "咖啡色"), "grey": ("#a3acb9", "grey", "灰色"), "black": ("#3b3f4a", "black", "黑色"),
    "white": ("#ffffff", "white", "白色"),
}


@dataclass(frozen=True)
class DrawCommand:
    """op: show, add, another, random, missing, unknown, blocked, more (other offers), decline, done, or an op of C3."""
    op: str
    words: tuple[str, ...] = ()      # what to draw (op "another": the words on the pad)
    color: str | None = None         # key of COLORS
    tool: str | None = None
    delta: int = 0
    missing: str | None = None       # a word without a drawing
    avoid: tuple[str, ...] = ()      # drawings on the pad now
    how: bool = False                # "how do you draw a fish"


@dataclass
class Pad:
    """What the page says about the pad (form field `pad`)."""
    open: bool = False
    words: tuple[str, ...] = ()
    ids: tuple[str, ...] = ()

    @classmethod
    def of(cls, d) -> "Pad":
        if not isinstance(d, dict) or not d.get("open"):
            return cls()
        ws = d.get("words") if isinstance(d.get("words"), list) else []
        ws = [w for w in ws if isinstance(w, str) and w] or ([d["word"]] if isinstance(d.get("word"), str) and d["word"] else [])
        i = d.get("id")
        return cls(True, tuple(w[:60] for w in ws[-MAX_ITEMS:]), (i[:40],) if isinstance(i, str) and i else ())


@dataclass
class Nouns:
    words: list[str] = field(default_factory=list)
    missing: str | None = None
    blocked: bool = False
    color: str | None = None
    rest: str = ""                   # what could not be explained
    lead: str = ""                   # the determiner in front of the first noun ("a", "the", "一隻")

    @property
    def any(self) -> bool:
        return bool(self.words or self.missing or self.blocked)


_CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿]")


def _rx(p: str) -> re.Pattern:
    return re.compile(p)


# ------------------------------------------------------------------------------------------------------------ shared
# Without "draw" these are calls, needs or small talk ("Mommy!", 「我要尿尿」, "you", "good night"), not things to draw.
_NOT_BARE = set("mom dad grandma grandpa family brother sister friend teacher myself pee poop fart booger number alphabet line dot money birthday "
                "christmas halloween easter wind body room store toilet water".split()) | {"little brother", "little sister", "night sky", "new year", "mother's day", "moon festival"}


class _Grammar:
    lang = ""
    SHORT: list[tuple[str, re.Pattern, dict]] = []    # pad open, whole sentence
    CLEAR: list[tuple[str, re.Pattern, dict]] = []    # also with the pad closed
    LEAD = COMMENT = TRAIL = _rx("$^")
    YES = NO = MORE = BOTH = EITHER = TWICE = _rx("$^")

    def __init__(self, vocab, pad: Pad, offer: tuple[str, ...]):
        self.v, self.pad, self.offer = vocab, pad, offer

    def hits(self, t: str) -> list:
        return self.v.find(t, self.lang)

    # one sentence (separators already reduced to commas)
    def sentence(self, c: str, explicit: bool = False) -> DrawCommand | None:
        if m := self.TWICE.fullmatch(self.trim(c)):           # "undo undo", 「再一個再一個」
            c = m.group(1)
        whole = c
        if self.offer and not explicit and (cmd := self.answer(c)):
            return cmd
        seen = ""
        for _ in range(9):
            c = self.trim(c)
            if not c:
                return None
            if cmd := self.step(c, seen, explicit):
                return cmd
            m = self.LEAD.match(c)
            if not m or not m.end():
                break
            seen += m.group(0)
            c = c[m.end():]
        return self.last_resort(self.trim(whole)) if self.pad.open and not explicit else None

    def step(self, c: str, seen: str, explicit: bool) -> DrawCommand | None:
        for op, rx, kw in self.SHORT if self.pad.open and not explicit else ():
            if rx.fullmatch(c):
                return DrawCommand(op, **kw)
        for op, rx, kw in self.CLEAR:
            if rx.fullmatch(c):
                if op == "open" and self.pad.words and (tool := self.wants_to_paint(c)):
                    return DrawCommand("tool", tool=tool)
                return DrawCommand(op, **kw)
        if self.pad.open and not explicit and (cmd := self.paint(c)):
            return cmd
        if cmd := self.request(c, seen):
            return cmd
        if (self.pad.open or self.offer) and not explicit:
            return self.bare(c, seen)
        return None

    def wants_to_paint(self, c: str) -> str | None:
        """"I want to colour" / 「我要塗顏色」 while a drawing is there: the tool for it."""
        return "fill" if re.search(r"\bcolor|顏色|塗色|著色", c) else "brush" if re.search(r"\bpaint(?!ing pad)", c) else None

    def trim(self, c: str) -> str:
        return self.TRAIL.sub("", c.strip(" ,"))

    def last_resort(self, c: str) -> DrawCommand | None:
        return None

    def answer(self, c: str) -> DrawCommand | None:
        """An answer to the offered words."""
        n = len(self.offer)
        c = self.trim(c) or c.strip(" ,")
        if self.MORE.fullmatch(c):
            return DrawCommand("more", avoid=self.offer)
        if self.NO.fullmatch(c):
            return DrawCommand("decline")
        if self.BOTH.fullmatch(c):
            return DrawCommand("show", self.offer[:MAX_ITEMS])
        if self.EITHER.fullmatch(c):
            return DrawCommand("random", self.offer)
        i = 0 if self.YES.fullmatch(c) else self.ordinal(c, n)
        return DrawCommand("show", (self.offer[i],)) if i is not None and -n <= i < n else None

    def ordinal(self, c: str, n: int) -> int | None:
        return None

    def draw(self, nn: Nouns, op: str = "show", how: bool = False) -> DrawCommand | None:
        if nn.blocked:
            return DrawCommand("blocked")
        if nn.words:
            return DrawCommand(op, tuple(nn.words[:MAX_ITEMS]), nn.color, missing=nn.missing, how=how)
        if nn.missing:
            return DrawCommand("missing", missing=nn.missing)
        return None

    def named(self, nn: Nouns) -> bool:
        """A bare noun phrase that asks for a drawing."""
        return nn.any and not nn.rest and not {nn.missing, *nn.words} & _NOT_BARE

    def on_pad(self, words) -> bool:
        return bool(words) and all(w in self.pad.words for w in words)


# ----------------------------------------------------------------------------------------------------------- English
_EN_COLOR = {"red": "red", "orange": "orange", "yellow": "yellow", "gold": "yellow", "golden": "yellow", "green": "green",
             "light green": "green", "dark green": "green", "blue": "blue", "dark blue": "blue", "light blue": "lightblue",
             "sky blue": "lightblue", "baby blue": "lightblue", "turquoise": "lightblue", "purple": "purple", "violet": "purple",
             "pink": "pink", "hot pink": "pink", "light pink": "pink", "brown": "brown", "black": "black", "grey": "grey",
             "gray": "grey", "silver": "grey", "white": "white", "dark red": "red", "skin color": "peach", "skin": "peach", "beige": "peach",
             "peach color": "peach", "cream": "peach", "lilac": "purple", "navy": "blue", "navy blue": "blue"}
_EN_COLOR_RX = _rx(r"\b(?:" + "|".join(sorted(_EN_COLOR, key=len, reverse=True)) + r")\b")
_EN_NUM = {"two": 2, "2": 2, "three": 3, "3": 3, "four": 3, "4": 3, "five": 3, "5": 3, "some": 1, "couple": 2, "many": 3}
_EN_DET = set("a an the my your his her its our some this that these those one another other two three four five 1 2 3 4 5 lots of "
              "couple many more new different next any few nother".split())
_EN_ADJ = set("big bigger biggest small smaller little tiny huge giant large tall short long fat thin cute cutest nice pretty beautiful "
              "lovely happy sad angry funny silly scary sleepy sleeping sweet good great cool real really very so super old young baby "
              "fluffy soft friendly kind simple easy strong fast round colorful magic bit way too teeny itsy bitsy flying "
              "running smiling jumping swimming dancing sparkly shiny brave lazy hungry wild gigantic enormous mini favorite "
              "favourite best plain spotted striped stripy light dark bright own".split())
_EN_LINK = set(", and with plus also or then & in on under beside behind near inside next to front of above below around by riding eating "
               "wearing holding having has that who is sitting standing playing chasing driving drinking over there too up".split())
_EN_STOP = set("from for to about at between into than because if when while which what why how are was were will would can up out "
               "off down away".split())
_EN_V = r"(?:draw|paint|sketch|doodle)"
_EN_PIC = r"(?:drawing|picture|painting|sketch|doodle|pic|photo)s?"
_EN_IDIOM = _rx(
    r"(?:(?:the|a|an|my|your|some|any|more|its|our|all|up|in|on) )*(?:curtains?|blinds?|drapes|shades?|conclusions?|attention|breath|near"
    r"|nearer|closer|close|back|up|upon|out|on|off|away|down|from|inspiration|comparisons?|parallels?|distinctions?|crowds?|lots(?! of)|straws?"
    r"|short straw|raffle|winners?|contracts?|will|charts?|graphs?|diagrams?|flow ?charts?|floor ?plans?|blueprints?|timelines?|mind ?maps?"
    r"|bar charts?|pie charts?|line charts?|text ?box(?:es)?|samples?|boundar(?:y|ies)|salary|pension|wages|power|electricity|current"
    r"|criticism|applause|fire|lessons?|inferences?|strength|comfort|level|even|to a close|a veil|the short)\b(?! (?:hat|cat|dog))")
_EN_IDIOM_CLOSED = _rx(r"(?:(?:the|a|an|my|some) )*(?:lines?|bath|blood|water|money|cash|cards?|names?|numbers?|tickets?|blank|map of|tables? (?:in|on|with|of))\b")
_EN_IT = r"(?:it|that|this|them|the (?:drawing|picture|painting|last one|last thing|whole thing))"
_EN_ASK = r"(?:can|could|would|will) (?:you|u|ya)|(?:can|could|may) (?:i|we)"


class _En(_Grammar):
    lang = "en"
    TRAIL = _rx(r"(?:[ ,]+(?:please|pls|for me|for us|right now|now|thanks|thank you|thank you very much|thank you so much|ok|okay"
                r"|(?<!draw )(?<!my )(?<! a )(?<!the )(?<!and )(?<!of )(?<!me )(?<!your )(?<!for )(?:mommy|mummy|mum|mom|daddy|dad|computer)|then|instead|if you can|to me|will you|would you|can you|could you|yeah|on the (?:pad|paper|page|screen|tablet)))+$")
    LEAD = _rx(
        r"(?:hey|hi|hello|ok|okay|alright|all right|u[mh]+|hm+|er+m?|a+h+|o+h+|eh|well|so|now|then|and|but|also|please|pls|just|maybe|yes|yeah|yep|no+|nope"
        r"|nah|wow|cool|yay|great|nice|haha|mommy|mummy|mum|mom|mama|daddy|dad|papa|computer|robot|teacher|thank you|thanks|first|next|quick|quickly|look|listen"
        r"|oops|whoops|wait|actually|i said|i mean|i meant|i think|you know what|guess what|let me see|this time|"
        r"(?:can|could|would|will|can't|won't) (?:you|u|ya)|you (?:can|could|should|have to|need to)|(?:would|do) you mind|i want you to|i need you to"
        r"|go ahead and|go on and|go and|try to|try and|(?:can|could) you help me(?: to)?|help (?:me|us)(?: to)?|are you able to|do you want to|please)(?: |$)[, ]*")
    COMMENT = _rx(r"(?:(?:i |we )?(?:really )?(?:like|love) (?:it|that|this|you|the \w+)|(?:it|that|this|he|she)(?:'s| is) (?:so |very |really |too )*(?:\w+)"
                  r"|(?:so |very |how )(?:cute|pretty|nice|funny|beautiful|cool)|good job|well done|perfect|awesome|amazing|beautiful|that was (?:fun|great|nice))")
    SHORT = [
        ("again", _rx(rf"(?:(?:do|draw|show|play|see|watch|can i see|let me see|i want to see|let's see)(?: me)?(?: {_EN_IT})? )?(?:again|once more|one more time)(?:[ ,]+(?:and )?again)*"
                      rf"|(?:replay|repeat)(?: {_EN_IT})?|(?:show me )?how (?:did you|do you|you) (?:do|did|draw|drew) (?:it|that|this)|{_EN_V} (?:it|that)|from the beginning"), {}),
        ("redo", _rx(r"(?:redo|undo the undo|(?:put|bring|get) (?:it|that|this|them) back|i want it back|go forward|forward|step forward)(?: (?:it|that|this))?"), {}),
        ("undo", _rx(rf"(?:undo|un do|and do|unto)(?: {_EN_IT})?|(?:go|step|one step|move) back(?: one(?: step)?| a step)?|back|one step back|take (?:it|that|this) (?:back|away|off)"
                     r"|(?:(?:uh oh|oh no)[ ,]+)?(?:(?:i made|that was|it was|that's|it's) a mistake|i didn't mean (?:that|to|it|to do (?:that|it)))"
                     r"|(?:remove|delete|erase|rub out) (?:that|the last (?:one|line|thing|color|bit))"), {}),
        ("clear", _rx(r"(?:(?:clear|erase|delete|remove|wipe|rub out|rub off|clean|wash|scrap|throw away)(?: up| off| away)? (?:it all|all|all of (?:it|this|that|them)|everything|(?:the |my |this )?(?:whole )?"
                      r"(?:page|paper|pad|screen|board|canvas|drawing|picture|painting|thing))(?: off| away| out)?|clear(?: it| that| this)?|clean(?: it)?|wipe (?:it|this)(?: off| away| up)?|delete it|throw (?:it|this) away"
                      r"|start (?:(?:all )?over|again|fresh|anew|from the (?:beginning|start))(?: again)?|(?:i want to |let's )start over"
                      r"|(?:(?:i want|i need|give me|get me|can i have|let's have|get|take|make|start|open|on) )?(?:to )?(?:a |the |an |another )?(?:new|clean|blank|empty|fresh|white|another|next) (?:page|paper|sheet|canvas|piece of paper|sheet of paper)|turn the page|next page|(?:(?:start|begin|make|do|i want|let's (?:start|make|do)) )?(?:a )?(?:new|fresh) (?:drawing|picture|painting))"), {}),
        ("save", _rx(rf"(?:i want to |let's |let me |we should )?(?:save|keep|store(?= ))(?: (?:it|this|that|{_EN_PIC}|(?:my|the|this) (?:\w+ )?(?:drawing|picture|painting|page|cat|dog|one)))?(?: for (?:later|me|mommy|mummy|mum|mom|daddy|dad))?|don't lose it"), {}),
        ("done", _rx(r"(?:(?:i'm|we're|it's|all) )?(?:all )?(?:done|finished)(?: now)?(?: (?:coloring|painting)(?: it)?)?|i(?:'ve| have)? finished(?: it)?"), {}),
        ("close", _rx(r"(?:close|shut|hide)(?: (?:it|this|that))?|(?:close|shut|exit|quit|leave|end|hide)(?: (?:the |this )?(?:drawing |painting )?(?:pad|board|page|window|app|drawing|picture))?|(?:stop|quit|finish|end) (?:drawing|painting|coloring)"
                      r"|(?:i'm |we're |all )?(?:done|finished) (?:with )?(?:drawing|painting|the (?:drawing|pad|drawing pad|picture)|this)|no more (?:drawing|painting)|(?:i |we )?(?:don't|do not) want to (?:draw|paint|color)(?: any ?more| now)?"
                      r"|(?:go|take me|i want to go|let's go|back) (?:back )?(?:home|to the (?:home|main|start|first)(?: page| screen| menu)?)"), {}),
        ("picker", _rx(r"(?:i (?:don't|do not) know(?: what(?: (?:to|i want to|i should|i can) draw)?)?|(?:let me|i want to|can i) (?:choose|pick|select)(?: (?:one|something|a (?:picture|drawing)|it))?(?: myself)?"
                       r"|(?:show me |open |see )?(?:the )?(?:picker|menu|choices)|(?:show me|see|let me see) (?:the |some |all (?:the )?|more )?(?:list|choices|options|pictures|animals|words|things)|what (?:else )?(?:is|do you have|have you got|else)(?: there)?|what else"
                       r"|what (?:can|should|could|shall|will|do) (?:i|we) (?:choose|pick|do)(?: now| next)?)"), {}),
        ("another", _rx(r"(?:(?:give|show|draw|do|make|get|try|see|have|i want|i want to see|i need|let's see|let's have|let's do|let's try|can i have|can i see|can i get|can we have|may i have|how about|what about"
                        r"|have you got|do you have|is there) (?:me |us |to see )?)?(?:(?:a|an|one|the|yet|some) )?(?:nother|other|another|different|next|new)(?: (?:one|ones|picture|drawing|version|kind))?(?: (?:again|of (?:it|them|those|that)))?"
                        r"|(?:(?:give|show|draw) (?:me )?|i want |can i have |and )?(?:one more|some more|more)(?: one)?"
                        r"|(?:i )?(?:don't|didn't|do not) (?:really )?(?:like|want|love) (?:it|this|that|him|her|these|(?:this|that|the) (?:one|picture|drawing))(?: one)?(?: any ?more| at all)?|not (?:this|that|like this|like that)(?: one)?"
                        r"|(?:that's|this is|it's|that is|it is|this one is) (?:not (?:right|good|nice|it|pretty|what i (?:want|wanted|said|meant))|wrong|ugly|bad|scary|too (?:hard|difficult|scary))|wrong(?: one| picture| drawing)?"
                        r"|(?:change|swap|switch|replace)(?: (?:it|this|that|one|(?:the|this) (?:picture|drawing|one)))?|(?:that|it|this) doesn't look (?:right|good|nice|like (?:a |an )?\w+)|try again"), {}),
    ]
    CLEAR = [
        ("gallery", _rx(rf"(?:(?:show|open|see|look at|find|get|can i see|can we see|i want to (?:see|look at)|let me see|let's see|let's look at|where are)(?: me| us)? )(?:all )?(?:of )?(?:my|our|the) (?:saved |old |other |own |last )*(?:{_EN_PIC.replace('|pic|photo', '')}|gallery|artwork|drawing gallery)"
                        r"|my (?:saved |old )?(?:drawings|paintings|gallery)|(?:can i see|show me|i want to see) what i (?:drew|made|painted|saved)|(?:show me )?what (?:have i|did i|i) (?:draw|drew|drawn|paint|painted|saved?)(?: (?:before|yesterday|last time))?"), {}),
        ("picker", _rx(r"(?:show me )?what (?:else |things |animals |pictures )?(?:can|could|do|will) (?:you|i|we)(?: know how to| all)? (?:draw|paint)(?: for me)?|what (?:else )?(?:should|shall|do|can|could) (?:i|we) (?:want to )?(?:draw|paint)(?: now| next| today| together)?"
                       r"|what (?:can|do) you (?:know how to )?draw|(?:which|what) (?:\w+ ){1,2}can (?:you|i|we) draw|show me (?:what|everything|all the things) (?:that )?(?:you|we|i) can draw"), {}),
        ("open", _rx(r"(?:open|start|launch|bring up|turn on|show(?: me)?|go to|get|use|give me|where is|where's)(?: up)? (?:the |my |a |your )?(?:drawing|painting|draw|coloring|sketch|paint)[ -]?(?:pad|board|app|page|paper|mode|game|screen|tablet|program)?"
                     r"|(?:drawing|painting|sketch)[ -]?(?:pad|board)|(?:it's )?(?:drawing|painting) time|(?:it's )?time to (?:draw|paint)|(?:start|begin) (?:drawing|painting)|i feel like (?:drawing|painting)"
                     r"|(?:(?:i|we) (?:(?:really|just|also) )*(?:want|need) to|let's|let us|(?:can|could|may|shall|should) (?:i|we)|(?:can|could) you(?= (?:draw|paint|doodle|sketch)(?: with me| too)?$)|why don't we|teach me(?: how)? to|show me how to|help me(?: to)?|do you know how to|i want to learn (?:how )?to|let me)"
                     r" (?:please |go )?(?:draw|paint|doodle|sketch|do (?:some )?(?:drawing|painting|coloring|art)|make (?:a |some )?(?:drawings?|pictures?|paintings?|art)|play (?:the )?(?:drawing|painting)(?: game)?|color(?: in)?)"
                     r"(?: (?:something|anything|some|a picture|a drawing|pictures|some pictures|things|together|with (?:you|me)|too|some more|more|again|now|here|on the (?:pad|tablet|screen)))*"
                     r"|(?:draw|paint)(?: with me| together)?"), {}),
    ]
    TWICE = _rx(r"(\w.*?)(?:[ ,]+\1)+")
    YES = _rx(r"(?:(?:yes|yeah|yep|yup|ya|ok|okay|sure|please|good|great|cool|fine|alright|all right|do it|go|i do|i would|of course|definitely|draw it|that(?: one)?|this one|that's good|sounds good|yes you can|you can|yay|uh huh|mhm)[ ,]*)+")
    NO = _rx(r"(?:(?:no|nope|nah|no way|never ?mind|neither|none|none of (?:them|those|these)|not (?:that|those|these|them)|i (?:don't|do not) (?:want|like) (?:that|those|these|them|any|it|to)|forget it|stop|cancel|thank you|thanks)[ ,]*)+")
    MORE = _rx(r"(?:(?:no|nope|show me|give me|what|how about|i want|do you have|can you draw)[ ,]+)*(?:something else|anything else|some ?thing different|(?:the )?others?|other (?:ones|things|pictures)|(?:some )?different (?:ones|things)|more|what else|else)")
    BOTH = _rx(r"(?:(?:i want|draw|yes|give me)[ ,]+)*(?:both|all|all of them|both of them|all three|the two|everything)(?: of them)?")
    EITHER = _rx(r"(?:you (?:choose|pick|decide)|either(?: one)?|any(?: one| of them)?|i (?:don't|do not) (?:care|mind|know)|whatever|whichever|surprise me|it doesn't matter)")
    _ORD = {"first": 0, "1": 0, "one": 0, "1st": 0, "left": 0, "second": 1, "2": 1, "two": 1, "2nd": 1, "other": 1, "third": 2, "3": 2, "three": 2,
            "3rd": 2, "last": -1, "right": -1}
    _ORD_RX = _rx(r"(?:(?:yes|yeah|no|um|uh|i want|i'll take|i like|draw|give me|take|pick|maybe|can i have|choose|please)[ ,]+)*(?:the |number |option |my )*(first|second|third|last|left|right|middle|other|one|two|three|1st|2nd|3rd|[123])"
                  r"(?: (?:one|1|picture|card|thing|side|hand side))*(?: on the (left|right))?")

    # do = "draw …", want = "I want to draw …" (an empty object opens the pad), how = "how do you draw …"
    REQ = [
        ("do", _rx(rf"(?:{_EN_V}[ ,]+)+(?:(?:me|us|for me|for us|with me|here|him|her)\b ?)*(?P<o>.*)")),
        ("want", _rx(rf"(?:(?:i|we) (?:(?:really|just|also|still|now) )*(?:want|need|have|got)(?: to)?(?: (?:go|try|learn|start|see|see you|watch you|know|see how you)(?: how)?(?: to)?)*"
                     rf"|let's(?: (?:all|go|please|now|try to|both))*|(?:shall|can|could|may|should) (?:i|we)(?: please)?|why don't we|how about we|let me|time to|we (?:can|could|should)) (?:please )?(?:{_EN_V}|drawing|painting)\b ?(?P<o>.*)")),
        ("how", _rx(rf"(?:how (?:do|can|could|would|should|does) (?:you|i|we|u|one)|how to|(?:show|teach|tell) (?:me|us)(?: how)?(?: (?:to|you|i can|you can|i|do you|we|we can))?|do you know how to|(?:can|could) (?:you|i|we) learn to|let me see you|let me see how you"
                    rf"|(?:can|could|may) (?:i|we) see (?:you|how you)) {_EN_V}\b ?(?P<o>.*)")),
        ("do", _rx(r"(?:make|do|create|draw)(?: me| us)? (?:(?:a|an|another|the|some|one more|nice|big|little|cute|new|beautiful|quick) )*(?:drawing|picture|painting|sketch|doodle)s? (?:of|with|about) (?P<o>.*)")),
        ("do", _rx(r"(?:give|show|get|i want|i need|can i have|can i get|can we have|could i have|may i have|can i see|let me see|do you have)(?: me| us)? (?:(?:a|an|another|the|some|one more|nice|big|little|cute|new|beautiful|quick) )*(?:drawing|painting|sketch|doodle)s? (?:of|with) (?P<o>.*)")),
        ("do", _rx(r"(?:give(?: me| us)?|i want|i need|can i have|can we have|could i have|may i have) (?:(?:a|an|another|some|one more|nice|big|little|cute|new|beautiful) )*(?:picture|pic)s? (?:of|with) (?P<o>.*)")),
    ]
    NOT_BUT = _rx(r"(?:(?:no|it's|that's|i said|i want|i don't want|i didn't say|i didn't want)[ ,]+)*(?:not )?(?:a |an |the )?[\w' ]+?[ ,]+(?:(?:but|i want|i said|it's|draw|make|i meant)[ ,]+)*(?P<o>(?:a |an |the )?[\w' ]+)")
    GREETING = _rx(r"home$|rock[ ,]+paper|(?:hello|hi|hey) (?:again|you|there)|(?:.* )?(?:pee|poop|poo|potty|bathroom)$|(?:happy|merry) \w+|(?:good|nice) (?:morning|night|evening|day|afternoon)|trick or treat|once upon")
    EXCLAIM = _rx(r"(?:^|[ ,])(?:look|listen|guess what|you know what)\b")
    SLIP = _rx(r"(?:can you )?(drawer|drawers|drew|drawn|draws|drawing|throw|dro|drow|jaw|droid|joe|roll|raw|dry) (?:me |us )?(?P<o>(?:(?:a|an|the|my|two|three|some) )?.*)")
    RANDOM = _rx(rf"(?:something|some ?thing|anything|whatever|(?:a|some|an?other|any|one)(?: \w+)? (?:{_EN_PIC}|surprise|thing|things|stuff|{_EN_PIC} for me))(?: .{{0,30}})?|{_EN_PIC}|surprise me|stuff|things|what (?:you|ever you) (?:want|like)|you choose|you pick")
    OF = _rx(rf"(?:(?:a|an|another|the|some|one|more|nice|big|little|cute|new|beautiful|quick|my|your) )*{_EN_PIC} (?:of|with|about) (?P<o>.*)")
    ADD = _rx(r"(?:(?:and )?(?:also |then |now |please )*(?:add|at|put|place|stick|also draw|draw also|and draw|with draw)(?: (?:in|on|also|me|us))?|and(?: also| then| with)?|also|plus|with)\b[ ,]*(?P<o>.*)")
    GIVE = _rx(r"(?:can you )?(?:give|get|draw|put on) (?:him|her|it|them|(?:the|my|this) \w+(?: \w+)?) (?P<o>(?:a|an|some|two|three|\w+ (?:a|an)) .*)|(?:it|he|she|they|(?:the|my) \w+) (?:needs?|wants?|should have|must have|also needs) (?P<o2>(?:a|an|some|two|three) .*)")
    TAIL_ADD = _rx(r"[ ,]+(?:too|as well|also|next to (?:it|him|her|them|the .*)|beside (?:it|him|her|the .*)|there|over there|on top|on (?:it|him|her)|under (?:it|him|her|the .*)|behind (?:it|him|her|the .*)"
                   r"|in the (?:sky|corner|background|back|front|middle|picture|drawing)|(?:to|for|on|in|with|near|by) (?:it|him|her|them|(?:the|my|this) .*)|on (?:his|her|its) \w+)$")
    BARE = _rx(r"(?:(?:(?:i|we) (?:(?:really|just|also|still|now) )*(?:want|need|choose|pick|said|meant|mean)(?: to (?:see|have))?|(?:can|could|may) (?:i|we) (?:please )?(?:have|see)|(?:give|show|get|make|do|find) (?:me|us)|what about|how about|make|do|try"
               r"|let's (?:do|see|try|have|make|get|go for)|(?:change|turn|switch|make) (?:it|this|that|the \w+) (?:to|into)|(?:change|switch) to|make (?:it|that|this)(?= an? )|(?:do|can|could) you (?:have|do|make|know)|maybe|next|now)[ ,]+)?(?P<o>.*)")
    TOOL = _rx(r"(?:(?:i|we|can i|can we|could i|may i|let me|do you|please) )*(?:(?:want|need|have|get|use|take|give me|switch to|change to|select|pick|choose|try|with|where is|where's|now|back to|go back to|go to|use) )*(?:to )?(?:(?:use|have|get|take) )?(?P<d>(?:the|a|an|my|some) )?"
               r"(?:(?:big|small|thick|thin|fat|red|blue|green|yellow|black|different|normal) )*(?P<t>eraser|rubber|erase|eraser tool|rub it out|rub out|erase (?:it|this|that)|brush|paint ?brush|brush tool|brushes|pen|pens|pencil|crayon|crayons|marker|felt ?tip(?: pen)?|colored pencil|fill|fill(?: it)? in|bucket|paint bucket|paint can|fill tool|fill bucket"
               r"|fill(?: it)?(?: all)?(?: up)?|color(?: it)? in|paint|paint pot|pour(?: (?:the )?(?:paint|color))?|bucket tool)(?: (?:tool|now|one))?")
    _TOOLS = {"era": "eraser", "rub": "eraser", "bru": "brush", "pen": "pen", "cra": "pen", "mar": "pen", "fel": "pen", "fil": "fill", "buc": "fill", "col": "fill", "pou": "fill"}
    SIZE = _rx(r"(?:(?:can you |i want |i need |give me |use |with )?(?:(?:make|draw|have) )?(?:(?:it|this|that|them|(?:the|my) (?:brush|pen|pencil|line|lines|crayon|eraser|size|stroke)) )?(?:is )?(?:a |an |the |to be )?(?:(?:little|bit|lot|much|even|way|far|tiny) )*)"
               r"(?P<s>bigger|thicker|fatter|larger|wider|big|thick|fat|large|wide|smaller|thinner|tinier|finer|skinnier|small|thin|tiny|fine|skinny)(?P<n> (?:brush|pen|pencil|one|line|lines|crayon|size|tool|eraser|rubber|marker|stroke|tip))?"
               r"|(?:(?:it|this|that|the (?:brush|pen|pencil|line|crayon|marker|eraser|size|tip))(?:'s| is) )?(?:way |much |a bit )?too (?P<z>big|thick|fat|wide|small|thin|tiny|large|fine)")
    PAINT_OK = set("i we you can could may want need to have get give me us use using with in make do color coloring fill it this that them him her the a an some all over take pick "
                   "choose change switch turn try put on into now then and , one paint pen pencil crayon brush marker please of bit little light dark bright nice really just "
                   "ears eyes nose tail hair head legs feet paws body mouth tummy belly wings "
                   "instead my his its more everything whole inside no not maybe let's would will should be here there where what's the".split())

    def request(self, c: str, seen: str) -> DrawCommand | None:
        for kind, rx in self.REQ:
            if m := rx.fullmatch(c):
                if c.startswith("paint ") and not self.pad.open and re.match(r"paint (?:the|my|your|our|his|her|this|that|it)\b", c):
                    return None                # "paint the house"
                return self.object(m.group("o").strip(" ,"), kind)
        if (m := self.SLIP.fullmatch(c)) and (nn := self.nouns(m.group("o"), strict=True)).words and not nn.rest:
            if nn.lead in ("a", "an", "two", "three", "some", "my") or m.group(1).startswith("drawer"):
                if m.group(1) not in ("throw", "roll") or not any(re.search(r"ball|boomerang|puck|snow", w) for w in nn.words):
                    return self.draw(nn)
        return None

    def object(self, o: str, kind: str) -> DrawCommand | None:
        """What follows "draw"."""
        if m := self.OF.fullmatch(o):
            o = m.group("o")
        if not o or re.fullmatch(r"(?:a )?(?:picture|drawing)", o) and kind == "want":
            return DrawCommand("open")
        if not self.pad.open and _EN_IDIOM_CLOSED.match(o) or (m := _EN_IDIOM.match(o)) and not any(h.start < m.end() for h in self.hits(o)):
            return None
        if self.RANDOM.fullmatch(o) and not self.nouns(o).any:
            return DrawCommand("random", avoid=self.pad.words if "else" in o or "different" in o or "new" in o else ())
        o, add = self.tail(o)
        nn = self.nouns(o)
        if self.pad.open and nn.words and not add and re.match(r"(?:the|that|this|my) .* (?:again|once more|one more time)$", o) and self.on_pad(nn.words):
            return DrawCommand("again")
        if cmd := self.draw(nn, "add" if add else "show", how=kind == "how"):
            return cmd
        toks = [w for w in o.replace(",", " ").split() if w not in _EN_ADJ]
        det = toks[0] if toks and toks[0] in _EN_DET else ""
        name = [w for w in toks if w not in _EN_DET]
        if not 1 <= len(name) <= 3 or any(w in _EN_STOP or w in _EN_LINK or w in ("it", "i", "me", "you", "he", "she", "we", "they") for w in name):
            return None
        if not self.pad.open and (det in ("the", "this", "that", "your", "these", "those", "any", "more") or len(name) > 2 and not det):
            return None
        return DrawCommand("unknown")

    def nouns(self, o: str, strict: bool = False) -> Nouns:
        """The things named in a noun phrase. strict: every word must be explained (bare nouns), otherwise the phrase ends
        where something else begins ("a cat because I like cats" -> cat)."""
        nn, pos, n, lead = Nouns(), 0, 1, []
        hits = [h for h in self.hits(o) if not (o[h.start:h.end] in _EN_COLOR and (
            re.match(r" (?!and\b|or\b|,)\w", o[h.end:]) or not re.search(r"\ban? $|\bsome $|\b(?:two|three) $", o[:h.start])))]
        prev = None
        for h in hits:
            gap = o[pos:h.start]
            toks = self.tokens(gap, nn)
            new = [w for w in toks if w not in _EN_DET and w not in _EN_ADJ]
            if prev is None:
                if any(w in _EN_STOP for w in new) or len(new) > (1 if strict else 2) or new and strict and not toks[0] in ("a", "an", "my", "the"):
                    nn.rest = gap.strip() or "?"
                    return nn
                nn.lead = toks[0] if toks and toks[0] in _EN_DET else ""
            else:
                if "without" in toks or "or" in toks:
                    nn.rest = "" if "or" in toks else gap
                    return nn
                odd = [w for w in new if w not in _EN_LINK and not w.endswith("ing") and w not in ("colored", "shaped")]
                if odd or strict and any(w not in (",", "and", "with", "plus", "also", "then") for w in new):
                    if strict:
                        nn.rest = gap
                    return nn
                if (not gap.strip() and not self.same_group(prev, h) or gap.split()[:1] in (["colored"], ["shaped"])) and prev.kind == "word":
                    nn.words.pop()                    # "rainbow cat", "rainbow colored cat": the last noun counts
                elif gap.strip() and not {",", "and", "plus", "also", "then"} & set(toks):
                    if prev.kind == "missing" and not nn.words:
                        return nn
                    if h.kind == "missing":
                        continue
            n = max([_EN_NUM.get(w, 1) for w in toks] or [1])
            pos, prev = h.end, h
            self.take(nn, h, n, repeat="and" in toks or "another" in toks)
        tail = self.tokens(o[pos:], nn) if prev else o.split()
        left = [w for w in tail if w not in ("please", ",", "too", "one", "ones", "again", "picture", "drawing", "now", "then", "in", "with", "color")]
        if left:
            nn.rest = " ".join(left)
        return nn

    def take(self, nn: Nouns, h, n: int, repeat: bool) -> None:
        if h.kind == "blocked":
            nn.blocked = True
        elif h.kind == "missing":
            nn.missing = nn.missing or h.key
        elif h.key not in nn.words or repeat:
            nn.words += [h.key] * min(n, MAX_ITEMS)

    def same_group(self, a, b) -> bool:
        g = getattr(self.v, "group", None)
        return a.kind == b.kind == "word" and (g is None or g(a.key) == g(b.key))

    @staticmethod
    def tokens(s: str, nn: Nouns) -> list[str]:
        """The words of a gap without colours (the last colour is kept in nn.color)."""
        for m in _EN_COLOR_RX.finditer(s):
            nn.color = _EN_COLOR[m.group(0)]
        return _EN_COLOR_RX.sub(" ", s).split()

    def tail(self, o: str) -> tuple[str, bool]:
        """("a sun", True) for "a sun next to the cat", "a sun too" while a cat is on the pad."""
        for m in self.TAIL_ADD.finditer(o) if self.pad.open else ():
            there = [h for h in self.hits(m.group(0)) if h.kind == "word" and self.v.group(h.key) != "body"]
            vague = re.search(r"(?:the|my|this) (?!(?:drawing|picture|page|paper|pad|scene|sky|corner|background|top|side|middle|left|right)\b)", m.group(0)) is not None
            if self.nouns(o[:m.start()]).any and all(h.key in self.pad.words for h in there) and (there or not vague):
                return o[:m.start()], True
        return o, False

    def bare(self, c: str, seen: str) -> DrawCommand | None:
        if self.EXCLAIM.search(seen) or self.GREETING.match(c):      # "look, a cat!"
            return None
        if self.pad.open:
            for rx in (self.ADD, self.GIVE):
                if m := rx.fullmatch(c):
                    nn = self.nouns(self.tail((m.group("o") or m.groupdict().get("o2") or "").strip(" ,"))[0], strict=True)
                    if self.named(nn):
                        return self.draw(nn, "add")
        o, add = self.tail(re.sub(r"[ ,]+(?:and )?not (?:a|an|the|that) .*$", "", self.BARE.fullmatch(c).group("o").strip(" ,")))
        if m := self.OF.fullmatch(o):
            o = m.group("o")
        nn = self.nouns(o, strict=True)
        if self.named(nn):
            add = add and nn.lead in ("a", "an", "some", "two", "three", "another") or nn.lead == "more"
            return self.draw(nn, "add" if add and self.pad.open else "show")
        if re.match(r"(?:.*\b)?(?:not|don't|didn't)\b", seen + c) and (m := self.NOT_BUT.fullmatch(c)):      # "not a cat, a dog"
            nn = self.nouns(m.group("o"), strict=True)
            if self.named(nn) and not self.on_pad(nn.words):
                return self.draw(nn)
        ws = o.replace(",", " ").split()                       # "cat dog bird"
        if 2 <= len(ws) <= 4 and all(len(hs := self.hits(w)) == 1 and hs[0].kind == "word" for w in ws):
            return DrawCommand("show", tuple(self.hits(w)[0].key for w in ws)[:MAX_ITEMS])
        return None

    def paint(self, c: str) -> DrawCommand | None:
        """Colour, tool and size words."""
        if m := self.TOOL.fullmatch(c):
            t = m.group("t")
            if not (m.group("d") in ("a ", "an ", "some ") and m.start("d") == 0):      # "a pencil!" = draw one
                tool = "brush" if t.startswith("paint") and "brush" in t else "fill" if t.startswith("paint") else self._TOOLS.get(t[:3], "pen")
                if cm := _EN_COLOR_RX.search(c):
                    return DrawCommand("color", color=_EN_COLOR[cm.group(0)], tool=tool)
                return DrawCommand("tool", tool=tool)
        if m := self.SIZE.fullmatch(c):
            s, z = m.group("s"), m.group("z")
            if z:
                return DrawCommand("size", delta=-1 if z in ("big", "thick", "fat", "wide", "large") else 1)
            if s.endswith("er") or m.group("n"):
                return DrawCommand("size", delta=1 if re.match(r"big|thick|fat|large|wide", s) else -1)
        colors = [_EN_COLOR[m.group(0)] for m in _EN_COLOR_RX.finditer(c)]
        if not colors or len(set(colors)) > 2 or re.search(r"\ban orange$", c):
            return None
        rest = _EN_COLOR_RX.sub(" ", re.sub(r"\b(\w+)'s (?=(?:ears?|eyes?|nose|tail|hair|head|face|legs?|feet|paws?|hat|body|mouth|tummy|belly)\b)", "", c))
        for h in reversed(self.hits(rest)):
            before, verb = rest[:h.start].split(), re.match(r"(?:\w+ ){0,3}(?:make|color|paint|fill|turn)\b", rest)
            theirs = before and before[-1] in ("the", "his", "her", "its", "my", "this", "that")
            if rest[h.start:h.end] in self.PAINT_OK:
                continue
            if not (theirs and (verb or self.on_pad([h.key])) or verb and before and before[-1] not in _EN_DET):
                return None
            rest = rest[:h.start] + " " + rest[h.end:]
        if any(w not in self.PAINT_OK for w in rest.split()):
            return None
        return DrawCommand("color", color=colors[0] if " and " in c else colors[-1])

    def ordinal(self, c: str, n: int) -> int | None:
        m = self._ORD_RX.fullmatch(c)
        if not m:
            return None
        w = m.group(2) or m.group(1)
        return (n - 1) // 2 if w == "middle" else self._ORD.get(w)

    def last_resort(self, c: str) -> DrawCommand | None:
        # "I can't draw a cat": draw it; "that's not a cat" (a cat is on the pad): try another one
        if m := re.fullmatch(rf"i (?:can't|don't know how to) {_EN_V}(?: (?:a|an|the))? ?(?P<o>.*)", c):
            nn = self.nouns(m.group("o"), strict=True)
            return self.draw(nn, how=True) if nn.any and not nn.rest else DrawCommand("picker") if not m.group("o") else None
        if m := re.fullmatch(r"(?:no[ ,]+)?(?:that's not|this is not|it's not|that is not|it is not|that isn't|this isn't|it isn't|(?:i )?don't (?:like|want)) (?:a|an|the|my|this|that) (?P<o>.*)", c):
            nn = self.nouns(m.group("o"), strict=True)
            if not nn.rest and self.on_pad(nn.words) and not re.search(r"(?:like|want) (?:a|an) ", c):
                return DrawCommand("another")
        return None


# ----------------------------------------------------------------------------------------------------------- Chinese
_ZH_COLOR = {"紅": "red", "大紅": "red", "深紅": "red", "橘": "orange", "橙": "orange", "橘紅": "orange", "黃": "yellow", "金": "yellow", "金黃": "yellow",
             "綠": "green", "草綠": "green", "深綠": "green", "淺綠": "green", "淡綠": "green", "藍": "blue", "深藍": "blue", "淺藍": "lightblue", "淡藍": "lightblue",
             "天藍": "lightblue", "水藍": "lightblue", "天空藍": "lightblue", "紫": "purple", "淺紫": "purple", "粉紅": "pink", "粉": "pink", "桃紅": "pink", "咖啡": "brown", "棕": "brown",
             "褐": "brown", "黑": "black", "灰": "grey", "銀": "grey", "白": "white", "皮膚": "peach", "膚": "peach", "米": "peach"}
_ZH_CNAME = "|".join(sorted(_ZH_COLOR, key=len, reverse=True))
_ZH_COLOR_RX = _rx(rf"(?P<c>{_ZH_CNAME})(?:色|顏色)")                       # a colour by name
_ZH_COLOR_ANY = _rx(rf"(?P<c>(?!皮膚|膚|米|咖啡|金|銀)(?:{_ZH_CNAME}))(?:(?P=c))?(?:色|顏色)?")           # also 「紅的」「紅紅的」
_ZH_MW = "隻只個条條尾頭匹朵棵顆粒輛台部架艘間棟座把枝支根片張幅本件頂雙對杯碗盤塊份串扇盞位名群堆排道輪種些列節圈滴株束瓶罐盒包袋副套幢坨架輪"
_ZH_NUM = {"二": 2, "兩": 2, "2": 2, "三": 3, "3": 3, "四": 3, "五": 3, "六": 3, "好多": 3, "很多": 3, "許多": 3, "一堆": 3, "一群": 3, "幾": 3, "4": 3, "5": 3}
_ZH_ADJ = ("可愛|漂亮|美麗|巨大|超級|超大|超|迷你|快樂|開心|生氣|難過|兇猛|兇|恐怖|小小|大大|胖胖|圓圓|長長|高高|胖嘟嘟|毛茸茸|非常|很|好|最|真|特別|簡單|好笑|好玩|不一樣|其他|別"
           "|大|小|胖|瘦|高|矮|長|短|老|新|舊|圓|方|花|乖|笨|壞|美|醜|肥|壯|帥|野|嬰兒|寶寶")
_ZH_NP = _rx(rf"(?P<num>(?:這|那|另外?|另|別|每|同)?(?:[一二兩三四五六七八九十1-9幾]|好多|很多|許多|一些|一點點?)?(?:(?:{'|'.join('大小')})?[{_ZH_MW}])|(?:好多|很多|許多|一些|那些|這些|一點點?|[一二兩三四五六七八九十1-9])|這|那|我們?家?的|我們?家?(?=媽|爸|妹|弟|姊|姐|哥|阿|奶|爺|老師|朋友)|你的|牠的|他的|她的)"
             rf"|(?P<adj>(?:{_ZH_ADJ})+的?)|(?P<color>(?:{_ZH_CNAME})+(?:色|顏色)?的?)")
_ZH_LINK = _rx(r"(?:，|和|跟|還有|與|以及|加上?|或者?是?|還是|、|再|然後|還要|也要|以|及|配|帶|戴著?|穿著?|拿著?|有|抱著?|騎著?|坐在|在|吃著?|喝著?|玩著?|看著?|追著?|開著?|站在|躺在|住在|睡在|旁邊|上面?|下面?|裡面?|前面?|後面?|中間|的)+")
_ZH_TAILS = _rx(r"(?:，|的?(?:圖片|圖案|圖畫|圖|畫|照片|樣子|臉)|的|出來|看看|一下|在(?:睡覺|跑步|跑|飛|笑|玩|游泳|跳舞|跳|唱歌|散步|吃東西|吃飯|哭|叫)|吧|嗎|呢|了|啊|耶|也)+$")
_ZH_TAILS_STRICT = _rx(r"(?:，|的?(?:圖片|圖案|圖畫|圖|畫)|的|看看|吧|嗎|呢|啊|耶)+$")
_ZH_V = r"畫(?!面(?!包)|家|展|質|素|框|廊|冊|報(?!紙)|風(?!車|箏|扇|景)|室|像(?!貓)|的|得|了|過|完|好(?!多|大|可愛|漂亮|朋友|棒)|錯|壞|著|中|裡|下(?!一|雨|雪)|清|分|重點|線|押|蛇添足|龍點睛|大餅|餅充|地自限|虎不成|句點|上句點|上等號|上休止|作(?!業)|壇|皮(?!卡|球|鞋|帶|包)|舫|法(?!拉|國|老)|工(?!程|人|具|廠)|師|布(?!丁|偶)|板|筆(?!電|記)|圖板|不)"
_ZH_OFFICE = _rx(r"(?:[一二兩三四五1-9]?[張個條份]?的?)?(?:表格|圖表|流程圖|長條圖|圓餅圖|折線圖|統計圖|心智圖|甘特圖|平面圖|設計圖|組織圖|架構圖|示意圖|重點|底線|直線|橫線|界線|等號|線|大餅|句點|妝|錢|時間|輔助線|簽名)")
_ZH_THIS = r"(?:這個|那個|這張|那張|這隻|那隻|這一?[個張隻]|它|牠|這|那|這樣|剛剛的|剛剛那[個張隻]|剛才的)"
_ZH_PIC = r"(?:畫|圖|圖畫|圖案|作品|圖片|畫作)"


class _Zh(_Grammar):
    lang = "zh"
    TWICE = _rx(r"(..+?)(?:，?\1)+")
    TRAIL = _rx(r"(?:，|嗎|呢|吧|啦|囉|嘍|喔|哦|噢|啊|阿|呀|耶|欸|嘛|喲|唷|齁|吼|咧|(?<=.)哈|好嗎|好不好|可以嗎|可不可以|行嗎|行不行|謝謝(?:你|您|囉)?|拜託(?:你|您)?|給(?:我|我們|媽媽|爸爸|妹妹|弟弟)(?:看看|看|一下)?|(?<!看)看看|快點|ok|好了嗎)+$")
    LEAD = _rx(
        r"(?:，|嗨|哈囉|你好(?=，)|喂|欸|誒|ㄟ|嘿+|嗯+|呃+|啊+|喔+|哦+|噢+|耶+|哇+|呵+|哈+|那麼|那個(?!是)|那就|那|然後|接著|接下來|現在|等一下|等等|拜託(?:你|您)?|請問|請|麻煩(?:你|您)?|老師|媽媽|媽咪|馬麻|爸爸|爸比|把拔|電腦|機器人"
        r"|對了|對啊|對(?=，)|好(?:的|啊|呀|喔|哇|耶|吧|棒喔?|可愛喔?|漂亮喔?)?(?=，)|好(?:啊|的|喔)?(?=畫|換|我要|再|來)|謝謝(?:你|您)?|不對(?:啦|啊|喔)?|不是(?:啦|喔)?(?=，)|不要(?:啦|喔)?(?=，)|不要啦|不要了?(?=全部|都|擦|清|換|我要|給我)|(?:我)?(?:畫|弄|說)錯了(?=我要|換|畫)|不行(?=，)|不好(?=，)|不(?=，)|ok|yes|no|最後|快點?|趕快|就|先|來(?!一?[回到])|嗯哼|可是|因為"
        r"|(?:你|您)(?:們)?(?=還|也|再|可|能|會|要|願|應|來|就|先|幫|畫|給|快|直接|教|換|話|化|花|看不|知|用)(?:還|也|再)?(?:可不可以|可以|可否|能不能|能|會不會|會|要不要|願意|應該)?(?:再|來|就|先)?|可不可以|可以|可否|能不能|能|會不會|要不要|幫(?:我們?|忙|他|她|妹妹|弟弟)?|替我|為我|給我們?|教(?:我們?|一下)?(?:怎麼|如何)?|怎麼樣?|如何|要怎麼|該怎麼|告訴我(?:怎麼)?|示範(?:一下)?|跟我說(?:怎麼)?"
        r"|(?:我們?|大家)(?:大家|兩個)?(?:還|也|真的|好|很|就是|現在|今天|只|先|再|比較|突然|又|都)*(?:想要|想|要|可以|能不能|可不可以|能|來|一起|需要)(?:再|先|來|學|看|你|您|學著|試試看|試著|試試)*(?:幫我|教我)?|讓我們?|我們|一起|想要|想學|想|要|開始|繼續|陪我們?(?:一起)?|[跟和]我們?(?:一起)?(?=畫)|我?跟你說(?:喔|哦)?|我說|再(?=幫|請|來畫|給)|也(?=要|想|幫)|還(?=要|想)|學)")
    COMMENT = _rx(r"(?:(?:好|很|真|超|太)(?:棒|可愛|漂亮|厲害|好笑|好玩|讚|酷|美|像)(?:了|喔|耶|啊)?|我(?:好|很|超)?喜歡(?:這個|這隻|它|牠)?|哈+|謝謝你?)+")
    SHORT = [
        ("again", _rx(r"(?:我?(?:還)?(?:想|要)?)?(?:再|重新?|多)(?:畫|看|播放?|來|放|做|演|跑|秀|給我看)?(?:給我看)?(?:一|多|1)?(?:次|遍|回)(?:看看)?|重播|重複|重新播放?|再看(?:看|一下)?|重新?(?:畫|看|播|放)(?:一|1)(?:次|遍)|再(?:一次)+|(?:你)?(?:剛剛|剛才)?(?:是)?怎麼畫的|再來一次|我?還?(?:想要|想|要)再?看(?:一|1)?(?:次|遍)"), {}),
        ("redo", _rx(r"重做|下一步|取消(?:復原|上一步)|恢復|(?:再)?(?:變|弄|拿|放)回來|回來|不要復原|往前一步|前進一步"), {}),
        ("undo", _rx(rf"(?:回到?|退回?|返回|回去)?(?:到)?上一?(?:個)?步(?:驟)?|復原|還原|退回去?|退一步|倒退|倒回去?|取消(?:剛剛|剛才)?(?:的|那個|這個)?|收回|撤銷|撤回|回去(?:一步)?|往後一步|後退(?:一步)?"
                     rf"|(?:擦掉|刪掉|不要|拿掉|去掉|清掉)(?:剛剛|剛才|最後)(?:的|那個|那筆|那一筆|畫的|那條|一筆)*|(?:剛剛|剛才|最後)(?:的|那個|那筆|那一筆|畫的|那條|一筆)*(?:不要|擦掉|刪掉|拿掉|不對|不算)(?:了)?|我?(?:不小心)?(?:畫|弄|按|塗|點|用)錯(?:了|掉)?|我?不小心的?"), {}),
        ("clear", _rx(r"(?:把)?(?:它|這個|這張|全部|都|通通|統統|全都?|整個|整張|所有|畫面|畫板|上面|這些|東西|的|圖|紙|畫)*(?:擦|清|刪|洗|消|弄|拿|丟)(?:掉|光光?|除|空|乾淨|理|走)+(?:全部|所有|整張|整個|畫面|畫板|全|的|東西|顏色|都|這張|圖|紙|畫)*(?<!^擦掉)"
                      r"|(?:擦|清)(?:全部|光光|空)|清空|清除|(?:全部|都|通通|統統)不要(?:了)?|重新?(?:開始|來過?|畫過?)|重來|從頭(?:開始|再?來|畫)"
                      r"|(?:換|給我|我要|開|要|再?來|拿|翻)?(?:到)?(?:(?:一|新的?一|另外?一|下一|另一)(?:張|頁))?(?:新的|乾淨的?|空白的?|白色?的?|全新的?|別的)*(?:一張)?(?:紙|頁|畫紙|圖畫紙|畫布|白紙|空白頁|新的?一[頁張])|翻頁|下一[頁張]|新的一[頁張]|換新的"), {}),
        ("save", _rx(rf"(?:我?(?:想|要|想要)?(?:把)?)?(?:{_ZH_THIS}|我的|{_ZH_PIC})*(?:存|儲存|保存|收藏|留|保留)(?:起來|檔|下來|著|好|一下|下|住)?(?:{_ZH_THIS}|我的|{_ZH_PIC}|的)*|存檔|儲存"), {}),
        ("done", _rx(rf"我?(?:們)?(?:已經)?(?:全部|都)?(?:畫|塗|弄|做|著色|上色)(?:好|完)(?:了|囉|嘍|啦)*|完成(?:了|囉)?|我?好了|我用好了"), {}),
        ("close", _rx(r"(?:把)?(?:畫板|畫圖板|畫布|圖畫板|畫畫|畫圖|這個|它|視窗)?(?:關掉|關閉|關起來|關上|收起來)(?:畫板|畫圖板|畫布|圖畫板|畫畫|畫圖|這個|它|視窗)?|關(?:畫板|畫圖板)|(?:我(?:們)?)?(?:不想?要?|不)(?:再)?畫(?:畫|圖)?了|(?:我)?不(?:想|要)(?:再)?(?:畫畫|畫圖)(?:了)?"
                      r"|離開(?:畫板|這裡|畫圖板)?|結束(?:畫畫|畫圖)?|退出|停止(?:畫畫|畫圖)|回(?:到)?(?:首頁|主頁|主畫面|主選單)|我?要?出去"), {}),
        ("picker", _rx(r"(?:我)?不知道(?:要|該|能)?(?:畫)?(?:什麼|什麼好)?|(?:讓|給)?我?(?:自己)?(?:要|想|來)?(?:自己)?(?:選|挑)(?:一?(?:個|張|隻|下|選)|看看|圖)?|選單|還有(?:什麼|哪些|別的|其他的)(?:圖|東西|可以選)?|有(?:什麼|哪些)(?:圖|東西|動物|可以選|可以畫|好畫|選擇)?(?:的)?|選圖|看(?:有|還有)什麼"), {}),
        ("another", _rx(rf"(?:我)?(?:還)?(?:要|想要)?(?:再|換|要|另外|來|畫|給|看|再畫|再來|再換|換成|我要|還要)*(?:(?:另外?|別的?|下|不同的?|不一樣的?|其他的?|新的?|再|多)?[一1](?:[{_ZH_MW}])?|別[{_ZH_MW}]|[個隻張])(?:不同|不一樣|別|其他|新|另外)?(?:的)?"
                        rf"|(?:我)?(?:還要|還想要|還想看|再來|再畫|再換|換|換掉(?:它|牠|這個|這隻|這張)?|換別的|換其他的|換不一樣的|別的|其他的|另外的|不一樣的|不同的|下一?[個隻張]|再給我|再要|更多)"
                        rf"|(?:我)?(?:不要|不想要|不喜歡|不愛|討厭|別){_ZH_THIS}(?:了)?|我不喜歡|(?:還)?有沒有(?:別的|其他的?|不一樣的)|不是{_ZH_THIS}|{_ZH_THIS}(?:不好看|不好|不對|不像|好醜|很醜|不漂亮|不要|不喜歡|怪怪的|好奇怪|很奇怪|好可怕|不是我要的)|(?:畫得?)?(?:不像|不好看|好醜|醜醜的|怪怪的|不對)|不是我要的"), {}),
    ]
    CLEAR = [
        ("gallery", _rx(rf"(?:我?(?:想|要|想要)?)?(?:打開|開|看看?|看一下|給我看|秀出|顯示|找|開啟)?(?:看看?)?(?:我們?)(?:之前|以前|昨天|上次|剛剛|存|畫|儲存|保存|過|起來|下來|全部|所有|的)*(?:的|過)(?:{_ZH_PIC}|畫冊|圖畫書)|(?:打開|看|開啟|看看)?(?:我的)?(?:畫冊|作品集|圖庫|畫廊)|我?(?:之前|以前|昨天|上次)畫(?:的|過)?(?:了|過)?(?:什麼|哪些|圖|畫)|(?:給我)?(?:看|看看|打開)我(?:之前|以前|昨天|上次|存|畫|過)+(?:起來)?的"), {}),
        ("picker", _rx(r"(?:你|我|我們|還|可以|會|能|要|想|今天|現在|接下來|到底|那|再|都)*畫(?:些|點)?(?:什麼|哪些)(?:東西|圖|動物|好|呢|好呢|給我)*|(?:有)?(?:什麼|哪些)(?:東西|圖|動物)?(?:你|我|我們)?(?:可以|會|能|好)畫(?:的)?|(?:你|我們?)?(?:可以|會|能)畫(?:的)?(?:有)?(?:什麼|哪些)"), {}),
        ("random", _rx(r"(?:隨便|隨意|都可以，?)畫?(?:[一1]?[個張隻]|什麼都(?:可以|好)|點什麼|個?什麼|畫)?(?:東西|圖|畫)?(?<!^隨便)(?<!^隨意)|(?:給我)?(?:[一1]個)?驚喜"), {}),
        ("open", _rx(r"(?:打開|開啟|開|開始|啟動|進入|叫出|拿出)(?:一下|我的|那個)?(?:畫板|畫圖板|畫畫板|繪圖板|畫布|圖畫板|畫畫|畫圖|塗鴉|塗鴉板|小畫家|畫畫模式|畫圖模式)(?:功能|程式)?|(?:畫板|畫圖板|塗鴉板|繪圖板)|(?:玩|做)?(?:畫畫|畫圖|塗鴉|畫圖畫|塗顏色|塗色|著色|畫東西|塗塗看|畫)(?:時間)?|畫畫畫+|(?:玩|做)(?:畫畫|畫圖)(?:遊戲)?"), {}),
    ]
    YES = _rx(r"(?:(?:好|好的|好啊|好呀|好喔|好哇|好吧|可以|要|我要|對|對啊|嗯|恩|是|是的|行|ok|yes|沒問題|當然|可以啊|要啊|要喔|就這個|這個|那個|畫吧|畫啊|畫)(?:啊|喔|耶|呀|啦|吧|呢|哇)?，?)+")
    NO = _rx(r"(?:(?:不要|都不要|都不好|不好|不用|不|不行|不想|不喜歡|都不喜歡|算了|不要了|不了|no|取消)(?:啊|喔|啦|耶|了|謝謝)?，?)+")
    MORE = _rx(r"(?:(?:不要|都不要|不好|我要|想要|有沒有|還有|有|換|看|給我|我想要?|畫)，?)*(?:別的|其他的?|換一個|換別的|不一樣的|另外的|其他東西|別的東西|還有什麼|還有嗎|換一批|別種)(?:嗎|東西)?")
    BOTH = _rx(r"(?:我)?(?:[兩三]個)?(?:都|全部都?|通通|全部)(?:要|畫|想要)?(?:[兩三]個都要)?")
    EITHER = _rx(r"隨便|(?:都|哪個都|什麼都)(?:可以|好|行)|你(?:幫我)?(?:選|決定|挑)|不知道")
    _ORD_RX = _rx(r"(?:(?:我要|我想要|要|選|畫|那|就|我選|給我|嗯|好|，)*)(?:(?:第|地)?([一二兩三123])(?:個|隻|張|號|種|台|項)?的?|(左|右|中|旁|前|後)(?:邊|間|面)(?:的|那個|那隻|那張|那一[個隻張])*|(最後|前面|後面)(?:面)?(?:的|一個|一隻|那個|那隻)*)")
    NEXT_TO = _rx(r"在?(?P<n>.{1,5}?)的?(?:旁邊|上面|下面|後面|前面|左邊|右邊|頭上|身上|背上|裡面|手上)(?:再|也|要|有|幫我|請)*(?:畫|加|放|戴)?(?:上|個)?(?P<o>.+)")
    _LOC = r"(?:(?:在|它|牠|他|背景|遠處|遠方|旁邊|上面|下面|後面|前面|左邊|右邊|天空上?|天上|地上|角落|這裡|那裡|中間|頭上|身上|的|邊|裡面)+)"
    ADD = _rx(rf"(?:我?(?:還|再|也|然後|另外)*(?:想要|想|要|幫我|請)?{_LOC}?(?:再|也|還要|要有|要|多|有)*(?:加上?|加個|加入|添上?|放上?|補上?|多|多畫|多加|畫上|貼上?|還要|還有|戴上?|穿上?|拿))(?P<o>.+)"
              rf"|(?:我?(?:還|再|也|然後|另外)*(?:想要|想|要|幫我|請)?{_LOC})(?:再|也|還要|要有|要|多|有|幫我|加)*畫?(?P<o4>.+)"
              r"|(?:和|跟|還有|還要|還想要|也要|以及|加上?|另外|再來|再要|再(?=[一1兩二三]?[^一1兩二三次遍])|然後|多)(?P<o2>.+)|(?:幫|給|讓)(?![我你])(?:它|牠|他|她|[^\s畫]{1,3})(?:戴上?|穿上?|加上?|畫上?|拿|騎|一|有|吃)+(?P<o3>.+)")
    BODY = _rx(r"尿|便便|大便|嗯嗯|廁所|生日快樂|新年快樂|聖誕快樂")
    BARE = _rx(r"(?:我說(?!的)|我要看|我想看|換畫|換成?|改畫|改成?|變成|我(?:要|說|想要)的是|我是說|我的意思是|畫成|來|叫你畫|選|(?:不是|不要|不).{1,4}，?(?:我)?(?:是|要|想要|我說的是|我說|換))?，?(?P<o>.+)")
    _SLIP = _rx(r"(?P<s>[話化花劃划華滑嘩畵])(?P<o>.+)")
    _TOOL = _rx(r"(?:用|拿|換成?|給我|我要|要|選|改成?|改用|換用|借我|來|一[枝支個塊把]|那[枝支個]|的|在哪裡?|[粗細大小]的?|我的)*(?P<t>橡皮擦|橡皮|擦布|擦子|擦擦|擦掉|擦|擦一下|擦掉(?:它|這個|這裡|一點)|畫筆|筆刷|水彩筆?|刷子|毛筆|油漆刷|彩筆|鉛筆|筆|原子筆|彩色筆|蠟筆|簽字筆|麥克筆|色鉛筆|油漆桶|油漆|桶子|填滿|填色|倒顏[料色]|塗滿|塗色|上色|著色|塗顏色|全部塗滿|顏料桶|倒進去|填充)(?:工具)?(?:在哪裡?)?(?:一下|來)?")
    _SIZE = _rx(r"(?:把|再|變|弄|調|換|用|我要|要|給我|讓|改|換成|變成|一|的|它|牠|畫筆|筆刷|筆|線|線條|橡皮擦|刷子|蠟筆|太|比較|更|可以|枝|支|條|得)*(?P<s>大|粗|胖|小|細|瘦)(?:大|粗|小|細)?(?:枝|支|條)?(?:一?點點?|一些|一號|的|點|很多|得多|了|枝|支|筆|畫筆|線|條|筆刷|刷子|橡皮擦|那|這)*")
    _PAINT_OK = _rx(r"(?:我們?|你|想要|想|要|用|塗|換|變|改|把|它|牠|他|她|這|那|個|隻|張|給|幫|選|拿|填|滿|弄|染|畫|都|全部|整個|整隻|的|筆|蠟|彩|水彩|顏料|顏色|色|一點|請|可以|可不可以|能不能|能|枝|支|一|成|上|加|著|為|去|來|看看|看|再|先|現在|就|也|來|身體|全身|裡面|背景|地方|這裡|那裡|下|讓|好|是(?=用|要)|用，|，|不要|不是|喜歡用|試試?|改用|換用)+")

    def request(self, c: str, seen: str) -> DrawCommand | None:
        how = re.search(r"怎麼|如何|教", seen) is not None
        asked = re.search(r"幫|教|請|你|要|想|給我|可以|怎麼|讓我|我們|拜託|能|來|再", seen) is not None
        again = seen.endswith(("再", "也")) or c.startswith(("再", "也"))
        m = re.fullmatch(rf"(?:再|又|也|就|先|直接|快點?|來|去|多)*{_ZH_V}(?P<d>畫(?!家|面|展))*(?:畫看|看看|一下|出來?|出|給我們?看?|上)?(?P<o>.*)", c)
        if m:
            o = m.group("o").strip("，")
            if not o:
                return DrawCommand("open")
            if o in ("我", "我們", "自己"):
                return DrawCommand("unknown")
            if _ZH_OFFICE.match(o) and (not self.pad.open or not self.nouns(o).words):
                return None
            if re.fullmatch(rf"(?:[一1]?[張幅個些]?(?:{_ZH_PIC}|東西)|隨便.{{0,6}}|什麼都(?:可以|好|行)|都可以|.{{0,4}}你(?:喜歡|想畫|會|愛)的?.{{0,2}}|[一1]?[個張隻]?(?:別的|其他的?|不一樣的)(?:東西|圖|動物)?|好玩的.{{0,2}}|[一1]?[個張]?驚喜)", o):
                if self.pad.open and self.pad.words and re.fullmatch(r"[一1]?[個張隻]?(?:別的|其他的?|不一樣的)", o):
                    return DrawCommand("another")
                if re.fullmatch(rf"[一1]?[張幅些]?{_ZH_PIC}", o) and re.search(r"我[要想]|我們|讓我|我可以", seen) and not re.search(r"你|幫", seen):
                    return DrawCommand("open")
                return DrawCommand("random", avoid=self.pad.words if re.search(r"別的|其他|不一樣", o) else ())
            o = re.sub(r"^我們?家?的?(?=[^的們家])", "", o)          # 「畫我媽媽」
            nn = self.nouns(o)
            if self.pad.open and again and nn.words:
                return DrawCommand("another") if self.on_pad(nn.words) else self.draw(nn, "add")
            if cmd := self.draw(nn, how=how):
                return cmd
            name = re.sub(rf"^(?:{_ZH_NP.pattern.replace('?P<num>', '?:').replace('?P<adj>', '?:').replace('?P<color>', '?:')})+", "", o)
            counted = re.match(rf"[一二兩三1-3](?:[{_ZH_MW}])", o) is not None
            if not m.group("d") and 1 <= len(name) <= (6 if counted or self.pad.open or asked else 4) and not re.search(r"[什麼誰哪嗎嘛為因所但說是不給到在成我你他她它牠了過著，]", name):
                return DrawCommand("unknown")
            return None
        if m := re.fullmatch(r"(?:你知道|你會)?(?P<o>.{1,9}?)(?:要|該|應該)?(?:是)?怎麼畫(?:的)?", c):      # 「恐龍怎麼畫」
            nn = self.nouns(m.group("o"), strict=True)
            if nn.any and not nn.rest:
                return self.draw(nn, how=True)
        if m := self._SLIP.fullmatch(c):
            o = m.group("o")
            counted = re.match(rf"(?:一|兩|三|1|2|3)?[{_ZH_MW}]", o) is not None
            if counted or m.group("s") in "話化" and re.search(r"幫|教|我[要想]", seen) or re.search(r"幫我|教我", seen):
                nn = self.nouns(o, strict=True)
                if nn.any and not nn.rest and not re.search(r"錢|時間", o):
                    return self.draw(nn, how=how)
        return None

    def nouns(self, o: str, strict: bool = False) -> Nouns:
        """The things named in a noun phrase. A known word inside an unknown one (馬 in 馬路) does not count."""
        nn, pos, n, unknown, prev, linked, sep = Nouns(), 0, 1, "", None, True, ""
        at = {h.start: h for h in self.hits(o)}
        while pos < len(o):
            h = at.get(pos)
            if h:
                color = re.match(rf"(?:{_ZH_CNAME})", o[pos:h.end]) and _ZH_COLOR_RX.match(o, pos)
                if color is None or not color:
                    if unknown:                       # 海馬: not a horse
                        nn.rest = unknown + o[pos:h.end]
                        return nn
                    if prev is not None and not linked and prev.kind == "word" and not self.same_group(prev, h) and nn.words:
                        nn.words.pop()                # 「彩虹貓」: the last noun counts
                    if sep and re.search(r"或|還是", sep):
                        return nn
                    self.take(nn, h, n, repeat=bool(sep))
                    if prev is None:
                        nn.lead = nn.lead or o[:pos]
                    prev, pos, n, linked, sep = h, h.end, 1, False, ""
                    continue
            if prev is not None and (_ZH_TAILS_STRICT if strict else _ZH_TAILS).match(o, pos):
                break
            if (m := _ZH_LINK.match(o, pos)) and (prev is not None or m.group(0) in ("，", "的")):
                if strict and not re.fullmatch(r"(?:，|和|跟|還有|與|以及|加上?|、|再|然後|還要|也要|的)+", m.group(0)):
                    nn.rest = o[pos:]
                    return nn
                linked, sep, pos = True, m.group(0), m.end()
                continue
            if m := _ZH_NP.match(o, pos):
                if prev is not None and not linked and m.group("adj"):        # 「貓咪好可愛」: a statement
                    nn.rest = o[pos:]
                    return nn
                if m.group("num"):
                    n = max([v for k, v in _ZH_NUM.items() if k in m.group("num")] or [1])
                    linked = True
                if m.group("color"):
                    nn.color = _ZH_COLOR.get(re.sub(r"(?:色|顏色)?的?$", "", m.group("color")), nn.color)
                pos = min([x for x in at if pos < x < m.end()] or [m.end()])      # 「一個人」: the word is 個人
                continue
            # an unknown run: an adjective phrase when it ends in 的 before the first noun, otherwise an unknown thing
            if not strict and (m := re.compile(r"[^，的]{1,7}的(?=.)").match(o, pos)) and not any(pos <= s < m.end() for s in at):
                pos = m.end()
                continue
            if prev is not None:
                if not strict and (m := re.compile(r"(?:在|正在|吃|喝|騎|坐|跑|跳|飛|游|睡|玩|抱|看|拿|穿|戴|追|開|站|躺|住|跟|唱|咬|踢|打)").match(o, pos)):
                    linked, sep, pos = True, "v", m.end()
                    continue
                if not linked and prev.kind != "blocked":                     # 馬路: not a horse
                    nn.words, nn.missing = nn.words[:-1] if prev.kind == "word" else nn.words, None if prev.kind == "missing" else nn.missing
                nn.rest = o[pos:]
                return nn
            unknown += o[pos]
            pos += 1
        nn.rest = unknown
        return nn

    take, same_group = _En.take, _En.same_group

    def bare(self, c: str, seen: str) -> DrawCommand | None:
        if re.search(r"你看|看我", seen + c) or self.BODY.search(c):           # 「你看我的貓」
            return None
        if self.pad.open and (m := self.NEXT_TO.fullmatch(c)) and self.on_pad(self.nouns(m.group("n"), strict=True).words):
            nn = self.nouns(m.group("o"), strict=True)
            if self.named(nn):
                return self.draw(nn, "add")
        if self.pad.open and (m := self.ADD.fullmatch(seen[-1:] + c if seen[-1:] in "再還也" and seen else c)):
            o = next(x for x in m.groups() if x)
            nn = self.nouns(o, strict=True)
            if self.named(nn):
                same = self.on_pad(nn.words) and not re.search(r"加|放|多|補|添", c)
                return DrawCommand("another") if same else self.draw(nn, "add")
        if m := re.fullmatch(r"(?:這個?|這隻|牠|它)?(?:不是|不像|一點都不像)(?P<o>.+)", c):
            nn = self.nouns(m.group("o"), strict=True)
            if nn.words and not nn.rest and self.on_pad(nn.words):             # 「這不是貓」
                return DrawCommand("another")
        nn = self.nouns(re.sub(r"(?<=.)好了$", "", self.BARE.fullmatch(c).group("o")), strict=True)
        return self.draw(nn) if self.named(nn) else None

    def paint(self, c: str) -> DrawCommand | None:
        if m := self._SIZE.fullmatch(c):
            up = m.group("s") in "大粗胖"
            if re.search(r"太", c):
                return DrawCommand("size", delta=-1 if up else 1)
            return DrawCommand("size", delta=1 if up else -1)
        if (m := self._TOOL.fullmatch(c)) and c[0] != "一":          # 「一枝鉛筆」 = draw one
            t = m.group("t")
            tool = ("eraser" if re.match(r"橡|擦", t) else "brush" if re.match(r"畫筆|筆刷|水彩|刷子|毛筆|油漆刷|彩筆", t)
                    else "fill" if re.match(r"油漆|桶|填|倒|塗|上|著|全部|顏料", t) else "pen")
            return DrawCommand("tool", tool=tool)
        c = re.sub(rf"^(?:不是|不要)(?:{_ZH_CNAME})色?的?，?(?=是|要|我要|用|塗|換)是?|(?<=色)好了$", "", c)
        cs = list(_ZH_COLOR_RX.finditer(c)) or [m for m in _ZH_COLOR_ANY.finditer(c) if re.search(r"^.{0,4}$|塗|用|要|換|成|的$", c)]
        if not cs:
            return None
        m = cs[-1]
        before, after = c[:m.start()], c[m.end():]
        if len(cs) > 1:
            before = c[cs[-2].end():m.start()] if re.search(r"不要|不是|不", c[:cs[0].start()]) else before
        for h in reversed(self.hits(before)):
            before = before[:h.start] + before[h.end:]
        if before and not self._PAINT_OK.fullmatch(before) or after and not self._PAINT_OK.fullmatch(after):
            return None
        return DrawCommand("color", color=_ZH_COLOR[m.group("c")])

    def ordinal(self, c: str, n: int) -> int | None:
        m = self._ORD_RX.fullmatch(c)
        if not m or not any(m.groups()) or m.group(1) and not re.search(r"第|地|個|隻|張|號", c):
            return None
        if m.group(1):
            return {"一": 0, "1": 0, "二": 1, "2": 1, "兩": 1, "三": 2, "3": 2}[m.group(1)]
        w = m.group(2) or m.group(3)
        return 0 if w[0] in "左前" else (n - 1) // 2 if w[0] == "中" else -1


# ------------------------------------------------------------------------------------------------------------- entry
_SMALL_TALK = _rx(r"(?:(?:hello|hi|hey|you|and you|thank you|thanks) again|你好(?:嗎|啊|呀|世界|可愛|棒)|(?:早安|晚安|午安|再見))$")
_ZH_VARIANTS = str.maketrans("臺裏着妳您祇麽嚒", "台裡著你你只麼麼")


def _clean(text: str) -> tuple[str, bool]:
    """(normalised text, Chinese?): commas are soft separators, "|" ends a sentence."""
    t = unicodedata.normalize("NFKC", text).lower().replace("’", "'").replace("`", "'").replace("‘", "'").strip()
    zh = _CJK.search(t) is not None
    if zh:
        t = to_taiwan(t).translate(_ZH_VARIANTS)
        t = re.sub(r"[。.!?！？;；…\n~～]+", "|", t)
        t = re.sub(r"[,，、:：]+", "，", t)
        t = re.sub(r"[\"'「」『』《》〈〉()（）\[\]【】*_-]+", "", t)
        t = re.sub(r"(?<![a-z])\s+|\s+(?![a-z])", "", t)
        return re.sub(r"，*\|[，|]*", "|", t).strip("|，"), True
    t = re.sub(r"[.!?;…\n~]+(?=\s|$)", " | ", t)
    t = re.sub(r"[,:]+(?=\s|$)", " , ", t)
    t = re.sub(r"[^\w' ,|&-]+", " ", t)
    for a, b in ((r"\bi(?:'d| would)(?: really)? (?:like|love)\b", "i want"), (r"\bwanna\b", "want to"), (r"\bgonna\b", "going to"), (r"\bgimme\b", "give me"),
                 (r"\blemme\b", "let me"), (r"\b(?:lets|let us)\b", "let's"), (r"\bcolour", "color"), (r"\bdont\b|\bdo not\b", "don't"), (r"\bi am\b|\bim\b", "i'm"),
                 (r"\bcan not\b|\bcannot\b", "can't"), (r"\bdrawring\b", "drawing"), (r"\s+", " ")):
        t = re.sub(a, b, t)
    return t.strip(" ,|"), False


def parse(text: str, vocab, pad: Pad | None = None, offer: tuple[str, ...] = ()) -> DrawCommand | None:
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_CHARS:
        return None
    t, zh = _clean(text)
    if not t or _SMALL_TALK.match(t):
        return None
    pad = pad or Pad()
    g = (_Zh if zh else _En)(vocab, pad, tuple(offer))
    comma = "，" if zh else " , "
    cmd = g.sentence(t.replace("|", comma) if zh else re.sub(r" ?\| ?", comma, t))
    if cmd is None:
        parts = [p.strip(" ,，") for p in t.split("|") if p.strip(" ,，")]
        talk = [p for p in parts if not g.COMMENT.fullmatch(g.trim(p)) and g.trim(p)]
        if len(parts) > 1 and len(talk) == 1:             # "So cute! Another one!"
            cmd = g.sentence(talk[0])
        if cmd is None and len(parts) > 1 or cmd is None and zh and "，" in t:
            for p in reversed(re.split(r"[|，]", t) if zh else parts):      # "I'm Emma. Can you draw a cat?"
                if p and (cmd := g.sentence(p, explicit=True)):
                    break
    if cmd is not None and pad.open:
        if cmd.op == "another":
            cmd = replace(cmd, words=pad.words)
        cmd = replace(cmd, avoid=cmd.avoid or pad.ids)
    return cmd
