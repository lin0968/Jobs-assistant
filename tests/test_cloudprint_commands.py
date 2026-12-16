"""7-ELEVEN printing by voice (contract C2): phrases, spellings of speech recognition, negatives, executor flows, /api/turn."""
from __future__ import annotations

import asyncio
import json
import time

import pytest

from conftest import login
from vv import server
from vv.commands.cloudprint import CloudPrintExecutor, parse_cloudprint
from vv.commands.docs import DocsExecutor, parse_docs

KNOWN = ["2026 Q3 季報", "報價單", "Contract ACME", "預算表"]

# (text, expected fields)
PRINT = [
    ("用 7-11 列印季報", {"query": "季報"}), ("用7-ELEVEN列印季報", {"query": "季報"}), ("用小七印合約", {"query": "合約"}),
    ("ibon 列印合約", {"query": "合約"}), ("用 iBon 印報價單", {"query": "報價單"}), ("幫我用 i-bon 列印預算表", {"query": "預算表"}),
    ("用愛蹦列印季報", {"query": "季報"}), ("用 seven eleven 列印季報", {"query": "季報"}), ("去7/11印季報", {"query": "季報"}),
    ("到 7:11 列印合約", {"query": "合約"}), ("用711印季報", {"query": "季報"}), ("在 7-Eleven 便利商店列印會議記錄", {"query": "會議記錄"}),
    ("我要去小七印季報", {"query": "季報"}), ("把合約拿去 7-11 印", {"query": "合約"}), ("把季報送到 7-11", {"query": "季報"}),
    ("把剛剛上傳的檔案送到 7-11 印", {"ref": "last"}), ("把剛剛的文件送到 7-11 印", {"ref": "last"}), ("把剛剛的檔案送到7-11 in。", {"ref": "last"}),
    ("用 7-11 印這份文件", {"ref": "this"}), ("這個拿去小七印", {"ref": "this"}), ("用 7-11 列印", {"ref": "this"}), ("把這份文件用 ibon 印出來", {"ref": "this"}),
    ("我要去便利商店應這份報告。", {"ref": "this"}), ("用 7-11 列印這份檔案", {"ref": "this"}),
    ("列印季報，用 7-11", {"query": "季報"}), ("列印合約到 7-11", {"query": "合約"}), ("請幫我把報價單用小七印出來", {"query": "報價單"}),
    ("用 7-11 列印季報兩份", {"query": "季報", "copies": 2}), ("用小七彩色列印合約", {"query": "合約", "color": True}),
    ("用 7-11 黑白列印季報第 3 到 5 頁", {"query": "季報", "pages": "3-5", "color": False}), ("用 ibon 印季報第二頁，三份", {"query": "季報", "pages": "2", "copies": 3}),
    ("用艾邦列印季報", {"query": "季報"}), ("用艾班印合約", {"query": "合約"}), ("用I幫列印季報", {"query": "季報"}), ("用 i版 印季報", {"query": "季報"}),
    ("用愛辦列印季報", {"query": "季報"}), ("用艾巴恩列印合約", {"query": "合約"}), ("用小七印記報", {"query": "記報"}),
    ("print the quarterly report at 7-Eleven", {"query": "quarterly report"}), ("Print the contract at 7-11", {"query": "contract"}),
    ("print the contract at 7.11.", {"query": "contract"}), ("please print my budget at seven eleven", {"query": "budget"}),
    ("print this document at 7-Eleven", {"ref": "this"}), ("print it at the 7-Eleven", {"ref": "this"}), ("print this with ibon", {"ref": "this"}),
    ("print the file I just uploaded at 7-Eleven", {"ref": "last"}), ("use 7-Eleven to print the contract", {"query": "contract"}),
    ("can you print the contract at 7-Eleven, two copies in color", {"query": "contract", "copies": 2, "color": True}),
    ("print pages 2 to 4 of the contract at 7-Eleven in black and white", {"query": "contract", "pages": "2-4", "color": False}),
    ("send the contract to 7-Eleven", {"query": "contract"}), ("send this to 7-Eleven for printing", {"ref": "this"}),
    ("I want to print the report at 7-Eleven", {"query": "report"}), ("Print the quarterly report with IBON.", {"query": "quarterly report"}),
    ("Send the contract to the iBond machine.", {"query": "contract"}), ("print the contract with I-BOM", {"query": "contract"}),
    ("print the budget with IBAN. ﹔", {"query": "budget"}), ("get the contract printed at 7-Eleven", {"query": "contract"}),
    ("7-Eleven print the contract", {"query": "contract"}), ("print three copies of the contract at the convenience store", {"query": "contract", "copies": 3}),
]
CODE = [
    ("取件碼是 1234567890", {"code": "1234567890"}), ("取件編號 9037552184", {"code": "9037552184"}), ("曲鍵編號是9037552184。", {"code": "9037552184"}),
    ("取見碼是 9037552184", {"code": "9037552184"}), ("取劍碼 9037552184", {"code": "9037552184"}), ("去見編號是9037552184", {"code": "9037552184"}),
    ("7-11 的號碼是 9037552184", {"code": "9037552184"}), ("小七給我的號碼是 9037 552 184", {"code": "9037552184"}),
    ("取件碼是一二三四五六七八九零", {"code": "1234567890"}), ("取件碼是 么兩三四五六拐八勾洞", {"code": "1234567890"}),
    ("取件碼是九零三七，五五二，一八四", {"code": "9037552184"}), ("取件碼是 903 然後 755 再來 2184", {"code": "9037552184"}),
    ("取件碼是 A1B2C3D4", {"code": "A1B2C3D4"}), ("季報的取件碼是 1234567890", {"code": "1234567890", "query": "季報"}),
    ("記住取件碼是 1234567890", {"code": "1234567890"}), ("取件碼改成 1234567891", {"code": "1234567891", "change": True}),
    ("1234567890 是取件碼", {"code": "1234567890"}), ("取件碼是 123", {"code": "123"}), ("我拿到取件碼了", {"code": None}), ("我要輸入取件碼", {"code": None}),
    ("the pickup code is 1234567890", {"code": "1234567890"}), ("the pick up code is 9037-552-184.", {"code": "9037552184"}),
    ("my 7-Eleven code is nine oh three seven, five five two, one eight four", {"code": "9037552184"}),
    ("the pickup code is one two three double five six seven eight nine zero", {"code": "1235567890"}),
    ("pickup code 9 0 3 7 5 5 2 1 8 4", {"code": "9037552184"}), ("pickup code is double oh seven, triple five, 1234", {"code": "0075551234"}),
    ("the code from 7-Eleven is 9037552184", {"code": "9037552184"}), ("the pickup code for the contract is 9037552184", {"code": "9037552184", "query": "contract"}),
    ("the pickup code is A B 1 2 3 4 5 6", {"code": "AB123456"}), ("remember my pickup code is 9037552184", {"code": "9037552184"}),
    ("my ibon code is 903 755 2184", {"code": "9037552184"}), ("I got the pickup code", {"code": None}),
]
BARE = [
    ("1234567890", "1234567890"), ("9037552184。", "9037552184"), ("9037 552 184.", "9037552184"), ("九零三七五五二一八四", "9037552184"), ("是 9037552184", "9037552184"),
    ("nine oh three seven five five two one eight four", "9037552184"), ("it's 9037552184", "9037552184"), ("the code is 9037552184", "9037552184"),
    ("號碼是 9037552184", "9037552184"), ("好了，9037552184，謝謝", "9037552184"), ("9037-552-184", "9037552184"), ("九零三七 嗯 五五二 一八四", "9037552184"),
    ("ok, 9037552184 thanks", "9037552184"), ("不對，是 9037552185", "9037552185"),
]
OTHERS = [
    ("我的 7-11 取件碼", {}, "list"), ("我有哪些取件碼", {}, "list"), ("列出我的取件編號", {}, "list"), ("取件碼清單", {}, "list"), ("顯示我的取件碼", {}, "list"),
    ("我的取件碼", {}, "list"), ("my 7-Eleven codes", {}, "list"), ("show my pickup codes", {}, "list"), ("what pickup codes do I have", {}, "list"),
    ("list my 7-Eleven codes", {}, "list"), ("我的曲劍碼", {}, "list"), ("取見嗎?", {}, "list"),
    ("季報的取件碼是多少", {"query": "季報"}, "show"), ("告訴我合約的取件編號", {"query": "合約"}, "show"), ("取件碼是多少", {"query": None}, "show"),
    ("季報的取件碼", {"query": "季報"}, "show"), ("what's the pickup code for the quarterly report", {"query": "quarterly report"}, "show"),
    ("what is my pickup code", {"query": None}, "show"), ("show the pickup code for the contract", {"query": "contract"}, "show"),
    ("when does my pickup code expire", {"query": None}, "show"), ("我的取件碼什麼時候到期", {"query": None}, "show"),
    ("顯示 QR code", {"query": None}, "show_qr"), ("給我看 QR code", {}, "show_qr"), ("打開季報的 QR code", {"query": "季報"}, "show_qr"), ("開啟 QR code", {}, "show_qr"),
    ("show the QR code", {"query": None}, "show_qr"), ("show me the QR code for the contract", {"query": "contract"}, "show_qr"), ("QR code", {}, "show_qr"),
    ("刪除季報的取件碼", {"query": "季報"}, "delete"), ("把合約的取件碼刪掉", {"query": "合約"}, "delete"), ("刪掉取件碼", {"query": None}, "delete"),
    ("delete the pickup code for the contract", {"query": "contract"}, "delete"), ("remove my 7-Eleven code", {"query": None}, "delete"), ("forget the pickup code", {}, "delete"),
    ("在 ibon 怎麼印", {}, "steps"), ("到了 7-11 要怎麼印", {}, "steps"), ("ibon 要怎麼操作", {}, "steps"), ("取件碼怎麼用", {}, "steps"), ("在機台怎麼列印", {}, "steps"),
    ("在基臺上怎麼印", {}, "steps"), ("怎麼用 7-11 列印", {}, "steps"), ("how do I print it at the machine", {}, "steps"), ("how do I print at 7-Eleven", {}, "steps"),
    ("what do I press on the ibon machine", {}, "steps"), ("How do I print it at the I-BOM machine?", {}, "steps"), ("how do I use the pickup code", {}, "steps"),
]
NEGATIVE = [
    "7-11 幾點關門", "小七的咖啡多少錢", "附近有 7-11 嗎", "最近的小七在哪裡", "7-11 有賣雨傘嗎", "7-11 列印一張多少錢", "小七可以印照片嗎", "我昨天在 7-11 印了一份合約",
    "列印季報", "把合約印出來", "印這個", "列印 7-11 的合約", "列印 7/11 的會議記錄", "7-11月的報表", "驗證碼是 1234", "我的密碼是 123456", "統一編號是 12345678",
    "7-11 的電話號碼是多少", "7-11 的發票號碼是 AB12345678", "包裹的取件碼是 12345678", "提醒我明天去 7-11 印合約", "我要去見媽媽", "ibon 怎麼買高鐵票", "7-11 怎麼去",
    "設定 7 點 11 分的鬧鐘", "不要用 7-11 印", "什麼是取件碼", "艾邦是誰", "小七是一隻貓", "QR code 是什麼", "幫我做一個 QR code", "全家可以印季報嗎", "在全家便利商店印合約",
    "is there a 7-Eleven nearby", "what time does 7-Eleven close", "how much is coffee at 7-Eleven", "print the report", "print this", "print the 7-Eleven contract",
    "print the proposal for 7-Eleven", "my error code is 404", "the door code is 123456", "my zip code is 90210", "I printed the report at 7-Eleven yesterday",
    "how much does it cost to print at 7-Eleven", "remind me to print the report at 7-Eleven", "does 7-Eleven print photos", "what is an IBAN number", "my IBAN is 1234567890",
    "show me the code", "read the code again", "how do I get to 7-Eleven", "how do I buy a ticket at the ibon machine", "what is a pickup code", "make a QR code for my website",
    "scan this QR code", "the parcel pickup code is 123456", "call 0912345678", "1234567890", "yes", "好", "第二個", "取消", "seven eleven is my favourite store", "don't print it at 7-Eleven",
    "set an alarm for 7:11", "what is 7-11", "write a poem about 7-Eleven", "print hello world in python at 7-Eleven",
]


