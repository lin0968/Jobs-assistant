"""Office voice editing on the server: /api/turn -> office_actions event -> /api/office/result -> spoken line (contract C3)."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time

import pytest
from conftest import login

import vv.server as server
from vv.commands.docs import DocsExecutor
from vv.office_actions import session as sess_mod
from vv.office_actions.choose import candidates, choose, may_choose, sounds_like_edit
from vv.office_actions.compose import clean, compose
from vv.office_actions.parse import Parsed
from vv.office_actions.schema import validate
from vv.office_actions.session import OfficeVoice, Say, question, spoken

HELLO = [{"op": "insert_text", "text": "hello"}]


class Page:
    """Plays the page: posts a turn and answers every office_actions event from another thread."""

    def __init__(self, c, monkeypatch):
        self.c, self.voice, self.monkeypatch = c, OfficeVoice(enabled=True), monkeypatch
        self.answer = {"ok": True, "error": None, "results": []}      # None = never answers
        self.status, self.parsed, self.seen_parse = [], {}, []
        route = next(r for r in server.app.router.routes if getattr(r, "path", "") == "/api/office/result")
        assert route.methods == {"POST"}
        old = server.S.office_voice
        monkeypatch.setattr(old, "enabled", True)
        self.voice = old
        for d in (old._pending, old._waiting, old._used, old._opened):
            d.clear()
        monkeypatch.setattr(sess_mod, "parse", self._parse)

    def _parse(self, text, app, pending=False):
        self.seen_parse.append((text, app, pending))
        if pending and text in ("yes", "好"):
            return Parsed("confirm", app)
        if pending and text in ("no", "取消"):
            return Parsed("cancel", app)
        return self.parsed.get(text)

    def says(self, text, kind="actions", app="writer", **kw):
        self.parsed[text] = Parsed(kind, app, **kw)
        return text

    def turn(self, text, doc=None, client=None, **form):
        data = {"text": text, "speak": "0", **form}
        if doc is not None:
            data["office"] = doc if isinstance(doc, str) else json.dumps(doc)
        out = {}
        t = threading.Thread(target=lambda: out.update(r=(client or self.c).post("/api/turn", data=data)))
        t.start()
        answered = set()
        while t.is_alive():
            for cid in list(self.voice._waiting):
                if self.answer is not None and cid not in answered:
                    answered.add(cid)
                    self.status.append(self.c.post("/api/office/result", json={"id": cid, **self.answer}).status_code)
            time.sleep(0.005)
        t.join()
        assert out["r"].status_code == 200
        ev = [json.loads(x) for x in out["r"].text.splitlines() if x.strip()]
        assert ev[-1]["type"] == "done", ev
        return ev, ev[-1]["text"]


@pytest.fixture
def page(app_client, monkeypatch):
    monkeypatch.setattr(server.S.office, "enabled", True)
    monkeypatch.setattr(server.S, "docs", None)

    async def path():
        return "/office/browser/abc/cool.html"
    monkeypatch.setattr(server.S.office, "editor_path", path)
    assert login(app_client).status_code == 200
    return Page(app_client, monkeypatch)


@pytest.fixture
def doc(page):
    f = server.S.office.storage().create("alice", "a.odt", b"1")
    return {"app": "writer", "file_id": f.id}


def types(ev):
    return [e["type"] for e in ev]


def test_command_round_trip(page, doc, caplog):
    caplog.set_level(logging.INFO)
    page.answer["results"] = [{"op": "insert_text", "ok": True}]
    ev, said = page.turn(page.says("write hello", actions=HELLO), doc)
    assert types(ev) == ["office_actions", "delta", "done"] and said == "Done." and page.status == [204]
    e = ev[0]
    assert (e["app"], e["file_id"], e["timeout_ms"]) == ("writer", doc["file_id"], 12000) and len(e["id"]) == 16
    assert e["actions"] == [{"op": "insert_text", "text": "hello", "where": "cursor"}]
    assert page.seen_parse == [("write hello", "writer", False)] and not page.voice._waiting
    assert "hello" not in caplog.text and "ops=insert_text" in caplog.text
    _, said = page.turn(page.says("寫 hello", actions=HELLO), doc)
    assert said == "好了。"


@pytest.mark.parametrize("answer,zh,en", [
    ({"ok": False, "error": "not_found"}, "找不到", "couldn't find"),
    ({"ok": False, "error": "no_document"}, "沒有打開", "No document"),
    ({"ok": False, "error": "<script>"}, "沒有成功", "didn't work"),
    ({"ok": "true"}, "沒有成功", "didn't work"),
    ({"ok": True, "results": [{"op": "insert_text", "ok": False}]}, "沒有成功", "didn't work"),
])
def test_never_done_without_ok(page, doc, answer, zh, en):
    page.answer = answer
    assert en in page.turn(page.says("write hello", actions=HELLO), doc)[1]
    assert zh in page.turn(page.says("寫 hello", actions=HELLO), doc)[1]


def test_no_answer_is_a_timeout(page, doc, monkeypatch):
    monkeypatch.setattr(sess_mod, "TIMEOUT_MS", 50)
    monkeypatch.setattr(sess_mod, "GRACE_S", 0.05)
    page.answer = None
    ev, said = page.turn(page.says("write hello", actions=HELLO), doc)
    assert "didn't respond" in said
    late = page.c.post("/api/office/result", json={"id": ev[0]["id"], "ok": True, "results": []})
    assert late.status_code == 404


def test_no_document_opens_one_first(page):
    ev, said = page.turn(page.says("write hello", actions=HELLO))
    assert types(ev) == ["office", "office_actions", "delta", "done"] and said == "Done."
    assert ev[0]["app"] == "writer" and ev[1]["file_id"] == ev[0]["file_id"] and ev[1]["timeout_ms"] == 45000
    assert page.seen_parse == [("write hello", None, False)]
    assert server.S.office.storage().stat("alice", ev[0]["file_id"]).name.endswith(".odt")


def test_other_app_opens_a_new_document(page, doc):
    ev, _ = page.turn(page.says("open Calc and put 5 in A1", app="calc", actions=[{"op": "set_cell", "cell": "A1", "value": 5}]), doc)
    assert types(ev)[:2] == ["office", "office_actions"] and ev[0]["app"] == "calc" == ev[1]["app"]


def test_editor_not_running(page, monkeypatch):
    async def none():
        return None
    monkeypatch.setattr(server.S.office, "editor_path", none)
    ev, said = page.turn(page.says("write hello", actions=HELLO))
    assert types(ev) == ["office", "delta", "done"] and "isn't available" in said


def test_office_field_is_checked(page, doc):
    other = server.S.office.storage().create("bob", "b.odt", b"1")
    page.parsed = {}
    for bad in ("{", "[]", "1", '"x"', "[" * 290, {"app": "writer"}, {"app": "vim", "file_id": doc["file_id"]}, {"app": ["writer"], "file_id": doc["file_id"]},
                {"app": "writer", "file_id": other.id}, {"app": "writer", "file_id": "0" * 16}, {"app": "writer", "file_id": "../../etc"},
                {"app": "writer", "file_id": doc["file_id"] + "\n"}, {"app": "writer", "file_id": 5}, {**doc, "x": "y" * 400}):
        page.turn("hi", bad)
    assert {a for _, a, _ in page.seen_parse} == {None}
    page.turn("hi", doc)
    assert page.seen_parse[-1][1] == "writer"


DELETE_ALL = [{"op": "delete", "target": "all"}]


def test_destructive_asks_first(page, doc):
    page.says("delete everything", actions=DELETE_ALL)
    ev, said = page.turn("delete everything", doc)
    assert types(ev) == ["delta", "done"] and "delete everything in the document?" in said
    ev, said = page.turn("yes", doc)
    assert types(ev)[0] == "office_actions" and ev[0]["actions"] == DELETE_ALL and said == "Done."
    ev, _ = page.turn("yes", doc)                          # only once
    assert types(ev) == ["delta", "done"] and page.seen_parse[-1] == ("yes", "writer", False)
    page.turn("delete everything", doc)
    ev, said = page.turn("no", doc)
    assert types(ev) == ["delta", "done"] and said == "OK, I won't."


def test_any_other_sentence_or_60s_drops_the_question(page, doc, monkeypatch):
    page.says("delete everything", actions=DELETE_ALL)
    for between in ("how are you", "remember that I like tea", "open Writer"):
        page.turn("delete everything", doc)
        page.turn(between, doc)
        assert types(page.turn("yes", doc)[0]) == ["delta", "done"], between
    t = [1000.0]
    monkeypatch.setattr(page.voice, "clock", lambda: t[0])
    page.turn("delete everything", doc)
    t[0] += 61
    assert types(page.turn("yes", doc)[0]) == ["delta", "done"]
    page.turn("delete everything", doc)
    t[0] += 59
    assert types(page.turn("yes", doc)[0])[0] == "office_actions"


def test_question_belongs_to_one_session(page, doc):
    page.says("delete everything", actions=DELETE_ALL)
    page.turn("delete everything", doc)
    token = next(iter(page.voice._pending))
    assert page.voice.take_pending("another-session") is None and token in page.voice._pending


def test_print_question_and_office_question(page, doc, monkeypatch):
    """"yes" answers whichever question is newer."""
    class Store:
        def list(self, user):
            return []
    t = [1000.0]
    docs = DocsExecutor(Store(), clock=lambda: t[0])
    monkeypatch.setattr(server.S, "docs", docs)
    monkeypatch.setattr(page.voice, "clock", lambda: t[0])
    ran = []

    async def run(cmd, lang, user, printer=None):
        ran.append(cmd.op)
        docs.clear_pending(user)
        return docs._res("printed")
    monkeypatch.setattr(docs, "run", run)
    page.says("delete everything", actions=DELETE_ALL)
    page.turn("delete everything", doc)
    t[0] += 1
    docs._set_pending("alice", kind="print")
    assert page.turn("yes", doc)[1] == "printed" and ran == ["confirm"]
    docs._set_pending("alice", kind="print")
    t[0] += 1
    page.turn("delete everything", doc)
    assert types(page.turn("yes", doc)[0])[0] == "office_actions" and ran == ["confirm"]


def test_bad_parser_output_is_refused(page, doc):
    for acts in ([{"op": "uno", "cmd": ".uno:Quit"}], [], [{"op": "format", "size": {"abs": 900}}], HELLO * 21):
        ev, said = page.turn(page.says("do it", actions=acts), doc)
        assert types(ev) == ["delta", "done"] and said == "I can't do that."
    ev, _ = page.turn(page.says("which", "ask", question="Which size?"), doc)
    assert ev[-1]["text"] == "Which size?"


def test_parser_crash_is_a_normal_turn(page, doc, monkeypatch):
    def boom(*a, **k):
        raise KeyError("secret text")
    monkeypatch.setattr(sess_mod, "parse", boom)
    assert page.turn("hi", doc)[1] == "好的。"


def test_rate_limit(page, doc, monkeypatch):
    t = [0.0]
    v = OfficeVoice(clock=lambda: t[0])
    assert all(v.allow("a") for _ in range(40)) and not v.allow("a") and v.allow("b")
    t[0] += 60
    assert v.allow("a")
    monkeypatch.setattr(page.voice, "allow", lambda u: False)
    ev, said = page.turn(page.says("write hello", actions=HELLO), doc)
    assert types(ev) == ["delta", "done"] and "wait" in said


def test_result_endpoint_checks(page, doc, app_client):
    post = lambda **k: app_client.post("/api/office/result", **k)  # noqa: E731
    assert post(json={"id": "0" * 16, "ok": True}).status_code == 404
    assert post(json=[1]).status_code == 400 and post(content=b"{").status_code == 400 and post(content=b"[" * 60000).status_code == 400
    assert post(json={"id": ["x"]}).status_code == 404
    assert post(content=b" " * (65 * 1024)).status_code == 413
    assert post(json={"id": "x"}, headers={"origin": "https://evil.test"}).status_code == 403
    fut = asyncio.new_event_loop().create_future()
    page.voice._waiting["ab" * 8] = sess_mod._Waiting("someone-else", fut)
    assert post(json={"id": "ab" * 8, "ok": True}).status_code == 404 and not fut.done()
    page.voice._waiting.clear()
    app_client.cookies.clear()
    assert post(json={"id": "0" * 16, "ok": True}).status_code == 401


def test_switched_off(page, doc, monkeypatch):
    page.says("write hello", actions=HELLO)
    for obj in (server.S.office, page.voice):
        monkeypatch.setattr(obj, "enabled", False)
        assert page.turn("write hello", doc)[1] == "好的。" and page.seen_parse == []
        assert page.c.post("/api/office/result", json={"id": "x"}).status_code == 404
        monkeypatch.setattr(obj, "enabled", True)
    monkeypatch.setattr(server.S, "commands_on", False)
    assert page.turn("write hello", doc)[1] == "好的。" and page.seen_parse == []


def test_not_stored_in_history(page, doc, monkeypatch):
    stored = []
    monkeypatch.setattr(server, "record_turn", lambda *a, **k: stored.append(a))
    page.turn(page.says("write hello", actions=HELLO), doc)
    assert stored == []
    page.turn("hi", doc)
    assert len(stored) == 1


# ---------------------------------------------------------------- compose
def test_compose_inserts_a_draft(page, doc, monkeypatch):
    asked = []

    async def complete(system, user, max_tokens=32):
        asked.append((system, user, max_tokens))
        return "Here is a paragraph about tea:\n\n**Tea** is nice."
    monkeypatch.setattr(page.c.fake, "complete", complete)
    spec = {"request": "write a paragraph about tea", "lang": "en", "length": "paragraph", "where": "cursor"}
    page.says("write a paragraph about tea", "compose", compose=spec)
    ev, said = page.turn("write a paragraph about tea", doc)
    assert ev[0]["actions"] == [{"op": "insert_text", "text": "Tea is nice.", "where": "new_paragraph"},
                                {"op": "para", "target": "last", "style": "normal"}, {"op": "clear_format", "target": "last"}]
    assert said == "Draft inserted. Say undo to remove it." and asked[0][1] == spec["request"]
    page.says("write about tea", "compose", app="impress", compose=spec)
    ev, _ = page.turn("write about tea", {**doc, "app": "impress"})
    assert ev[0]["actions"] == [{"op": "insert_text", "text": "Tea is nice.", "where": "cursor"}]
    page.answer = {"ok": False, "error": "failed"}
    assert "didn't work" in page.turn("write a paragraph about tea", doc)[1]

    async def broken(*a, **k):
        raise RuntimeError("no model")
    monkeypatch.setattr(page.c.fake, "complete", broken)
    ev, said = page.turn("write a paragraph about tea", doc)
    assert types(ev) == ["delta", "done"] and "couldn't write" in said
    calc = {**doc, "app": "calc"}
    page.says("write a poem", "compose", app="calc", compose=spec)
    assert "isn't possible" in page.turn("write a poem", calc)[1]


@pytest.mark.parametrize("raw,lang,length,want", [
    ("Sure! Here's a short paragraph about dogs:\n\nDogs are loyal.", "en", "paragraph", "Dogs are loyal."),
    ("Here are the reasons we win: speed and care.", "en", "paragraph", "Here are the reasons we win: speed and care."),
    ("“Dogs are loyal.”", "en", "short", "Dogs are loyal."),
    ("# Title\n\n- one\n- **two**\n1. x", "en", "list", "Title\none\ntwo\nx"),
    ("```\nHello `you`\n```", "en", "short", "Hello you"),
    ("Dear Ann,\n\n\n\nThanks.\n\nBest", "en", "letter", "Dear Ann,\n\nThanks.\n\nBest"),
    ("<think>hmm</think>2 * 3 * 4 = 24", "en", "short", "2 * 3 * 4 = 24"),
    ("好的，以下是一段關於台灣的文字：\n\n台湾很美。", "zh", "paragraph", "臺灣很美。|台灣很美。"),
    ("「天氣很好。」", "zh", "short", "天氣很好。"),
    ("", "en", "short", ""),
])
def test_clean(raw, lang, length, want):
    assert clean(raw, lang, length) in want.split("|")


def test_compose_cap_and_cut():
    run = lambda out, **k: asyncio.run(compose(_fixed(out), {"request": "x", "lang": "en", **k}))  # noqa: E731
    assert len(run("word " * 2000)) <= 3000
    long = "This is a sentence. " * 80 + "And this one is cut in the"
    assert run(long).endswith("sentence.")
    assert run("   ") is None and asyncio.run(compose(None, {"request": "x"})) is None


@pytest.mark.parametrize("request_,lang,want", [("a letter to my boss", "en", "Write a letter to my boss"), ("一封信給老師", "zh", "請寫一封信給老師"),
                                                ("write a poem", "en", "write a poem"), ("寫一首詩", "zh", "寫一首詩")])
def test_compose_request_is_an_instruction(request_, lang, want):
    seen = []

    async def complete(system, user, max_tokens=32):
        seen.append(user)
        return "x"
    asyncio.run(compose(complete, {"request": request_, "lang": lang}))
    assert seen == [want]


def _fixed(out):
    async def complete(system, user, max_tokens=32):
        return out
    return complete


# ---------------------------------------------------------------- spoken lines
@pytest.mark.parametrize("action,result,zh,en", [
    ({"op": "info", "what": "size"}, {"value": "24.0"}, "字體大小是 24。", "The font size is 24."),
    ({"op": "info", "what": "color"}, {"value": "#ff0000"}, "文字顏色是紅色。", "The text colour is red."),
    ({"op": "info", "what": "words"}, {"value": 1}, "總共 1 個字。", "There is 1 word."),
    ({"op": "info", "what": "size"}, {"value": None}, "這段文字的格式不只一種。", "The text has more than one format."),
    ({"op": "info", "what": "cell"}, {"value": "100", "cell": "A1"}, "A1 是 100。", "A1 is 100."),
    ({"op": "formula", "fn": "sum"}, {"value": 120.0, "cell": "B5"}, "總和是 120，在 B5。", "The sum is 120, in B5."),
    ({"op": "formula", "fn": "average"}, {"value": "#DIV/0!"}, "這個公式算不出結果。", "That formula has no result."),
    ({"op": "read"}, {"text": "Hello there"}, "Hello there", "Hello there"),
    ({"op": "read"}, {"text": ""}, "這裡沒有內容。", "There is nothing there."),
    ({"op": "format"}, {}, "好了。", "Done."),
])
def test_spoken(action, result, zh, en):
    r = [{"op": action["op"], "ok": True, **result}]
    assert spoken([action], r, "zh") == Say(zh, "zh") and spoken([action], r, "en") == Say(en, "en")


def test_question_without_answer_is_not_done():
    assert "didn't work" in spoken([{"op": "info", "what": "size"}], [], "en").text


def test_read_back_of_chinese_uses_the_chinese_voice():
    assert spoken([{"op": "read"}], [{"op": "read", "ok": True, "text": "你好"}], "en").lang == "zh"


@pytest.mark.parametrize("actions,app,zh,en", [
    ([{"op": "replace", "find": "cat", "with": "dog", "all": True}], "writer", "要把全部的「cat」換成「dog」嗎？", "replace every “cat” with “dog”?"),
    ([{"op": "delete_row", "at": 3}], "calc", "要刪除第 3 列嗎？", "delete row 3?"),
    ([{"op": "delete_row", "at": None, "count": 2}], "calc", "要刪除從目前這列開始的 2 列嗎？", "delete 2 rows starting at the current row?"),
    ([{"op": "delete_col", "at": "B"}], "calc", "要刪除 B 欄嗎？", "delete column B?"),
    ([{"op": "clear_cells", "range": "A1:B2"}], "calc", "要清除 A1:B2 的內容嗎？", "clear A1:B2?"),
    ([{"op": "delete_slide"}], "impress", "要刪除目前這張投影片嗎？", "delete the current slide?"),
])
def test_questions_name_what_happens(actions, app, zh, en):
    acts = validate(actions, app)
    assert question(acts, "zh").startswith(zh) and en in question(acts, "en")


# ---------------------------------------------------------------- model-assisted choice
def test_choice_is_a_number_of_our_own_candidates(page, doc, monkeypatch):
    text = "I'd love to see that title in a nice red"
    assert may_choose(text, "writer")
    first = candidates(text, "writer")[0][1]
    assert first == validate([{"op": "format", "target": "title", "color": "#FF0000"}], "writer")
    for answer, want in (("1", first), (" 1.\n", first), ("0", None), ("99", None), ("-1", None), ("1 or 2", None),
                         ('{"op":"delete"}', None), ("", None)):
        assert asyncio.run(choose(text, "writer", _fixed(answer))) == want, answer
    monkeypatch.setattr(page.c.fake, "complete", _fixed("1"))
    ev, said = page.turn(text, doc)
    assert ev[0]["type"] == "office_actions" and ev[0]["actions"] == first and said == "Done."
    monkeypatch.setattr(page.c.fake, "complete", _fixed("0"))
    assert page.turn(text, doc)[1] == "I didn't catch that edit. Please say it another way."
    assert page.turn(text)[1] == "好的。"                  # no document open: never asked


@pytest.mark.parametrize("text", ["what does bold mean", "what is the capital of France", "今天天氣如何", "play Yellow", "粗體是什麼意思",
                                  "I read a paragraph about history", "delete the last paragraph of text", "how big is a blue whale"])
def test_nothing_to_choose(text):
    assert not may_choose(text, "writer")


def test_candidates_are_bounded_and_never_destructive():
    from vv.office_actions.schema import is_destructive
    for text in ("delete all the text in red bold italic underline bigger center right left", "清掉整份文件的字，紅色粗體置中放大"):
        for app in ("writer", "calc", "impress"):
            c = candidates(text, app)
            assert len(c) <= 12 and not any(is_destructive(a) for _, a in c)


@pytest.mark.parametrize("text,app,want", [
    ("標題我想要紅色的大一點的字", "writer", {"op": "format", "target": "title", "color": "#FF0000", "size": {"add": 2}}),
    ("how about a 24 point title", "writer", {"op": "format", "target": "title", "size": {"abs": 24}}),
    ("the words are too small", "writer", {"op": "format", "target": "auto", "size": {"add": 2}}),
    ("把字弄成24號", "writer", {"op": "format", "target": "auto", "size": {"abs": 24}}),
    ("這段字放在中間比較好看", "writer", {"op": "para", "target": "auto", "align": "center"}),
    ("B column numbers should be bold", "calc", {"op": "format", "range": "B:B", "bold": True}),
    ("I need the total of the column B cells", "calc", {"op": "formula", "fn": "sum", "range": "B:B", "cell": None}),
    ("let me have another slide", "impress", {"op": "new_slide", "layout": "title_content"}),
])
def test_first_candidate(text, app, want):
    assert may_choose(text, app) and candidates(text, app)[0][1] == [want]


# ---------------------------------------------------------------- with the real parser
def test_real_parser_end_to_end(page, doc, monkeypatch):
    from vv.office_actions.parse import parse
    monkeypatch.setattr(sess_mod, "parse", parse)
    ev, said = page.turn("Write hello.")
    assert types(ev)[:2] == ["office", "office_actions"] and ev[1]["actions"][0]["text"] == "hello" and said == "Done."
    ev, said = page.turn("寫 hello", doc)
    assert ev[0]["file_id"] == doc["file_id"] and ev[0]["actions"][0]["text"] == "hello" and said == "好了。"
    ev, said = page.turn("make the text twice as big", doc)
    assert ev[0]["actions"] == validate([{"op": "format", "size": {"mul": 2}}], "writer")
    for q, yes, no in (("replace all cat with dog", "Yes.", "no"), ("把全部的貓換成狗", "好。", "取消")):
        assert types(page.turn(q, doc)[0]) == ["delta", "done"]
        ev, _ = page.turn(yes, doc)
        assert ev[0]["type"] == "office_actions" and ev[0]["actions"][0]["op"] == "replace" and ev[0]["actions"][0]["all"] is True
        page.turn(q, doc)
        ev, said = page.turn(no, doc)
        assert types(ev) == ["delta", "done"] and said in ("OK, I won't.", "好，不做了。")
    page.turn("replace all cat with dog", doc)
    assert types(page.turn("yes")[0])[0] == "office_actions"      # the card was closed: the page answers no_document
    for text in ("what is the capital of France", "你是誰", "yes", "好"):
        assert types(page.turn(text, doc)[0]) == ["delta", "done"], text
    assert types(page.turn("list my documents", doc)[0])[0] == "command"
    assert types(page.turn("set a timer for 5 minutes", doc)[0])[0] == "command"
    assert types(page.turn("open Calc", doc)[0])[0] == "office"


# ---------------------------------------------------------------- the chat model never claims an edit
def chats(page):
    return [c for c in page.c.fake.calls if "text" in c]


def test_chat_model_is_told_that_it_cannot_edit(page, doc, monkeypatch):
    monkeypatch.setattr(server, "memory_prompt", lambda *a: "REMEMBERED")
    page.turn("who wrote Hamlet", doc)
    note = chats(page)[-1]["memory"]
    assert note.startswith("REMEMBERED\n\n") and "cannot change it" in note and "Please say it another way." in note
    page.turn("誰寫了紅樓夢", doc)
    assert "也不能修改它" in chats(page)[-1]["memory"] and "請換個說法" in chats(page)[-1]["memory"]
    page.turn("who wrote Hamlet")                          # no document: the prompt is unchanged
    assert chats(page)[-1]["memory"] == "REMEMBERED"
    monkeypatch.setattr(server, "memory_prompt", lambda *a: "")
    page.turn("who wrote Hamlet")
    assert "memory" not in chats(page)[-1]


def test_unclear_edit_does_not_reach_the_chat_model(page, doc, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    stored = []
    monkeypatch.setattr(server, "record_turn", lambda *a, **k: stored.append(a))
    for text, want in (("文字放大到剛剛好", "我沒聽懂要怎麼改，請換個說法。"), ("put a fresh column over there", "I didn't catch that edit. Please say it another way.")):
        ev, said = page.turn(text, doc)
        assert types(ev) == ["delta", "done"] and said == want
        assert text not in caplog.text
    assert chats(page) == [] and stored == [] and caplog.text.count("command=office_voice") == 2
    page.turn("put a fresh column over there")              # no document open: normal chat
    assert len(chats(page)) == 1 and len(stored) == 1


def test_office_turns_are_not_chat_context(page, doc):
    page.turn(page.says("make it bold", actions=[{"op": "format", "bold": True}]), doc)
    page.turn("put a fresh column over there", doc)
    page.turn("who wrote Hamlet", doc)
    assert chats(page)[-1]["history"] == 0
    page.turn("and when", doc)
    assert chats(page)[-1]["history"] == 2


@pytest.mark.parametrize("text", ["文字縮小到剛好", "把它置中看看", "這裡加粗一下啦", "標題弄漂亮", "多一欄", "第二列弄掉", "儲存格塗滿", "投影片換一下", "加上符號",
                                  "jazz up the title", "another column please", "Fix that row.", "tidy the cells", "swap the slides", "a nicer font",
                                  "split this paragraph", "bullet it", "make everything slightly bigger", "bold please"])
def test_sounds_like_an_edit(text):
    assert sounds_like_edit(text)


@pytest.mark.parametrize("text", ["標題是什麼意思", "要怎麼放大？", "這個字可以放大嗎", "what is a column", "How do I add a row?", "is that a title", "why is bold text heavier",
                                  "我的名字是小明", "列出三個台灣的城市", "你好", "tell me a joke", "my cell phone is broken", "who wrote Hamlet", "介紹投影片的歷史",
                                  "我昨天晚上和朋友一起去看電影然後回家寫了很多很多的字最後累到睡著了", "I went to the library and read a very long book about the history of the title page",
                                  ""])
def test_normal_chat_sentences(text):
    assert not sounds_like_edit(text)


def test_office_event_says_when_voice_editing_is_off(page, monkeypatch):
    assert "voice" not in page.turn("open Writer")[0][0]
    monkeypatch.setattr(page.voice, "enabled", False)
    ev = page.turn("open Writer")[0][0]
    assert ev["type"] == "office" and ev["voice"] is False and ev["file_id"]


def test_fresh_document_gets_the_long_timeout_until_its_first_answer(page, monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(page.voice, "clock", lambda: t[0])
    page.says("write hello", actions=HELLO)
    ms = lambda d: next(e for e in page.turn("write hello", d)[0] if e["type"] == "office_actions")["timeout_ms"]  # noqa: E731
    new = lambda: {"app": "writer", "file_id": page.turn("open Writer")[0][0]["file_id"]}  # noqa: E731
    a = new()
    page.answer = {"ok": False, "error": "timeout"}
    assert ms(a) == 45000                                   # still loading: the next command waits as long
    page.answer = {"ok": True, "results": []}
    t[0] += 20
    assert ms(a) == 45000 and ms(a) == 12000                # answered once: normal from now on
    b = new()
    t[0] += 60
    assert ms(b) == 12000
    c = new()
    assert page.voice._timeout_ms("another-session", c["file_id"]) == 12000
    d = page.turn("write hello")[0][0]                      # opened by the command itself and answered
    assert ms({"app": "writer", "file_id": d["file_id"]}) == 12000
