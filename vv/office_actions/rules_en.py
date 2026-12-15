"""English rules. All patterns run on folded (lower case) text; literal text is cut from the original by position."""
from __future__ import annotations

import re

from .rules import Ask, checked, scan_actions, snap_spacing, where
from .values import CELL, COLOR_EN, FONT, FONT_OTHER, NE, OE, cellref, col_letter, color, font, num, range_of

R = re.compile
POLITE = R(r"(?:(?:hey|hi|ok|okay|so|now|well|please|kindly|just|alright|all right|and|then|also|next,|(?:can|could|would|will) you(?: please)?|would you mind|"
           r"i want you to|i'd like you to|i would like you to|i need you to|i want to|i'd like to|i would like to|i need to|let's|let us|go ahead and|"
           r"help me(?: to)?|you can|can i|can we|could we)\b[\s,]*)+")
TAIL = R(r"[\s,]*(?:\b(?:please|for me|thank you|thanks|right now|now|if you can|okay|ok)\b[\s,.!?]*)+$|[\s,.!?;:]+$")
_ATTRW = r"(?:bold|italics?|underlined?|red|blue|green|yellow|orange|purple|pink|black|white|gr[ae]y|brown|bigger|smaller|larger|big|small|twice|half|double|much|size|colou?r|align(?:ed)?|left|right|a little|way|look|appear|should|you|i|we|on|of|at|strike\w*|centering|to|into|in|with|and|a|the|is|cent(?:er|re)(?:ed|d)?)\b"

# --- targets ---------------------------------------------------------------------------------------------------------
_T = [
    (r'(?:the )?(?:words?|text|phrase|name|sentence|part)?\s*"([^"]+)"', "text", "named"),
    (rf"the (?:word|name|phrase|text) (?!{_ATTRW})([\w'-]+)", "text", "named"),
    (r"(?:the )?(?:selected|highlighted) (?:text|words?|part|paragraphs?|sentences?|cells?|range|box|area)|(?:the |my |this )?(?:current )?selection|what i(?:'ve| have)? selected", "selection", "named"),
    (r"(?:the |this |that |my )?(?:current |last )?word", "word", "named"),
    (r"(?:the |this |that |my )?(?:current |last )?sentence", "sentence", "named"),
    (r"(?:the |my )?(?:very )?(?:first|1st|opening|top) (?:paragraph|line)", "first_paragraph", "named"),
    (r"(?:the |my )?(?:very )?(?:last|final|bottom) (?:paragraph|line)", "last_paragraph", "named"),
    (r"(?:the |this |that |my )?(?:current |whole |entire )?(?:paragraph|line)", "paragraph", "named"),
    (r"(?:everything|all (?:of )?(?:the |my |this )?(?:text|words|it|document|content|letters|paragraphs|writing)|(?:the |this |my )?(?:whole|entire|full|complete) (?:thing|document|text|page|file|doc)|the document|the page|all)", "all", "named"),
    (r"(?:the )?(?:last|latest|new|newly) (?:inserted |added |written )?text|(?:the text |the words )?(?:what |that )?(?:you|i|we) (?:have |'ve )?just (?:wrote|typed|added|inserted|written|said)", "last", "named"),
    (r"(?:the |this |my )?(?:main |document |page |slide |slide's )?(?:title|headline|header|heading)(?: text)?(?! ?(?:[1-3]|one|two|three)\b)", "title", "named"),
    (r"(?:the |this |my )?(?:slide )?(?:body(?: text)?|contents?|main text|text ?box|slide text|bullet points|bullets)", "body", "named"),
    (r"(?:the |this |that |these |those )?(?:current )?(?:cells?|box|shape)", "auto", "pron"),
    (r"(?:it|this|that|them|these|those)(?: (?:text|part|words?|one|font|letters?|bit))?", "auto", "pron"),
    (r"(?:the |my |all the )?(?:text|fonts?|letters?|words|writing|characters?|lettering|typeface)(?: here)?", "auto", "gen"),
]
_TRX = [(R(rf"(?:{p})(?!\w)"), t, k) for p, t, k in _T]


def target_at(f, pos, app):
    for rx, t, kind in _TRX:
        m = rx.match(f, pos)
        if m and m.end() > pos and (t != "body" or app == "impress"):
            d = {"target": t}
            if t == "text":
                d["find"] = (m.start(1), m.end(1))
            return d, kind, m.end()
    return None


def target_of(o, f, app):
    """The target named by a whole phrase, with the app's field names; None if it is not one."""
    if app == "calc":
        r = range_of(f)
        if r:
            return {"range": r}
    m = re.fullmatch(r"the (?:words?|text|phrase|name|sentence) ([\w'-]+(?: [\w'-]+){0,7})", f)
    if m and app == "writer" and not re.match(r"(?:you|i|that) ", m[1]):
        return {"target": "text", "find": o[m.start(1):m.end(1)]}
    t = target_at(f, 0, app)
    if not t or t[2] != len(f):
        return None
    d = dict(t[0])
    if "find" in d:
        d["find"] = o[slice(*d["find"])]
    return where(d, app)


# --- attributes ------------------------------------------------------------------------------------------------------
def _verb(s, m):
    s.verb, s.neg = True, False


def _neg(s, m):
    return s.negate()


def _set(k, v=True):
    def f(s, m):
        setattr(s, k, v)
    return f


def _flag(k, val=None):
    def f(s, m):
        if val is None:
            s.flag(k)
        else:
            s.fmt[k], s.strong = val, True
    return f


def _size(kind, fn):
    return lambda s, m: s.size(kind, fn(m))


def _color(s, m):
    c = color(m.group(1) if m.lastindex else m.group(0))
    if s.hl and "highlight" not in s.fmt:
        s.fmt["highlight"], s.strong = c, True
    elif "color" in s.fmt or s.neg:
        return False
    else:
        s.fmt["color"] = c


def _hl_color(s, m):
    s.fmt["highlight"], s.strong = color(m.group(1)), True


def _align(v):
    def f(s, m):
        a = v or ("center" if m.group(1).startswith("cent") else m.group(1))
        if s.neg:
            a = "left"
        s.para["align"] = a
    return f


def _style(s, m):
    n = next((g for g in m.groups() if g), None)
    n = num(n) if n else 1
    if n not in (1, 2, 3) or s.app != "writer":
        return False
    s.para["style"] = f"heading{n}" if not s.neg else "normal"


def _as_style(s, m):
    if s.app != "writer" or s.target is None or (s.tkind == "gen" and not re.match(r"(?:a|an|as|into)\b", m.group(0))):
        return False
    s.para["style"] = "heading1" if m.group(1) == "heading" else "title"


def _const(d, k, v):
    def f(s, m):
        if s.app == "calc" or (s.app == "impress" and k in ("style", "spacing")):
            return False
        getattr(s, d)[k] = "none" if (k == "list" and s.neg) else v
    return f


def _spacing(s, m):
    v = snap_spacing(num(m.group(1)))
    if v is None or s.app != "writer":
        raise Ask("limit")
    s.para["spacing"] = v


def _by(s, m):
    if not s.dir:
        return False
    v = num(m.group(1))
    if m.group(2) and m.group(2).startswith(("%", "per")):
        return s.size("mul", 1 + s.dir * v / 100)
    if m.group(2) and m.group(2).startswith("time"):
        return s.size("mul", v if s.dir > 0 else round(1 / v, 3) if v else 0)
    return s.size("add", s.dir * v)


