"""Document voice commands (docs-commands, contract C2): blind sets, parser, executor (pending/confirm/cancel/TTL,
choose), and the /api/turn wiring with a fake store and a fake job maker."""
from __future__ import annotations

import asyncio
import json
import pathlib
import time

import pytest

from conftest import login
from vv import server
from vv.commands import parse as parse_command
from vv.commands.docs import DocCommand, DocsExecutor, parse_docs

DATA = pathlib.Path(__file__).parent / "commands_data"
FIELDS = ("query", "ref", "copies", "pages", "duplex", "color")


def _blind(name):
    return [json.loads(l) for l in (DATA / name).read_text(encoding="utf-8").splitlines() if l.strip()]


def _ok(case) -> bool:
    r = parse_docs(case["text"])
    if case["op"] is None:
        return r is None
    return r is not None and r.op == case["op"] and all(getattr(r, k) == case[k] for k in FIELDS if k in case)


@pytest.mark.parametrize("name", ["docs_zh.jsonl", "docs_en.jsonl"])
def test_blind_set(name):
    cases = _blind(name)
    good = [c for c in cases if _ok(c)]
    negatives = [c for c in cases if c["op"] is None]
    assert len(cases) >= 40 and len(negatives) >= 10
    assert all(_ok(c) for c in negatives), [c["text"] for c in negatives if not _ok(c)]
    assert len(good) / len(cases) >= 0.9, [c["text"] for c in cases if not _ok(c)]


def test_existing_command_sets_are_not_stolen():
    for f in DATA.glob("commands_blind*.json"):
        for c in json.loads(f.read_text(encoding="utf-8")):
            assert parse_docs(c["text"]) is None, c["text"]


def test_confirm_cancel_only_when_pending():
    for t in ("好", "yes", "印吧", "OK", "不要", "cancel", "第二個", "the second one", "number 2"):
        assert parse_docs(t) is None or parse_docs(t).op not in ("confirm", "cancel", "pick"), t
    assert parse_docs("好", pending=True).op == "confirm"
    assert parse_docs("yes", pending=True).op == "confirm"
    assert parse_docs("印吧", pending=True).op == "confirm"
    assert parse_docs("不要", pending=True).op == "cancel"
    assert parse_docs("cancel", pending=True).op == "cancel"
    assert parse_docs("第二個", pending=True).index == 2
    assert parse_docs("the second one", pending=True).index == 2
    assert parse_docs("number 3", pending=True).index == 3
    # the timer/list commands still parse as before
    assert parse_command("set a timer for 5 minutes").kind == "timer_start"


def test_known_title_makes_open_and_ask():
    known = ["2026 Q3 季報", "Budget 2027"]
    assert parse_docs("打開 Q3 季報", known=known).op == "open"
    c = parse_docs("Q3 季報的結論是什麼？", known=known)
    assert c.op == "ask" and c.query == "2026 Q3 季報"
    assert parse_docs("Q3 季報的結論是什麼？") is None   # no explicit reference and no known title


# --- executor with a fake store (same methods as the C1 DocStore) -------------------------------------------------
class FakeStore:
    def __init__(self, docs=()):
        self.docs = {d["id"]: dict(d) for d in docs}
        self.touched = []

    def list(self, user):
        return sorted(self.docs.values(), key=lambda d: -d["uploaded"])

    def get(self, user, doc_id):
        return self.docs.get(doc_id)

    def touch(self, user, doc_id):
        self.touched.append(doc_id)
        self.docs[doc_id]["last_used"] = time.time()

    def focus(self, user):
        return max(self.docs.values(), key=lambda d: max(d["uploaded"], d["last_used"]), default=None)

    def last_upload(self, user):
        return max(self.docs.values(), key=lambda d: d["uploaded"], default=None)

    def delete_all(self, user):
        n = len(self.docs)
        self.docs.clear()
        return n