def _check(text, op, want, **kw):
    r = parse_cloudprint(text, known=KNOWN, **kw)
    assert r is not None, f"{text!r}: not recognised"
    assert r.op == op, f"{text!r}: {r}"
    for k, v in want.items():
        assert getattr(r, k) == v, f"{text!r}: {r}"
    if op == "print":
        assert (r.query is None) != (r.ref is None), f"{text!r}: {r}"


@pytest.mark.parametrize("text,want", PRINT, ids=[x[0] for x in PRINT])
def test_print(text, want):
    _check(text, "print", want)


@pytest.mark.parametrize("text,want", CODE, ids=[x[0] for x in CODE])
def test_code(text, want):
    _check(text, "code", want)


@pytest.mark.parametrize("text,code", BARE, ids=[x[0] for x in BARE])
def test_code_alone_only_while_waiting(text, code):
    assert parse_cloudprint(text, known=KNOWN) is None
    _check(text, "code", {"code": code}, pending="code")


@pytest.mark.parametrize("text,want,op", OTHERS, ids=[x[0] for x in OTHERS])
def test_codes_and_steps(text, want, op):
    _check(text, op, want)
    _check(text, op, want, has_codes=True)


@pytest.mark.parametrize("text", NEGATIVE)
def test_not_ours(text):
    for kw in ({}, {"has_codes": True}, {"known": KNOWN, "has_codes": True}):
        assert parse_cloudprint(text, **kw) is None, (kw, parse_cloudprint(text, **kw))


