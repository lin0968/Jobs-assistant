"""Finding a document by its spoken name (contract C2.3): rules and string similarity only, the model never picks.

normalize(s): Traditional -> Simplified (small office-word map, no OpenCC), NFKC (full/half width), case, file
extension, separators. match_docs(query, docs) scores title and original name with difflib, token/substring
containment and pinyin similarity (pypinyin, optional, imported lazily), plus a small bonus for recently used files.
decide(scored) -> ("one", [doc]) | ("choose", [2-3 docs]) | ("none", []).
"""
from __future__ import annotations

import difflib
import re
import time
import unicodedata

# Traditional -> Simplified for characters common in office document names (both forms are accepted).
_T2S_PAIRS = (
    "報报 劃划 單单 書书 價价 會会 議议 據据 資资 帳账 務务 計计 錄录 歲岁 開开 發发 檔档 約约 圖图 劃划 "
    "與与 點点 戶户 財财 稅税 銷销 貨货 購购 員员 運运 營营 統统 細细 歷历 簡简 紀纪 記记 錶表 樣样 "
    "請请 單单 職职 產产 業业 務务 費费 薪薪 預预 決决 審审 補补 頁页 張张 份份 書书 傳传 實实 驗验 "
    "測测 試试 項项 專专 案案 標标 準准 規规 範范 範范 綜综 合合 體体 總总 結结 華华 東东 區区 處处 "
    "門门 廠厂 庫库 機机 關关 係系 價价 數数 據据 層层 級级 條条 證证 說说 明明 書书 冊册 頭头 舊旧 "
    "新新 進进 線线 網网 電电 腦脑 話话 學学 習习 課课 程程 樓楼 間间 時时 週周 備备 註注 "
    "請请 領领 導导 長长 經经 師师 責责 隊队 組组 優优 惠惠 廣广 告告 換换 單单 號号 碼码 個个 這这 剛刚 "
    "麼么 嗎吗 們们 來来 後后 對对 裡里 現现 從从 還还 讓让 給给 處处 邊边 種种 氣气 東东 車车 鐘钟 頁页"
)
T2S: dict[str, str] = {}
for _pair in _T2S_PAIRS.split():
    if len(_pair) == 2 and _pair[0] != _pair[1]:
        T2S[_pair[0]] = _pair[1]

_EXT = re.compile(r"\.(pdf|docx?|xlsx?|pptx?|txt|jpe?g|png|odt|ods|odp|csv|rtf)$", re.IGNORECASE)
_SEP = re.compile(r"[\s_\-.·・,，、/\\()（）\[\]【】「」『』\"'“”‘’]+")
# Words that only say "a document" and carry no name.
_GENERIC = re.compile(r"\b(?:the|my|a|an|this|that|file|files|document|documents|doc|docs|pdf)\b|文件|档案|档|的")

# A few spoken English names -> Chinese title words (so "the quarterly report" can find 季報).
SYNONYMS = {
    "quarterly report": "季报", "annual report": "年报", "monthly report": "月报", "report": "报告",
    "contract": "合约", "invoice": "发票", "quote": "报价", "quotation": "报价单", "price list": "价目表",
    "budget": "预算", "meeting notes": "会议记录", "minutes": "会议记录", "plan": "计划", "proposal": "企划书",
    "resume": "履历", "receipt": "收据", "schedule": "行程", "agenda": "议程", "manual": "手册",
}


def t2s(s: str) -> str:
    return "".join(T2S.get(c, c) for c in s)


def normalize(s: str) -> str:
    """Comparable form of a title, filename or spoken name."""
    s = unicodedata.normalize("NFKC", s or "").strip()
    s = _EXT.sub("", s)
    s = t2s(s.lower())
    s = _SEP.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def _core(s: str) -> str:
    """normalize() without generic words ("the file", 「文件」)."""
    s = _GENERIC.sub(" ", normalize(s))
    return re.sub(r"\s+", " ", s).strip()


_PINYIN = None


def pinyin(s: str) -> str:
    """Toneless pinyin of the Chinese characters (other characters kept); "" when pypinyin is not installed."""
    global _PINYIN
    if _PINYIN is None:
        try:
            from pypinyin import lazy_pinyin   # MIT; optional
            _PINYIN = lazy_pinyin
        except ImportError:   # pragma: no cover - optional dependency
            _PINYIN = False
    if not _PINYIN or not re.search(r"[一-鿿]", s):
        return ""
    return "".join(_PINYIN(s)).replace(" ", "")


def _tokens(s: str) -> list[str]:
    """English words and single CJK characters."""
    return re.findall(r"[a-z0-9]+|[一-鿿]", s)


def similarity(query: str, name: str) -> float:
    """0..1: how well a spoken name fits a document title or filename."""
    q, n = _core(query), normalize(name)
    if not q or not n:
        return 0.0
    if q == n:
        return 1.0
    best = difflib.SequenceMatcher(None, q, n).ratio()
    if q in n:   # 季报 in 2026 q3 季报: the spoken name is part of the title
        best = max(best, 0.85 + 0.1 * len(q) / len(n))
    elif n in q and len(n) >= 2:
        best = max(best, 0.75 + 0.1 * len(n) / len(q))
    qt, nt = _tokens(q), set(_tokens(n))
    if qt:
        cover = sum(1 for t in qt if t in nt) / len(qt)
        best = max(best, 0.8 * cover)
    qp, np_ = pinyin(q), pinyin(n)
    if qp and np_:   # 季報 vs 季报告, homophones from speech recognition (記錄/纪录)
        pr = difflib.SequenceMatcher(None, qp, np_).ratio()
        if qp in np_:
            pr = max(pr, 0.8 + 0.1 * len(qp) / len(np_))
        best = max(best, 0.95 * pr)
    return min(best, 1.0)


def _get(d, key, default=None):
    return d.get(key, default) if isinstance(d, dict) else getattr(d, key, default)


def score_doc(query: str, doc, now: float | None = None) -> float:
    names = [str(_get(doc, "title", "") or ""), str(_get(doc, "name", "") or "")]
    queries = [query]
    ql = normalize(query)
    for en, zh in SYNONYMS.items():
        if re.search(rf"\b{en}\b", ql):
            queries.append(zh)
        elif zh in ql:   # 「合約」 finds "Contract ACME"
            queries.append(en)
    s = max(similarity(q, n) for q in queries for n in names if n)
    last = float(_get(doc, "last_used", 0) or 0)
    if last:
        age_days = max(0.0, ((now or time.time()) - last) / 86400)
        s += 0.05 * max(0.0, 1 - age_days / 30)   # recency bonus, gone after a month
    return s


def match_docs(query: str, docs, now: float | None = None) -> list[tuple[float, object]]:
    """[(score, doc)] best first, for every document scoring at least MIN_SCORE."""
    scored = [(score_doc(query, d, now), d) for d in docs]
    scored = [x for x in scored if x[0] >= MIN_SCORE]
    scored.sort(key=lambda x: -x[0])
    return scored


MIN_SCORE = 0.55   # below this a document is not considered at all
CLOSE = 0.08       # candidates within this of the best one are "close"


def decide(scored: list[tuple[float, object]]) -> tuple[str, list]:
    if not scored:
        return "none", []
    best = scored[0][0]
    close = [d for s, d in scored if s >= best - CLOSE]
    if len(close) == 1:
        return "one", close
    return "choose", close[:3]
