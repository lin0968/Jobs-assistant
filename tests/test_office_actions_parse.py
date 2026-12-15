"""Voice editing parser: schema, values, contract examples, no stolen sentences, and the blind sets (scorer below)."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from vv.commands import parse as parse_command
from vv.commands.docs import parse_docs
from vv.music import detect_music_intent
from vv.office_actions import ActionError, is_destructive, parse, validate
from vv.office_actions.parse import merge
from vv.office_actions.values import color, fold, num, range_of

DATA = Path(__file__).parent / "office_data"


# --- scorer -----------------------------------------------------------------------------------------------------------
def norm(actions, app):
    """Comparable form: defaults filled in, neighbouring format/para merged, "last" after an insert = "auto"."""
    out, inserted = [], False
    for a in merge(validate(actions, app)):
        a = {k: v for k, v in a.items() if v is not None}
        if inserted and a.get("target") == "last":
            a["target"] = "auto"
        if a["op"] == "goto_slide" and a["to"] == 1:
            a["to"] = "first"
        inserted = inserted or a["op"] == "insert_text"
        out.append(a)
    return merge(out)


def judge(row):
    """"ok" | "invalid" (the expectation itself is outside the catalogue) | "wrong"."""
    exp, got = row["expect"], parse(row["text"], row.get("app"), pending=bool(row.get("pending")))
    if exp is None:
        return "ok" if got is None else "wrong"
    want = None
    if exp["kind"] == "actions":
        try:
            want = norm(exp["actions"], exp["app"])
        except ActionError:
            return "invalid"
    if got is None or got.kind != exp["kind"] or got.app != exp.get("app", row.get("app")):
        return "wrong"
    return "ok" if want is None or norm(got.actions, got.app) == want else "wrong"


def rows(lang):
    p = DATA / f"blind_{lang}.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def score(lang):
    tab: dict = {}
    for r in rows(lang):
        t = tab.setdefault(r.get("app") or "none", {"ok": 0, "wrong": 0, "invalid": 0})
        t[judge(r)] += 1
    return tab


def show(p):
    return None if p is None else {"kind": p.kind, "app": p.app, **({"actions": p.actions} if p.actions else {}), **({"compose": p.compose} if p.compose else {})}


if __name__ == "__main__":      # python -m tests.test_office_actions_parse [-v]
    import sys
    for lg in ("zh", "en"):
        print(lg, score(lg))
        for r in rows(lg) if "-v" in sys.argv else ():
            if (j := judge(r)) != "ok":
                print(" ", j, json.dumps(r, ensure_ascii=False), "\n      GOT", json.dumps(show(parse(r["text"], r.get("app"), pending=bool(r.get("pending")))), ensure_ascii=False))


# --- schema and values ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad,app", [
    ([{"op": "run_macro"}], "writer"), ([{"op": "format", "size": {"abs": 500}}], "writer"), ([{"op": "format"}], "writer"),
    ([{"op": "insert_text", "text": ""}], "writer"), ([{"op": "insert_text", "text": "x", "uno": ".uno:Quit"}], "writer"),
    ([{"op": "set_cell", "cell": "A1", "value": "=SUM(A1)"}], "calc"), ([{"op": "set_cell", "cell": "A0", "value": 1}], "calc"),
    ([{"op": "format", "range": "A1", "color": "red"}], "calc"), ([{"op": "new_slide"}], "writer"), ([{"op": "undo"}] * 21, "writer"), ([], "writer"),
    ([{"op": "format", "bold": 1}], "writer"), ([{"op": "undo", "count": True}], "writer"), ([{"op": "undo"}], "draw"), ("undo", "writer")])
def test_schema_refuses(bad, app):
    with pytest.raises(ActionError):
        validate(bad, app)


def test_schema_normalises_and_destructive():
    assert validate([{"op": "format", "range": "b10:a1", "color": "#ff0000"}], "calc") == [{"op": "format", "range": "A1:B10", "color": "#FF0000"}]
    assert validate([{"op": "undo"}], "writer") == [{"op": "undo", "count": 1}]
    for a in ({"op": "delete", "target": "all"}, {"op": "delete_row"}, {"op": "replace", "all": True}, {"op": "clear_cells", "range": "A1:B2"}, {"op": "delete_slide"}):
        assert is_destructive([a])
    assert not is_destructive([{"op": "clear_cells", "range": "A1"}, {"op": "delete", "target": "auto"}, {"op": "replace", "all": False}])


def test_values():
    assert [num(x) for x in ("24", "1,200", "twenty four", "one point five", "二十四", "一點五", "兩百")] == [24, 1200, 24, 1.5, 24, 1.5, 200]
    assert [range_of(fold(x)) for x in ("A1 to B10", "A1到B10", "column B", "B欄", "第三列", "A one", "hello")] == ["A1:B10", "A1:B10", "B:B", "B:B", "3:3", "A1", None]
    assert [color(fold(x)) for x in ("紅色", "红色", "green", "dark blue", "sky")] == ["#FF0000", "#FF0000", "#00A933", "#000080", None]
    t = "把「標題」改成紅色，Ａ１"
    assert len(fold(t)) == len(t)


# --- examples ---------------------------------------------------------------------------------------------------------
I = lambda t, **k: {"op": "insert_text", "text": t, **k}  # noqa: E731
F = lambda **k: {"op": "format", **k}  # noqa: E731
P = lambda **k: {"op": "para", **k}  # noqa: E731
RED = "#FF0000"
CASES = [
    ("writer", "Write hello.", [I("hello")]), ("writer", "寫Hello。", [I("Hello")]), ("writer", "寫 我愛台灣", [I("我愛台灣")]), ("writer", "write salt and pepper", [I("salt and pepper")]),
    ("writer", "Write I love Taiwan very much.", [I("I love Taiwan very much.")]), ("writer", "write hello in red and bold", [I("hello"), F(color=RED, bold=True)]), ("writer", "write hello in red", [I("hello"), F(color=RED)]),
    ("writer", "write hello and make it twice as big", [I("hello"), F(size={"mul": 2})]), ("writer", "寫 hello，加粗，置中", [I("hello"), F(bold=True), P(align="center")]),
    ("writer", "寫早安，然後換行，寫你好嗎", [I("早安"), {"op": "new_paragraph"}, I("你好嗎")]), ("writer", "在最後寫謝謝大家", [I("謝謝大家", where="end")]),
    ("writer", "make the title red and bigger", [F(target="title", color=RED, size={"add": 2})]), ("writer", "make the text twice as big", [F(size={"mul": 2})]), ("writer", "half the size", [F(size={"mul": 0.5})]),
    ("writer", "字放大兩倍", [F(size={"mul": 2})]), ("writer", "縮小一半", [F(size={"mul": 0.5})]), ("writer", "大一點", [F(size={"add": 2})]), ("writer", "24號字", [F(size={"abs": 24})]), ("writer", "字體大小24", [F(size={"abs": 24})]),
    ("writer", "把標題改成紅色", [F(target="title", color=RED)]), ("writer", "标题变红", [F(target="title", color=RED)]), ("writer", "標題變紅，再大一點", [F(target="title", color=RED, size={"add": 2})]),
    ("writer", "這段置中", [P(target="paragraph", align="center")]), ("writer", "center this", [P(align="center")]), ("writer", "把標題設成標題一", [P(target="title", style="heading1")]), ("writer", "全部改成黑體", [F(target="all", font="Noto Sans CJK TC")]),
    ("writer", "取消粗體", [F(bold=False)]), ("writer", "把 hello 改成紅色", [F(target="text", find="hello", color=RED)]), ("writer", "用黃色螢光筆標記這句", [F(target="sentence", highlight="#FFFF00")]),
    ("writer", "行距改成1.5倍", [P(spacing=1.5)]), ("writer", "turn this into a bullet list", [P(list="bullet")]), ("writer", "undo the last three changes", [{"op": "undo", "count": 3}]), ("writer", "復原", [{"op": "undo"}]),
    ("writer", "把所有的蘋果換成香蕉", [{"op": "replace", "find": "蘋果", "with": "香蕉", "all": True}]), ("writer", "replace cat with dog", [{"op": "replace", "find": "cat", "with": "dog"}]), ("writer", "刪除最後一段", [{"op": "delete", "target": "last_paragraph"}]),
    ("writer", "插入一個三列四欄的表格", [{"op": "insert_table", "rows": 3, "cols": 4}]), ("writer", "insert a table with 2 columns and 5 rows", [{"op": "insert_table", "rows": 5, "cols": 2}]), ("writer", "close the document", [{"op": "close"}]),
    ("writer", "把底線拿掉", [F(underline=False)]), ("writer", "turn the bold off", [F(bold=False)]), ("writer", "寫你好，字體24，紅色", [I("你好"), F(size={"abs": 24}, color=RED)]), ("writer", "標題的字體大小改成30", [F(target="title", size={"abs": 30})]),
    ("calc", "A1 輸入 100", [{"op": "set_cell", "cell": "A1", "value": 100}]), ("calc", "put 100 in A1 and 200 in A2", [{"op": "set_cell", "cell": "A1", "value": 100}, {"op": "set_cell", "cell": "A2", "value": 200}]),
    ("calc", "sum column B", [{"op": "formula", "fn": "sum", "range": "B:B"}]), ("calc", "B欄加總", [{"op": "formula", "fn": "sum", "range": "B:B"}]), ("calc", "在B11計算B1到B10的平均", [{"op": "formula", "fn": "average", "range": "B1:B10", "cell": "B11"}]),
    ("calc", "把A1到B10加粗", [F(range="A1:B10", bold=True)]), ("calc", "B欄改成台幣格式", [{"op": "number_format", "range": "B:B", "kind": "twd"}]), ("calc", "按B欄由大到小排序", [{"op": "sort", "by": "B", "desc": True}]),
    ("impress", "新增一張投影片，標題是公司介紹", [{"op": "new_slide", "title": "公司介紹"}]), ("impress", "add a slide titled Our Plan", [{"op": "new_slide", "title": "Our Plan"}]), ("impress", "next slide", [{"op": "goto_slide", "to": "next"}]),
    ("impress", "標題改成大家好", [{"op": "set_title", "text": "大家好"}]), ("impress", "把標題改成紅色", [F(target="title", color=RED)]),
    (None, "write hello", [I("hello")]), (None, "打字 你好", [I("你好")]), (None, "打開 Writer 寫 hello", [I("hello")]),
]


@pytest.mark.parametrize("app,text,want", CASES, ids=[f"{a}-{t}" for a, t, _ in CASES])
def test_examples(app, text, want):
    p = parse(text, app)
    assert p is not None and p.kind == "actions" and p.app == (app or "writer")
    assert norm(p.actions, p.app) == norm(want, app or "writer")


@pytest.mark.parametrize("app,text,kind", [
    ("writer", "寫一段關於公司介紹的文字", "compose"), ("writer", "寫一封信給老闆請假", "compose"), ("writer", "write a letter to my boss about vacation", "compose"), (None, "write a letter in a new document", "compose"),
    ("writer", "插入表格", "ask"), ("writer", "font size 500", "ask"), ("writer", "換個顏色", "ask")])
def test_compose_and_ask(app, text, kind):
    p = parse(text, app)
    assert p is not None and p.kind == kind and (p.question if kind == "ask" else p.compose["request"])


@pytest.mark.parametrize("text", ["what is the capital of France", "今天天氣如何", "play Yellow", "播放周杰倫", "next song", "stop", "remember that I like red", "open Calc", "print this document", "what does bold mean",
                                  "你好嗎", "set a timer for 5 minutes", "大聲一點", "把音量調大", "寫得很好", "thank you", "我喜歡紅色", "change the language to English"])
@pytest.mark.parametrize("app", ["writer", "calc", "impress", None])
def test_normal_turns_stay(app, text):
    assert parse(text, app) is None


@pytest.mark.parametrize("text", ["write a poem", "write a Python function", "寫一首詩", "幫我寫一封信", "make it bold", "undo", "加粗"])
def test_no_document(text):
    assert parse(text, None) is None


def test_pending():
    assert [parse(t, "writer", pending=True).kind for t in ("yes", "好", "確定", "no", "取消", "不要")] == ["confirm"] * 3 + ["cancel"] * 3
    assert parse("好", "writer") is None


def test_steals_nothing_from_other_commands():
    base = Path(__file__).parent
    texts = set(re.findall(r'\(\s*"([^"]+)"', (base / "test_music_intent.py").read_text(encoding="utf-8")))
    for p in (base / "commands_data").glob("*.jsonl"):
        texts |= {json.loads(x).get("text", "") for x in p.read_text(encoding="utf-8").splitlines() if x.strip()}
    for p in (base / "commands_data").glob("*.json"):
        texts |= {x["text"] for x in json.loads(p.read_text(encoding="utf-8")) if isinstance(x, dict) and "text" in x}
    stolen = [(t, a) for t in texts if t and (parse_command(t) or parse_docs(t) or detect_music_intent(t).kind in ("music", "control"))
              for a in (None, "writer", "calc", "impress") if parse(t, a)]
    assert stolen == []


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_blind_sets_stay_solved(lang):
    assert [r["text"] for r in rows(lang) if judge(r) != "ok"] == []


# --- misheard command words -------------------------------------------------------------------------------------------
SUM_B = [{"op": "formula", "fn": "sum", "range": "B:B"}]
A1_100 = [{"op": "set_cell", "cell": "A1", "value": 100}]
HEARD = [
    ("writer", "自放大兩倍", [F(size={"mul": 2})]), ("writer", "至終", [P(align="center")]), ("writer", "至中，", [P(align="center")]), ("writer", "把標題智中", [P(target="title", align="center")]), ("writer", "橡木符號", [P(list="bullet")]),
    ("writer", "变成专案符号", [P(list="bullet")]), ("writer", "自型改成黑體", [F(font="Noto Sans CJK TC")]), ("writer", "家粗", [F(bold=True)]), ("writer", "鞋體", [F(italic=True)]), ("writer", "加低線", [F(underline=True)]),
    ("writer", "富原", [{"op": "undo"}]), ("writer", "表提改成紅色", [F(target="title", color=RED)]), ("writer", "幻行", [{"op": "new_paragraph"}]), ("writer", "under line", [F(underline=True)]), ("writer", "bolt", [F(bold=True)]),
    ("writer", "undue", [{"op": "undo"}]), ("writer", "make this bullet lists", [P(list="bullet")]), ("writer", "加粗，加粗，", [F(bold=True)]),
    ("calc", "B蘭加總", SUM_B), ("calc", "加總B籃", SUM_B), ("calc", "B欄加總，B欄加總，", SUM_B), ("calc", "some of column B", SUM_B), ("calc", "B藍改成紅色", [F(range="B:B", color=RED)]),
    ("calc", "基數入100", A1_100), ("calc", "積數入100", A1_100), ("calc", "A1書入100", A1_100), ("calc", "put 100 in A1s.", A1_100), ("calc", "put 100 in A one", A1_100),
    ("calc", "write 10 in B1, 20 in B2 and 30 in B3", [{"op": "set_cell", "cell": f"B{i}", "value": 10 * i} for i in (1, 2, 3)]),
    ("impress", "新增一張投影騙，標題是產品介紹", [{"op": "new_slide", "title": "產品介紹"}]),
]


@pytest.mark.parametrize("app,text,want", HEARD, ids=[f"{a}-{t}" for a, t, _ in HEARD])
def test_heard_repair(app, text, want):
    p = parse(text, app)
    assert p is not None and norm(p.actions, app) == norm(want, app)


def test_heard_repair_keeps_text_and_normal_sentences():
    assert parse("寫至終", "writer").actions[0]["text"] == "至終"
    assert parse("write bolt", "writer").actions[0]["text"] == "bolt"
    for app, t in (("writer", "自己"), ("writer", "至終至少要有三個人"), ("writer", "他已經復員了"), ("writer", "the bolt is loose"), ("calc", "some columns are missing"), ("calc", "some people like it"), (None, "至終"), (None, "bolt")):
        assert parse(t, app) is None, t


def test_long_sentences_are_fast():
    import time
    t0 = time.perf_counter()
    for app in ("writer", "calc", "impress", None):
        for s in ("今天我們去公園玩，然後吃飯，再回家，" * 25, "then we went to the park and ate a big red apple, and " * 12, "寫" + "今天天氣很好，我們去公園玩。" * 35, "write " + "I like red and blue, and then we sum the numbers in it. " * 10):
            parse(s + "結束", app)
    assert time.perf_counter() - t0 < 4