# --- executor with a fake backend (the methods of contract C1) --------------------------------------------------------
class CloudPrintError(Exception):
    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class FakeStore:
    def __init__(self, docs):
        self.docs, self.touched = [dict(d) for d in docs], []

    def list(self, user):
        return list(self.docs)

    def focus(self, user):
        return self.docs[0] if self.docs else None

    def last_upload(self, user):
        return self.docs[-1] if self.docs else None

    def touch(self, user, doc_id):
        self.touched.append(doc_id)


class FakeCP:
    def __init__(self, wall, consent=True):
        self.wall, self.consent, self.jobs, self.saved, self.prepared, self.fail = wall, consent, [], [], [], None
        self.parts, self.warnings, self.n = 1, [], 0

    def has_consent(self, user):
        return self.consent

    def give_consent(self, user):
        self.consent = True

    def prepare(self, user, doc_id, *, color=None, copies=1, pages=""):
        if self.fail:
            raise CloudPrintError(self.fail)
        self.prepared.append((doc_id, color, copies, pages))
        self.n += 1
        title = next(d["title"] for d in DOCS if d["id"] == doc_id)
        job = {"id": f"job{self.n}", "doc_id": doc_id, "title": title, "files": [{"n": i + 1} for i in range(self.parts)], "pages": 3,
               "cost": {"bw": 9 * copies, "color": 30 * copies, "currency": "TWD"}, "color": color, "copies": copies,
               "warnings": self.warnings, "created": self.wall()}
        self.jobs.append(job)
        return job

    def job(self, user, job_id):
        return next((j for j in self.jobs if j["id"] == job_id), None)

    def waiting_job(self, user):
        done = {c["job_id"] for c in self.saved}
        return next((j for j in reversed(self.jobs) if j["id"] not in done), None)

    def add_code(self, user, code, job_id=None, source="typed"):
        code = "".join(c for c in code.upper() if c.isalnum())
        if not 6 <= len(code) <= 10:
            raise CloudPrintError("bad_code")
        job = self.job(user, job_id) if job_id else None
        self.n += 1
        c = {"id": f"code{self.n}", "job_id": job_id, "code": code, "title": job["title"] if job else "", "doc_id": job["doc_id"] if job else None,
             "source": source, "expires": self.wall() + 72 * 3600, "check": not (len(code) == 10 and code.isdigit()), "has_qr": False}
        self.saved.append(c)
        return c

    def change_code(self, user, code_id, code):
        c = self.code(user, code_id)
        c["code"] = code
        return c

    def codes(self, user):
        return list(reversed(self.saved))

    def code(self, user, code_id):
        return next((c for c in self.saved if c["id"] == code_id), None)

    def delete_code(self, user, code_id):
        n = len(self.saved)
        self.saved = [c for c in self.saved if c["id"] != code_id]
        return len(self.saved) < n


