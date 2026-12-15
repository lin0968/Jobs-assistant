"""parse(text, app, pending) -> Parsed | None: one spoken sentence -> catalogue actions. Rules only, no model, no I/O."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import rules_en as en
from . import rules_zh as zh
from .rules import ASK, Ask
from .rules_heard import keeps_text, repair
from .schema import ActionError, validate
from .values import Z, fold, is_zh


@dataclass
class Parsed:
    kind: str                                    # actions | compose | ask | confirm | cancel
    app: str | None
    actions: list = field(default_factory=list)
    compose: dict | None = None
    question: str | None = None


_YES = Z(r"(?:yes|yeah|yep|yup|sure|ok|okay|confirm(?:ed)?|do it|go ahead|yes please|yes,? do it|of course|please do|right|correct|go for it|absolutely|definitely|"
         r"好|好的|好啊|好喔|可以|確定|對|是|是的|沒錯|確認|當然|要|嗯|行|沒問題|就這樣|刪吧|刪除吧|換吧|執行|對啊|好,?確定|確定刪除|是,?確定)(?:[\s,]+(?:please|thanks|謝謝|do it|確定|刪除))?")
_NO = Z(r"(?:no|nope|nah|cancel|stop|don't|do not|never ?mind|no thanks?|(?:no|nope),? (?:don't|cancel|thank you|stop|keep (?:it|them)|leave (?:it|them)|never ?mind|wait|please don't|do not)(?: do (?:it|that)| it| that)?|don't do (?:it|that)|cancel (?:it|that)|forget it|leave it|wait|"
        r"不|不要|不用|取消|不是|不行|算了|別|別刪|不要刪除?|先不要|不可以|不用了|不要了|等等|停|不對|不好|別這樣)(?:[\s,]*(?:謝謝|取消|不要|算了|了|吧))?")
_SEP = Z(r"\s*[,;。.!、]\s*(?:(?:and then|and also|and|then|also|after that|next|finally)\b[\s,]*|(?:然後再?|接著再?|再來|並且|並|而且|且|也|還有|最後(?![一面的那幾寫加])|之後再?|順便)\s*)?|\s+(?:and then|and also|and|then)\s+|\s*(?:然後再?|接著再?|並且|而且|並|之後再?|以及|還要|再(?=把|將|加|寫|打|輸入|設|改|變|插入|置|換)|和(?=把|將)|順便)\s*")
_OPEN_EN = re.compile(r"(?:open|start|launch|use|create|make)(?: up)? (?:(?:a|an|the|me a) )?(?:(?:new|blank|empty) )*(?:(?:libre ?office )?(writer|calc|impress)(?: (?:document|file|sheet|spreadsheet|presentation))?|"
                      r"(?:(?:text )?(document)|(spreadsheet)|(presentation|slide ?show)))(?: for me)?(?:\s*,\s*(?:and |then |and then )?|\s+(?:and then|and|then|to)\s+)(?=\S)")
_OPEN_ZH = Z(r"(?:打開|開啟|啟動|新增|建立|開|用)\s*(?:一個|一份|一張|個)?\s*(?:新的?|空白的?)?\s*(?:(writer|calc|impress)(?:\s*(?:文件|程式|試算表|簡報))?|(文件|文檔)|(試算表)|(簡報))\s*(?:[,\s]|然後|並且|並|接著|再|來|裡面?)*(?=\S)")
_IN_EN = re.compile(r"(?:in|into) (?:(?:(?:a|the) )?(?:new )?(?:(?:libre ?office )?(writer|calc|impress))|a (?:new|blank) (?:(?:writer |text )?(document|doc)|(spreadsheet)|(presentation)))(?: document)?")
_IN_ZH = Z(r"在(?:一個|一份)?(?:新的?|空白的?)?(?:(writer|calc|impress)(?:\s*文件)?|新的?(?:一個|一份)?(文件|文檔)|新的?(試算表)|新的?(簡報))(?:裡面|裡|中|上)?\s*,?\s*")


def _appof(m):
    return m[1] if m[1] else "writer" if m[2] else "calc" if m[3] else "impress"


_GREEDY = ("set_cell", "set_title", "set_body", "new_slide", "replace")     # their text may run into the next command


_TOO = Z(r"(?:太[大小]了?|too (?:big|large|small|tiny))$")
_CANYOU = Z(r"(?:hey |ok |okay |so |please )?(?:can|could|would|will) you\b.*[^?]\?$|(?:你)?(?:可以|能不能|可不可以|能)(?:請你|麻煩你)?(?:幫我|幫忙|替我).*(?:嗎\??|\?)$")
_ASKED = Z(r".*\b(?:write|type)(?: down)? (?:how|what|when|where|who|why|which|are|is|do|does|did|can|code|poems?|stories|songs?|essays|letters)\b|.*(?:什麼|怎麼|哪|誰|你好嗎|好嗎\??$)")


def _strip(o, f):
    """Drop the polite opening of either language."""
    for _ in range(3):
        m = en.POLITE.match(f) or zh.POLITE.match(f)
        if not m or m.end() >= len(f):
            break
        o, f = o[m.end():], f[m.end():]
    n = len(f) - len(f.lstrip(" ,"))
    return o[n:], f[n:]


def _command(o, f, app):
    order = (zh, en) if is_zh(f) else (en,)
    for mod in order:
        r = mod.command(o, f, app)
        if r:
            return r
    if app == "calc":
        g = f.rstrip(" ,.。!?")
        for rx, c, v in ((en.C_PUT, 2, 1), (en.C_PUT2, 1, 2), (en.C_SET, 1, 2)):
            if (m := rx.fullmatch(g)) and not (rx is en.C_SET and re.search(r"\?\s*$", f)):
                return en._cellact(en.cellref(m[c]), o[m.start(v):m.end(v)])
    return None


def _literal(o, f, app, opened=True):
    for mod in ((zh, en) if is_zh(f[:12]) else (en, zh)):
        r = mod.literal(o, f, app, opened)
        if r:
            return r
    return None


def _chain(o, f, app, prev=None, depth=0):
    """Whole phrase as one command, else the first split whose parts all parse, else literal text."""
    o, f = _strip(o, f)
    if not f.strip(" ,.。!?") or depth > 8:
        return None
    ask = whole = None
    try:
        r = _command(o, f, app) or (_loose(prev, f) and (zh if is_zh(f) else en).attrs(o.rstrip(" .。!?"), f.rstrip(" .。!?"), app, True))
        if r and (r[-1]["op"] not in _GREEDY or not any(r[-1]["op"] in _GREEDY and isinstance(v, str) and _SEP.search(fold(v)) for v in r[-1].values())):
            return _inherit(prev, r)
        whole = _inherit(prev, r) if r else None
    except Ask as e:
        ask = e
    if r := _follow(o, f, app, prev):
        return r
    if len(f) < 600:
        r = _literal_fmt(o, f, app) if not whole else None
        if r:
            return r
        for m in _SEP.finditer(f):
            a, b = f[:m.start()], f[m.end():]
            if not a.strip() or not b.strip(" .。!?") or len(b) > 150 or (f[m.start()] == "." and m.end() == m.start() + 1 and m.end() < len(f)) or a.count('"') % 2:
                continue
            try:
                left = _follow(o[:m.start()], a, app, prev) or _single(o[:m.start()], a, app)
                if not left or isinstance(left, dict):
                    continue
                left = _inherit(prev, left)
                rest = _chain(o[m.end():], b, app, (prev or []) + left, depth + 1)
            except Ask:
                continue
            if not rest or isinstance(rest, dict):
                continue
            if _TOO.search(a) and "size" in rest[0]:      # 「字太大了，小一點」: one wish, not two
                return _inherit(left, rest)
            if left[-1]["op"] == "insert_text" and rest[0]["op"] in ("insert_text", "set_cell") and re.fullmatch(r"\s+and\s+", m[0]):
                continue
            if whole and whole[-1]["op"] == "new_slide" and (left[-1]["op"] != "new_slide" or rest[0]["op"] in ("set_title", "set_body")):
                continue
            return left + rest
    if whole:
        return whole
    if ask:
        raise ask
    return _literal(o, f, app)


def _follow(o, f, app, prev):
    """"put 100 in A1 and 200 in A2": the second part has no verb."""
    if app == "calc" and prev and prev[-1]["op"] == "set_cell" and (m := en.C_PUT3.fullmatch(f.rstrip(" .。!"))):
        return en._cellact(en.cellref(m[2]), o[m.start(1):m.end(1)])
    return None


def _literal_fmt(o, f, app):
    """"write hello in red and bold": literal text whose whole ending is formatting."""
    try:
        r = _literal(o, f, app)
    except Ask:
        return None
    if not isinstance(r, list) or len(r) < 2 or r[0]["op"] != "insert_text":
        return None
    return r if not any(_tail_parses(r[0]["text"], m, app) for m in _SEP.finditer(fold(r[0]["text"]))) else None


def _loose(prev, f):
    """A bare colour counts as a follow-up, but not in "write black and white"."""
    return prev and (is_zh(f) or prev[-1]["op"] != "insert_text")


def _tail_parses(t, m, app):
    try:
        return bool(_command(t[m.end():], fold(t)[m.end():], app))
    except Ask:
        return False


def _single(o, f, app):
    o, f = _strip(o, f)
    return (_command(o, f, app) or _literal(o, f, app)) if f.strip() else None


def _inherit(prev, actions):
    """「標題變紅，再大一點」: a follow-up without its own target keeps the one before."""
    last = next((a for a in reversed(prev or []) if a["op"] in ("format", "para", "insert_text", "select", "set_cell", "number_format")), None)
    if not last or last["op"] not in ("format", "para", "number_format", "set_cell"):
        return actions
    out = []
    for a in actions:
        a = dict(a)
        if a["op"] in ("format", "para", "number_format"):
            if a.get("target") == "auto" and last.get("target", "auto") != "auto":
                a["target"] = last["target"]
                if "find" in last:
                    a["find"] = last["find"]
            elif "range" in a and a["range"] is None and (last.get("range") or last.get("cell")):
                a["range"] = last.get("range") or last.get("cell")
        out.append(a)
    return out


def merge(actions: list) -> list:
    """Neighbouring format (or para) actions on the same target become one."""
    out: list = []
    for a in actions:
        k = lambda x: (x["op"], x.get("target"), x.get("find"), x.get("range"))  # noqa: E731
        i = len(out) - 1
        while i >= 0 and out[i]["op"] in ("format", "para") and k(out[i]) != k(a):
            i -= 1
        if a["op"] in ("format", "para") and i >= 0 and k(out[i]) == k(a) and not (a.get("size") and out[i].get("size")):
            out[i] = {**out[i], **a}
        else:
            out.append(dict(a))
    return out


def _result(r, app) -> Parsed | None:
    if not r:
        return None
    if isinstance(r, dict):
        return Parsed("compose", app, compose=r["compose"])
    try:
        acts = validate(merge(r), app)
    except ActionError:
        return None
    return Parsed("actions", app, actions=acts)


_TWICE = re.compile(r"(.{2,}?)(?:[\s,.。!?、]+\1)+[\s,.。!?、]*|(.{3,}?)\2+[\s,.。!?、]*")


def _once(text: str) -> str:
    """Speech recognition may return the same phrase twice: 「B欄加總，B欄加總，」."""
    t = text.strip()
    m = _TWICE.fullmatch(fold(t)) if len(t) <= 200 else None
    return t[:m.end(1) if m[1] else m.end(2)] if m else t


def parse(text: str, app: str | None, pending: bool = False) -> Parsed | None:
    text = _once(text or "")
    p = _parse(text, app, pending)
    if p is None and app and len(text or "") <= 120 and (fixed := repair(text, app)):
        p = _parse(fixed, app, False)
        if p and not (p.kind == "actions" and keeps_text(p.actions, text)):
            return None
    return p


def _parse(text: str, app: str | None, pending: bool) -> Parsed | None:
    o = (text or "").strip()
    if app == "calc":      # "put 100 in A1s": a plural or possessive s heard after the last cell
        o = re.sub(r"(?i)(\b[a-z]{1,2}\d{1,5})['’]?s(?=[\s.!?,，。]*$)", r"\1", o)
    if not o or len(o) > 8000:
        return None
    f = fold(o)
    if pending:
        g = f.strip(" ,.。!?")
        if _YES.fullmatch(g):
            return Parsed("confirm", app)
        if _NO.fullmatch(g):
            return Parsed("cancel", app)
    lang = 0 if is_zh(o) else 1
    target = app
    try:
        if _CANYOU.fullmatch(f) and not _ASKED.match(f):      # the question mark belongs to "can you", not to the text
            f = re.sub(r"[吗?\s]+$", "", f)
            o = o[:len(f)]
        o, f = _strip(o, f)
        if app is None:
            return _unopened(o, f)
        return _result(_chain(o, f, app), app)
    except Ask as e:
        return Parsed("ask", target, question=ASK[e.key][lang])


def _unopened(o, f):
    for rx in (_OPEN_EN, _OPEN_ZH, _IN_ZH, _IN_EN):
        m = rx.match(f)
        if m and f[m.end():].strip(" .。!?"):
            rest = f[m.end():].lstrip(" ,")
            if rest.strip(" .。!?,") in ("please", "now", "for me", "thanks", "吧", "谢谢", "好吗", "吗"):
                return None
            a = _appof(m)
            r = _chain(o[len(o) - len(rest):], rest, a)
            return _result(r, a) if not r or isinstance(r, dict) or r[0]["op"] not in ("undo", "redo", "save", "close", "read", "info") else None
    if m := re.search(r"[\s,]+" + _IN_EN.pattern + r"[\s.!]*$", f):
        a = m[1] or ("writer" if m[2] else "calc" if m[3] else "impress")
        return _result(_chain(o[:m.start()], f[:m.start()], a), a)
    en_w, zh_w = en.WRITE.match(f), zh.WRITE.match(f) or zh.USE.match(f)
    if not en_w and not zh_w:
        return None
    if en.COMPOSE.fullmatch(f[en_w.end():]) if en_w else False:
        return None
    try:
        for mod in ((zh, en) if is_zh(f[:12]) else (en, zh)):
            first = mod.literal(o, f, "writer", opened=False)
            if first:
                break
    except Ask:
        return None
    if not first or isinstance(first, dict):
        return None
    r = _chain(o, f, "writer")
    return _result(r, "writer") if isinstance(r, list) and r[0]["op"] == "insert_text" else None
