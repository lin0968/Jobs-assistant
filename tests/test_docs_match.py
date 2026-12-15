"""Document name matching (docs-commands, C2.3): Traditional/Simplified, width, case, extension, pinyin, recency."""
from __future__ import annotations

import time

from vv.commands.docs_match import decide, match_docs, normalize, pinyin, similarity


def doc(i, title, name=None, last_used=0.0):
    return {"id": f"{i:016x}", "title": title, "name": name or title + ".pdf", "pages": 3, "last_used": last_used}


def test_normalize_trad_simp_width_case_extension():
    assert normalize("２０２６　Ｑ３ 季報.PDF") == normalize("2026 q3 季报")
    assert normalize("會議_記錄-0315.docx") == "会议 记录 0315"
    assert normalize("Budget.XLSX") == "budget"


def test_pinyin_optional_and_working():
    assert pinyin("季報") in ("jibao", "")   # "" only when pypinyin is missing


def test_spoken_name_inside_title():
    assert similarity("季報", "2026 Q3 季報") >= 0.85
    assert similarity("季报", "季报告") >= 0.7
    assert similarity("合約", "週報") < 0.55


def test_one_clear_match():
    docs = [doc(1, "2026 Q3 季報"), doc(2, "報價單"), doc(3, "員工手冊")]
    how, c = decide(match_docs("季報", docs))
    assert how == "one" and c[0]["id"] == docs[0]["id"]


def test_simplified_query_finds_traditional_title():
    docs = [doc(1, "會議記錄 2026-12"), doc(2, "預算表")]
    how, c = decide(match_docs("会议记录", docs))
    assert how == "one" and c[0]["title"].startswith("會議")


def test_english_spoken_name_and_synonym():
    docs = [doc(1, "Quarterly Report Q3"), doc(2, "Contract ACME"), doc(3, "2026 Q3 季報")]
    how, c = decide(match_docs("contract", docs))
    assert how == "one" and c[0]["title"] == "Contract ACME"
    scored = match_docs("quarterly report", [doc(3, "2026 Q3 季報"), doc(2, "Contract ACME")])
    assert scored and scored[0][1]["title"] == "2026 Q3 季報"


def test_two_close_matches_choose():
    docs = [doc(1, "2026 Q2 季報"), doc(2, "2026 Q3 季報"), doc(3, "員工手冊")]
    how, c = decide(match_docs("季報", docs))
    assert how == "choose" and {d["title"] for d in c} == {"2026 Q2 季報", "2026 Q3 季報"}


def test_choose_at_most_three():
    docs = [doc(i, f"季報 {i}") for i in range(1, 6)]
    how, c = decide(match_docs("季報", docs))
    assert how == "choose" and len(c) == 3


def test_none():
    assert decide(match_docs("合約", [doc(1, "季報"), doc(2, "Budget")])) == ("none", [])


def test_recency_bonus_breaks_ties():
    now = time.time()
    docs = [doc(1, "季報 A", last_used=now - 40 * 86400), doc(2, "季報 B", last_used=now - 60)]
    scored = match_docs("季報", docs, now=now)
    assert scored[0][1]["title"] == "季報 B" and scored[0][0] > scored[1][0]


def test_filename_matches_when_title_differs():
    docs = [doc(1, "Untitled", name="invoice_2026_11.pdf"), doc(2, "Notes")]
    how, c = decide(match_docs("invoice", docs))
    assert how == "one" and c[0]["id"] == docs[0]["id"]


def test_object_docs_supported():
    class M:
        def __init__(self, title):
            self.title, self.name, self.last_used = title, title + ".pdf", 0
    how, c = decide(match_docs("季報", [M("季報"), M("合約")]))
    assert how == "one" and c[0].title == "季報"