DOCS = [{"id": "a" * 16, "title": "2026 Q3 季報"}, {"id": "b" * 16, "title": "報價單"}, {"id": "c" * 16, "title": "Contract ACME"}]


class Talk:
    """One user talking to the executor; `say` is a whole turn without the server."""
    def __init__(self, docs=DOCS, consent=True):
        self.clock, self.wall = Clock(), Clock(1_800_000_000.0)
        self.store, self.cp = FakeStore(docs), FakeCP(self.wall, consent)
        self.ex = CloudPrintExecutor(self.cp, self.store, clock=self.clock, wall=self.wall)
        self.events = []

    def wait(self, sec):
        self.clock.t += sec
        self.wall.t += sec

    def match(self, text, others=()):
        return self.ex.match("alice", text, [d["title"] for d in self.store.docs], others)

    def say(self, text, lang="zh", others=(), **kw):
        cmd = self.match(text, others)
        assert cmd is not None, text

        async def go():
            return [ev async for ev in self.ex.steps(cmd, lang, "alice", **kw)]
        *self.events, res = asyncio.run(go())
        assert res.kind == "cloudprint" and not any(w in res.say for w in ("已上傳", "上傳好了", "I uploaded", "has been uploaded", "printed it"))
        return res


def op(res):
    return res.action["op"]