def _bare(s, m):
    if not (s.to or s.sized):
        if not (s.verb and s.tkind == "pron" and 8 <= num(m.group(0)) <= 144):
            return False
    if s.app == "calc" and not s.sized:
        return False
    return s.size("abs", num(m.group(0)))


def _font_other(s, m):
    raise Ask("font")


def _font(s, m):
    s.fmt["font"], s.strong = font(m.group(1)), True


def _target(t, kind):
    def f(s, m):
        if t == "body" and s.app != "impress":
            return False
        d = {"target": t}
        if t == "text":
            if s.app != "writer":
                return False
            d["find"] = (m.start(1), m.end(1))
        return s.set_target(d, kind)
    return f


_BIG, _SMALL = r"(?:bigger|larger|greater|big|large)", r"(?:smaller|tinier|small|tiny)"
_AS = r"(?: as (?:it is(?: now)?|now|before|it was|that))?"
TOKENS = [(R(rf"(?:{p})(?!\w)"), fn) for p, fn in [
    (r"turn off|switch off|take off|take away|get rid of|remove|clear|don't make|do not make|no longer|not|no|without|cancel|stop", _neg),
    (r"off|away", lambda s, m: s.negate() if s.done() else False), (r"un-?bold", _flag("bold", False)), (r"un-?underline", _flag("underline", False)), (r"un-?italici[sz]e", _flag("italic", False)),
    (rf"(?:(?:line )?spacing (?:to |of |at )?(?:be )?({NE})(?: lines?)?)", _spacing), (rf"({NE})(?:[- ]line)?[- ](?:line )?spac(?:ed|ing)", _spacing),
    (r"double[- ](?:line )?spac(?:e|ed|ing)|(?:line )?spacing (?:to )?double", _const("para", "spacing", 2)), (r"single[- ](?:line )?spac(?:e|ed|ing)|(?:line )?spacing (?:to )?single", _const("para", "spacing", 1)),
    (r"(?:one and a half|one-and-a-half|1\.5)(?: line)? spac(?:ed|ing)|(?:line )?spacing (?:to )?one and a half", _const("para", "spacing", 1.5)),
    (rf"({NE})(?:%| percent) (?:{_BIG}|more)", _size("mul", lambda m: 1 + num(m[1]) / 100)), (rf"({NE})(?:%| percent) (?:{_SMALL}|less)", _size("mul", lambda m: 1 - num(m[1]) / 100)),
    (rf"({NE}) times (?:as (?:big|large)|{_BIG}|(?:the|its)(?: \w+)? size)" + _AS, _size("mul", lambda m: num(m[1]))), (rf"({NE}) times {_SMALL}" + _AS, _size("mul", lambda m: round(1 / (num(m[1]) or 99), 3))),
    (rf"(?:twice|two times|double) (?:as (?:big|large)|(?:the |its |in )?(?:(?:current |original |font |text )*)size|{_BIG})" + _AS, _size("mul", lambda m: 2)),
    (rf"(?:half|one half|50%) (?:as (?:big|large)|(?:of )?(?:the |its |in )?(?:(?:current |original |font |text )*)size|{_BIG}|{_SMALL})" + _AS + r"|(?:by|in) half", _size("mul", lambda m: 0.5)),
    (r"doubled?|twice", _size("mul", lambda m: 2)), (r"tripled?|three times|three-fold", _size("mul", lambda m: 3)), (r"halved?|half", _size("mul", lambda m: 0.5)), (r"quadrupled?", _size("mul", lambda m: 4)),
    (rf"({NE}) ?(?:points?|pts?|sizes?) {_BIG}", _size("add", lambda m: num(m[1]))), (rf"({NE}) ?(?:points?|pts?|sizes?) {_SMALL}", _size("add", lambda m: -num(m[1]))),
    (rf"{_BIG} by ({NE})(?: ?(?:points?|pts?|sizes?))?", _size("add", lambda m: num(m[1]))), (rf"{_SMALL} by ({NE})(?: ?(?:points?|pts?|sizes?))?", _size("add", lambda m: -num(m[1]))),
    (rf"(?:much|a lot|lots|way|far|really|very|super|significantly|considerably) (?:much )?{_BIG}|huge|giant|enormous", _size("add", lambda m: 8)),
    (rf"(?:much|a lot|lots|way|far|really|very|super|significantly|considerably) (?:much )?{_SMALL}", _size("add", lambda m: -8)),
    (rf"(?:(?:a (?:little |tiny |small )?bit|a little|a touch|slightly|somewhat|even|one size|a size|still) )?{_BIG}(?: (?:a (?:little |tiny )?bit|a little|slightly))?", _size("add", lambda m: 2)),
    (rf"(?:(?:a (?:little |tiny |small )?bit|a little|a touch|slightly|somewhat|even|one size|a size|still) )?{_SMALL}(?: (?:a (?:little |tiny )?bit|a little|slightly))?", _size("add", lambda m: -2)),
    (rf"(?:font |text |letter )?size (?:of |to |at |is |as |= ?)?({NE})(?:[- ]?(?:points?|pts?|px))?", _size("abs", lambda m: num(m[1]))),
    (rf"by ({NE}) ?(%|percent|times|points?|pts?|sizes?)?", _by),
    (rf"({NE})[- ]?(?:points?|pts?|px)(?: (?:font|size|type))?", _size("abs", lambda m: num(m[1]))),
    (r"increase|enlarge|grow|raise|boost|scale up|blow up", lambda s, m: (_verb(s, m), _set("dir", 1)(s, m)) and None),
    (r"decrease|reduce|shrink|lower|scale down", lambda s, m: (_verb(s, m), _set("dir", -1)(s, m)) and None),
    (r"(?:(?:is|are|looks?) )?(?:much |way |far |a bit )?too (?:small|tiny|little)", _size("add", lambda m: 2)), (r"(?:(?:is|are|looks?) )?(?:much |way |far |a bit )?too (?:big|large|huge)", _size("add", lambda m: -2)),
    (r"bold(?:face|faced|ed)?(?: (?:text|font|type|letters|face|print))?", _flag("bold")), (r"italics?|italici[sz]ed?|slanted", _flag("italic")),
    (r"underlin(?:e|ed|ing)", _flag("underline")), (r"strike-? ?(?:it )?(?:through|out)|strikethrough|struck (?:through|out)|cross(?:ed)? (?:it )?out", _flag("strike")),
    (rf"({COLOR_EN}) (?:background|highlight(?:er|ing)?|shading|marker|fill|backdrop)(?: colou?r)?", _hl_color),
    (r"(?:the )?(?:background|highlight(?:ed|er|ing|s)?|shade|shading|marker|backdrop|fill)(?: colou?r)?", _set("hl")),
    (rf"({COLOR_EN})(?: (?:colou?r|ink|font|text|letters))?", _color),
    (r"(left|right|cent(?:er|re))[- ]?(?:align(?:ed|ment)?|justif(?:y|ied))", _align(None)), (r"align(?:ed|ment)?", lambda s, m: (_set("al")(s, m), _verb(s, m)) and None),
    (r"(?:to|on|at) the (left|right)(?: (?:hand )?side)?(?: of the page)?|flush (left|right)", lambda s, m: s.para.update(align=m[1] or m[2])),
    (r"(?:(?:in|to|at|on) )?(?:the )?(?:cent(?:er|re)(?:ed|d|ing)?|cent(?:ering|ring)|middle)(?: of the (?:page|line|slide))?", _align("center")),
    (r"(left|right)", lambda s, m: s.para.update(align=m[1]) if s.al else False), (r"(?:full(?:y)? )?justif(?:y|ied)|justification", _align("justify")),
    (r"(?:a |an |the |as )*(?:level[- ]?(\d|one|two|three)|(first|second|third)[- ]level) heading", _style),
    (r"(?:a |an |the |as |into )*(?:heading(?: level| style)?|header|h) ?(1|2|3|one|two|three)(?: style)?", _style),
    (r"(?:a |an |the |as |into )*(?:sub-? ?heading|sub-? ?title)", _const("para", "style", "heading2")),
    (r"(?:(?:a|an|the|as|into|main|big|document|page) )*(title|heading|headline)(?: style)?", _as_style),
    (r"(?:a |the |as )*(?:(?:normal|plain|regular|standard|ordinary)(?: (?:body )?(?:text|paragraph|style))?|body text)", _const("para", "style", "normal")),
    (r"(?:a |an |the |as )*(?:bullet(?:ed)?[- ]?(?:points?)?(?: lists?)?|bullets|unordered lists?)(?: style)?", _const("para", "list", "bullet")),
    (r"(?:a |an |the |as )*(?:number(?:ed)? lists?|numbering|ordered lists?|numbered)", _const("para", "list", "number")),
    (r"(?:a |the )*list(?: formatting)?", lambda s, m: s.para.update(list="none") if s.neg and s.app != "calc" else False),
    (rf"({FONT})(?: (?:font|typeface))?", _font), (FONT_OTHER, _font_other),
    (r"make|turn|set|change|paint|let|have|give|put|use|apply|switch|convert|format|mark|start|render|show|add|adjust|do|want", _verb),
    (r"colou?r", lambda s, m: _set("colored")(s, m)), (r"(?:font |text )?size", _set("sized")),
    *[(p, _target(t, k)) for p, t, k in _T],
    (r"to|into", _set("to")),
    (r"be|in|with|as|the|a|an|and|also|then|of|'s|its|fonts?|text|style|format(?:ting)?|please|on|at|here|using|look|appear|become|effect|type|both|but|too|as well|for|different|another", lambda s, m: None),
    (NE, _bare),
]]