def D(i, title, pages=12, uploaded=0.0):
    return {"id": f"{i:016x}", "title": title, "name": title + ".pdf", "type": "pdf", "pages": pages,
            "size": 1000, "uploaded": uploaded or 1000.0 + i, "last_used": 0.0, "tags": [], "has_text": True,
            "scope": "user"}


def fake_job(store, user, doc_id, opts):
    return {"id": "job1", "doc_id": doc_id, "title": store.get(user, doc_id)["title"], "pages_total": 12,
            "url": "/api/docs/print/tok", "expires": time.time() + 300, **opts}


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def run(ex, text, lang="zh", user="alice", printer=None):
    cmd = parse_docs(text, pending=ex.has_pending(user), known=ex.titles(user))
    assert cmd is not None, text
    return asyncio.run(ex.run(cmd, lang, user, printer=printer))


def make(docs=None, **kw):
    store = FakeStore(docs if docs is not None else [D(1, "2026 Q3 季報"), D(2, "報價單", 2), D(3, "Contract ACME", 5)])
    return DocsExecutor(store, job_maker=fake_job, **kw), store


def test_print_confirm_then_yes():
    ex, store = make()
    r = run(ex, "列印季報", printer="HP LaserJet")
    assert r.kind == "docs" and r.action["op"] == "print_confirm"
    assert r.action["doc"]["title"] == "2026 Q3 季報"
    assert r.say == "要印『2026 Q3 季報』共 12 頁，印到 HP LaserJet 嗎？"
    r = run(ex, "好")
    assert r.action["op"] == "print_go" and r.action["job"]["doc_id"] == f"{1:016x}"
    assert store.touched == [f"{1:016x}"] and not ex.has_pending("alice")


def test_print_options_and_cancel_en():
    ex, _ = make()
    r = run(ex, "print the contract, pages 2 to 3, two copies, double-sided, black and white", "en")
    o = r.action["opts"]
    assert (o["pages"], o["copies"], o["duplex"], o["color"]) == ("2-3", 2, "long", False)
    assert "pages 2 to 3" in r.say and "2 copies" in r.say
    r = run(ex, "cancel", "en")
    assert r.action["op"] == "print_cancel" and not ex.has_pending("alice")


def test_last_upload_and_focus():
    ex, store = make()
    r = run(ex, "把剛剛上傳的檔案印兩份")
    assert r.action["doc"]["title"] == "Contract ACME" and r.action["opts"]["copies"] == 2
    store.touch("alice", f"{2:016x}")
    r = run(ex, "印這個")
    assert r.action["doc"]["title"] == "報價單"


def test_pending_expires_after_ttl():
    clock = Clock()
    ex, _ = make(clock=clock)
    run(ex, "列印季報")
    assert ex.has_pending("alice")
    clock.t += 91
    assert not ex.has_pending("alice")
    assert parse_docs("好", pending=ex.has_pending("alice")) is None


def test_pending_is_per_user():
    ex, _ = make()
    run(ex, "列印季報", user="alice")
    assert ex.has_pending("alice") and not ex.has_pending("bob")


def test_choose_then_pick():
    ex, _ = make([D(1, "2026 Q2 季報"), D(2, "2026 Q3 季報"), D(3, "合約")])
    r = run(ex, "列印季報")
    assert r.action["op"] == "choose" and len(r.action["candidates"]) == 2 and "第幾個" in r.say
    second = r.action["candidates"][1]["title"]
    r = run(ex, "第二個")
    assert r.action["op"] == "print_confirm" and r.action["doc"]["title"] == second
    r = run(ex, "yes")
    assert r.action["op"] == "print_go"


def test_not_found_offers_list():
    ex, _ = make()
    r = run(ex, "列印員工手冊")
    assert r.action == {"type": "docs", "op": "list", "q": ""}
    assert r.say == "找不到叫『員工手冊』的文件，要看文件清單嗎？"
    r = run(ex, "print the employee handbook", "en")
    assert "couldn't find a document called" in r.say