def test_first_time_consent_then_goes_on():
    t = Talk(consent=False)
    r = t.say("用 7-11 列印季報，兩份彩色")
    assert op(r) == "consent" and "72" in r.say and "下載" in r.say and r.say.endswith("？") and not t.cp.prepared
    r = t.say("好")
    assert t.cp.consent and op(r) == "guide" and t.cp.prepared == [("a" * 16, True, 2, "")]
    assert t.events[0]["action"] == {"type": "cloudprint", "op": "preparing", "title": "2026 Q3 季報"} and t.events[0]["kind"] == "cloudprint"
    assert "2026 Q3 季報" in r.say and "3 頁" in r.say and "60 元" in r.say and "自己上傳" in r.say and "取件編號" in r.say
    assert t.store.touched == ["a" * 16]


@pytest.mark.parametrize("no,lang", [("不要", "zh"), ("我不同意", "zh"), ("no, I don't agree", "en"), ("cancel", "en")])
def test_consent_refused(no, lang):
    t = Talk(consent=False)
    t.say("print the contract at 7-Eleven" if lang == "en" else "用 7-11 列印季報", lang)
    r = t.say(no, lang)
    assert op(r) == "none" and not t.cp.consent and not t.cp.prepared and t.match("好") is None


@pytest.mark.parametrize("yes", ["好", "我同意", "可以，繼續", "yes", "I agree", "sure, go ahead", "that's fine", "OK"])
def test_consent_words(yes):
    t = Talk(consent=False)
    t.say("用 7-11 列印季報")
    assert op(t.say(yes)) == "guide"


def test_consent_expires_and_agreeing_on_the_card_ends_the_question():
    t = Talk(consent=False)
    t.say("用 7-11 列印季報")
    t.wait(91)
    assert t.match("好") is None and not t.cp.consent
    t.say("用 7-11 列印季報")
    t.cp.consent = True                   # tapped on the card
    assert t.match("好") is None


def test_guide_lines_en():
    t = Talk()
    r = t.say("print the contract at 7-Eleven", "en")
    assert r.say == ("“Contract ACME” is ready: 3 pages, about NT$9 in black and white or NT$30 in colour. Download it from the card, "
                     "upload it yourself on 7-ELEVEN's page, then tell me the pickup code.")
    assert r.action["job"]["id"] == "job1"
    r = t.say("print the contract at 7-Eleven, two copies in black and white", "en")
    assert "2 copies, about NT$18 in black and white." in r.say