def attrs(o, f, app, loose=False):
    return scan_actions(o, f, app, TOKENS, loose)


# --- other commands --------------------------------------------------------------------------------------------------
_DOC = r"(?:the |this |my )?(?:document|doc|file|text|page|work|changes|spreadsheet|sheet|workbook|presentation|slides|slideshow|it|this|that)"
_APPW = r"(?:the |this |my )?(?:document|doc|file|editor|writer|calc|impress|spreadsheet|sheet|presentation|slideshow)"
_N = rf"(?:(a|an|another|{NE}|some) )"


def _count(s, default=1):
    if not s or s in ("a", "an", "another", "the", "last", "some"):
        return default
    return {"twice": 2, "once": 1, "couple": 2}.get(s) or num(s)


def _g(m, k):
    return m.group(k) if m else None


UNDO = R(rf"(?:undo|un-do|revert|take back|reverse)(?: (?:it|that|this|all that))?(?: (?:the |my |your )?(?:last|previous)?(?: ?({NE}|couple(?: of)?))?(?: ?(?:changes?|steps?|actions?|edits?|things?|times|commands?|one)))?(?: (twice|once|{NE} times))?|(?:take (?:it|that) back|go back (?:a|one) step|step back|undo twice)")
REDO = R(rf"(?:redo|re-do)(?: (?:it|that|this))?(?: (?:the |my )?(?:last|previous)?(?: ?({NE}))?(?: ?(?:changes?|steps?|actions?|edits?|times|one)))?(?: (twice|once|{NE} times))?|undo the undo|bring (?:it|that) back")
SAVE = R(rf"save(?: {_DOC})?(?: (?:now|please))?|save (?:all )?(?:my|the) (?:changes|work|document|file)")
CLOSE = R(rf"(?:close|exit|quit|leave)(?: {_APPW})|(?:close (?:it|this|up)|close)|i'm (?:done|finished) with (?:the|this) (?:document|file|editor)")
NEWP = R(rf"(?:(?:insert|add|start|begin|make|create|give me|go to|type|put(?: in)?|enter|leave) )?(?:(?:the|a|an|another|{NE}) )?(?:new |next |blank |empty |fresh )*(?:paragraphs?|lines?|line breaks?|newlines?)(?: here)?|press (?:enter|return)|(?:hit|press) the enter key|skip a line|line break|newline")
PAGEB = R(r"(?:(?:insert|add|put(?: in)?|make|create|start|begin|go to) )?(?:(?:a|the|another) )?(?:page ?break|(?:new|next|blank|fresh) page)(?: here)?")
DATE = R(r"(?:(?:insert|add|put(?: in)?|type|write|enter|include|give me) )(?:(?:the|a) )?(?:(?:current|today's|todays|present) )?(date and time|time and date|date|time|day)(?: and (time|date))?(?: (?:here|now|of today|today|in the document|at the cursor))*")
TABLE = R(rf"(?:(?:insert|add|create|make|draw|put(?: in)?|give me|i need|build) )(?:me )?(?:(?:a|an|the|another|new) )*(?:({NE}) ?(?:by|x|times|\*) ?({NE}) )?(?:empty |blank )?table(?: here)?(?: (?:with|of|that has|having|which has)?(?: size)? ?({NE}) ?(?:(rows?|columns?|cols?) ?(?:and|by|x|,)? ?({NE}) ?(?:rows?|columns?|cols?)|(?:by|x) ?({NE})))?(?: here)?")
TABLE1 = R(rf"(?:(?:insert|add|create|make|draw|put(?: in)?) )(?:a |an )?({NE})[- ](row|column)s?(?:,| and| by)? ({NE})[- ](?:row|column)s? table")
CLEARF = R(r"(?:clear|remove|reset|delete|strip|get rid of) (?:all )?(?:(?:the|any|this|its) )?(?:text )?(?:formatting|format|styles?|styling)(?: (?:from|of|on|in) (.+))?|(?:make (?:it|this|the text) )(?:plain|unformatted)(?: text)?|clear (.+?)(?:'s)? format(?:ting)?")
DEL = R(r"(?:delete|remove|erase|get rid of|cut|wipe|scratch|take out|clear) (.+)|(?:delete|erase|backspace)")
SEL = R(r"(?:select|mark|highlight) (.+)")
FIND = R(r'(?:find|search for|look for|locate|go to|jump to) (?:the )?(?:(?:next )?(?:word|text|phrase|name|term)s? (.+?)(?: in (?:the|this) (?:document|text|file))?|"(.+?)"(?: in (?:the|this) (?:document|text|file))?|(.+?) in (?:the|this|my) (?:document|text|file))')
REPL = R(r"(?:(?:find and )?replace|substitute|swap|find) (all |every |each )?(?:(?:of )?the )?(?:(?:occurrences?|instances?|mentions?) of )?(?:the )?(?:words? |texts? |phrases? |name )?(.+?) (?:with|by|for|and replace (?:it|them|all|all of them) with) (?:the )?(?:words? |text |phrase |name )?(.+?)(,? (?:everywhere|throughout(?: the (?:document|text|file))?|in the (?:whole|entire) (?:document|text|file|sheet)|all over|all of them|all|each time|every ?time))?(?: in (?:the|this) (?:document|text|sheet|file))?")
CHG = R(r"(?:change|correct|rename) (all |every )?(?:(?:of )?the )?(?:(?:occurrences?|instances?) of )?(?:words? |texts? |phrases? |name )?(.+?) (?:to|into) (?:the )?(?:words? |text )?(.+?)(,? (?:everywhere|throughout(?: the document)?|in the (?:whole|entire) (?:document|text)|all over))?")
NOT_DOC = R(r".*\b(?:language|voices?|volume|speak|speech|your|my (?:name|mind|password|alarm|timer)|music|songs?|playlist|timers?|alarms?|reminders?|subject|topic|lights?|temperature|unit|units|channel|microphone|mic|camera|theme|settings?)\b")
READ = R(r"(?:read|say|speak)(?: (?:out(?: loud)?|aloud|back|me|to me))?(?: (.+?))?(?: (?:out(?: loud)?|aloud|back|to me|for me|back to me))*")
INFO = [(R(r"(?:what(?:'s| is)|tell me|which) (?:the )?(?:current )?(?:font |text |letter |point )?size(?: (?:is|of) (?:it|this|that|the (?:text|font|title|selection)|this text))?(?: is (?:this|it|the text))?|how (?:big|large) is (?:it|this|the (?:text|font|title))(?: text| font)?|what size (?:is|are) .{2,20}|what font size (?:is|am|do) .{2,20}"), "size"),
        (R(r"(?:what(?:'s| is)|tell me|which) (?:the )?(?:current )?(?:font |text )?colou?r(?: (?:is|of) (?:it|this|that|the (?:text|font|title|selection)|this text))?(?: is (?:this|it|the text))?|what colou?r is (?:it|this|that|the (?:text|font|title|selection|selected text))(?: text| font)?"), "color"),
        (R(r"(?:what(?:'s| is)|tell me|which) (?:the )?(?:current )?font(?: name)?(?: (?:is|of) (?:it|this|the text|this text|being used|used))?(?: is (?:this|it|the text|used))?(?: here)?|(?:what|which) font (?:is|are|am) .{2,20}"), "font"),
        (R(r"(?:what(?:'s| is)|tell me|give me|show(?: me)?|check)? ?(?:the )?(?:current )?word count(?: of (?:this|the) (?:document|text))?|how many words(?: (?:are (?:there|in)|do i have|have i (?:written|typed)|does (?:this|the|it)|is this|did i write|so far).{0,40})?|count (?:the |all the |my )?words(?: in (?:the|this) (?:document|text))?|how long is (?:the|this|my) (?:document|text)"), "words")]
