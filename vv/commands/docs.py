"""Document voice commands (contract C2): print, open, list, summarize, ask, printer status, delete all.

    cmd = parse_docs(text, pending=bool, known=titles)   # rules only; None -> not a document command
    ex = DocsExecutor(store, qa=None)                    # store: vv.docs.DocStore (C1); qa: vv.docqa.DocQA (C5)
    result = await ex.run(cmd, lang, user, printer=None) # -> CommandResult(kind "docs")

Every print (and "delete all my documents") waits for a spoken or tapped "yes": the pending state is kept per user
for PENDING_TTL seconds. Numbers, pages and copies are parsed by code. The model never picks a file
(docs_match.py). The server never prints: print_go hands a one-time job to the page / desktop app.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass

from .docs_match import decide, match_docs, normalize
from .executors import CommandResult
from .numbers import normalize_numbers

__all__ = ["DocCommand", "DocsExecutor", "match_docs", "parse_docs"]

PENDING_TTL = 90.0


@dataclass
class DocCommand:
    op: str                       # print|open|list|summarize|ask|printer_status|confirm|cancel|delete_all|pick
    query: str | None = None      # spoken document name
    ref: str | None = None        # "last" (just uploaded) | "this" (focus) | None
    copies: int = 1
    pages: str = ""               # "3-5", "2", "" = all
    duplex: str | None = None     # simplex|long|short; None = printer default
    color: bool | None = None     # None = printer default
    question: str | None = None
    index: int | None = None      # op "pick": 1-based choice after a numbered list


# --- vocabulary ---------------------------------------------------------------------------------------------------
_ZH_DOC = r"文件|文檔|文档|檔案|档案|檔|档|合約|合约|合同|報告|报告|PDF|pdf|簡報|简报|資料|资料"
_ZH_DOC_NAMEISH = (r"報|报|約|约|合約|合约|合同|書|书|單|单|表|記錄|记录|紀錄|纪录|計畫|計劃|计划|企劃|企划|簡報|简报|手冊|手册|"
                   r"履歷|履历|收據|收据|發票|发票|議程|议程|文件|檔案|档案|PDF|pdf|資料|资料")
_EN_DOC = r"documents?|docs?|files?|pdfs?|reports?|contracts?|invoices?|budgets?|notes|proposals?|plans?|brochures?|" \
          r"agendas?|manuals?|receipts?|slides|presentations?|spreadsheets?|minutes|resumes?|quotes?|quotations?|letters?|forms?"
_LAST_ZH = r"(?:剛剛|剛才|刚刚|刚才|最近|最後|最后|剛|刚)(?:才)?(?:上傳|上传|傳|传)(?:的|上來的|上来的)?(?:那個|那个|那份|這個|这个)?(?:" + _ZH_DOC + r")?"
_LAST_EN = r"(?:the |that |my )?(?:file|document|doc|pdf|one|thing)?\s*(?:that )?i (?:just |last )?uploaded|(?:the |my )?(?:last|latest|newest|most recent) (?:upload|uploaded (?:file|document)|file|document)|what i just uploaded"
_GEN_DOC = r"文件|文檔|文档|檔案|档案|檔|档|document|file|doc|pdf"
_THIS_ZH = r"這個|这个|這份|这份|這|这|此"
_THIS_EN = r"\b(?:this|that|it)\b"
_POLITE_ZH = r"^(?:我想要|我想|我要|請你?|请你?|幫我|帮我|麻煩你?|麻烦你?|可以|可不可以|能不能|你可以|你能|替我|給我|给我|那就)*"
_POLITE_EN = r"^(?:(?:please|can you|could you|would you|will you|hey|ok|okay|now|and|then|just|go ahead and|i want to|i'd like to|i would like to)\s+)*"

_ORD_EN = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "last": -1}


def _has(t: str, pat: str) -> bool:
    return re.search(pat, t) is not None


# --- options: copies, pages, duplex, colour ---------------------------------------------------------------------------
def _options(t: str, tl: str) -> tuple[dict, str, str]:
    """(opts, t, tl) with the option phrases removed from both strings."""
    o: dict = {}
    pats_zh: list[str] = []
    pats_en: list[str] = []
    m = re.search(r"第\s*(\d+)\s*(?:頁|页)?\s*(?:到|至|-|~|－|—)\s*第?\s*(\d+)\s*(?:頁|页)", t)
    if m:
        o["pages"] = f"{m.group(1)}-{m.group(2)}"
        pats_zh.append(re.escape(m.group(0)))
    else:
        m = re.search(r"第\s*(\d+)\s*(?:頁|页)", t)
        if m:
            o["pages"] = m.group(1)
            pats_zh.append(re.escape(m.group(0)))
    m = re.search(r"\bpages?\s+(\d+)\s*(?:to|-|through|thru|until)\s*(\d+)(?:\s+of)?", tl)
    if m:
        o["pages"] = f"{m.group(1)}-{m.group(2)}"
        pats_en.append(re.escape(m.group(0)))
    else:
        m = re.search(r"\bpage\s+(\d+)(?:\s+of)?", tl)
        if m:
            o["pages"] = m.group(1)
            pats_en.append(re.escape(m.group(0)))
    m = re.search(r"(\d+)\s*(?:份|張|张|本|套)", t)
    if m:
        o["copies"] = int(m.group(1))
        pats_zh.append(re.escape(m.group(0)))
    m = re.search(r"\b(\d+)\s*(?:copies|copy|times)(?:\s+of)?\b", tl) or re.search(r"\bcopies\s*:?\s*(\d+)", tl)
    if m:
        o["copies"] = int(m.group(1))
        pats_en.append(re.escape(m.group(0)))
    if _has(t, r"雙面|双面"):
        o["duplex"] = "short" if _has(t, r"短邊|短边|橫|横") else "long"
        pats_zh.append(r"(?:長邊|长边|短邊|短边)?(?:雙面|双面)")
    elif _has(t, r"單面|单面"):
        o["duplex"] = "simplex"
        pats_zh.append(r"(?:單面|单面)")
    if _has(tl, r"double[- ]sided|two[- ]sided|duplex|both sides"):
        o["duplex"] = "short" if _has(tl, r"short edge") else "long"
        pats_en.append(r"(?:,\s*)?(?:on )?(?:double|two)[- ]sided|duplex|on both sides|both sides|(?:on the )?(?:short|long) edge")
    elif _has(tl, r"single[- ]sided|one[- ]sided|simplex"):
        o["duplex"] = "simplex"
        pats_en.append(r"(?:,\s*)?(?:single|one)[- ]sided|simplex")
    if _has(t, r"黑白|灰階|灰阶"):
        o["color"] = False
        pats_zh.append(r"黑白|灰階|灰阶")
    elif _has(t, r"彩色"):
        o["color"] = True
        pats_zh.append(r"彩色")
    if _has(tl, r"black and white|black & white|b&w|gr[ae]yscale|monochrome"):
        o["color"] = False
        pats_en.append(r"(?:in )?(?:black and white|black & white|b&w|gr[ae]yscale|monochrome)")
    elif _has(tl, r"\bin colou?r\b|\bcolou?r\b"):
        o["color"] = True
        pats_en.append(r"(?:in )?(?:full )?colou?r")
    for p in pats_zh:
        t = re.sub(p, " ", t)
        tl = re.sub(p, " ", tl)
    for p in pats_en:
        tl = re.sub(p, " ", tl)
        t = re.sub(p, " ", t, flags=re.IGNORECASE)
    return o, t, tl


def _clean_zh(q: str) -> str:
    q = re.sub(_POLITE_ZH, "", q.strip())
    q = re.sub(r"^(?:把|將|将|幫|帮)", "", q)
    q = re.sub(r"(?:列印|打印|印出來|印出来|印出|印一下|印)(?:出來|出来|一下)?", " ", q)
    q = re.sub(r"(?:一下|給我|给我|吧|嗎|吗|呢|喔|哦|啊|好嗎|好吗|謝謝|谢谢)", " ", q)
    q = re.sub(r"[，。,.!?！？、\s]+", " ", q).strip()
    q = re.sub(r"^(?:我的|那個|那个|那份)", "", q)
    if len(q) > 3:
        q = re.sub(r"的(?:文件|檔案|档案|檔|档)$", "", q)
    return q.strip(" 的")


def _clean_en(q: str) -> str:
    q = re.sub(_POLITE_EN, "", q.strip())
    q = re.sub(r"\b(?:please|for me|now|out|thanks|thank you)\b", " ", q)
    q = re.sub(r"[,.!?;]+", " ", q)
    q = re.sub(r"^\s*(?:of\s+)?(?:the|my|our|a|an)\s+", "", q.strip())
    q = re.sub(r"\s+(?:document|file|doc|pdf)$", "", q.strip()) if len(q.split()) > 1 else q
    return re.sub(r"\s+", " ", q).strip()


def _target(t: str, tl: str, q_zh: str, q_en: str) -> tuple[str | None, str | None]:
    """(ref, query) of a document mention."""
    if _has(t, _LAST_ZH) or _has(tl, _LAST_EN):
        return "last", None
    q = q_zh if re.search(r"[一-鿿]", t) else q_en
    q = re.sub(r"^(?:the )?(?:last|latest) (?:one|upload)$", "", q)
    if not q or re.fullmatch(r"(?:" + _THIS_ZH + r")(?:" + _ZH_DOC + r"|個|个|份|一份|一個)?", q) or \
            re.fullmatch(r"(?:this|that|it)(?: (?:" + _EN_DOC + r"|one))?", q) or re.fullmatch(_GEN_DOC, q):
        return "this", None
    q = re.sub(r"^(?:" + _THIS_ZH + r")(?:份|個|个|張|张|篇|本)?", "", q) if re.search(r"[一-鿿]", q) else re.sub(r"^(?:this|that) ", "", q)
    return None, q.strip() or None


# --- intents ----------------------------------------------------------------------------------------------------------
def _print(t: str, tl: str) -> DocCommand | None:
    en = re.match(_POLITE_EN + r"print\b(?!er|ing|ed)", tl)
    if en and _has(tl, r"hello world|\bin (?:python|java|c\+\+|javascript)\b|\bstatement\b|\bfunction\b"):
        return None
    zh = False
    if re.search(r"[一-鿿]", t):
        if _has(t, r"印表機|印表机|列印機|列印机|打印機|打印机|印象|印度|印尼|印章|印刷廠|影印店|列印出來的|印出來的東西"):
            return None
        zh = _has(t, _POLITE_ZH + r"(?:把|將|将)?.{0,24}?(?:列印|打印|印出來|印出来|印出|印一下|印(?=[\d第這这兩两個个份彩黑雙双單单那]|$|吧|嗎|吗|，|。))") and \
            (re.match(_POLITE_ZH + r"(?:把|將|将|\S{0,4}(?:列印|打印|印))", t) is not None
             or _has(t, r"^(?:彩色|黑白|雙面|双面|單面|单面)") or _has(t, r"^(?:列印|打印|印)"))
        zh = zh or re.match(_POLITE_ZH + r"(?:列印|打印|印)(?!象|度|尼|章|表|刷|的|過|过|了)\S", t) is not None
    if not en and not zh:
        return None
    opts, t2, tl2 = _options(t, tl)
    if en:
        q = re.sub(_POLITE_EN + r"print\b", "", tl2.strip())
        ref, query = _target(t, tl, "", _clean_en(q))
    else:
        ref, query = _target(t, tl, _clean_zh(t2), "")
    if ref is None and not query:
        ref = "this"
    return DocCommand("print", query=query, ref=ref, copies=max(1, min(int(opts.get("copies", 1)), 99)),
                      pages=opts.get("pages", ""), duplex=opts.get("duplex"), color=opts.get("color"))


def _list(t: str, tl: str) -> DocCommand | None:
    if _has(t, r"我(?:有|的)(?:哪些|什麼|什么|那些|多少)(?:" + _ZH_DOC + r")|(?:" + _ZH_DOC + r")(?:清單|清单|列表|庫|库)|"
                 r"(?:顯示|显示|列出|看看?|打開|打开|開啟|开启)我?的?(?:所有的?)?(?:文件|檔案|档案|文檔|文档)(?:清單|清单|列表|庫|库)?$|文件夾|文件夹|我的文件$"):
        if _has(t, r"刪除|删除|清空|刪掉|删掉"):
            return None
        return DocCommand("list")
    if _has(tl, r"^(?:please |can you |could you )*(?:show|list|open|see|display)(?: me)? (?:all )?(?:of )?my (?:documents|files|docs|pdfs)\b|"
                r"what (?:documents|files|docs) do i have|(?:show|open)(?: me)? (?:my |the )?(?:document|documents|file) library|"
                r"^(?:my )?(?:documents|files) list$"):
        return DocCommand("list")
    return None


def _known_in(t: str, known) -> str | None:
    n = normalize(t)
    best = None
    for title in known or ():
        k = normalize(str(title))
        for v in {k, re.sub(r"^(?:19|20)\d\d\s*", "", k)}:   # 「Q3 季報」 for the title "2026 Q3 季報"
            if len(v) >= 2 and v in n and (best is None or len(v) > len(normalize(best))):
                best = str(title)
    return best


def _open(t: str, tl: str, known) -> DocCommand | None:
    m = re.match(_POLITE_ZH + r"(?:打開|打开|開啟|开启|預覽|预览|顯示|显示|叫出)(.+)$", t)
    if m:
        q = _clean_zh(m.group(1))
        if _has(q, r"購物|购物|待辦|待办|清單$|清单$") and not _known_in(q, known):
            return None
        if q and (_has(q, _ZH_DOC_NAMEISH) or _known_in(q, known)):
            ref, query = _target(t, tl, q, "")
            return DocCommand("open", query=query, ref=ref)
        return None
    m = re.match(_POLITE_EN + r"(?:open|preview|show me|pull up|bring up)\s+(.+)$", tl)
    if m:
        q = _clean_en(m.group(1))
        if _has(q, r"\b(?:shopping|grocery|to-?do|todo)\b"):
            return None
        if q and (_has(q, r"\b(?:" + _EN_DOC + r")$") or _known_in(q, known)):
            ref, query = _target(t, tl, "", q)
            return DocCommand("open", query=query, ref=ref)
    return None


def _summarize(t: str, tl: str, known) -> DocCommand | None:
    if _has(t, r"摘要|總結|总结|重點|重点|概要|大意|整理一下"):
        m = re.search(r"(?:" + _THIS_ZH + r")(?:份|個|个|篇)?(?:" + _ZH_DOC_NAMEISH + r")", t)
        if m:
            return DocCommand("summarize", ref="this")
        k = _known_in(t, known)
        q = re.sub(_POLITE_ZH + r"|摘要|總結|总结|重點|重点|概要|大意|整理一下|一下|的|把|將|将|[，。,.!?！？\s]", "", t)
        if k or (q and _has(q, r"(?:" + _ZH_DOC_NAMEISH + r")$") and len(q) <= 12):
            return DocCommand("summarize", query=k or q)
        return None
    if _has(tl, r"\bsummar(?:y|ize|ise|ising|izing)\b|\b(?:key|main) points\b|\btl;?dr\b"):
        if _has(tl, r"\b(?:this|that|the current) (?:" + _EN_DOC + r")\b") or _has(tl, r"summari[sz]e (?:this|it)\b"):
            return DocCommand("summarize", ref="this")
        k = _known_in(tl, known)
        m = re.search(r"(?:summar(?:y|ize|ise)|points)(?: of| from| for)?\s+(.+)$", tl)
        q = _clean_en(m.group(1)) if m else ""
        if k or (q and _has(q, r"\b(?:" + _EN_DOC + r")$") and len(q.split()) <= 5):
            return DocCommand("summarize", query=k or q)
    return None


def _ask(t: str, tl: str, known, raw: str) -> DocCommand | None:
    zq = r"什麼|什么|多少|哪|幾|几|何時|何时|是否|有沒有|有没有|有提到|提到|嗎|吗|[?？]|怎麼|怎么|誰|谁|寫了|写了|說了|说了"
    m = re.search(r"(?:這|这)(?:份|個|个|篇)?[^，。,\s]{0,4}?(?:" + _ZH_DOC_NAMEISH + r")", t)
    if m and _has(t, zq) and not _has(t, r"你覺得|你觉得"):
        return DocCommand("ask", ref="this", question=raw)
    eq = r"^(?:what|when|who|how|does|do|is|are|which|where|why|can|did)\b|\?$|\b(?:say|says|mention|mentions)\b"
    if _has(tl, r"\b(?:in|according to|from|about) (?:this|that|the current) (?:" + _EN_DOC + r")\b|\b(?:this|that) (?:" + _EN_DOC + r")\b") \
            and _has(tl, eq):
        return DocCommand("ask", ref="this", question=raw)
    k = _known_in(t, known)
    if k and (_has(t, zq) or _has(tl, eq)):
        return DocCommand("ask", query=k, question=raw)
    return None


def _printer_status(t: str, tl: str) -> DocCommand | None:
    if _has(t, r"(?:列印機|列印机|印表機|印表机|打印機|打印机)(?:的)?(?:狀態|状态|狀況|状况|設定|设定|是哪)|"
               r"(?:用|選|选|是|連|连)(?:的是)?(?:哪|哪一)(?:台|個|个)(?:列印機|列印机|印表機|印表机|打印機|打印机)"):
        return DocCommand("printer_status")
    if _has(tl, r"\bprinter status\b|\bwhich printer\b|\bwhat printer (?:is|am i|are we|will)\b|\b(?:selected|default|current) printer\b"):
        if _has(tl, r"\bbuy|cost|price|best\b"):
            return None
        return DocCommand("printer_status")
    return None


def _delete_all(t: str, tl: str) -> DocCommand | None:
    if _has(t, r"(?:刪除|删除|清空|刪掉|删掉|移除)(?:我)?(?:的)?(?:所有|全部)(?:的)?(?:" + _ZH_DOC + r")|"
               r"(?:所有|全部)(?:的)?(?:" + _ZH_DOC + r")(?:都)?(?:刪除|删除|刪掉|删掉|清空)|清空(?:我的)?(?:文件庫|文件库)"):
        return DocCommand("delete_all")
    if _has(tl, r"\b(?:delete|remove|erase|clear)\b (?:all|every one) (?:of )?my (?:documents|files|docs)|"
                r"\b(?:delete|clear|empty|wipe)\b my (?:document )?library"):
        return DocCommand("delete_all")
    return None


def _pending_reply(t: str, tl: str) -> DocCommand | None:
    s = re.sub(r"[\s，。,.!?！？~～]+", "", tl)
    if re.fullmatch(r"(?:不要|不用|不印|不印了|不要印|别印|別印|取消|取消列印|取消打印|算了|不了|不|先不要|等一下|no|nope|cancel|stop|nevermind|don't|dont|notnow|noth?anks|nottoday)+(?:了|吧|啦)?", s):
        return DocCommand("cancel")
    if re.fullmatch(r"(?:好|好的|好啊|好呀|好喔|可以|行|對|对|是|是的|確定|确定|沒問題|没问题|嗯|恩|要|ok|okay|yes|yeah|yep|yup|sure|"
                    r"goahead|doit|printit|confirm|confirmed|please|yesplease|correct|right|印吧|印|列印|打印|印出來|印出来|麻煩了|麻烦了|"
                    r"確認|确认|對的|对的|沒錯|没错)+(?:吧|啦|呀|喔|了)?", s):
        return DocCommand("confirm")
    m = re.fullmatch(r"(?:選|选|要|就)?第(\d+)(?:個|个|份|號|号|項|项)?(?:吧|好了)?", s)
    if m:
        return DocCommand("pick", index=int(m.group(1)))
    m = re.fullmatch(r"(?:the|number|no|#)?(\d+)(?:st|nd|rd|th)?(?:one|file|document)?(?:please)?", s)
    if m:
        return DocCommand("pick", index=int(m.group(1)))
    m = re.fullmatch(r"(?:the)?(first|second|third|fourth|fifth|last)(?:one|1|file|document)?(?:please)?", s)
    if m:
        return DocCommand("pick", index=_ORD_EN[m.group(1)])
    if re.fullmatch(r"(?:最後|最后)(?:一個|一个|1個|1个|那個|那个)", s):
        return DocCommand("pick", index=-1)
    return None


def parse_docs(text: str, pending: bool = False, known=()) -> DocCommand | None:
    """The document command in a user utterance, or None. confirm/cancel/pick only when something is pending.
    `known`: the user's document titles, so 「打開 Q3 季報」 or a question naming a title is recognised."""
    if not text or len(text) > 200:
        return None
    raw = text.strip()
    t = normalize_numbers(raw)
    t = re.sub(r"(?<=\d)\s*(?:兩|两)(?=份)", "", t)
    tl = re.sub(r"[’`]", "'", t.lower())
    if pending:
        cmd = _pending_reply(t, tl)
        if cmd is not None:
            return cmd
    for f in (_printer_status, _delete_all, _list):
        cmd = f(t, tl)
        if cmd is not None:
            return cmd
    cmd = _summarize(t, tl, known) or _ask(t, tl, known, raw) or _print(t, tl) or _open(t, tl, known)
    return cmd


