"""Printing at 7-ELEVEN by voice (contract C2, guided flow): parser (rules only) and executor.

    cmd = parse_cloudprint(text, pending=None|"consent"|"choose"|"delete"|"code", known=titles, has_codes=bool)
    ex = CloudPrintExecutor(cloudprint, docs_store)       # vv.cloudprint.CloudPrint (C1); a DocStore or a callable
    result = await ex.run(cmd, lang, user)                # CommandResult(kind "cloudprint"); None from the parser = not ours
    cmd = ex.match(user, text, known, others=times)       # the parser with this user's open question and codes
    async for ev in ex.steps(cmd, lang, user, ...):       # dict = event for the page, the last item is the CommandResult

The assistant only prepares the file. The PERSON uploads it on 7-ELEVEN's page and tells the pickup code (取件編號): no
line here says that something was uploaded or printed, and a code only ever comes from the user's own words.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
import time
import unicodedata
from dataclasses import dataclass, replace
from functools import lru_cache
from zoneinfo import ZoneInfo

from .catalogue import DEFAULT_ZONE
from .docs import (_EN_DOC, _LAST_EN, _LAST_ZH, _POLITE_EN, _POLITE_ZH, _ZH_DOC, _ZH_DOC_NAMEISH, _attr, _clean_en, _clean_zh,
                   _has, _meta, _options, _pending_reply)
from .docs_match import decide, match_docs, normalize, pinyin
from .executors import CommandResult, fmt_date, fmt_time
from .numbers import cn_to_int, normalize_numbers

__all__ = ["CloudPrintCommand", "CloudPrintExecutor", "parse_cloudprint"]

log = logging.getLogger("vision-voice.cloudprint")

PENDING_TTL = 90.0      # consent / choose / delete questions
BARE_CODE_S = 600.0     # digits alone are a pickup code this long after the guide card
FIX_S = 180.0           # ... and a correction this long after a code was read back


@dataclass
class CloudPrintCommand:
    op: str                       # print|code|list|show|show_qr|delete|steps|confirm|cancel|pick
    query: str | None = None      # spoken document name
    ref: str | None = None        # "last" (just uploaded) | "this" (open or last used) | None
    copies: int = 1
    pages: str = ""
    color: bool | None = None
    code: str | None = None       # op "code": as understood, not checked yet; None = the user has a code but did not say it
    index: int | None = None      # op "pick": 1-based, -1 = last
    change: bool = False          # op "code": replaces the code told last

    @property
    def kind(self) -> str:        # the turn log line: the op, never text
        return "cloudprint_" + self.op


# --- vocabulary: 7-ELEVEN / ibon as speech recognition writes them ---------------------------------------------------
# (?<![a-z]) instead of \b: Chinese characters count as word characters, so 「用ibon」 has no \b.
_SEVEN = (r"(?:(?<![\d./:-])7\s*[-/:.~]?\s*(?:11|eleven)(?!\d|\s*[-/:]\s*\d|\s*(?:月|日|點|点|分|[ap]\.?m(?![a-z])))"
          r"|七\s*-?\s*(?:十一|一\s*一|么么|幺幺|11)(?!月|日|點|点)|(?<![a-z])seven\s*-?\s*(?:eleven|11|十一)(?![a-z])"
          r"|小\s?(?:七|7|柒|漆)(?!月|日|點|点|歲|岁|\d)|(?:統一|统一)超商|(?<=[用在去到])\s?seven(?![a-z]|\s*-?\s*(?:eleven|11|十一)))")
_IBON_SURE = r"(?:(?<![a-z])i[\s-]?bon(?![a-z])|(?<![a-z])eye[\s-]?bon(?![a-z]))"
# what recognition makes of "ibon"; words of their own too (an IBAN), so only with a print / machine / pickup word around
_IBON = (rf"(?:{_IBON_SURE}|(?<![a-z])i[\s-]?b(?:one|onn?e|orn|ong|om|omb|ond|onds|un|urn)(?![a-z])|(?<![a-z])eye[\s-]?b(?:one|orn)(?![a-z])"
         r"|(?<![a-z])e-?bon(?![a-z])|(?<![a-z])(?<!my )(?<!your )(?<!our )(?<!an )iban(?!\s*(?:number|code|account|no)|[a-z]))")
_STORE = r"(?:便利商店|便利店|超商|convenience stores?|corner store)"
_V = rf"(?:(?:{_SEVEN}|{_IBON})(?:'s)?(?:\s*{_STORE})?)"
_VS = rf"(?:(?:{_SEVEN}|{_IBON_SURE})(?:'s)?(?:\s*{_STORE})?)"
_MACHINE = r"機器|机器|機台|机台|機臺|基臺|基台|機苔"
_GENERIC = r"文件|文檔|文档|檔案|档案|檔|档|pdf|東西|东西"
_OTHER_CHAIN = r"全家|萊爾富|莱尔富|(?<![a-z])ok\s?超商|family\s?mart|hi-?\s?life|全聯|影印店"
_PUT = r"(?:用|使用|利用|在|到|去|至|往|拿|帶|带|送|傳|传|丟|丢|寄|交|給|给|從|从|由|透過|通過|经由|經由|靠|找|以|跑|經過|上傳|上传)+"
_AT = r"(?:at|in|on|with|using|use|via|through|by|to|from|over at|over to|down at|inside)"
_P_ZH = r"(?:(?:雲端|云端)?(?:列印|打印|影印|輸出|输出)(?!機|机|店)(?:出來|出来|一下)?|印(?!表|象|度|尼|章|刷|務|信|製|泥|第安)(?:出來|出来|一下|出)?)"
_P_EN = r"(?<![a-z])(?:cloud[\s-]?)?print(?:ed|ing|s)?(?:\s+(?:out|off))?(?![a-z])"

# 取件碼 / pickup code
_ZC = (r"(?:(?:取件|領件|领件|領取|领取)(?:編號|编号|號碼|号码|代碼|代码|代號|代号|序號|序号|碼|码|號(?!碼)|号(?!码)|\s?code)"
       r"|(?:列印|打印)(?:編號|编号|號碼|号码|代碼|代码|序號|碼|码))")
_EC = r"(?:(?<![a-z])(?:pick[\s-]?up|picking up|collection|retrieval|collect)[\s-]*(?:code|coat|cold|number|no\.?|num|id|pin)s?(?![a-z]))"
_NUM_ZH = r"(?:取件|列印|打印)?\s*(?:號碼|号码|編號|编号|代碼|代码|代號|代号|數字|数字|碼|码|code(?![a-z]))"
_STRONG = rf"(?:{_ZC}|{_EC})"
_WEAK = (rf"(?:{_VS}\s*(?:網頁|网页|網站|网站|機器|那邊|那边|上面|剛剛|刚刚)?(?:上|上面)?\s*(?:顯示|显示|寫|写|說|说|發|发)?(?:給我|给我|給|给)?(?:的|那個|那个)*\s*{_NUM_ZH}"
         rf"|{_VS}\s+(?:pick[\s-]?up\s+|print(?:ing|out)?\s+|document\s+|upload\s+)?(?:code|number)s?(?![a-z])"
         rf"|(?<![a-z])(?:code|number)s?\s+(?:that\s+|which\s+)?(?:i\s+(?:got|have)\s+)?(?:from|at|on|by)?\s*(?:the\s+)?{_VS}(?:\s+(?:gave|gives|showed|shows|told|sent|page|website|site|says?|me|us))*)")
_PARCEL = (r"包裹|寄件|蝦皮|虾皮|網購|网购|快遞|快递|物流|貨|货|掛號|挂号|宅配|"
           r"(?<![a-z])(?:parcels?|packages?|delivery|locker|amazon|courier|shopee|shipments?|shipping|mail)(?![a-z])")
_OTHER = (r"驗證|验证|密碼|密码|優惠|优惠|折扣|邀請|邀请|兌換|兑换|郵遞|邮递|區號|区号|統一編號|统一编号|統編|统编|訂單|订单|電話|电话|手機|手机|發票|发票|"
          r"會員|会员|門市|门市|店號|店号|帳號|账号|學號|学号|身分證|身份证|車牌|车牌|條碼|条码|錯誤|错误|門禁|门禁|房號|原始碼|源碼|源码|程式碼|中獎|彩券|"
          r"(?<![a-z])(?:error|verification|verify|security|access|zip|postal|area|country|promo|promotion|coupon|discount|gift|voucher|invite|"
          r"door|gate|lock|pin|otp|sms|login|password|passcode|tracking|order|phone|telephone|mobile|fax|account|member(?:ship)?|booking|flight|"
          r"reference|serial|model|product|source|bar|barcode|morse|dress|tax|bank|card|wi-?fi|router|alarm|room|python|java|html)(?![a-z])")
_QR = r"(?:(?<![a-z])q\s?r(?:\s?-?\s?(?:code|coat|cold|碼|码|扣|口))?s?(?![a-z])|二維碼|二维码|二維條碼|行動條碼|行动条码)"
_BY_SOUND = sorted(((("qu", "jian", "ma"), "取件碼"), (("qu", "jian", "bian", "hao"), "取件編號"), (("qu", "jian", "hao", "ma"), "取件號碼"),
                    (("qu", "jian", "dai", "ma"), "取件代碼"), (("qu", "jian", "xu", "hao"), "取件序號")), key=lambda x: -len(x[0]))


@lru_cache(maxsize=4096)
def _py(c: str) -> str:
    return pinyin(c) if "一" <= c <= "鿿" else ""


def _by_sound(t: str) -> str:
    """曲鍵編號, 取見碼 -> 取件編號, 取件碼; 用艾邦印 -> 用 ibon 印: recognition writes the sound, not the word.
    Not 去見媽(媽); 艾邦 is also a name, so only where a place to print or a machine would stand."""
    ps = [_py(c) for c in t]
    if "jian" in ps:
        out, i = [], 0
        while i < len(t):
            for key, word in _BY_SOUND:
                if tuple(ps[i:i + len(key)]) == key and not (key[-1] == "ma" and len(key) == 3 and
                                                             (t[i + 2] in "媽妈罵骂" or (t[i] == "去" and t[i + 2] not in "碼码"))):
                    out.append(word)
                    i += len(key)
                    break
            else:
                out.append(t[i])
                i += 1
        t = "".join(out)
        ps = [_py(c) for c in t]
    if "ai" in ps or re.search(r"(?<![a-z])i\s?-?[一-鿿]", t, re.I):
        out, i = [], 0
        while i < len(t):
            n = 0
            if ps[i] == "ai" and ps[i + 1:i + 3] == ["ba", "en"]:
                n = 3
            elif i + 1 < len(t) and ps[i + 1] in ("ban", "bang", "pang", "beng", "ben", "pan") and (
                    ps[i] == "ai" or (t[i] in "iI" and not re.search(r"[a-z]$", t[:i], re.I))):
                n = 2
            if n and (not t[:i].strip() or re.search(r"(?:[用在去到給给從从往至以靠]|使用|利用)\s*$", t[:i])
                      or re.match(r"[\s、,的]*(?:列印|打印|印|應|应|in(?![a-z])|機|机|基臺|取件|雲端|代碼|代码|號碼|編號)", t[i + n:], re.I)):
                out.append(" ibon ")
                i += n
            else:
                out.append(t[i])
                i += 1
        t = "".join(out)
    return t


def _canon(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).strip()
    t = re.sub(r"[‐‑‒–—−]", "-", t)
    return _by_sound(re.sub(r"[’`]", "'", t))


def _unstray(text: str) -> str:
    """Recognition sometimes ends a sentence with a stray ﹔ ﹑ ４ Ｂ."""
    t = text.rstrip(" \t﹐﹑﹒﹔﹕﹖﹗；、")
    return re.sub(r"(?<=[\sA-Za-z。.!?！？，,、])[０-９Ａ-Ｚａ-ｚ][\s﹐-﹫]*$", "", t).rstrip(" \t﹐﹑﹒﹔﹕；、") or text


def _rx(t: str, pat: str) -> bool:
    return re.search(pat, t, re.I) is not None


def _cjk(t: str) -> bool:
    return re.search(r"[一-鿿]", t) is not None


# --- a spoken code ----------------------------------------------------------------------------------------------------
_D_EN = {"zero": "0", "oh": "0", "o": "0", "nought": "0", "naught": "0", "null": "0", "one": "1", "won": "1", "two": "2", "three": "3",
         "tree": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "niner": "9"}
_D_EN |= {w: str(i) for i, w in enumerate("ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), 10)}
_TENS = {w: i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_D_ZH = dict(zip("零〇洞一么幺壹二兩两貳贰三參叁四肆五伍六陸陆七柒拐八捌九玖勾鉤", "00011112222333445566677788999"[:0] or
                 "0001111222223334455666777889999"))
_SOFT = {"to": "2", "too": "2", "for": "4", "fore": "4", "ate": "8", "a": "A", "i": "I", "腰": "1", "妖": "1"}   # only between digits
_FILL_EN = set("uh um er erm hmm mm ah and then dash hyphen space comma next followed by so".split())
_FILL_ZH = re.compile(r"然後|然后|再來|再来|接著|接着|接下來|接下来|那個|那个|橫線|横线|空格|減號|减号|逗號|逗号|[嗯呃啊喔哦槓杠]")
_TOKEN = re.compile(r"[a-z]+'[a-z]+|[a-z0-9]+|[一-鿿〇]|[^\sa-z0-9一-鿿]", re.I)
_ORDINAL = re.compile(r"\d+(?:st|nd|rd|th|am|pm|min|mb|kb|gb|x|d)", re.I)


def _digits(s: str) -> tuple[str, int, int, bool]:
    """(code, start, end, alone): the longest run of code characters in s, written or spoken, with pauses and fillers
    inside; alone = there is nothing else but fillers. "double five" -> 55, 「三個零」 -> 000, "twenty three" -> 23."""
    pad = lambda m, v: v.ljust(len(m.group(0)))[:max(len(m.group(0)), len(v))]  # noqa: E731
    s = _FILL_ZH.sub(lambda m: " " * len(m.group(0)), s)
    s = re.sub(r"[一二三四五六七八九]?十[一二三四五六七八九]?", lambda m: pad(m, str(cn_to_int(m.group(0)))), s)
    s = re.sub(r"([二兩两三四2-4])\s*[個个]\s*([零〇洞一么幺二兩两三四五六七八九\d])(?!\d)",
               lambda m: pad(m, _D_ZH.get(m.group(2), m.group(2)) * int(_D_ZH.get(m.group(1), m.group(1)))), s)
    toks = [(m.group(0), m.start(), m.end()) for m in _TOKEN.finditer(s)]
    vals: list[str | None] = []      # "" = filler, None = something else
    rep = 1
    for i, (w, _, _) in enumerate(toks):
        lw = w.lower()
        if lw in ("double", "triple", "twice"):
            rep, v = 3 if lw == "triple" else 2, ""
            vals.append(v)
            continue
        if lw in _TENS:
            nxt = toks[i + 1][0].lower() if i + 1 < len(toks) else ""
            v = str(_TENS[lw]) + ("" if nxt in _D_EN and len(_D_EN[nxt]) == 1 and nxt not in ("zero", "oh", "o") else "0")
        elif lw in _D_EN:
            v = _D_EN[lw]
        elif w in _D_ZH:
            v = _D_ZH[w]
        elif lw in _SOFT:
            v = "~" + _SOFT[lw]
        elif re.search(r"\d", w) and re.fullmatch(r"[a-z0-9]+", w, re.I):
            v = None if _ORDINAL.fullmatch(w) else w.upper()
        elif re.fullmatch(r"[a-z]", w, re.I):
            v = w.upper()
        elif re.fullmatch(r"[A-Z]{2,3}", w) and w not in ("OK", "QR", "PDF", "THE", "NO", "ID", "IS", "IT", "MY"):
            v = "~" + w
        elif lw in _FILL_EN or re.fullmatch(r"[,.。、;:_#()\"'「」『』…·?!~-]", w):
            v = ""
        else:
            v = None
        if v and rep > 1:
            v = v.lstrip("~")
            v = v * rep if len(v) == 1 else v
            rep = 1
        vals.append(v)
    hard = [bool(v) and not v.startswith("~") for v in vals]
    for i, v in enumerate(vals):    # "for" between two digits is 4, 「AB 1234」 belongs together, anything else is a word
        if v and v.startswith("~"):
            before = next((hard[j] for j in range(i - 1, -1, -1) if vals[j] != ""), False)
            after = next((hard[j] for j in range(i + 1, len(vals)) if vals[j] != ""), False)
            letters = toks[i][0].isupper() and (toks[i][0] != "I")
            vals[i] = v[1:] if (before and after) or (letters and (before or after)) else None
    best, cur, start, end = ("", 0, 0), "", 0, 0
    for v, (_, a, b) in [*zip(vals, toks), (None, ("", 0, 0))]:
        if v is None:
            if len(cur) > len(best[0]):
                best = (cur, start, end)
            cur = ""
        elif v:
            start, end, cur = (a if not cur else start), b, cur + v
    return best[0], best[1], best[2], all(v is not None for v in vals)


_LEAD = (r"^(?:ok(?:ay)?|好了|好的|好|有了|拿到了?|完成了?|上[傳传](?:好了|完了|完成了?)|got it|here it is|here's|here is|alright|done|yes|yeah|嗯|呃|那|喔|哦|the|my|our|it's|that's|"
         r"it|page|site|website|says?|shows?|它|他|她|這個|这个|那個|那个|我的|上面|網頁上?|网页上?|畫面上?|寫著?|写着?|顯示|显示|說|说|給我|给我|就是|應該是|应该是|"
         r"是|為|为|is|are|was|code|number|號碼|号码|編號|编号|代碼|代码|數字|数字|碼|码|的|不對|不对|錯了|错了|no|sorry|actually|not|[\s,.。:;!、=-])(?![a-z])\s*")
_TRAIL = (r"(?:謝謝你?|谢谢你?|感謝|thanks?(?: you)?|thank you|please|喔|哦|啦|囉|了|吧|就這樣|就这样|that's it|that is it|幫我記.*|帮我记.*|請?記下來?.*|记下来?.*|"
          r"(?:can you |please )?(?:save|remember|keep|store|write) (?:it|that|this)(?: down)?|[\s,.。!、])+$")


def _bare_code(t: str) -> str | None:
    """Only a code (and words like "it's", "thanks" around it): 5 characters or more, at least 4 of them digits."""
    s, n = t, None
    while n != len(s):
        n = len(s)
        s = re.sub(_LEAD, "", s, flags=re.I)
    code, _, _, alone = _digits(re.sub(_TRAIL, "", s, flags=re.I))
    if re.search(r"\d\s*-\s*\d", s) and len(code) != 10:
        return None                # a subtraction, a phone number
    return code if alone and len(code) >= 5 and sum(c.isdigit() for c in code) >= 4 else None


# --- names ------------------------------------------------------------------------------------------------------------
_NOISE_ZH = (rf"{_V}|{_STORE}|我的|我們的|我们的|網頁|网页|網站|网站|畫面|画面|上面|這裡|这里|那邊|那边|新的|新|剛剛|刚刚|剛才|刚才|剛拿到|目前|現在|现在|所有|全部|"
             r"請問|请问|幫我|帮我|麻煩你?|麻烦你?|請你?|请你?|可以|可不可以|能不能|能|我想要|我想|我要|想要|想|給我|给我|讓我|让我|告訴我|告诉我|跟我說|跟我说|再|"
             r"顯示|显示|開啟|开启|看一下|看看|查看|查詢|查询|查一下|查|看|秀出來|秀|唸|念|說|说|讀|读|列出|打開|打开|叫出|找出|找|出示|放大|"
             r"刪除|删除|刪掉|删掉|移除|清掉|清除|忘掉|忘記|丟掉|取消|把|將|将|記住|记住|記下來?|记下来?|記錄|记录|記一下|記得|記|记|輸入|输入|新增|加入|更新|修改|更改|改|存|"
             r"好了|有了|拿到了?|上[傳传](?:好了?|完成?了?)|它|他|這個|这个|那個|那个|個|个|出來|出来|一下|是|叫|為|为|了|嗎|吗|呢|吧|喔|哦|啊|嗯|那|我")
_NOISE_EN = (rf"{_V}|(?<![a-z])(?:please|can you|could you|would you|will you|what is|what's|whats|what are|what was|tell me|show me|show|give me|read me|read out|read|say|"
             r"display|open|bring up|pull up|see|view|find|get|check|delete|remove|erase|clear|forget|get rid of|cancel|drop|throw away|discard|"
             r"i want to|i'd like to|i need to|i need|i want|let me|save|store|remember|note down|note|write down|enter|add|record|change|update|correct|"
             r"do i have|have|got|is|are|was|the|my|our|a|an|this|that|it's|it|again|now|new|latest|last|current|hey|ok|okay|so|and|then|in|on|at|to|from|"
             r"for me|i|you|of|for|code|page|website|site|up|out|here|says|any|all)(?![a-z'])|'s(?![a-z])")


def _name(s: str, known) -> str | None:
    """The document name left in the part of a sentence beside 「取件碼」 / "pickup code", or None."""
    hit = _title_in(s, known)
    if hit:
        return hit
    if _cjk(s):
        q = re.sub(_NOISE_ZH, " ", s, flags=re.I)
        q = re.sub(rf"(?:{_ZH_DOC})$", lambda m: m.group(0) if len(q.strip()) > len(m.group(0)) else "", q.strip())
        q = re.sub(r"[\s，。,.!?、:;]+", " ", q).strip(" 的")
        q = re.sub(r"^(?:的|份|這份|这份|那份)\s*|\s*(?:的|份)$", "", q).strip(" 的")
        return q if len(q) >= 2 and not q.isdigit() else None
    q = re.sub(_NOISE_EN, " ", s.lower())
    q = re.sub(r"[,.!?;:\"]+", " ", q)
    q = re.sub(r"\s+", " ", q).strip(" -'")
    q = re.sub(r"\s+(?:document|file|doc|pdf)$", "", q)
    return q if len(q) >= 2 and not q.isdigit() and not re.fullmatch(r"documents?|files?|docs?|pdfs?", q) else None


def _title_in(s: str, known) -> str | None:
    """A known title (or the title without its year) that is named in s: the words as spoken, for docs_match."""
    n = normalize(s)
    best = None
    for title in known or ():
        k = normalize(str(title))
        for v in (k, re.sub(r"^(?:19|20)\d\d\s*", "", k)):
            if len(v) >= 2 and v in n and (best is None or len(v) > len(best[0])):
                best = (v, str(title))
    if best is None:
        return None
    m = re.search(r"[\s_./-]*".join(re.escape(c) for c in best[0] if c != " "), s, re.I)
    if not m:                              # simplified / traditional differ
        return best[1]
    return m.group(0) if _cjk(m.group(0)) else m.group(0).lower()


def _ref(s: str) -> str | None:
    if _has(s, _LAST_ZH) or _rx(s, _LAST_EN) or _rx(s, rf"(?:剛剛|剛才|刚刚|刚才)(?:的|那個|那个|那份|這份)(?:{_ZH_DOC})?"):
        return "last"
    if _rx(s, rf"(?:這|这)(?:份|個|个|篇|張|张)?(?:{_ZH_DOC})?(?=的|$|\s)|(?<![a-z])this(?: (?:{_EN_DOC}|one))?(?![a-z])"):
        return "this"
    return None


# --- intents: codes -------------------------------------------------------------------------------------------------
_DEL = r"刪除|删除|刪掉|删掉|刪了|移除|清掉|清除|清空|忘掉|忘記|忘记|丟掉|取消|作廢|(?<![a-z])(?:delete|remove|erase|clear|forget|get rid of|cancel|drop|throw away|discard)(?![a-z])"
_HOW = r"怎麼|怎么|如何|怎樣|怎样|咋|步驟|步骤|流程|教我|按哪|按什麼|按什么|選哪|选哪|選什麼|操作|(?<![a-z])(?:how|steps?|instructions?|walk me through|guide me|explain)(?![a-z])"
_MEANS = r"什麼是|什么是|什麼意思|什么意思|是什麼東西|是什么东西|是做什麼|幹嘛|什麼用|(?<![a-z])(?:what is an?|what's an?|what are (?:pick|coll)|mean|means|meaning|work|works)(?![a-z])"


def _code_phrase(t: str) -> tuple[re.Match | None, bool]:
    m = re.search(_STRONG, t, re.I)
    if m:
        v = re.search(_WEAK, t, re.I)      # 「7-11 的取件碼」: the longer match
        return (v if v and v.start() <= m.start() and v.end() >= m.end() else m), True
    return re.search(_WEAK, t, re.I), False


def _code(t: str, pending: str | None, waiting: bool, known) -> CloudPrintCommand | None:
    if _rx(t, _PARCEL):
        return None
    change = _rx(t, r"改成|改為|改为|更正|改一下|應該是|应该是|不對|不对|錯了|错了|(?<![a-z])(?:change|correct|correction|should be|wrong|actually)(?![a-z])")
    m, strong = _code_phrase(t)
    if m is not None and (strong or not _rx(t, _OTHER)):
        head, tail = t[:m.start()], t[m.end():]
        code, a, b, _ = _digits(tail)
        rest = tail[:a] + " " + tail[b:]
        if len(code) < 4:
            h = _digits(re.sub(_V, lambda x: "x" * len(x.group(0)) + "x", head, flags=re.I))
            if len(h[0]) >= 5:
                code, rest = h[0], tail
                head = head[:h[1]]
            elif not (code and re.match(r"\s*(?:就)?(?:是|為|为|:|=|is\b|was\b)", tail, re.I) and re.fullmatch(r"[\s,.。!]*", tail[b:])):
                code = ""
        if code and not _rx(t, _DEL):
            name = _name(head, known) or (None if _cjk(rest) and not _title_in(rest, known) else _name(rest, known))
            return CloudPrintCommand("code", code=code, query=name, change=change)
    if pending != "code" and not waiting:
        return None
    if _rx(t, _OTHER):
        return None
    m = re.match(r"^(?:(?:ok(?:ay)?|好了?|有了|yes|so|,|\s)*)(?:(?:the|my|our|this)\s+(?:code|number)(?:\s+for\s+(?P<q>.+?))?\s*(?:is|was|:|=)"
                 r"|(?:我的|那個|那个|這個|这个)?(?:號碼|号码|編號|编号|代碼|代码)\s*(?:就)?(?:是|為|为|:)?)\s*(?P<c>.+)$", t, re.I)
    if m:
        code = _bare_code(m.group("c"))
        if code:
            return CloudPrintCommand("code", code=code, query=_name(m.group("q") or "", known), change=change)
    if pending == "code":
        code = _bare_code(t)
        if code:
            return CloudPrintCommand("code", code=code, change=change)
        if _rx(t, r"^(?:我|已經|已经|ok|,|\s|好了)*(?:上[傳传]|傳)(?:好|完|完成|成功)?了?[\s。.!]*$|^(?:i(?:'ve| have)? |ok |okay |,|it's |it is )*(?:uploaded(?: it| the file)?|done uploading|finished uploading|upload(?:ed)? (?:is )?(?:done|finished|complete))[\s.!]*$"):
            return CloudPrintCommand("code")
    return None


def _about_codes(t: str, known, has_codes: bool, pending: str | None) -> CloudPrintCommand | None:
    """delete / show the QR code / list / show / "I have the code" """
    if _rx(t, _PARCEL):
        return None
    dele = _rx(t, _DEL)
    if _rx(t, _QR) and not dele:
        if _rx(t, r"做|產生|产生|生成|製作|制作|建立|掃描|扫描|掃一下|掃這|掃那|讀|读|是什麼|是什么|什麼是|什么是|怎麼|怎么|網址|网址|付款|支付|插入|加|(?<![a-z])(?:create|generate|make an?|make me|scan|read|"
                  r"what is|what's|how|website|link|url|wifi|wi-fi|menu|pay|insert|add|print|an? qr)(?![a-z])"):
            return None
        if _rx(t, r"顯示|显示|秀|打開|打开|開|开启|看|給我|给我|叫出|放大|出示|調出|找|要|(?<![a-z])(?:show|open|display|bring up|pull up|give|see|view|where|enlarge|bigger|need|get|please)(?![a-z])") \
                or re.fullmatch(rf"\s*(?:the\s+|my\s+)?(?:{_V}\s*(?:的\s*)?)?{_QR}[\s。.!?]*", t, re.I) or _name(re.sub(_QR, " ", t, flags=re.I), known):
            rest = re.sub(_QR, " ", re.sub(_STRONG, " ", t, flags=re.I), flags=re.I)
            return CloudPrintCommand("show_qr", query=_name(rest, known) if _ref(rest) is None else None, ref=_ref(rest))
        return None
    m, strong = _code_phrase(t)
    plain = None
    if m is None or (not strong and _rx(t, _OTHER)):
        if not has_codes or _rx(t, _OTHER):
            return None
        plain = re.match(r"^(?:please |can you |could you )*(?:(?:delete|remove|forget|show(?: me)?|read(?: me)?|what's|what is|tell me)\s+)(?:the|my|that|this)\s+code\s+(?:for|of)\s+(.+?)[\s.?!]*$", t, re.I)
        if not plain or not (_title_in(plain.group(1), known) or _rx(plain.group(1), rf"(?<![a-z])(?:{_EN_DOC})$")):
            return None            # "show me the code" alone may be about program code
    if _rx(t, _MEANS) and not _rx(t, r"取件碼是什麼[?？。]?$"):
        return None
    span = re.search(r"(?<![a-z])code(?![a-z])", t, re.I).span() if plain else m.span()
    rest = t[:span[0]] + " | " + t[span[1]:]
    rest = re.sub(r"什麼時候|什么时候|是?(?:多少|什麼|什么|幾號|几号|幾|哪些|哪個|哪个)|清單|清单|列表|到期|過期|有效|還|还|會|会|(?<![a-z])(?:when does|when do|when|will|does|expires?|valid|still|list|which|what)(?![a-z])", " ", rest, flags=re.I)
    ref = _ref(rest)
    query = None if ref else _name(rest.replace("|", " "), known)
    if dele:
        if _rx(t, r"列印(?!碼|編號|代碼|號碼)|取消列印"):
            return None
        return CloudPrintCommand("delete", query=query, ref=ref)
    if _rx(t, _HOW):
        return None                                  # steps
    plural = _rx(m.group(0), r"s$") if m else False
    asks = _rx(t, r"哪些|所有|全部|清單|清单|列表|列出|幾個|几个|有沒有|有没有|有什麼|有什么|多少個|(?<![a-z])(?:list|all|any)(?![a-z])|do i have|我有.*嗎")
    single = _rx(t, r"是?多少[?？。]?$|是什麼|是什么|幾號|几号|到期|過期|有效|(?<![a-z])(?:expire|expires|valid)(?![a-z])|再(?:唸|念|說|说)|唸|念")
    if query is None and ref is None and (asks or plural or (_cjk(t) and not single)):
        if _rx(t, r"(?:輸入|输入|新增|加入|記錄|记录|記下|记下|登記|填|存|拿到|收到|給你|给你|告訴你|告诉你|更新|修改|更改).{0,8}取件|取件.{1,4}(?:來了|来了|出來了|出来了|拿到了|有了)|我有.{0,6}取件\S{1,2}了"):
            return CloudPrintCommand("code")
        return CloudPrintCommand("list") if strong or asks or plural or _rx(t, r"我的|顯示|显示|看|查") else None
    if not _cjk(t) and _rx(t, r"(?<![a-z])(?:i (?:got|have|received)|i've got|enter|add|record|save|type|give you|tell you|change|update)(?![a-z])") and not _rx(t, r"do i have|what"):
        return CloudPrintCommand("code", query=query)
    if not strong and not _cjk(t) and plain is None and not _rx(t, r"(?<![a-z])(?:show|what|what's|tell|read|give|see|display|find|my)(?![a-z])"):
        return None
    return CloudPrintCommand("show", query=query, ref=ref)


def _steps(t: str, has_codes: bool, pending: str | None) -> CloudPrintCommand | None:
    """How to print at the machine."""
    if not _rx(t, _HOW + r"|做什麼|做什么|要幹嘛|然後呢|然后呢|之後呢|之后呢|(?<![a-z])what (?:do|should|must) i (?:do|press|push|select|choose|tap|need)|(?<![a-z])where do i (?:enter|type|put|scan)|在哪裡?輸入|在哪里?输入|輸入在哪"):
        return None
    if _rx(t, _PARCEL + r"|多少錢|多少钱|幾元|幾塊|how much|(?<![a-z])(?:cost|costs|price|prices)(?![a-z])|票|繳|缴|領錢|领钱|提款|咖啡|傳真|传真|掃描|扫描|叫車|計程車|點數|点数|儲值|储值|加值|怎麼去|怎么去|怎麼走|怎么走|怎麼到|應徵|加盟|(?<![a-z])(?:tickets?|bills?|coffee|cash|atm|money|"
               r"get to|go to|directions?|fax|top up|franchise|python|java|say|spell|pronounce|translate|write|remind|photocop\w*|recipe)(?![a-z])"):
        return None
    place = rf"{_V}|{_STORE}|{_MACHINE}|現場|店裡|店里|(?<![a-z])(?:the|that|a) (?:machine|kiosk|store|shop|terminal|counter)(?![a-z])|in[\s-]store"
    code = rf"{_STRONG}|{_WEAK}"
    use = (_P_ZH + r"|用|操作|取件|拿|領|领|輸入|输入|按|選|选|步驟|步骤|流程|做什麼|做什么|要幹嘛|然後呢|然后呢|之後呢|之后呢|" + _P_EN +
           r"|(?<![a-z])(?:use|using|pick (?:it |them |this |that |my \w+ )?up|collect|enter|type|press|push|select|choose|tap|do|steps?|instructions?|work|works|scan|get (?:it|my|the) (?:document|file|print|printout|copies|paper)?)(?![a-z])")
    if _rx(t, place):
        if _rx(t, _VS) or _rx(t, _P_ZH + "|" + _P_EN + "|" + code) or (_rx(t, _V) and _rx(t, _MACHINE + r"|machine|kiosk")) or has_codes or pending == "code":
            return CloudPrintCommand("steps") if _rx(re.sub(_V, " ", t, flags=re.I), use) else None
        return None
    if _rx(t, code) and _rx(re.sub(code, " ", t, flags=re.I), use):
        return CloudPrintCommand("steps")
    return None


# --- intent: print ----------------------------------------------------------------------------------------------------
_NO_PRINT_ZH = (r"多少錢|多少钱|多少元|幾元|幾塊|几块|價格|价格|價錢|费用|費用|貴嗎|便宜|為什麼|为什么|哪裡|哪里|哪一家|哪家|附近|最近的|營業|营业|幾點|几点|壞了|坏了|"
                r"不要|別|别(?!人)|不用|不想|不必|不能在|不可以|提醒|待辦|待办|清單|清单|翻譯|翻译|的時候|的时候|如果|聽說|听说|新聞|新闻|"
                r"印(?:了|過|过|好了|完)|列印(?:了|過|过|好了|完)|打印(?:了|過|过|好了|完)|怎麼|怎么|如何|什麼是|什么是")
_NO_PRINT_EN = (r"how much|how many|(?<![a-z])(?:cost|costs|price|prices|cheap|expensive|remind|reminder|to-?do|shopping list|translate|nearby|nearest one|open until|hello world|python|java|"
                r"javascript|statement|function|don't|dont|do not|never|yesterday|last (?:week|month|year|night)|poem|essay|story|why|where|when|who)(?![a-z])|how (?:do|to|does|can) |"
                r"have (?:already |just )?printed|had printed|i (?:already |just )?printed|was printed|were printed|(?<![a-z])(?:he|she|they) |my (?:friend|boss|mom|dad|wife|husband|sister|brother|colleague)(?![a-z])")


def _mask(t: str, known) -> tuple[str, list[str]]:
    """Titles that contain 7-11 -> ¤0¤, then every 7-ELEVEN / ibon word -> §."""
    names: list[str] = []
    for title in sorted((str(x) for x in known or () if _rx(str(x), _V)), key=len, reverse=True):
        k = re.sub(r"\.\w{3,4}$", "", _canon(title))
        pat = r"[\s_./:-]*".join(re.escape(c) for c in k if c not in " _./:-")
        m = re.search(pat, t, re.I) if len(k) > 4 else None
        if m:
            names.append(m.group(0))
            t = t[:m.start()] + f" ¤{chr(97 + len(names) - 1)}¤ " + t[m.end():]
    t = re.sub(rf"{_V}|{_STORE}", " § ", t, flags=re.I)
    t = re.sub(r"§(?:\s*(?:的|the)?\s*§)+", "§", t)
    return re.sub(r"[ \t]+", " ", t).strip(), names


def _print(t: str, known) -> CloudPrintCommand | None:
    m, names = _mask(t, known)
    if "§" not in m or _rx(t, _OTHER_CHAIN):
        return None
    zh = _cjk(re.sub(r"¤.¤", "", m))
    m = normalize_numbers(m)
    tl = m.lower()
    if zh:
        # 印 after 7-11 is heard as 應 or "in"; only believed when a document is named (checked below)
        guess = re.search(r"§\s*(?:去|來)?\s*(?:應(?!該|當|付|用|徵|有)|应(?!该|当|付|用|征|有)|in(?![a-z]))\s*(?=[一-鿿\d¤]|[。.,!]?\s*$)", m, re.I)
        if guess and not _rx(m, _P_ZH):
            m = m[:guess.start()] + "§ 印 " + m[guess.end():]
        else:
            guess = None
        bare = re.sub(_POLITE_ZH, "", re.sub(r"^(?:(?:明天|今天|等一下|等等|待會兒?|晚點|現在|现在|然後|然后|那|好|ok|[\s,])+)", "", m, flags=re.I))
        if _rx(m, _NO_PRINT_ZH) or _rx(bare, r"^(?:他|她|我媽|我爸|我朋友|我同事|我老闆|老師|有人|大家|很多人|加|插入|寫|写|輸入|输入|打上|新增)") \
                or _rx(m, r"印的(?!話)") or _rx(m, r"§\s*(?:的\s*\S{0,4})?(?:可以|能|能不能|可不可以|有沒有|有没有|會|会).{0,12}(?:嗎|吗|呢|什麼|什么|[?？]|$)"):
            return None
        where = rf"(?:的)?(?:\s*(?:{_MACHINE}|門市|门市|那邊|那边|那裡|那里|店裡|店|雲端列印|云端打印))?"
        role = rf"{_PUT}\s*(?:(?:附近|樓下|巷口|旁邊|隔壁)的?\s*)?§{where}(?:那裡|那邊|去|來)?"
        start = rf"^\s*§(?!\s*的){where}"
        sends = _rx(m, rf"(?:送|傳|传|上傳|上传|丟|丢|拿|帶|带)(?:去|到|給|给|至)?\s*§{where}\s*[。.!]?\s*(?:吧|好嗎|好吗|謝謝)?\s*$")
        verb = _rx(m, _P_ZH)
        ok = (verb and (_rx(m, rf"{role}.*?{_P_ZH}") or _rx(m, rf"{_P_ZH}.*?{role}") or _rx(bare, rf"{start}.*?{_P_ZH}")
                        or _rx(m, rf"[^\s的把將将]\s*§(?!\s*的)\s*{_P_ZH}") or _rx(m, rf"{_P_ZH}.+?[\s,]§\s*[。.!]?$"))) or sends
        if not ok:
            return None
        s = re.sub(r"前\s*(\d+)\s*[頁页]", lambda x: f"第1到{x.group(1)}頁" if x.group(1) != "1" else "第1頁", m)
        s = re.sub(r"第\s+(?=\d)", "第", s)
        s = re.sub(r"(?<![第\d])(\d+)\s*(?:到|至|-|~)\s*(\d+)\s*[頁页]", r"第\1到\2頁", s)
        opts, s, _ = _options(s, s.lower())
        s = re.sub(rf"{role}|§{where}", " ", s, flags=re.I)
        ref = _ref(s)
        s = re.sub(_P_ZH, " ", s, flags=re.I)
        s = re.sub(r"(?:送去|送到|傳去|傳到|传到|上傳到?|上传到?|拿去|拿到|帶去|丟到|取件|取貨|去拿|去取|拿|領)\s*(?=$|[\s,。])|(?<![a-z\d])a[34](?![a-z\d])|^\s*(?:ok|好|那)\s*", " ", s, flags=re.I)
        s = re.sub(r"(?:明天|今天|等一下|等等|待會兒?|晚點|現在|现在|馬上|马上|直接|順便|顺便|然後|然后|只要|只|需要|我(?=\s|$)|去(?=\s|$)|來(?=\s|$))", " ", s)
        q = _clean_zh(s) if ref is None else ""
        q = re.sub(r"^(?:要|想|去|來|把|將|用|在|我|先|就)+\s*|\s+(?:要|去|來|用|在|到)+$", "", q).strip(" 的")
        q = re.sub(r"^(?:份|個|个)\s*", "", q)
        if re.fullmatch(rf"(?:{_GENERIC}|它|他|\s)*|(?:這|这|那)(?:個|个|份|些)?(?:{_ZH_DOC}|東西)?", q, re.I):
            ref, q = ref or "this", ""
        if (guess or (sends and not verb)) and not (ref and _rx(m, rf"剛|刚|這|这|{_ZH_DOC}")) and \
                not (q and (_title_in(q, known) or names or _rx(q, rf"(?:{_ZH_DOC_NAMEISH})"))):
            return None
    else:
        if _rx(tl, _NO_PRINT_EN) or _rx(tl, r"^(?:what|who|which|is|are|was|does|do|did|has|will|if|tell me|write|type|insert|add|say|find|search|play|read|explain|describe)(?![a-z])"):
            return None
        lead = re.sub(r"^(?:[\s,]*(?:please|can|could|would|will|may|you|i|we|hey|ok|okay|now|and|then|just|go ahead and|want|would like|i'd|i'll|like|need|have|to|let's|let us|help me|me|so)(?![a-z']))+", "", tl).strip(" ,")
        tail_w = r"(?:'s)?(?:\s+(?:ibon|machines?|kiosks?|stores?|shop|cloud print(?:ing)?|cloud|printers?|service|app|convenience stores?|taiwan))*"
        role = rf"(?<![a-z]){_AT}\s+(?:(?:the|a|an|my|our|any|some|nearest|closest|local|nearby|next)\s+)*§{tail_w}"
        verb = re.search(_P_EN, tl)
        general = not _rx(tl, rf"print\w*(?:\s+(?:out|off))?\s+(?!{_AT}(?![a-z]))\w") and _rx(tl, r"^(?:can|could|may|do|is it possible)(?![a-z])")
        sends = re.search(rf"(?<![a-z])(?:send|upload|submit|take|bring|get|push|forward|transfer|prepare|put)\s+(?!to(?![a-z]))(.+?)\s+(?:over )?(?:to|for|on|at)\s+(?:the |a )?§{tail_w}(?:\s+(?:to|for|and)?\s*print\w*)?(?:\s+(?:it|please|now))?[\s.!?]*$", tl)
        ok = verb and not general and (
            (re.match(_P_EN, lead) and _rx(tl, rf"print.*?{role}")) or re.match(rf"(?:{role}|§{tail_w})[\s,]*(?:to |and |please |can you )*{_P_EN}", lead)
            or _rx(lead, rf"^(?:use|using|go to|with|at|via|through)\s+(?:the |a |my )?§{tail_w}[\s,]+(?:to |and |for |please )*{_P_EN}")
            or (re.match(_P_EN, lead) and _rx(lead, r"\w\s*,?\s*§[\s.!?]*(?:please)?[\s.!?]*$") and not _rx(lead, r"(?:about|for|of|from|called|named|with)\s+(?:the |a )?§"))
            or _rx(tl, rf"(?<![a-z])(?:get|have|need|want|like|make)\s+.+?\s+print(?:ed|out)?(?:\s+out)?\s+(?:.*?){role}"))
        if not ok and not sends:
            return None
        if _rx(tl, r"(?<![a-z])(?:invoice|receipt|letter|email|offer|quote|bill|notice|contract|report|news|article)s?\s+(?:from|about)\s+(?:the )?§"):
            return None            # a document from 7-ELEVEN, not a place to print
        s = re.sub(r"(?:the |only the )?first (\d+) pages?", lambda x: f"pages 1 to {x.group(1)}" if x.group(1) != "1" else "page 1", tl)
        s = re.sub(r"(?:the |only the )?first page(?![a-z])", "page 1", s)
        s = re.sub(r"(?<![a-z])a copy of", "1 copy of", s)
        opts, _, s = _options(s, s)
        s = re.sub(rf"{role}|§{tail_w}", " ", s)
        ref = _ref(s)
        if ref is None and _rx(s, r"(?<![a-z])(?:it|that|them|this)(?![a-z])\s*(?:please|for me|now|out|to|and|,|\.|\s|$)"):
            ref = "this"
        s = re.sub(_P_EN, " ", s)
        s = re.sub(r"^(?:[\s,]*(?:please|can|could|would|will|may|you|i|we|hey|ok|okay|now|and|then|just|go ahead and|want|would like|i'd|i'll|like|need|have|to|let's|help me|me|so|"
                   r"use|using|with|at|via|through|get|send|upload|submit|take|bring|push|forward|transfer|prepare|put|make|go|for|of)(?![a-z']))+", " ", s)
        s = re.sub(r"(?<![a-z])(?:please|for me|right now|now|tomorrow|today|tonight|later|thanks|thank you|and|to|for|at|on|so i can|pick it up|i want|i'd like|a4|a3)(?![a-z])[\s.!?,]*$", " ", s.strip())
        q = _clean_en(s) if ref is None else ""
        if re.fullmatch(r"(?:documents?|files?|docs?|pdfs?|something|stuff|things?|one|some|them|it|that|this|\s)*", q):
            ref, q = ref or "this", ""
        if sends and not verb and not (ref and _rx(tl, rf"(?<![a-z])(?:{_EN_DOC}|this|it|that|uploaded)(?![a-z])")) and not (q and (_title_in(q, known) or names or _rx(q, rf"(?:{_EN_DOC})$"))):
            return None
    for i, name in enumerate(names):
        q = re.sub(rf"\s*¤{chr(97 + i)}¤\s*", name, q)
    if "¤" in q:
        return None
    return CloudPrintCommand("print", query=q or None, ref=None if q else ref or "this", copies=max(1, min(int(opts.get("copies", 1)), 99)),
                             pages=opts.get("pages", ""), color=opts.get("color"))


# --- answers ----------------------------------------------------------------------------------------------------------
_YES = (r"(?:(?:(?:好|我)*(?:同意|接受|可以|繼續|继续|了解|知道了|明白|沒關係|没关系|刪掉|删掉|刪除|删除|刪|删|[\s,])(?:了|吧|啊|喔|它)*)+|(?:yes|yeah|ok|okay|sure|i|we|do|that's|that is|it's|fine|all right|alright|"
        r"agree|agreed|accept|accepted|go on|go ahead|continue|proceed|delete|delete it|remove it|sounds good|good|no problem|with me|,|\s)+)")
_NO = (r"(?:(?:我)?(?:不同意|不接受|不可以|不要刪|不要删|別刪|别删|不刪|不删|不行|不好|先不用|留著|留着|保留)(?:了|吧|喔|它)*|(?:no|nope|i|we|do not|don't|dont|disagree|agree|to that|refuse|keep it|"
       r"delete it|never mind|not|leave it|stop|,|\s)+)")


def _answer(t: str, pending: str, known) -> CloudPrintCommand | None:
    s = re.sub(r"[\s。.!?~,]+$", "", normalize_numbers(t)).strip()
    if pending == "code":
        if re.fullmatch(r"(?:取消|取消列印|取消打印|算了|不印了|不用了|不要印了|不要了|cancel(?: it| that| the print)?|never ?mind|forget it|i don't want to print(?: it)?(?: anymore)?)(?:吧|啦|了)?", s, re.I):
            return CloudPrintCommand("cancel")
        return None
    if re.fullmatch(_NO, s, re.I) and _rx(s, r"不|別|别|留|no|don't|dont|disagree|refuse|keep|leave|stop|never"):
        return CloudPrintCommand("cancel")
    d = _pending_reply(s, s.lower())
    if d is not None and not (d.op == "pick" and (d.index or 0) > 99):
        if d.op == "pick" and pending != "choose":
            return None
        return CloudPrintCommand(d.op, index=d.index)
    if pending in ("consent", "delete") and re.fullmatch(_YES, s, re.I) and not _rx(s, r"(?<![a-z])(?:no|not|don't)(?! problem)(?![a-z])"):
        return CloudPrintCommand("confirm")
    if pending == "choose":
        m = re.fullmatch(r"(?:我要|我選|我选|選|选|要|就|印|用|the|number|option|i want|i choose|i'll take|take|print|\s)*(?:第)?\s*(\d{1,2})\s*(?:號|号|個|个|份|項|项|st|nd|rd|th)?\s*(?:那個|那个|那份|one|please|吧|好了|\s)*", s, re.I)
        if m:
            return CloudPrintCommand("pick", index=int(m.group(1)))
        m = re.fullmatch(r"(?:i want |i choose |i'll take |take |print |no,? )*(?:the )?(first|second|third|fourth|fifth|last)(?: (?:one|1|file|document))?(?: please)?", s, re.I)
        if m:
            return CloudPrintCommand("pick", index={"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "last": -1}[m.group(1).lower()])
        if _rx(s, r"^(?:我要|選|就)?(?:最後|最后|最下面)(?:面)?(?:的|那|一|1)*(?:個|个|份)?"):
            return CloudPrintCommand("pick", index=-1)
        if len(s) <= 40 and not _rx(s, rf"{_V}|{_P_ZH}|{_P_EN}|打開|摘要|open|summar|[?？嗎吗]"):
            q = re.sub(r"我要|我選|我选|選|选|就|那個|那个|那份|這個|这个|的|吧|(?<![a-z])(?:the|one|i want|i'll take|please)(?![a-z])", " ", s, flags=re.I).strip()
            n = normalize(q)
            if len(n) >= 2 and any(n in normalize(str(x)) or normalize(str(x)) in n for x in known or ()):
                return CloudPrintCommand("pick", query=q if _cjk(q) else q.lower())
    return None


def parse_cloudprint(text: str, pending: str | None = None, known=(), has_codes: bool = False, waiting: bool = False) -> CloudPrintCommand | None:
    """The 7-ELEVEN command in a user utterance, or None. confirm/cancel/pick and digits alone only while `pending`;
    `waiting`: a prepared document still waits for its code, so "the code is ..." is enough."""
    if not text or len(text) > 200:
        return None
    t = _canon(_unstray(text))
    if pending:
        cmd = _answer(t, pending, known)
        if cmd is not None:
            return cmd
    return (_code(_canon(text), pending, waiting, known) or _steps(t, has_codes, pending) or _about_codes(t, known, has_codes, pending)
            or _print(t, known))


# --- executor ---------------------------------------------------------------------------------------------------------
_ERRORS = {     # backend codes -> honest lines (zh, en)
    "not_found": ("找不到這份文件了，可能已經刪除。", "I can't find that document any more. It may have been deleted."),
    "not_printable": ("這份文件沒辦法轉成可以列印的 PDF，所以還沒準備好。", "I couldn't turn that document into a printable PDF, so nothing is ready."),
    "too_large": ("這份文件壓縮後還是超過 7-ELEVEN 的 15 MB 上限，沒辦法準備。可以試試只印幾頁。",
                  "Even compressed, that document is over 7-ELEVEN's 15 MB limit, so I couldn't prepare it. You could try fewer pages."),
    "bad_code": ("取件編號應該是 6 到 10 個數字或英文字母，我聽到的是 {n} 個，所以沒有記下來。請再說一次，或在卡片上輸入。",
                 "A pickup code has 6 to 10 digits or letters, but I got {n}, so I didn't save it. Please say it again or type it on the card."),
    "": ("現在沒辦法準備這份文件，請稍後再試。", "I couldn't prepare that document right now. Please try again later."),
}
_ASK_CODE = ("請把 7-ELEVEN 網頁上的取件編號唸給我聽，或在卡片上輸入。", "Please read me the pickup code from 7-ELEVEN's page, or type it on the card.")


class CloudPrintExecutor:
    def __init__(self, cloudprint, docs_store, ttl: float = PENDING_TTL, clock=time.monotonic, wall=time.time):
        self.cp = cloudprint
        self._docs = docs_store if callable(docs_store) else lambda: docs_store
        self.ttl = ttl
        self.clock = clock            # the clock of DocsExecutor and OfficeVoice: which question is newer
        self.wall = wall              # epoch seconds, like the backend's job["created"]
        self._pending: dict[str, dict] = {}   # user -> {"kind": consent|choose|delete, "at", "expires", ...}
        self._parts: dict[str, dict] = {}     # user -> a job of several files: {"job", "n", "got"}: one code each
        self._told: dict[str, dict] = {}      # user -> {"id", "at"}: the code read back last, for "no, it's ..."
        self._dropped: dict[str, str] = {}    # user -> job id the user cancelled: digits alone are not its code any more

    # state ----------------------------------------------------------------------------------------------------------
    def question(self, user: str) -> dict | None:
        """The open yes/no or which-one question."""
        p = self._pending.get(user)
        if p and (p["expires"] < self.clock() or (p["kind"] == "consent" and self._has_consent(user))):   # agreed on the card
            p = self._pending.pop(user, None) and None
        return p

    def drop_question(self, user: str) -> None:
        """Another command or question came: a later "yes" must not answer ours."""
        self._pending.pop(user, None)

    def _ask(self, user: str, kind: str, **p) -> None:
        now = self.clock()
        self._pending[user] = {**p, "kind": kind, "at": now, "expires": now + self.ttl}

    def _has_consent(self, user: str) -> bool:
        try:
            return bool(self.cp.has_consent(user))
        except Exception:  # noqa: BLE001 - unreadable: ask (again)
            return False

    def _waiting(self, user: str) -> dict | None:
        """The prepared document that still waits for a code."""
        part = self._parts.get(user)
        if part:
            job = self.cp.job(user, part["job"])
            if job:
                return job
            self._parts.pop(user, None)
        return self.cp.waiting_job(user)

    def match(self, user: str, text: str, known=(), others=()) -> CloudPrintCommand | None:
        """parse_cloudprint() with this user's state. others: times (same clock) of other open questions (print, office
        edit): a "yes" belongs to the newest one."""
        q = self.question(user)
        try:
            job, codes = self._waiting(user), bool(self.cp.codes(user))
        except Exception as e:  # noqa: BLE001 - broken storage must not break normal chat turns
            log.error("cloudprint state unavailable: %s", type(e).__name__)
            job, codes = None, False
        told = self._told.get(user)
        bare = (job is not None and self._dropped.get(user) != job["id"] and self.wall() - float(job.get("created", 0)) < BARE_CODE_S) or \
            (told is not None and self.wall() - told["at"] < FIX_S)
        kinds = [k for k in (q["kind"] if q else None, "code" if bare else None) if k] or [None]
        for k in kinds:     # an open question first; digits alone still count while a question is open
            cmd = parse_cloudprint(text, pending=k, known=known, has_codes=codes, waiting=job is not None)
            if cmd is not None:
                break
        if cmd is not None and cmd.op in ("confirm", "cancel", "pick") and any(
                t is not None and t > (q["at"] if q and k != "code" else float("-inf")) for t in others):
            return None
        return cmd

    # helpers --------------------------------------------------------------------------------------------------------
    @staticmethod
    def _res(lang, pair, action=None, **data) -> CommandResult:
        return CommandResult("cloudprint", pair[0 if lang == "zh" else 1], {"type": "cloudprint", **(action or {"op": "none"})}, data)

    def _error(self, lang, e, n: int = 0) -> CommandResult:
        code = getattr(e, "code", "") if type(e).__name__ in ("CloudPrintError", "DocError") else ""
        if not code:
            log.error("cloudprint: %s", type(e).__name__)
        pair = _ERRORS.get(code, _ERRORS[""])
        return self._res(lang, tuple(x.format(n=n) if "{n}" in x else x for x in pair),
                         {"op": "ask_code"} if code == "bad_code" else None, error=code or "failed")

    def _until(self, code: dict, lang: str) -> str:
        t = dt.datetime.fromtimestamp(float(code["expires"]), ZoneInfo(DEFAULT_ZONE))
        return f"{fmt_date(t.date(), lang)}{fmt_time(t, lang)}" if lang == "zh" else f"{fmt_date(t.date(), lang)}, {fmt_time(t, lang)}"

    @staticmethod
    def _spell(code: str, lang: str) -> str:
        return ("、" if lang == "zh" else ", ").join(code)

    @staticmethod
    def _title(x: dict | None, lang: str) -> str:
        t = (x or {}).get("title") or ""
        return (f"『{t}』的" if lang == "zh" else f" for “{t}”") if t else ""

    # run ------------------------------------------------------------------------------------------------------------
    async def run(self, cmd: CloudPrintCommand, lang: str, user: str, **kw) -> CommandResult:
        result = None
        async for ev in self.steps(cmd, lang, user, **kw):
            result = ev
        return result

    async def steps(self, cmd: CloudPrintCommand, lang: str, user: str, open_doc: dict | None = None, save_open=None):
        """Events for the page (dicts, e.g. "preparing"), then the CommandResult. open_doc: the open editor card
        {"app", "file_id"}; save_open(open_doc): async iterator of events, then an object with .doc and .error (C0)."""
        lang = "zh" if lang in ("zh", "nan") else "en"
        try:
            if cmd.op == "print":
                cmd, found = replace(cmd), None
            elif cmd.op in ("confirm", "cancel", "pick"):
                q = self.question(user)
                res = await self._reply(cmd, q, lang, user)
                if isinstance(res, CommandResult):
                    yield res
                    return
                cmd, found, open_doc = res     # the request that waited for this answer
            else:
                yield await getattr(self, "_" + cmd.op)(cmd, lang, user)
                return
            async for ev in self._print(cmd, found, lang, user, open_doc, save_open):
                yield ev
        except Exception as e:  # noqa: BLE001 - CloudPrintError/DocError carry a code; anything else: a short honest line
            yield self._error(lang, e)

    # print ------------------------------------------------------------------------------------------------------------
    async def _print(self, cmd, found, lang, user, open_doc, save_open):
        if not await asyncio.to_thread(self._has_consent, user):
            self._ask(user, "consent", cmd=cmd, found=found, open_doc=open_doc)
            yield self._res(lang, (
                "第一次使用前先說明：檔案由你自己上傳到 7-ELEVEN 的伺服器，最多保留 72 小時，知道取件編號的人都可以列印或下載。你同意嗎？",
                "Before the first time: you upload the file yourself to 7-ELEVEN's servers. It stays there for up to 72 hours, and anyone "
                "with the code can print or download it. Do you agree?"), {"op": "consent"})
            return
        store = self._docs()
        if found is None and cmd.ref == "this" and open_doc is not None and save_open is not None:
            saved = None
            async for ev in save_open(open_doc):     # the page saves the open document, the copy goes to the library
                if isinstance(ev, dict):
                    yield ev
                else:
                    saved = ev
            found = getattr(saved, "doc", None)
            if found is None:
                yield self._res(lang, ("打開的文件還沒有存好，所以沒有準備列印檔。請再試一次，或先說「儲存到文件庫」。",
                                       "The open document isn't saved yet, so I didn't prepare it. Please try again, or say “save to my documents” first."),
                                error=getattr(saved, "error", None) or "not_saved")
                return
        if found is None:
            how, found = await asyncio.to_thread(self._find, store, cmd, user)
            if how == "choose":
                self._ask(user, "choose", cmd=cmd, candidates=found, what="print", open_doc=open_doc)
                names = ("、" if lang == "zh" else "; ").join(f"{i}. {_attr(d, 'title', '')}" for i, d in enumerate(found, 1))
                yield self._res(lang, (f"找到 {len(found)} 個文件：{names}。要印第幾個？", f"I found {len(found)} documents: {names}. Which one?"),
                                {"op": "choose", "candidates": [_meta(d) for d in found]})
                return
            if how == "empty":
                yield CommandResult("cloudprint", "你的文件庫裡還沒有文件，可以先上傳一個。" if lang == "zh" else
                                    "There are no documents in your library yet. You can upload one first.", {"type": "docs", "op": "list", "q": ""})
                return
            if how != "one":
                yield CommandResult("cloudprint", f"找不到叫『{cmd.query}』的文件，這是你的文件清單。要印哪一個？" if lang == "zh" else
                                    f"I couldn't find a document called “{cmd.query}”. Here are your documents. Which one should I prepare?",
                                    {"type": "docs", "op": "list", "q": ""})
                return
        title, did = _attr(found, "title", ""), _attr(found, "id")
        yield self._res(lang, ("", ""), {"op": "preparing", "title": title}).to_event()
        job = await asyncio.to_thread(lambda: self.cp.prepare(user, did, color=cmd.color, copies=cmd.copies, pages=cmd.pages))
        try:
            await asyncio.to_thread(store.touch, user, did)
        except Exception:  # noqa: BLE001 - only the "last used" time
            pass
        self._parts.pop(user, None)
        self._told.pop(user, None)
        self._dropped.pop(user, None)
        if len(job.get("files") or ()) > 1:
            self._parts[user] = {"job": job["id"], "n": len(job["files"]), "got": 0}
        yield self._res(lang, self._guide(job, title), {"op": "guide", "job": job})

    @staticmethod
    def _find(store, cmd, user):
        """("one", doc) | ("choose", [docs]) | ("none", None) | ("empty", None)"""
        if cmd.ref or not cmd.query:
            d = store.last_upload(user) if cmd.ref == "last" else store.focus(user)
            return ("one", d) if d is not None else ("empty", None)
        docs = store.list(user)
        if not docs:
            return "empty", None
        how, cands = decide(match_docs(cmd.query, docs))
        return how, (cands[0] if how == "one" else cands if how == "choose" else None)

    @staticmethod
    def _guide(job: dict, title: str) -> tuple[str, str]:
        pages, n, cost, copies = int(job.get("pages") or 0), len(job.get("files") or ()), job.get("cost") or {}, int(job.get("copies") or 1)
        color = job.get("color")
        bw, col = cost.get("bw"), cost.get("color")
        zh, en = f"『{title}』準備好了", f"“{title}” is ready"
        if pages:
            zh, en = zh + f"，共 {pages} 頁", en + f": {pages} page{'' if pages == 1 else 's'}"
            if copies > 1:
                zh, en = zh + f"、{copies} 份", en + f", {copies} copies"
        if bw is not None and col is not None:
            if color is None:
                zh, en = zh + f"，黑白大約 {bw} 元，彩色大約 {col} 元", en + f", about NT${bw} in black and white or NT${col} in colour"
            else:
                zh = zh + (f"，彩色大約 {col} 元" if color else f"，黑白大約 {bw} 元")
                en = en + (f", about NT${col} in colour" if color else f", about NT${bw} in black and white")
        zh, en = zh + "。", en + ". "
        if "confidential" in (job.get("warnings") or ()):
            zh += "注意，這份文件看起來是機密文件，知道取件編號的人都能下載，請先確認可以上傳。"
            en += "Careful: this document looks confidential, and anyone with the code can download it. "
        if n > 1:
            zh += f"檔案太大，分成 {n} 個，請在 7-ELEVEN 的網頁分 {n} 次自己上傳，每個檔案有自己的取件編號，再一個一個告訴我。"
            en += f"It was too big, so it is {n} files: upload them yourself one at a time on 7-ELEVEN's page. Each gets its own pickup code; tell me each one."
        else:
            zh += "請從卡片下載檔案，到 7-ELEVEN 的網頁自己上傳，再把取件編號告訴我。"
            en += "Download it from the card, upload it yourself on 7-ELEVEN's page, then tell me the pickup code."
        return zh, en

    # answers ----------------------------------------------------------------------------------------------------------
    async def _reply(self, cmd, q, lang, user):
        """A CommandResult, or (cmd, doc, open_doc): go on with the request that waited."""
        if q is None:
            if cmd.op == "cancel":      # after the guide card: digits alone are no longer taken as its code
                job = self.cp.waiting_job(user)
                if job:
                    self._dropped[user] = job["id"]
                self._parts.pop(user, None)
                return self._res(lang, ("好，先不印了。", "OK, we'll leave it."))
            return self._res(lang, ("目前沒有等待確認的事。", "There's nothing waiting for an answer."))
        kind = q["kind"]
        if cmd.op == "cancel":
            self._pending.pop(user, None)
            return self._res(lang, {"consent": ("好，那就不用 7-ELEVEN 列印，檔案沒有交給任何人。", "OK, no 7-ELEVEN printing then. The file stays here."),
                                    "delete": ("好，取件編號留著。", "OK, I'll keep the code.")}.get(kind, ("好，取消了。", "OK, cancelled.")))
        if kind == "choose":
            cands = q["candidates"]
            if cmd.op == "confirm":
                return self._res(lang, ("請說第幾個，例如「第二個」。", "Please say which one, for example “the second one”."))
            if cmd.query:
                how, hit = decide(match_docs(cmd.query, cands))
                i = cands.index(hit[0]) + 1 if how == "one" else 0
            else:
                i = len(cands) if cmd.index == -1 else cmd.index or 0
            if not 1 <= i <= len(cands):
                return self._res(lang, (f"請說 1 到 {len(cands)} 之間的號碼。", f"Please say a number from 1 to {len(cands)}."))
            self._pending.pop(user, None)
            if q["what"] == "delete":
                return self._ask_delete(cands[i - 1], lang, user)
            return q["cmd"], cands[i - 1], q.get("open_doc")
        if cmd.op == "pick":
            return self._res(lang, ("請說「好」或「不要」。", "Please say yes or no."))
        self._pending.pop(user, None)
        if kind == "delete":
            gone = await asyncio.to_thread(self.cp.delete_code, user, q["code"]["id"])
            if not gone:
                return self._res(lang, ("這個取件編號已經不在了。", "That code is already gone."), {"op": "deleted", "id": q["code"]["id"]})
            return self._res(lang, ("我這裡的取件編號刪除了。如果檔案已經在 7-ELEVEN，會在到期後由他們刪除。",
                                    "I deleted the code here. If the file is at 7-ELEVEN, they remove it when it expires."), {"op": "deleted", "id": q["code"]["id"]})
        await asyncio.to_thread(self.cp.give_consent, user)
        return q["cmd"], q.get("found"), q.get("open_doc")

    # codes ------------------------------------------------------------------------------------------------------------
    async def _code(self, cmd, lang, user):
        job = await asyncio.to_thread(self._waiting, user)
        if not cmd.code:
            return self._res(lang, _ASK_CODE, {"op": "ask_code"})
        told, part = self._told.get(user), self._parts.get(user)
        fix = told and (cmd.change or (job is None and self.wall() - told["at"] < FIX_S))
        try:
            if fix and await asyncio.to_thread(self.cp.code, user, told["id"]):
                code = await asyncio.to_thread(self.cp.change_code, user, told["id"], cmd.code)
                part = None
            else:
                code = await asyncio.to_thread(lambda: self.cp.add_code(user, cmd.code, job_id=job["id"] if job else None, source="spoken"))
        except Exception as e:  # noqa: BLE001
            if getattr(e, "code", "") == "bad_code":
                return self._error(lang, e, len(cmd.code))
            raise
        self._told[user] = {"id": code["id"], "at": self.wall()}
        zh = f"記下來了，{self._title(code, 'zh')}取件編號是 {self._spell(code['code'], 'zh')}。請和 7-ELEVEN 網頁上的核對一下。"
        en = f"Saved. The pickup code{self._title(code, 'en')} is {self._spell(code['code'], 'en')}. Please compare it with 7-ELEVEN's page."
        if code.get("check"):
            n = len(code["code"])
            zh += f"通常是 10 位數字，這個是 {n} 個字，請特別注意。"
            en += f" These codes usually have 10 digits and this one has {n} characters, so please check it carefully."
        if part and not fix:
            part["got"] += 1
            if part["got"] < part["n"]:
                zh += f"還有 {part['n'] - part['got']} 個檔案的取件編號，上傳後再告訴我。"
                en += f" {part['n'] - part['got']} more to go: tell me the next code after you upload the next file."
            else:
                self._parts.pop(user, None)
        return self._res(lang, (zh, en), {"op": "code", "code": code})

    def _pick_codes(self, cmd, user) -> list[dict]:
        codes = self.cp.codes(user)
        if cmd.query:
            return decide(match_docs(cmd.query, codes))[1]
        if cmd.ref and codes:
            d = self._docs().last_upload(user) if cmd.ref == "last" else self._docs().focus(user)
            return [c for c in codes if d is not None and c.get("doc_id") == _attr(d, "id")] or codes[:1]
        return codes

    async def _none(self, cmd, lang, user):
        job = await asyncio.to_thread(self._waiting, user)
        if cmd.query and await asyncio.to_thread(self.cp.codes, user):
            return self._res(lang, (f"我這裡沒有『{cmd.query}』的取件編號。", f"I have no pickup code for “{cmd.query}”."))
        if job:
            return self._res(lang, (f"{self._title(job, 'zh')}取件編號還沒有告訴我。上傳後 7-ELEVEN 的網頁會顯示，請唸給我聽。",
                                    f"You haven't told me the pickup code{self._title(job, 'en')} yet. 7-ELEVEN's page shows it after you upload the file; read it to me."),
                             {"op": "ask_code"})
        return self._res(lang, ("目前沒有有效的取件編號。", "There are no valid pickup codes right now."))

    async def _list(self, cmd, lang, user):
        codes = await asyncio.to_thread(self.cp.codes, user)
        if not codes:
            return await self._none(cmd, lang, user)
        names = [c.get("title") or ("沒有名稱" if lang == "zh" else "no title") for c in codes]
        if len(codes) == 1:
            return self._res(lang, (f"你有 1 個取件編號：{self._title(codes[0], 'zh')}{self._spell(codes[0]['code'], 'zh')}，大約到{self._until(codes[0], 'zh')}。",
                                    f"You have one pickup code{self._title(codes[0], 'en')}: {self._spell(codes[0]['code'], 'en')}, valid until about {self._until(codes[0], 'en')}."),
                             {"op": "list", "codes": codes})
        return self._res(lang, (f"你有 {len(codes)} 個取件編號：{'、'.join(names)}。", f"You have {len(codes)} pickup codes: {', '.join(names)}."),
                         {"op": "list", "codes": codes})

    async def _show(self, cmd, lang, user):
        hits = await asyncio.to_thread(self._pick_codes, cmd, user)
        if not hits:
            return await self._none(cmd, lang, user)
        if len(hits) > 1:
            return await self._list(replace(cmd, query=None), lang, user)
        c = hits[0]
        return self._res(lang, (f"{self._title(c, 'zh')}取件編號是 {self._spell(c['code'], 'zh')}，大約到{self._until(c, 'zh')}。",
                                f"The pickup code{self._title(c, 'en')} is {self._spell(c['code'], 'en')}, valid until about {self._until(c, 'en')}."),
                         {"op": "code", "code": c})

    async def _show_qr(self, cmd, lang, user):
        hits = await asyncio.to_thread(self._pick_codes, cmd, user)
        if not hits:
            return await self._none(cmd, lang, user)
        with_qr = [c for c in hits if c.get("has_qr")]
        c = (with_qr or hits)[0]
        if not with_qr:
            return self._res(lang, ("我沒有這個 QR code，因為只有 7-ELEVEN 的網頁會顯示。你可以把那張圖片加到卡片上，或在機器上直接輸入取件編號。",
                                    "I don't have that QR code: only 7-ELEVEN's page shows it. You can add its picture to the card, or just type the pickup code at the machine."),
                             {"op": "code", "code": c})
        return self._res(lang, (f"這是{self._title(c, 'zh')} QR code。", f"Here is the QR code{self._title(c, 'en')}."), {"op": "code", "code": c, "qr": True})

    async def _delete(self, cmd, lang, user):
        hits = await asyncio.to_thread(self._pick_codes, cmd, user)
        if not hits:
            return await self._none(cmd, lang, user)
        if len(hits) == 1:
            return self._ask_delete(hits[0], lang, user)
        self._ask(user, "choose", cmd=cmd, candidates=hits, what="delete")
        names = ("、" if lang == "zh" else "; ").join(f"{i}. {c.get('title') or c['code']}" for i, c in enumerate(hits, 1))
        return self._res(lang, (f"有 {len(hits)} 個取件編號：{names}。要刪除第幾個？", f"There are {len(hits)} pickup codes: {names}. Which one should I delete?"),
                         {"op": "list", "codes": hits})

    def _ask_delete(self, code, lang, user) -> CommandResult:
        self._ask(user, "delete", code=code)
        return self._res(lang, (f"要刪除{self._title(code, 'zh')}取件編號 {self._spell(code['code'], 'zh')} 嗎？刪除後我就不會再提醒你。",
                                f"Delete the pickup code{self._title(code, 'en')}, {self._spell(code['code'], 'en')}? I won't remind you about it any more."),
                         {"op": "delete_confirm", "code": code})

    async def _steps(self, cmd, lang, user):
        return self._res(lang, ("在 ibon 機器首頁左上角選「代碼輸入／掃描」，輸入取件編號或掃 QR code，選紙張、顏色和份數，列印後到櫃台付款。",
                                "On the ibon home screen, top left, choose code input or scan. Enter the pickup code or scan the QR code, choose paper, colour and copies, "
                                "print, and pay at the counter."), {"op": "steps"})