INFO_CELL = R(r"(?:which|what) cell (?:is (?:this|it|selected|active)|am i (?:in|on|at))(?: in)?|where am i|what(?:'s| is) the (?:current|active|selected) cell")


def command(o, f, app):
    """One command that is not free text: list of actions, or None. Raises Ask."""
    f2 = TAIL.sub("", f)
    o = o[:len(f2)]
    f = f2
    if not f:
        return None
    fm = lambda rx: rx.fullmatch(f)  # noqa: E731
    if m := fm(UNDO):
        return checked([{"op": "undo", "count": _count((_g(m, 1) or "").replace(" of", "") or (_g(m, 2) or "").replace(" times", "") or ("twice" if "twice" in f else ""))}], app) or _limit()
    if m := fm(REDO):
        return checked([{"op": "redo", "count": _count(_g(m, 1) or (_g(m, 2) or "").replace(" times", ""))}], app) or _limit()
    if fm(SAVE):
        return [{"op": "save"}]
    if fm(CLOSE):
        return [{"op": "close"}]
    if app == "calc":
        r = calc(o, f)
        if r:
            return r
    if app == "impress":
        r = impress(o, f)
        if r:
            return r
    if m := fm(CLEARF):
        x = _g(m, 1) or _g(m, 2)
        t = target_of(o, f[m.start(1):m.end(1)] if _g(m, 1) else x, app) if x else {}
        return checked([{"op": "clear_format", **t}], app) if t is not None else None
    if app == "writer":
        if m := fm(NEWP):
            n = re.search(rf"\b({NE})\b", f)
            return checked([{"op": "new_paragraph", "count": num(n[1]) if n else 1}], app) or _limit()
        if fm(PAGEB):
            return [{"op": "page_break"}]
        if m := fm(TABLE1):
            a, b = num(m[1]), num(m[3])
            return checked([{"op": "insert_table", "rows": a if m[2] == "row" else b, "cols": b if m[2] == "row" else a}], app) or _limit()
        if m := fm(TABLE):
            a, b = (m[1], m[2]) if m[1] else (m[3], m[5] or m[6]) if m[3] else (None, None)
            if not a:
                raise Ask("table")
            a, b = num(a), num(b)
            if not m[1] and m[4] and m[4].startswith("col"):
                a, b = b, a
            return checked([{"op": "insert_table", "rows": a, "cols": b}], app) or _limit()
    if app != "impress" and (m := fm(DATE)):
        k = m[1]
        kind = "datetime" if " and " in k or m[2] else "time" if k == "time" else "date"
        return [{"op": "insert_date", "kind": kind, "lang": "en"}]
    for rx, what in INFO:
        if fm(rx) and (what != "words" or app == "writer"):
            return [{"op": "info", "what": what}]
    r = attrs(o, f, app)
    if r:
        return r
    if m := fm(DEL):
        if app == "writer":
            if not m[1]:
                return [{"op": "delete", "target": "auto"}]
            t = {"target": "all"} if f.startswith("clear") and re.fullmatch(_DOC[:-len("|it|this|that)")] + ")", m[1]) else \
                None if re.fullmatch(r"(?:the |this |that )?(?:document|doc|file|page)", m[1]) else target_of(o[m.start(1):], m[1], app)
            if t is None or (f.startswith(("clear", "cut")) and t["target"] == "auto"):
                return None
            return checked([{"op": "delete", **t}], app)
    if app == "writer":
        if m := fm(SEL):
            t = target_of(o[m.start(1):], m[1], app)
            return checked([{"op": "select", **t}], app) if t else None
        if m := fm(REPL):
            return _replace(o, m, app)
        if m := fm(FIND):
            g = next(i for i in (1, 2, 3) if m[i])
            return checked([{"op": "select", "target": "text", "find": unq(o[m.start(g):m.end(g)])}], app)
    if app == "calc" and (m := fm(REPL)):
        return _replace(o, m, app)
    if re.fullmatch(r"(?:find and )?replace(?: (?:the )?(?:word |text )?\S+(?: \S+)?)?", f) and app != "impress":
        raise Ask("with")
    if app != "impress" and (m := fm(CHG)) and not NOT_DOC.match(f) and len(m[2].split()) <= 4 and (m[2][0] == '"' or not target_of(o, m[2], app)) and not re.search(r"\b(?:size|colou?r|font|title|heading|column|row)\b", m[2]):
        return _replace(o, m, app)
    if m := fm(READ):
        if not m[1] and f not in ("read", "read it", "read out loud", "read aloud", "read it back", "read back"):
            return None
        x = m[1] or "it"
        x = "the document" if x in ("my document", "the document", "this document", "the spreadsheet") and app == "writer" else x
        t = target_of(o[m.start(1):] if x == m[1] else o, x, app)
        if t is None or (f.startswith(("say", "speak")) and t.get("target") != "selection"):
            return None
        return checked([{"op": "read", **t}], app)
    if app == "writer" and re.fullmatch(r"(?:what does (?:it|the (?:document|text)|this (?:document|text)) say|what(?:'s| is) (?:written )?in (?:the|this) document)", f):
        return [{"op": "read", "target": "all"}]
    return None


def _limit():
    raise Ask("limit")


def unq(s: str) -> str:
    s = s.strip()
    return s[1:-1].strip() if len(s) > 2 and s[0] in "\"'「『“‘《" and s[-1] in "\"'」』”’》" else s


