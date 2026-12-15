"""Office voice editing end to end: commands typed in the page -> parser -> page -> script in a real Collabora -> the saved
file is read back and checked. Fake models, temp users and data; one app, one Collabora and one browser for the module.

    PLAYWRIGHT_BROWSERS_PATH=... python -m pytest tests/test_office_voice_e2e.py -q       (VV_E2E_PORT, VV_E2E_OFFICE_PORT)

Skipped without coolwsd (scripts/install_collabora.sh) or the Playwright browser. The tests of one app share a document and
run in order.
"""
from __future__ import annotations

import shutil

import pytest

pw_api = pytest.importorskip("playwright.sync_api")
if shutil.which("coolwsd") is None:
    pytest.skip("Collabora (coolwsd) is not installed", allow_module_level=True)

from office_e2e.stack import Office, Stack  # noqa: E402

REPLY, DRAFT = "This is a test reply from the fake model.", "Summer is warm and bright."     # office_e2e/fake_server.py


@pytest.fixture(scope="module")
def session():
    with pw_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except pw_api.Error as e:
            pytest.skip(f"Chromium for Playwright is missing: {str(e).splitlines()[0]}")
        with Stack() as stack:
            made = {}

            def get(user) -> Office:
                if user not in made:
                    made[user] = Office(browser, stack, user)
                return made[user]
            get.made = made
            yield get
            for s in made.values():
                s.close()
        browser.close()


@pytest.fixture
def w(session):
    """An empty Writer document."""
    s = session("writer1")
    s.empty_writer()
    return s


@pytest.fixture
def w2(session):     # a second user: at most 40 commands per minute and user
    s = session("writer2")
    s.empty_writer()
    return s


# ---------------------------------------------------------------- Writer
def test_write_without_a_document_opens_writer(session):
    s = session("writer1")
    t = s.do("write hello", "insert_text")
    assert t.opened["app"] == "writer" and t.office_field is None and 0 < len(t.answer) < 40
    assert s.read().text.strip() == "hello"
    t = s.do("寫 你好世界", "insert_text")
    assert t.opened is None and t.office_field == {"app": "writer", "file_id": s.file_id} and "好了" in t.answer
    text = s.read().text
    assert "hello" in text and "你好世界" in text


def test_bold_italic_underline(w):
    w.do("write hello")
    w.do("make it bold", "format")
    r = w.read().run("hello")
    assert r.bold and not r.italic and not r.underline
    w.do("make it italic", "format")
    w.do("underline it", "format")
    r = w.read().run("hello")
    assert r.bold and r.italic and r.underline


def test_font_size_absolute_and_relative(w):
    w.do("write hello")
    assert w.read().run("hello").size == 12
    w.do("make the text twice as big", "format")
    assert w.read().run("hello").size == 24
    w.do("字縮小一半", "format")
    assert w.read().run("hello").size == 12
    w.do("font size 24", "format")
    r = w.read().run("hello")
    assert r.size == 24 and r.size_asian == 24


def test_heading_and_title_colour(w):
    w.do("write Sales report")
    w.do("make it heading 1", "para")
    p = w.read().para("Sales report")
    assert p.style == "Heading 1" and p.level == 1
    w.do("標題改成紅色", "format")
    assert {r.color for r in w.read().para("Sales report").runs} == {"#ff0000"}


def test_center_and_bullets(w):
    w.do("write hello")
    w.do("center the text", "para")
    assert w.read().para("hello").align == "center"
    w.do("make it a bullet list", "para")
    assert w.read().para("hello").list == "bullet"


def test_undo_and_redo_are_one_command(w):
    w.do("write hello")
    w.do("make it bold and red")
    w.do("undo", "undo")
    r = w.read().run("hello")
    assert not r.bold and r.color != "#ff0000"
    w.do("redo", "redo")
    r = w.read().run("hello")
    assert r.bold and r.color == "#ff0000"