def test_numbered_choice():
    docs = [{"id": "1" * 16, "title": "Q2 季報"}, {"id": "2" * 16, "title": "Q3 季報"}]
    DOCS.extend(docs)
    try:
        for answer, doc in (("第二個", 1), ("the second one", 1), ("1", 0), ("最後一個", 1), ("Q2 那個", 0)):
            t = Talk(docs)
            r = t.say("用 7-11 列印季報")
            assert op(r) == "choose" and len(r.action["candidates"]) == 2 and "1. " in r.say and "第幾個" in r.say
            want = r.action["candidates"][doc] if "Q2" not in answer else docs[0]
            r = t.say(answer)
            assert op(r) == "guide" and r.action["job"]["doc_id"] == want["id"], answer
        t = Talk(docs)
        t.say("用 7-11 列印季報")
        assert "1 到 2" in t.say("第五個").say and op(t.say("第一個")) == "guide"
        t.say("用 7-11 列印季報")
        t.wait(91)
        assert t.match("第一個") is None
    finally:
        del DOCS[-2:]


def test_not_found_and_empty_library():
    r = Talk().say("用 7-11 列印員工手冊")
    assert r.action == {"type": "docs", "op": "list", "q": ""} and "員工手冊" in r.say and "清單" in r.say
    r = Talk([]).say("print this at 7-Eleven", "en")
    assert r.action["type"] == "docs" and "no documents" in r.say


def test_confidential_every_time():
    t = Talk()
    t.cp.warnings = ["confidential"]
    for _ in range(2):
        r = t.say("用 7-11 列印季報")
        assert "機密" in r.say and op(r) == "guide"
    assert "confidential" in t.say("print the contract at 7-Eleven", "en").say


def test_code_read_back_and_correction():
    t = Talk()
    t.say("用 7-11 列印季報")
    r = t.say("九零三七，五五二，一八四")
    assert op(r) == "code" and r.action["code"]["code"] == "9037552184" and r.action["code"]["source"] == "spoken"
    assert "9、0、3、7、5、5、2、1、8、4" in r.say and "核對" in r.say and "2026 Q3 季報" in r.say
    r = t.say("不對，是 9037552185")
    assert [c["code"] for c in t.cp.saved] == ["9037552185"] and "9、0、3、7、5、5、2、1、8、5" in r.say
    t.wait(200)
    assert t.match("9037552186") is None            # digits alone: only shortly after
    r = t.say("取件碼改成 9037552186")
    assert [c["code"] for c in t.cp.saved] == ["9037552186"]
    r = t.say("what's my pickup code", "en")
    assert "9, 0, 3, 7, 5, 5, 2, 1, 8, 6" in r.say and op(r) == "code"


def test_code_lengths():
    t = Talk()
    t.say("用 7-11 列印季報")
    r = t.say("取件碼是 123")
    assert op(r) == "ask_code" and not t.cp.saved and "6 到 10" in r.say and "3 個" in r.say
    r = t.say("the pickup code is 12345678", "en")
    assert op(r) == "code" and "usually have 10 digits" in r.say and "8 characters" in r.say
    assert op(Talk().say("我拿到取件碼了")) == "ask_code"


def test_bare_digits_only_ten_minutes_but_the_job_still_waits():
    t = Talk()
    assert t.match("9037552184") is None
    t.say("用 7-11 列印季報")
    assert t.match("9037552184").code == "9037552184"
    t.wait(601)
    assert t.match("9037552184") is None
    assert op(t.say("the code is 9037552184", "en")) == "code" and t.cp.saved[0]["title"] == "2026 Q3 季報"
    assert t.cp.waiting_job("alice") is None


def test_cancel_after_the_guide_card():
    t = Talk()
    t.say("用 7-11 列印季報")
    assert t.match("好") is None                    # no question is open
    assert op(t.say("算了")) == "none" and t.match("9037552184") is None
    assert op(t.say("取件碼是 9037552184")) == "code"


def test_several_files_several_codes():
    t = Talk()
    t.cp.parts = 2
    r = t.say("用 7-11 列印季報")
    assert "2 次" in r.say and "每個檔案有自己的取件編號" in r.say
    r = t.say("1111111111")
    assert "還有 1 個" in r.say and t.cp.waiting_job("alice") is None
    r = t.say("2222222222")
    assert "還有" not in r.say and [(c["code"], c["job_id"]) for c in t.cp.saved] == [("1111111111", "job1"), ("2222222222", "job1")]