def _replace(o, m, app):
    a, b = unq(o[m.start(2):m.end(2)]), unq(o[m.start(3):m.end(3)])
    return checked([{"op": "replace", "find": a, "with": b, "all": bool(m[1] or m[4])}], app)


# --- Calc ------------------------------------------------------------------------------------------------------------
_FN = {"sum": "sum", "total": "sum", "add": "sum", "average": "average", "mean": "average", "avg": "average", "min": "min", "minimum": "min", "smallest": "min", "lowest": "min",
       "max": "max", "maximum": "max", "largest": "max", "highest": "max", "biggest": "max", "greatest": "max", "count": "count"}
_FNW = r"(?:sum|total|average|mean|avg|min(?:imum)?|max(?:imum)?|smallest|lowest|largest|highest|biggest|greatest|count)"
_V = r"(?:put|enter|type|write|insert|set|add|input|place|fill in|fill|store|key in)"
_KIND = r"(percent(?:age)?s?|%|(?:new )?taiwan(?:ese)? dollars?|nt ?\$|nt dollars?|ntd|twd|(?:us )?dollars?|usd|\$|currency|money|dates?|numbers?|numeric|plain text|text)"
C_PUT = R(rf"{_V} (?:(?:the )?(?:number|value|text|word|words) )?((?:(?! (?:in|into|to|at) (?:cell )?{CELL}).)+?) (?:in|into|to|at|inside|on) (?:the )?(?:cell )?({CELL})")
C_PUT2 = R(rf"(?:in|into|at) (?:the )?(?:cell )?({CELL}),? (?:{_V}|please {_V}) (?:the )?(?:(?:number|value|text|word) )?(.+)")
C_SET = R(rf"(?:(?:set|change|make|update) )?(?:the )?(?:value of )?(?:cell )?({CELL})(?:'s value)? (?:to|equals?|=|as|is|should be|equal to|:) ?(?:the )?(?:(?:number|value|text|word) )?(.+)")
C_PUT3 = R(rf"((?:(?! (?:in|into) (?:cell )?{CELL}).)+?) (?:in|into) (?:cell )?({CELL})")
C_FN = R(rf"(?:(?:insert|calculate|compute|find|get|give me|show(?: me)?|add|put|do|work out|tell me|what(?:'s| is)|make|create|enter|write|place) )?(?:me )?(?:the |a )?({_FNW})(?: (?:value|formula|up|number|total|function))*(?: (?:of|for|in|from|on|the))*(?: (?:all )?(?:the )?(?:numbers|values|entries|cells|data|figures)(?: (?:in|of|from))?)? ?(.*?)")
C_ADDUP = R(r"(?:add|sum|total|tally)(?: up)?(?: (?:all )?(?:the )?(?:numbers|values|cells|figures)(?: (?:in|of|from))?)? ?(.*?)(?: (?:up|together))?")
C_OUT = R(rf"(.+?),? (?:(?:and )?(?:put|write|place|store|show|insert)(?: (?:it|the result|that|the answer|the total|the sum))? )?(?:in|into|at|to) (?:cell )?({CELL})")
C_OUT2 = R(rf"(?:in|into) (?:cell )?({CELL}),? (.+)")
C_FMT = R(rf"(?:format|show|display|set|make|turn|change|convert)(?: the (?:format|numbers) (?:of|in))? ?(.*?)(?: format)? (?:as|to|into|in|with|a) (?:an? )?{_KIND}(?: (?:format|values?|formatting|numbers?))?(?:,? (?:with|and|to) ({NE}|no) (?:decimals?|decimal (?:places?|digits?)|digits?))?")
C_FMT3 = R(rf"(?:format|show|display|set|make|round) ?(.*?) (?:with|to) ({NE}|no) (?:decimals?|decimal (?:places?|digits?))")
C_FMT4 = R(rf"(?:use |apply )?{_KIND} (?:format(?:ting)?)(?: (?:for|to|on|in) (.+))?")
C_WIDTH = R(rf"(?:make|set|change|adjust|auto[- ]?(?:fit|size)|resize|widen|fit)(?: the)?(?: width of)? ?(.*?)(?:'s)?(?: width| wider| automatically| auto-?fit| fit| to fit(?: the (?:content|text))?| to (?:auto(?:matic)?))*(?: (?:to |= ?)?({NE}) ?(mm|millimet(?:er|re)s?|cm|centimet(?:er|re)s?)(?: wide)?)?")
C_SORT = R(r"(?:sort|order|arrange)(?: (?:it|this|the (?:data|table|sheet|rows|list|cells)|everything|them))?(?: ?(.+?))??(?: (?:by|on|according to|based on) (?:the )?(?:values? (?:in|of) )?(.+?))??(?:,? ?(?:in )?((?:from )?(?:ascending|a to z|a-z|(?:smallest|lowest|low|small|least)(?: (?:to|first) ?(?:the )?(?:largest|highest|high|large|big)?)?)|(?:from )?(?:descending|z to a|z-a|(?:largest|highest|biggest|high|large|big|most)(?: (?:to|first) ?(?:the )?(?:smallest|lowest|low|small)?)?)|reverse)(?: order)?)?")
C_INS = R(rf"(?:insert|add|create|make|put(?: in)?) (?:(a|an|another|one|{NE}) )?(?:new |empty |blank |more |extra )*(rows?|columns?)(?: (?:here|at|above|below|under|before|after|to the (?:left|right) of|(?:on|to) the (left|right)(?: of)?|as|over))*(?: ?(.+))?")
C_DEL = R(r"(?:delete|remove|erase|get rid of|drop) (?:(?:this|the(?: current)?|that|current|the selected) (row|column)s?|(.+))")
C_CLR = R(r"(?:clear|empty|erase|delete|wipe|remove)(?: out)?(?: (?:the )?(?:contents?|values?|data|text|everything)(?: (?:of|in|from))?)? ?(.*)")
C_GOTO = R(rf"(?:go|jump|move|navigate|take me|switch|select|click(?: on)?|open)(?: to)?(?: the)?(?: cell)? ({CELL})(?: cell)?")
C_READ = R(r"(?:what(?:'s| is)(?: (?:the )?(?:value|content|number)s?)?(?: (?:in|of|inside|at))?|read(?: out| me)?|tell me(?: (?:what(?:'s| is) )?(?:the value )?(?:in|of))?|what does|what value (?:is )?(?:in|does)|show me) (?:the )?(.+?)(?: (?:say|contain|have|out|aloud|out loud|to me|equal|is))?")


def value(o: str):
    """The cell value as the user said it: a number when it is one, else text."""
    s = unq(o.strip().rstrip(".。,， ") or o.strip())
    n = num(s) if re.fullmatch(rf"[-+]?{NE}|[-+]?\d+(?:\.\d+)?", s.lower()) or re.fullmatch(r"[零〇一二兩两三四五六七八九十百千萬万]+(?:[點点][零〇一二兩两三四五六七八九]+)?|\d+(?:\.\d+)?[萬万]", s) else None
    if n is None and (m := re.fullmatch(r"(?:minus|negative|負|负)\s*(.+)", s.lower())):
        n = num(m[1])
        n = -n if n is not None else None
    return s if n is None else n


def _cellact(cell, o):
    v = value(o)
    if v == "" or (isinstance(v, str) and re.fullmatch(r"(?:it|this|that|something|a (?:number|value))", v.lower())):
        raise Ask("value")
    return checked([{"op": "set_cell", "cell": cell, "value": v}], "calc")