def test_compound_command_is_one_undo_step(w2):
    w2.do("write first")
    w2.do("write hello in red and bold")
    d = w2.read()
    r = d.run("hello")
    assert r.bold and r.color == "#ff0000" and "in red" not in d.text
    assert not d.run("first").bold
    w2.do("復原", "undo")
    assert w2.read().text.strip() == "first"


def test_replace_all_asks_first(w2):
    w2.do("write the cat saw the cat")
    for answer, text in (("no", "the cat saw the cat"), ("yes", "the dog saw the dog")):
        t = w2.say("replace all cat with dog")
        assert t.ok and not t.sent and "?" in t.answer, t
        assert w2.read().text.strip() == "the cat saw the cat"
        t = w2.do(answer, *(["replace"] if answer == "yes" else []))
        assert bool(t.sent) == (answer == "yes"), t
        assert w2.read().text.strip() == text


def test_model_draft_is_one_undo_step(w2):
    w2.do("write My holiday")
    t = w2.do("write a short paragraph about summer", "insert_text", "para", "clear_format")   # its own plain paragraph
    assert t.actions[0]["text"] == DRAFT and DRAFT in w2.read().text
    w2.do("undo", "undo")
    assert w2.read().text.strip() == "My holiday"


def test_chinese_text_formatting(w2):
    """The Asian character properties must change too, or Chinese text would stay as it was."""
    w2.do("寫 我愛台灣")
    w2.do("加粗", "format")
    w2.do("字體大小24", "format")
    r = w2.read().run("我愛台灣")
    assert r.bold_asian and r.size_asian == 24 and r.size == 24
    w2.do("字放大兩倍", "format")
    assert w2.read().run("我愛台灣").size_asian == 48


def test_questions_still_go_to_the_assistant(w2):
    w2.do("write hello")
    t = w2.say("what is the capital of France")
    assert t.ok and t.answer == REPLY and not t.sent
    assert w2.read().text.strip() == "hello"


def test_close_saves(w2):
    w2.do("write goodbye")
    w2.do("close the document")
    w2.page.wait_for_selector(".office-card.is-closed", timeout=20000)
    assert w2.page.inner_text(".office-card.is-closed .oc-msg").startswith("Saved")
    assert w2.read_stored().text.strip() == "goodbye"


# ---------------------------------------------------------------- Calc
def test_calc(session):
    s = session("calc1")
    s.do("open Calc")
    s.do("A1 輸入 100", "set_cell")
    s.do("put 50 in A2", "set_cell")
    t = s.do("sum column A", "formula")
    assert "150" in t.answer
    s.do("make A1 bold", "format")
    s.do("format A2 as US dollars", "number_format")
    c = s.read().cells
    assert (c["A1"].value, c["A2"].value, c["A3"].value) == (100, 50, 150)
    assert "SUM" in c["A3"].formula and c["A1"].run.bold and not c["A2"].run.bold
    assert c["A2"].format == "currency" and "$" in c["A2"].text and "50" in c["A2"].text
    t = s.say("clear A1 to A2")           # more than one cell: asks first
    assert t.ok and not t.sent, t
    t = s.say("no")
    assert t.ok and not t.sent and s.read().cells["A1"].value == 100


# ---------------------------------------------------------------- Impress
def test_impress(session):
    s = session("impress1")
    s.do("open Impress")
    s.do("set the title to Quarter four", "set_title")
    d = s.read()
    assert d.slide_text(0).strip() == "Quarter four" and len(d.slides[0]) == 2     # into the title box, no extra box
    s.do("add a slide titled Sales", "new_slide")
    d = s.read()
    assert len(d.slides) == 2 and "Sales" in d.slide_text(1) and "Sales" not in d.slide_text(0)
    s.do("undo", "undo")
    assert len(s.read().slides) == 1


def test_no_page_errors(session):
    assert session.made and {u: s.errors for u, s in session.made.items() if s.errors} == {}