@pytest.mark.parametrize("code,zh,en", [("not_found", "找不到", "can't find"), ("not_printable", "PDF", "printable"), ("too_large", "15 MB", "15 MB"),
                                        ("something_else", "稍後再試", "try again later")])
def test_backend_errors_are_honest(code, zh, en):
    t = Talk()
    t.cp.fail = code
    r = t.say("用 7-11 列印季報")
    assert op(r) == "none" and zh in r.say and r.data["error"] == code
    assert en in t.say("print the contract at 7-Eleven", "en").say


def _with_codes(*titles):
    t = Talk()
    for i, title in enumerate(titles):
        c = t.cp.add_code("alice", f"{i + 1}" * 10)
        c["title"], c["doc_id"] = title, next(d["id"] for d in DOCS if d["title"] == title)
    return t


def test_list_show_and_qr():
    t = _with_codes("2026 Q3 季報", "Contract ACME")
    r = t.say("我的 7-11 取件碼")
    assert op(r) == "list" and len(r.action["codes"]) == 2 and "2 個" in r.say
    r = t.say("季報的取件碼是多少")
    assert op(r) == "code" and r.action["code"]["code"] == "1" * 10 and "到" in r.say
    assert op(t.say("取件碼是多少")) == "list"           # two codes: show both
    r = t.say("show the QR code for the contract", "en")
    assert op(r) == "code" and "don't have" in r.say and "qr" not in r.action
    t.cp.saved[0]["has_qr"] = True
    r = t.say("顯示 QR code")
    assert r.action["code"]["title"] == "2026 Q3 季報" and r.action["qr"] is True
    assert "沒有" in t.say("報價單的取件碼是多少").say
    assert op(Talk().say("我的 7-11 取件碼")) == "none"


def test_delete_asks_first():
    t = _with_codes("2026 Q3 季報", "Contract ACME")
    r = t.say("刪除季報的取件碼")
    assert op(r) == "delete_confirm" and len(t.cp.saved) == 2 and r.say.startswith("要刪除")
    assert op(t.say("不要")) == "none" and len(t.cp.saved) == 2
    t.say("delete the pickup code for the contract", "en")
    r = t.say("yes", "en")
    assert r.action == {"type": "cloudprint", "op": "deleted", "id": "code2"} and [c["title"] for c in t.cp.saved] == ["2026 Q3 季報"]
    t = _with_codes("2026 Q3 季報", "Contract ACME")
    assert "第幾個" in t.say("刪掉取件碼").say
    assert op(t.say("第一個")) == "delete_confirm" and op(t.say("刪除")) == "deleted" and len(t.cp.saved) == 1
    t.say("刪掉取件碼")
    t.wait(91)
    assert t.match("好") is None


def test_steps_line():
    r = Talk().say("在 ibon 怎麼印")
    assert op(r) == "steps" and "左上角" in r.say and "櫃台付款" in r.say


def test_yes_answers_the_newest_question():
    t = Talk(consent=False)
    t.say("用 7-11 列印季報")
    asked = t.clock.t
    assert t.match("好", others=(asked + 5, None)) is None       # the printer asked later
    assert t.match("好", others=(asked - 5, None)).op == "confirm"
    t.ex.drop_question("alice")
    assert t.match("好") is None


def test_open_document_is_saved_first():
    class Saved:
        doc, error = DOCS[1], None

    async def save(card):
        assert card == {"app": "writer", "file_id": "f" * 16}
        yield {"type": "office_actions", "id": "1"}
        yield Saved()
    card = {"app": "writer", "file_id": "f" * 16}
    t = Talk(consent=False)
    t.say("用 7-11 印這份文件", open_doc=card, save_open=save)
    r = t.say("好", save_open=save)                  # the card that was open when the user asked
    assert [e["type"] for e in t.events] == ["office_actions", "command"] and t.cp.prepared[0][0] == "b" * 16 and op(r) == "guide"
    Saved.doc, Saved.error = None, "timeout"
    r = t.say("print this at 7-Eleven", "en", open_doc=card, save_open=save)
    assert op(r) == "none" and "isn't saved" in r.say and len(t.cp.prepared) == 1
    r = t.say("用 7-11 列印合約", open_doc=card, save_open=save)       # named: the open card does not matter
    assert t.cp.prepared[-1][0] == "c" * 16