def _rng(o, f):
    """(range,) for a cell phrase or "this"; None when it is something else."""
    f = re.sub(r"^(?:all )?(?:the )?(?:numbers|values|cells|data) (?:in|of|from) ", "", f.strip())
    if not f or re.fullmatch(r"(?:it|this|that|them|these|those|here|the selection|(?:the |this |these |my )?(?:selected |current )*(?:cells?|range|numbers?|values?|selection|data|column|row|area))", f):
        return (None,)
    r = range_of(f) or (range_of("column " + f) if re.fullmatch(r"[a-z]", f) else None)
    return (r,) if r else None


def formula(o, f):
    cell = None
    if (m := C_OUT2.fullmatch(f)) and not re.match(r"(?:write|type|enter|put) \S+$", m[2]):
        cell, f = cellref(m[1]), m[2]
    for rx in (C_FN, C_ADDUP):
        m = rx.fullmatch(f)
        if not m:
            continue
        rest = m[m.lastindex] if m.lastindex else ""
        fn = _FN[re.sub(r"imum$", "imum", m[1])] if rx is C_FN else "sum"
        r = _rng(o, rest)
        if r is None and cell is None and (x := C_OUT.fullmatch(" " + rest if not rest.startswith(" ") else rest)):
            r, cell = _rng(o, x[1].strip(" ,")), cellref(x[2])
        elif r is None and cell is None and (x := re.fullmatch(rf"(?:,? ?(?:and )?(?:put|write|place|show)(?: (?:it|the result|that))? )?(?:in|into|at) (?:cell )?({CELL})", rest)):
            r, cell = (None,), cellref(x[1])
        if r is None:
            cell = None if not C_OUT2.fullmatch(f) else cell
            continue
        if r[0] is None and cell is None and rx is C_FN and re.match(r"(?:what|tell|add|make|create|write|do)\b", f) and not re.search(r"this|these|column|row|cell|selec", f):
            return None
        if rx is C_ADDUP and not rest and f in ("add", "total"):
            return None
        return checked([{"op": "formula", "fn": fn, "range": r[0], "cell": cell}], "calc")
    return None


def _numfmt(kind):
    if kind.startswith(("perc", "%")):
        return "percent"
    if "taiwan" in kind or kind.startswith(("nt", "twd")):
        return "twd"
    if "dollar" in kind or kind in ("usd", "$", "us dollar"):
        return "usd"
    if kind in ("currency", "money"):
        return "twd"
    return "date" if kind.startswith("date") else "text" if "text" in kind else "number"


def calc(o, f):
    fm = lambda rx: rx.fullmatch(f)  # noqa: E731
    if fm(INFO_CELL):
        return [{"op": "info", "what": "cell"}]
    if m := fm(C_GOTO):
        return checked([{"op": "goto", "cell": cellref(m[1])}], "calc")
    r = formula(o, f)
    if r:
        return r
    if m := fm(C_FMT4):
        x = _rng(o, m[2] or "")
        if x:
            return checked([{"op": "number_format", "range": x[0], "kind": _numfmt(m[1])}], "calc")
    if m := fm(C_FMT):
        x = _rng(o, re.sub(r"^(?:the )?(?:numbers?|values?) (?:in|of) ", "", m[1]))
        if x:
            a = {"op": "number_format", "range": x[0], "kind": _numfmt(m[2])}
            return checked([{**a, "decimals": 0 if m[3] == "no" else num(m[3])} if m[3] else a], "calc")
    if m := fm(C_FMT3):
        x = _rng(o, m[1])
        if x:
            return checked([{"op": "number_format", "range": x[0], "kind": "number", "decimals": 0 if m[2] == "no" else num(m[2])}], "calc")
    r = attrs(o, f, "calc")
    if r:
        return r
    if re.search(r"\bwid(?:th|er|en)|fit|autosize|auto-size|\b(?:mm|cm)\b|millimet|centimet", f) and (m := fm(C_WIDTH)):
        x = re.sub(r"^(?:the )?(?:column )?width of ", "", m[1].strip())
        x = re.sub(r"^(?:the )?column$", "", x)
        r = _rng(o, x)
        if r and (r[0] is None or re.fullmatch(r"([A-Z]+):\1", r[0])):
            w = "auto" if not m[2] else num(m[2]) * (10 if m[3].startswith("c") else 1)
            return checked([{"op": "col_width", "col": r[0].split(":")[0] if r[0] else None, "width": w}], "calc") or _limit()
    if f.startswith(("sort", "order", "arrange")) and (m := fm(C_SORT)):
        desc = bool(m[3] and re.match(r"(?:from )?(?:desc|z|larg|high|big|most|rev)", m[3]))
        a, by = _rng(o, m[1] or ""), None
        b = re.fullmatch(r"(?:column )?([a-z]{1,2})(?: column)?", m[2]) if m[2] else None
        if m[2] and not b:
            rr = range_of(m[2])
            b = re.match(r"([A-Za-z]+)", rr) if rr else None
            if not b:
                return None
        by = b[1].upper() if b else None
        if a is None:
            return None
        rg = a[0]
        if rg and by is None and re.fullmatch(r"([A-Z]+):\1", rg):
            rg, by = None, rg.split(":")[0]
        return checked([{"op": "sort", "range": rg, "by": by, "desc": desc}], "calc")
    if m := fm(C_INS):
        return _insert(m, f)
    if m := fm(C_DEL):
        if m[1]:
            return [{"op": "delete_row" if m[1] == "row" else "delete_col", "at": None, "count": 1}]
        r = range_of(m[2])
        if r and re.fullmatch(r"\d+:\d+", r):
            a, b = map(int, r.split(":"))
            return checked([{"op": "delete_row", "at": a, "count": b - a + 1}], "calc") or _limit()
        if r and re.fullmatch(r"[A-Z]+:[A-Z]+", r):
            from .schema import col_num
            a, b = r.split(":")
            return checked([{"op": "delete_col", "at": a, "count": col_num(b) - col_num(a) + 1}], "calc") or _limit()
    if m := fm(C_CLR):
        r = _rng(o, m[1])
        if r and (m[1] or "content" in f):
            return checked([{"op": "clear_cells", "range": r[0]}], "calc")
    if m := fm(C_READ):
        r = range_of(m[1]) if not re.fullmatch(r"(?:it|this|this cell|the (?:current |selected )?cells?|the selection|here|the current cell)", m[1]) else None
        if r or (re.search(r"cell|selection", m[1]) or f.startswith("read") and m[1] in ("it", "this")):
            return checked([{"op": "read", "range": r}], "calc")
    return None


def _insert(m, f):
    n = _count(m[1])
    row = m[2].startswith("row")
    after = bool(re.search(r"\b(?:below|under|after|right)\b", f))
    x = (m[4] or "").strip()
    r = None
    if x and not re.fullmatch(r"(?:here|this(?: one| row| column)?|the current (?:row|column)|it)", x):
        r = range_of(x) or (range_of("row " + x) if row else range_of("column " + x))
        if not r:
            return None
    if row:
        k = re.match(r"[A-Z]*(\d+)", r) if r else None
        if r and not k:
            return None
        at = int(k[1]) + after if k else None
    else:
        k = re.match(r"([A-Z]+)", r) if r else None
        if r and not k:
            return None
        from .schema import col_num
        at = col_letter(col_num(k[1]) + after) if k else None
    return checked([{"op": "insert_row" if row else "insert_col", "at": at, "count": n}], "calc") or _limit()