def test_empty_library():
    ex, _ = make([])
    r = run(ex, "print this", "en")
    assert r.action["op"] == "list" and "no documents" in r.say


def test_list_open_printer_status():
    ex, _ = make()
    assert run(ex, "我有哪些文件").action == {"type": "docs", "op": "list", "q": ""}
    r = run(ex, "打開合約")
    assert r.action["op"] == "open" and r.action["doc"]["title"] == "Contract ACME"
    r = run(ex, "which printer is selected", "en", printer="HP LaserJet")
    assert r.action["op"] == "printer_status" and "HP LaserJet" in r.say
    assert "Settings" in run(ex, "printer status", "en").say


def test_delete_all_needs_confirmation():
    ex, store = make()
    r = run(ex, "刪除我所有的文件")
    assert r.action["op"] == "delete_confirm" and store.docs
    r = run(ex, "不要")
    assert store.docs and not ex.has_pending("alice")
    run(ex, "delete all my documents", "en")
    r = run(ex, "yes", "en")
    assert not store.docs and r.data["deleted"] == 3


def test_summary_and_ask_through_qa():
    class QA:
        async def summarize(self, user, doc_id, lang):
            return f"summary of {doc_id} in {lang}"

        async def ask(self, user, doc_id, q, lang):
            return f"answer to {q}"
    ex, _ = make()
    assert "isn't available" in run(ex, "summarize this document", "en").say or "aren't available" in run(ex, "summarize this document", "en").say
    ex.qa = QA()
    assert run(ex, "summarize this document", "en").say.startswith("summary of")
    assert run(ex, "這份合約的付款期限是什麼時候？").say == "answer to 這份合約的付款期限是什麼時候？"


def test_confirm_without_job_maker_is_safe(monkeypatch):
    import vv.commands.docs as d
    monkeypatch.setattr(d, "_default_job_maker", lambda: None)
    ex = DocsExecutor(FakeStore([D(1, "季報")]))
    run(ex, "列印季報")
    r = run(ex, "好")
    assert r.action["op"] == "none" and "還沒開啟" in r.say


# --- /api/turn wiring -----------------------------------------------------------------------------------------------
def _events(resp):
    assert resp.status_code == 200, resp.text
    return [json.loads(l) for l in resp.text.splitlines() if l.strip()]


def test_turn_print_confirm_then_yes(app_client, monkeypatch):
    c, fake = app_client, app_client.fake
    ex, _ = make()
    monkeypatch.setattr(server.S, "docs", ex)
    assert login(c).status_code == 200
    ev = _events(c.post("/api/turn", data={"text": "print the contract", "speak": "0", "printer": "HP LaserJet"}))
    cmd = [e for e in ev if e["type"] == "command"]
    assert cmd and cmd[0]["kind"] == "docs" and cmd[0]["action"]["op"] == "print_confirm", ev
    assert "HP LaserJet" in cmd[0]["say"] and ev[-1]["type"] == "done"
    ev = _events(c.post("/api/turn", data={"text": "yes", "speak": "0"}))
    cmd = [e for e in ev if e["type"] == "command"]
    assert cmd[0]["action"]["op"] == "print_go" and cmd[0]["action"]["job"]["url"].startswith("/api/docs/print/")
    assert all("say" in call for call in fake.calls)   # fixed lines, no LLM call
    # without a pending print, "yes" is a normal chat turn
    n = len(fake.calls)
    ev = _events(c.post("/api/turn", data={"text": "yes", "speak": "0"}))
    assert not [e for e in ev if e["type"] == "command"] and len(fake.calls) > n


def test_turn_timer_still_works_with_docs(app_client, monkeypatch):
    ex, _ = make()
    monkeypatch.setattr(server.S, "docs", ex)
    assert login(app_client).status_code == 200
    ev = _events(app_client.post("/api/turn", data={"text": "set a timer for 5 minutes", "speak": "0"}))
    assert [e for e in ev if e["type"] == "command"][0]["kind"].startswith("timer")