# --- executor ---------------------------------------------------------------------------------------------------------
def _meta(d) -> dict:
    if hasattr(d, "to_dict"):
        return d.to_dict()
    return dict(d) if isinstance(d, dict) else dict(vars(d))


def _attr(d, k, default=None):
    return d.get(k, default) if isinstance(d, dict) else getattr(d, k, default)


def _default_job_maker():
    try:
        from vv.docs.printjobs import make_job   # C1 (D1); guarded so this module works before the merge
        return make_job
    except ImportError:
        return None


class DocsExecutor:
    def __init__(self, store, qa=None, job_maker=None, ttl: float = PENDING_TTL, clock=time.monotonic):
        self.store = store
        self.qa = qa
        self._job_maker = job_maker
        self.ttl = ttl
        self.clock = clock
        self._pending: dict[str, dict] = {}   # user -> {"kind": print|delete_all|choose, ..., "expires": t}

    # pending state --------------------------------------------------------------------------------------------
    def pending(self, user: str) -> dict | None:
        p = self._pending.get(user)
        if p and p["expires"] < self.clock():
            self._pending.pop(user, None)
            return None
        return p

    def clear_pending(self, user: str) -> None:
        """The user tapped Print or Cancel on the page: a later \"yes\" must not print again."""
        self._pending.pop(user, None)

    def has_pending(self, user: str) -> bool:
        return self.pending(user) is not None

    def _set_pending(self, user: str, **p) -> None:
        self._pending[user] = {**p, "expires": self.clock() + self.ttl}

    def titles(self, user: str) -> list[str]:
        try:
            return [str(_attr(d, "title", "")) for d in self.store.list(user)]
        except Exception:  # noqa: BLE001
            return []

    # helpers ----------------------------------------------------------------------------------------------------
    @staticmethod
    def _z(lang, zh, en):
        return zh if lang == "zh" else en

    def _res(self, say, action=None, **data):
        return CommandResult("docs", say, action or {"type": "docs", "op": "none"}, data)

    def _resolve(self, cmd: DocCommand, user: str):
        """("one", doc) | ("choose", [docs]) | ("none", None) | ("empty", None)."""
        if cmd.ref == "last":
            d = self.store.last_upload(user)
            return ("one", d) if d is not None else ("empty", None)
        if cmd.ref == "this" or not cmd.query:
            d = self.store.focus(user)
            return ("one", d) if d is not None else ("empty", None)
        docs = self.store.list(user)
        if not docs:
            return "empty", None
        how, cands = decide(match_docs(cmd.query, docs))
        if how == "one":
            return "one", cands[0]
        if how == "choose":
            return "choose", cands
        return "none", None

    def _not_found(self, cmd, lang, kind):
        if kind == "empty":
            return self._res(self._z(lang, "你的文件庫裡還沒有文件，可以先上傳一個。",
                                     "There are no documents in your library yet. You can upload one first."),
                             {"type": "docs", "op": "list", "q": ""})
        q = cmd.query or ""
        return self._res(self._z(lang, f"找不到叫『{q}』的文件，要看文件清單嗎？",
                                 f"I couldn't find a document called “{q}”. Shall I show the list?"),
                         {"type": "docs", "op": "list", "q": ""})

    # run --------------------------------------------------------------------------------------------------------
    async def run(self, cmd: DocCommand, lang: str, user: str, printer: str | None = None) -> CommandResult:
        lang = "zh" if lang in ("zh", "nan") else "en"
        if self.store is None:
            return self._res(self._z(lang, "文件功能目前還沒開啟。", "Documents aren't available on this server yet."))
        if cmd.op in ("confirm", "cancel", "pick"):
            return await self._answer(cmd, lang, user, printer)
        if cmd.op == "list":
            return self._res(self._z(lang, "這是你的文件清單。", "Here are your documents."),
                             {"type": "docs", "op": "list", "q": cmd.query or ""})
        if cmd.op == "printer_status":
            say = (self._z(lang, f"目前選的印表機是 {printer}。", f"The selected printer is {printer}.") if printer else
                   self._z(lang, "這台裝置沒有設定印表機。在桌面版 App 的「設定 → 裝置 → 印表機」可以選擇。",
                           "No printer is set on this device. In the desktop app, choose one in Settings → Device → Printer."))
            return self._res(say, {"type": "docs", "op": "printer_status"}, printer=printer or "")
        if cmd.op == "delete_all":
            n = len(self.store.list(user))
            if not n:
                return self._res(self._z(lang, "你的文件庫已經是空的。", "Your document library is already empty."))
            self._set_pending(user, kind="delete_all")
            return self._res(self._z(lang, f"確定要刪除你全部 {n} 個文件嗎？這個動作不能復原。",
                                     f"Delete all {n} of your documents? This can't be undone."),
                             {"type": "docs", "op": "delete_confirm", "count": n})
        how, doc = self._resolve(cmd, user)
        if how == "choose":
            self._set_pending(user, kind="choose", cmd=cmd, candidates=doc)
            names = "、".join(f"{i}. {_attr(d, 'title', '')}" for i, d in enumerate(doc, 1)) if lang == "zh" else \
                "; ".join(f"{i}. {_attr(d, 'title', '')}" for i, d in enumerate(doc, 1))
            return self._res(self._z(lang, f"找到 {len(doc)} 個文件：{names}。第幾個？",
                                     f"I found {len(doc)} documents: {names}. Which one?"),
                             {"type": "docs", "op": "choose", "candidates": [_meta(d) for d in doc]})
        if how != "one":
            return self._not_found(cmd, lang, how)
        return await self._with_doc(cmd, doc, lang, user, printer)

    async def _with_doc(self, cmd, doc, lang, user, printer):
        title, did = _attr(doc, "title", ""), _attr(doc, "id")
        if cmd.op == "open":
            self._touch(user, did)
            return self._res(self._z(lang, f"打開『{title}』。", f"Opening “{title}”."),
                             {"type": "docs", "op": "open", "doc": _meta(doc)})
        if cmd.op in ("summarize", "ask"):
            if self.qa is None:
                return self._res(self._z(lang, "文件摘要和問答功能目前還沒開啟。",
                                         "Document summaries and questions aren't available yet."))
            self._touch(user, did)
            try:
                if cmd.op == "summarize":
                    say = await self.qa.summarize(user, did, lang)
                else:
                    say = await self.qa.ask(user, did, cmd.question or "", lang)
            except Exception as e:  # noqa: BLE001 - DocQAError carries a speakable line (timeout, not found)
                msg = getattr(e, "message", None) if type(e).__name__ == "DocQAError" else None
                say = msg or self._z(lang, f"沒辦法讀取『{title}』的內容。", f"I couldn't read “{title}”.")
            return self._res(say, {"type": "docs", "op": "none"}, doc_id=did)
        # print: always a confirmation first
        opts = {"copies": cmd.copies, "pages": cmd.pages, "duplex": cmd.duplex or "", "color": cmd.color}
        self._set_pending(user, kind="print", doc=doc, opts=opts)
        return self._res(self._confirm_line(doc, opts, lang, printer),
                         {"type": "docs", "op": "print_confirm", "doc": _meta(doc), "opts": opts})

    def _confirm_line(self, doc, opts, lang, printer) -> str:
        title, pages = _attr(doc, "title", ""), int(_attr(doc, "pages", 0) or 0)
        if lang == "zh":
            s = f"要印『{title}』"
            if opts["pages"]:
                s += f"的第 {opts['pages'].replace('-', ' 到 ')} 頁"
            elif pages:
                s += f"共 {pages} 頁"
            extra = []
            if opts["copies"] > 1:
                extra.append(f"{opts['copies']} 份")
            if opts["duplex"] in ("long", "short"):
                extra.append("雙面")
            elif opts["duplex"] == "simplex":
                extra.append("單面")
            if opts["color"] is False:
                extra.append("黑白")
            elif opts["color"] is True:
                extra.append("彩色")
            if extra:
                s += "，" + "、".join(extra)
            if printer:
                s += f"，印到 {printer}" + (" " if printer[-1:].isascii() else "")
            return s + "嗎？"
        s = f"Print “{title}”"
        if opts["pages"]:
            s += f", page{'s' if '-' in opts['pages'] else ''} {opts['pages'].replace('-', ' to ')}"
        elif pages:
            s += f", {pages} page{'s' if pages != 1 else ''}"
        if opts["copies"] > 1:
            s += f", {opts['copies']} copies"
        if opts["duplex"] in ("long", "short"):
            s += ", double-sided"
        elif opts["duplex"] == "simplex":
            s += ", single-sided"
        if opts["color"] is False:
            s += ", black and white"
        elif opts["color"] is True:
            s += ", in colour"
        if printer:
            s += f", on {printer}"
        return s + "?"

    def _touch(self, user, did):
        try:
            self.store.touch(user, did)
        except Exception:  # noqa: BLE001
            pass

    async def _answer(self, cmd, lang, user, printer):
        p = self.pending(user)
        if p is None:
            return self._res(self._z(lang, "目前沒有等待確認的事。", "There's nothing waiting for confirmation."))
        if cmd.op == "cancel":
            self._pending.pop(user, None)
            if p["kind"] == "print":
                return self._res(self._z(lang, "好，不印了。", "OK, I won't print it."), {"type": "docs", "op": "print_cancel"})
            return self._res(self._z(lang, "好，取消了。", "OK, cancelled."), {"type": "docs", "op": "none"})
        if p["kind"] == "choose":
            if cmd.op != "pick":
                return self._res(self._z(lang, "請說第幾個，例如「第二個」。", "Please say which one, for example “the second one”."))
            cands = p["candidates"]
            i = cmd.index if cmd.index and cmd.index > 0 else len(cands) if cmd.index == -1 else 0
            if not 1 <= i <= len(cands):
                return self._res(self._z(lang, f"請說 1 到 {len(cands)} 之間的號碼。", f"Please say a number from 1 to {len(cands)}."))
            self._pending.pop(user, None)
            return await self._with_doc(p["cmd"], cands[i - 1], lang, user, printer)
        if cmd.op == "pick":
            return self._res(self._z(lang, "請說「好」或「不要」。", "Please say yes or no."))
        self._pending.pop(user, None)   # confirm
        if p["kind"] == "delete_all":
            n = self.store.delete_all(user)
            return self._res(self._z(lang, f"已刪除 {n} 個文件。", f"Deleted {n} documents."),
                             {"type": "docs", "op": "list", "q": ""}, deleted=n)
        doc, opts = p["doc"], p["opts"]
        make_job = self._job_maker or _default_job_maker()
        if make_job is None:
            return self._res(self._z(lang, "列印功能目前還沒開啟。", "Printing isn't available on this server yet."))
        job_opts = dict(opts)   # integrate-docs: unspecified duplex/colour stay "printer default"
        try:
            job = make_job(self.store, user, _attr(doc, "id"), job_opts)
        except Exception:  # noqa: BLE001
            return self._res(self._z(lang, "這個文件現在沒辦法列印。", "I can't print that document right now."))
        self._touch(user, _attr(doc, "id"))
        return self._res(self._z(lang, "好，送去列印。", "OK, sending it to the printer."),
                         {"type": "docs", "op": "print_go", "doc": _meta(doc), "job": job})