# --- Impress ---------------------------------------------------------------------------------------------------------
_TTL = r"(?:titled|called|named|entitled|(?:with|and|having)?(?: (?:the|a))? ?(?:title|heading|headline)(?: (?:is|of|being|saying|as|that says|should be|reads))?|about)"
_BDY = r"(?:(?:with|and|having)?(?: (?:the|a|some))? ?(?:text|body(?: text)?|contents?|bullet points|bullets|points)(?: (?:is|of|being|saying|that says|should be|reads))?|saying|that says)"
I_NEW = R(rf"(?:(?:add|insert|create|make|start|give me|new|put(?: in)?) )?(?:me )?(?:(?:a|an|another|one more|one|the) )?(?:new |next |extra |more )*(blank|empty|title(?: and content)?|title only|section)? ?(?:page|slide)(?: here| at the end| after this(?: one)?)?(?:,? {_TTL}[:,]? (.+?))??(?:[,.;]? (?:and )?{_BDY}[:,]? (.+))?")
I_TITLE = R(r"(?:(?:set|change|make|edit|update|rename) (?:the |this )?(?:slide(?:'s)? )?(?:title|heading|headline)(?: (?:of (?:this|the) slide))? (?:to|as|into|be|say|read|:)|(?:the )?(?:slide )?title (?:is|should be|should say|:|says)|title:|(?:add|write|type|enter|put|insert) (?:the |a )?(?:title|heading|headline)(?: (?:saying|that says|:))?|(?:call|title|name) (?:this|the) slide)[:,]? (.+)")
I_TITLE2 = R(r"(?:write|type|put|add|enter|insert) (.+?) (?:in|into|as|to|for|on) (?:the |this |a )?(?:slide(?:'s)? )?(?:title|heading|headline)(?: (?:of (?:this|the) slide|box|field))?")
I_BODY = R(r"(?:(?:set|change|make|edit|update) (?:the |this )?(?:slide(?:'s)? )?(?:body(?: text)?|contents?|text)(?: (?:of (?:this|the) slide))? (?:to|as|into|be|say|read|:)|(?:the )?(?:slide )?(?:body(?: text)?|contents?) (?:is|should be|should say|:|says)|(?:add|write|type|enter|put|insert) (?:the |a )?(?:body(?: text)?|content)(?: (?:saying|that says|:))?)[:,]? (.+)")
I_BODY2 = R(r"(?:write|type|put|add|enter|insert) (.+?) (?:in|into|as|to|for) (?:the |this |a )?(?:slide(?:'s)? )?(?:body(?: text)?|contents?|text ?box)(?: (?:of (?:this|the) slide|box|field))?")
I_GO = R(rf"(?:(?:go|jump|move|switch|skip|take me|show(?: me)?|open|turn)(?: back| forward)?(?: to)? )?(?:the )?(?:(next|previous|prev|first|last|final|{OE}) (?:slide|page)|(?:slide|page)(?: number)? ({NE}))|(?:go |move )(back|forward)(?: (?:a|one) slide)?|(next|previous) (?:one|slide)")
I_DEL = R(rf"(?:delete|remove|erase|get rid of|drop) (?:(?:this|the(?: current)?|that|current) (?:slide|page)|(?:the )?({OE}) slide|(?:slide|page)(?: number)? ({NE})|the (last|next|previous) slide)")


def impress(o, f):
    fm = lambda rx: rx.fullmatch(f)  # noqa: E731
    cut = lambda m, g: unq(o[m.start(g):m.end(g)].strip(" ,，"))  # noqa: E731
    if m := fm(I_DEL):
        if m[3]:
            return None
        n = num(m[1] or m[2]) if m[1] or m[2] else None
        return checked([{"op": "delete_slide", "at": n}], "impress")
    if m := fm(I_GO):
        w = m[1] or m[3] or m[4]
        to = {"next": "next", "previous": "prev", "prev": "prev", "first": "first", "last": "last", "final": "last", "back": "prev", "forward": "next"}.get(w) if w else num(m[2])
        return checked([{"op": "goto_slide", "to": to if to is not None else num(w)}], "impress")
    if (m := fm(I_NEW)) and re.match(r"(?:add|insert|create|make|start|give me|new|put|another|a new|one more)\b", f):
        a = {"op": "new_slide", "layout": "blank" if m[1] in ("blank", "empty") else "title" if m[1] in ("title", "title only", "section") else "title_content"}
        if m[2]:
            a["title"] = cut(m, 2)
        if m[3]:
            a["body"] = _lines(cut(m, 3))
        return checked([a], "impress")
    r = attrs(o, f, "impress")
    if r:
        return r
    for rx, op in ((I_TITLE, "set_title"), (I_TITLE2, "set_title"), (I_BODY, "set_body"), (I_BODY2, "set_body")):
        if m := fm(rx):
            return checked([{"op": op, "text": cut(m, 1)}], "impress")
    if re.fullmatch(r"(?:set|change|edit|add) (?:the |a )?(?:slide )?title", f):
        raise Ask("title")
    return None


def _lines(s):
    return s


# --- free text: literal or written by the model ------------------------------------------------------------------------
WRITE = R(r"(?:write down|write|type in|type out|type|key in|jot down|dictate)\b(?: (?:out|down))?[:,]? ?")
INS = R(r"(?:insert|add|put|enter|append|include)(?: in)? (?:(?:the |this |some )?(?:words?|text|sentence|phrase|line|following(?: text)?)\b[:,]? ?(?:saying |that says |reading )?|(?=\"))")
PUT = R(r"(?:insert|put|enter|add) (.+?) (?:in(?:to|side)?|to|at (?:the )?(?:end|bottom) of) (?:the |this |my )?(?:document|text|page|doc|file)|(?:insert|put|enter|add) (.+?) at the (?:very )?(?:end|bottom)")
LEAD = R(r"(?:(?:the |this |some )?(?:(?:following )?(?:words?|text|sentence|phrase|line)|following)(?: (?:saying|that says))?(?:[:,] ?| (?=[\"']))|this[:,] ?|the (?:words?|text|sentence|phrase) (?!is |of |about |in |on )|[:,] ?)")
_NOUN = (r"(?:paragraphs?|letters?|e-?mails?|poems?|haikus?|stor(?:y|ies)|summar(?:y|ies)|essays?|lists?|introductions?|intros?|reports?|articles?|speech|speeches|notes?|messages?|"
         r"descriptions?|conclusions?|outlines?|recipes?|sentences?|invitations?|blog posts?|posts?|reviews?|announcements?|agendas?|proposals?|biograph(?:y|ies)|bios?|cover letters?|memos?|"
         r"jokes?|songs?|lyrics|slogans?|instructions|explanations?|texts?|draft|plan|thank[- ]you (?:note|letter|email)s?|apology|greetings?|complaints?|lines|words|bullet points|points|ideas|reasons|tips|section|page|piece|quotes?|press release|abstract|overview|dialogue|script|resignation|advertisement|ad)")
COMPOSE = R(rf"(?:me |us )?(?:(?:a|an|another|some|one|my|our|{NE})\b(?: (?!and\b)[\w'-]+){{0,4}}? {_NOUN}\b(?!'s)|(?:the )?{_NOUN} (?:about|for|to|on|that|explaining|describing|of)\b|(?:something|about|anything)\b(?: \w+)? ?(?:about|on|for)?\b|to (?:my|the|our|mr|mrs|ms|dr)\b).*")
COMPOSE_MAKE = R(rf"(?:create|make|generate|compose|draft|prepare|come up with)\s+((?:me |us )?(?:(?:a|an|another|some|{NE})\b(?: [\w'-]+){{0,4}}? )?{_NOUN} (?:about|for|to|on|of|explaining|describing|that|thanking|inviting)\b.*)")
DRAFT = R(r"(?:compose|draft)\s+((?:me )?(?:a|an|the|my|our)\b.*)")
CODE = R(r".*\b(?:python|javascript|java|c\+\+|sql|html|css|bash|shell|code|function|script in|program|programme|regex|algorithm|class)\b")
JUNK = R(r"(?:(?:some )?(?:python |computer )?(?:code|programs?|poems|stories|songs|essays|letters|music)[?]?$|it|that|this|them|something|anything|what i (?:say|said|tell)|what you|like|in (?:chinese|english|spanish|taiwanese|mandarin)|back|off|well|better|properly|about it|again|faster|here|there|a file|of|2 diabetes|the (?:document|file))\b(?: (?:down|again|please|here|in|there|out))*[?]?$|(?:of|off|like|back to)\b")
END = R(r"(.+?),? (?:(?:at|to|on) the (?:very )?(?:end|bottom)(?: of (?:the|this|my) (?:document|page|text|file))?|(?:(?:in|on|as) a (?:new|separate|fresh) (?:paragraph|line)|on the next line)|(?:in(?:to|side)?|on|to) (?:the|this|my) (?:document|doc|page|writer|file|slide|text)|in (?:writer|impress)|here|at the cursor|(?:for me|please|thank you|thanks))[.!]?")
PRE_END = R(r"(?:(?:at|to) the (?:very )?(?:end|bottom)(?: of the (?:document|page|text))?|(?:in|on) a (?:new|separate) (?:paragraph|line)|on the next line|(?:here|in (?:the|this) document))[, ]+(?=(?:write|type|add|insert|put|enter)\b)")
SUFFIX = R(r"(.+?),? ((?:in|with|as|using)(?: (?:a|an|the))? .{2,60}|centered|centred|underlined|italicized|bolded)$")
HEADING = R(r"(?:write|add|insert|type|put|create|make)(?: in)? (?:a |an |the |another )?(?:(?:(?:level|heading) )?(1|2|3|one|two|three) ?)?(?:(main |big |new |document |section )?(title|heading|headline|sub-?heading|subtitle))(?: (1|2|3|one|two|three))?(?:[:,] ?| (?:saying|called|that says|named|titled|reading|with the text|with the words) | (?=\"))(.+)")


def final_text(s: str) -> str:
    """Spoken text as it goes into the document: no quotes around it, no final period on a short text."""
    s = s.strip().strip(",，、 ").strip()
    core = re.sub(r"[.。]+$", "", s)
    short = len(re.findall(r"[\u3400-\u9fff]", core)) <= 8 if re.search(r"[\u3400-\u9fff]", core) else len(core.split()) <= 3
    if core and (short or (core[0] in "\"「『“" and core[-1] in "\"」』”")) and not s.endswith("..."):
        s = core
    return unq(s)


def literal(o, f, app, opened=True):
    """Writing: (actions) | {"compose": …} | None. opened=False: no document yet, stricter."""
    wh = "cursor"
    if m := PRE_END.match(f):
        wh = "end" if re.search(r"end|bottom", m[0]) else "new_paragraph" if "line" in m[0] or "paragraph" in m[0] else "cursor"
        o, f = o[m.end():], f[m.end():]
        if re.match(r"(?:add|insert|put|enter) ", f):
            o, f = "write " + o.split(" ", 1)[1], "write " + f.split(" ", 1)[1]
    if app == "writer" and (m := HEADING.fullmatch(f)):
        n = num(m[1] or m[4] or "1")
        st = "title" if m[3] == "title" else "heading2" if m[3].startswith("sub") else f"heading{n}"
        return checked([{"op": "insert_text", "text": final_text(o[m.start(5):m.end(5)])}, {"op": "para", "target": "auto", "style": st}], app)
    for rx in (COMPOSE_MAKE, DRAFT):
        if opened and app != "calc" and (m := rx.fullmatch(f)) and not CODE.match(f):
            return _compose(o[m.start(1):], m[1])
    m, put = WRITE.match(f), None
    if not m:
        m = INS.match(f)
        if not m:
            if app == "calc" and (m := re.match(r"(?:enter|put|insert|input|fill in) (?=\S)", f)) and not re.match(r"(?:a|an|the|another|new|on|some|my|up|down|away) ", f[m.end():]):
                pass
            elif app != "calc" and (put := PUT.fullmatch(f.rstrip(" .!"))) and not re.match(r"(?:a|an|the|another|new|today's|it|this|that)\b", put[1] or put[2]):
                wh = "end" if re.search(r" at (?:the )?(?:very )?(?:end|bottom)(?: of|$)", f.rstrip(" .!")) else wh
                g = 1 if put[1] else 2
                t = final_text(o[put.start(g):put.end(g)])
                return checked([{"op": "insert_text", "text": t, "where": wh}], app)
            else:
                return None
    o, f = o[m.end():], f[m.end():]
    if not f.strip(" .,!?"):
        if f.strip().endswith("?"):
            return None
        raise Ask("text")
    if m2 := LEAD.match(f):
        o, f = o[m2.end():], f[m2.end():]
    elif JUNK.match(f.strip(" .!")):
        if opened and re.fullmatch(r"something", f.strip(" .!")):
            raise Ask("text")
        return None
    elif f[0] not in '"\'' and COMPOSE.fullmatch(f):
        if CODE.match(f):
            return None
        return _compose(o, f) if app != "calc" else None
    if not opened and (CODE.match(f) or re.match(r"(?:a|an|some|me|my|your|about|to|an?other|how|why|what|more|[a-z]+ (?:code|essay|poem))\b", f)):
        return None
    if app == "calc":
        v = value(re.sub(r"(?i) (?:here|in this cell|in the (?:current |selected )?cell|into the cell)[.!]?$", "", o))
        return checked([{"op": "set_cell", "cell": None, "value": v}], app)
    while f[0] not in '"' and (e := END.fullmatch(f)):
        tail = f[e.end(1):]
        if re.search(r"\b(?:end|bottom)\b", tail):
            wh = "end"
        elif re.search(r"\b(?:new|separate|fresh|next) ?(?:paragraph|line)", tail):
            wh = "new_paragraph"
        o, f = o[:e.end(1)], f[:e.end(1)]
    extra = []
    if s := SUFFIX.fullmatch(f.rstrip(" .!?")):
        x = attrs(o[s.start(2):], s[2], app, True)
        if x and s[1].strip():
            extra, o = x, o[:s.end(1)]
    t = final_text(o)
    return checked([{"op": "insert_text", "text": t, "where": wh}, *extra], app) if t else None


def _compose(o, f):
    req = o.strip().rstrip(".").strip()
    req = re.sub(r"(?i)^(?:me|us) ", "", req)
    lang = "zh" if re.search(r"\bin (?:traditional |simplified )?(?:chinese|mandarin)\b", f) else "en"
    head = f[:60]
    length = ("letter" if re.search(r"\b(?:letter|e-?mail|invitation|resignation|memo|essay|article|report)", head) or f.startswith("to ") else
              "list" if re.search(r"\b(?:lists?|bullet points|agenda|ideas|tips|reasons|points)\b", head) else
              "short" if re.search(r"\b(?:(?:a|one|two|short) sentences?|sentence|title|slogan|joke|haiku|line|greeting)\b", head) else "paragraph")
    return {"compose": {"request": req, "lang": lang, "length": length, "where": "cursor"}}
