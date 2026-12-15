"""Voice editing scripts for Calc and Impress: helpers without UNO, then the real editor (skipped when Collabora, the installed
scripts or the browser are missing). Ports: VV_TEST_OFFICE_PORTS="app collabora", default 7876 9986."""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import bcrypt
import pytest
from conftest import write_users

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts" / "collabora"
SHARE = Path("/opt/collaboraoffice/share/Scripts/python")
sys.path.insert(0, str(SCRIPTS / "pythonpath"))

import vv_calc as calc  # noqa: E402
import vv_common as common  # noqa: E402
import vv_impress as impress  # noqa: E402


# ---- helpers ------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, want", [
    ("A1", ("cell", 0, 0, 0, 0)), ("b2", ("cell", 1, 1, 1, 1)), ("$C$3", ("cell", 2, 2, 2, 2)), ("A1:B10", ("range", 0, 0, 1, 9)),
    ("B10:A1", ("range", 0, 0, 1, 9)), ("B:B", ("cols", 1, 0, 1, 1048575)), ("3:3", ("rows", 0, 2, 16383, 2)),
    ("AA1", ("cell", 26, 0, 26, 0)), ("A1:A1", ("cell", 0, 0, 0, 0)), ("XFD1048576", ("cell", 16383, 1048575, 16383, 1048575))])
def test_parse_range(text, want):
    assert calc.parse_range(text) == want


@pytest.mark.parametrize("text", ["", "A", "1", "A0", "A1:B", "A1:B2:C3", "XFE1", "A1048577", "Sheet1.A1", "A1;B2", "Ａ1", None, 5])
def test_parse_range_refused(text):
    with pytest.raises(common.ActionError) as e:
        calc.parse_range(text)
    assert e.value.code == "bad_action"


def test_columns_and_numbers():
    assert all(calc.col_index(calc.col_name(i)) == i for i in (0, 25, 26, 701, 702, 16383))
    assert calc.a1(27, 4) == "AB5"
    assert [calc.short_number(v) for v in (12.0, 142.5, 10 / 3, -0.00001, 0.1 + 0.2)] == ["12", "142.5", "3.3333", "0", "0.3"]
    assert calc.format_code("twd", 0) == "[$NT$-404]#,##0" and calc.format_code("percent", 1) == "0.0%"
    with pytest.raises(common.ActionError):
        calc.format_code("evil", 0)


def test_slide_index():
    assert [impress.slide_index(t, 1, 4) for t in ("next", "prev", "first", "last", 3)] == [2, 0, 0, 3, 2]
    for to, cur in (("next", 3), ("prev", 0), (5, 0), (0, 0)):
        with pytest.raises(common.ActionError) as e:
            impress.slide_index(to, cur, 4)
        assert e.value.code == "not_found"


def test_every_catalogue_op_has_code():
    page_or_dispatcher = {"undo", "redo"}
    for mod, app in ((calc, "calc"), (impress, "impress")):
        ops = {op for op, (apps, _) in common.SCHEMA.items() if app in apps} - page_or_dispatcher
        assert ops == set(mod.OPS)


# ---- the real editor ----------------------------------------------------------------------------
def _missing():
    if not shutil.which("coolwsd") or os.geteuid() != 0:
        return "Collabora is not installed"
    for f in ("vv_office.py", "pythonpath/vv_common.py", "pythonpath/vv_calc.py", "pythonpath/vv_impress.py"):
        src, dst = SCRIPTS / f, SHARE / f
        if not dst.exists() or src.read_bytes() != dst.read_bytes():
            return f"installed script differs: {f} (run scripts/install_collabora.sh)"
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            return None if Path(pw.chromium.executable_path).exists() or os.environ.get("PLAYWRIGHT_BROWSERS_PATH") else "no browser"
    except Exception:  # noqa: BLE001
        return "no playwright"


def _answers(url):
    try:
        urllib.request.urlopen(url, timeout=2).close()
        return True
    except OSError:
        return False


@pytest.fixture(scope="module")
def editor(tmp_path_factory):
    """open(app) -> do(*actions) -> answer of the script."""
    if why := _missing():
        pytest.skip(why)
    from playwright.sync_api import sync_playwright
    app_port, cool_port = os.environ.get("VV_TEST_OFFICE_PORTS", "7876 9986").split()
    tmp, base = tmp_path_factory.mktemp("office"), f"http://127.0.0.1:{app_port}/"
    if _answers(base) or _answers(f"http://127.0.0.1:{cool_port}/office/hosting/discovery"):
        pytest.skip("test ports in use")
    users = tmp / "users.json"
    write_users(users, {"tester": bcrypt.hashpw(b"x", bcrypt.gensalt(4)).decode()})
    env = {**os.environ, "VV_OFFICE": "1", "VV_OFFICE_PORT": cool_port, "VV_PORT": app_port, "VV_TEST_PASSWORD": "x",
           "VV_FAKE_THINK_S": "0.1", "VV_FAKE_SPEAK_S": "0.1", "VV_OFFICE_TLS": "false"}
    log = open(tmp / "log", "wb")
    kw = dict(env=env, stdout=log, stderr=log, start_new_session=True)
    procs = [subprocess.Popen(["bash", str(REPO / "scripts/start_collabora.sh"), app_port, cool_port], **kw),
             subprocess.Popen([sys.executable, "-I", str(REPO / "tests/ui_fake_server.py"), app_port, str(users)], cwd=REPO, **kw)]
    try:
        for _ in range(80):
            if _answers(base) and _answers(f"http://127.0.0.1:{cool_port}/office/hosting/discovery"):
                break
            time.sleep(0.5)
        else:
            pytest.skip("Collabora did not start")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()

            def open_app(name):
                p = browser.new_context(viewport={"width": 1700, "height": 900}).new_page()
                p.goto(base)
                assert p.evaluate("""async () => (await fetch('/api/login', {method: 'POST', headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({username: 'tester', password: 'x'})})).status""") == 200
                p.goto(base)
                p.wait_for_timeout(1200)
                p.evaluate("() => { window.__m = []; window.addEventListener('message', e => window.__m.push(String(e.data))) }")
                p.fill("textarea, input[type=text]", "open " + name)
                p.keyboard.press("Enter")
                p.wait_for_selector("iframe.vv-office-frame", timeout=20000)
                p.wait_for_function("() => window.__m.some(x => x.includes('Document_Loaded'))", timeout=60000)
                p.wait_for_timeout(700)
                n = [0]

                def do(*actions):
                    n[0] += 1
                    rid = f"{n[0]:016x}"
                    req = json.dumps({"v": 1, "id": rid, "actions": list(actions)})
                    p.evaluate("""o => document.querySelector('iframe.vv-office-frame').contentWindow.postMessage(
                        JSON.stringify(o), location.origin)""", {"MessageId": "CallPythonScript", "ScriptFile": "vv_office.py",
                               "Function": "run", "Values": {"request": {"type": "string", "value": req}}})
                    find = "id => window.__m.find(x => x.includes('vv_office.py$run') && x.includes(id))"
                    p.wait_for_function(find, arg=rid, timeout=15000)
                    r = json.loads(json.loads(p.evaluate(find, rid))["Values"]["result"]["value"])
                    assert r["id"] == rid
                    return r
                do.page = p
                return do
            yield open_app
            browser.close()
    finally:
        for pr in procs:
            try:
                os.killpg(pr.pid, signal.SIGTERM)
                pr.wait(10)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                pass
        log.close()


def _ok(answer):
    assert answer["ok"], answer
    return answer["results"][-1]


def _table(do):
    rows = (("Item", "Price"), ("Tea", 30), ("Coffee", 12), ("蛋糕", 100))
    _ok(do(*({"op": "set_cell", "cell": f"{'AB'[c]}{r + 1}", "value": v} for r, row in enumerate(rows) for c, v in enumerate(row))))


def test_calc_formulas(editor):
    do = editor("Calc")
    _table(do)
    r = _ok(do({"op": "formula", "fn": "sum"}))                                  # cursor on the last number: total below
    assert (r["value"], r["cell"]) == ("142", "B5")
    assert _ok(do({"op": "undo"}))["value"] == "1" and _ok(do({"op": "read", "range": "B1:B9"}))["text"] == "Price\n30\n12\n100"
    assert _ok(do({"op": "formula", "fn": "sum", "range": "B:B"}))["cell"] == "B5"
    r = _ok(do({"op": "formula", "fn": "average", "range": "B:B"}))              # the old total is neither counted nor overwritten
    assert (r["value"], r["cell"]) == ("47.3333", "B6")
    assert _ok(do({"op": "formula", "fn": "max", "range": "B2:B4", "cell": "D1"}))["value"] == "100"
    assert do({"op": "formula", "fn": "sum", "range": "B2:B4", "cell": "B3"})["error"] == "bad_action"      # circular
    assert do({"op": "formula", "fn": "sum", "range": "F:F"})["error"] == "empty"
    assert do({"op": "set_cell", "cell": "A1", "value": "=1+1"})["error"] == "bad_action"
    assert _ok(do({"op": "goto", "cell": "E7"}, {"op": "info", "what": "cell"}))["value"] == "E7"


def test_calc_format_sort_rows(editor):
    do = editor("Calc")
    _table(do)
    assert _ok(do({"op": "format", "range": "A1:B1", "bold": True, "color": "#FF0000", "size": {"abs": 14}}))["value"] == "14"
    _ok(do({"op": "format", "range": "A1:B2", "size": {"mul": 2}}))              # each cell from its own size
    sizes = [_ok(do({"op": "goto", "cell": c}, {"op": "info", "what": "size"}))["value"] for c in ("A1", "A2", "A3")]
    assert sizes == ["28", "20", "10"]
    _ok(do({"op": "undo"}))
    assert _ok(do({"op": "goto", "cell": "A1"}, {"op": "info", "what": "size"}))["value"] == "14"
    _ok(do({"op": "number_format", "range": "B:B", "kind": "twd"}))
    assert _ok(do({"op": "formula", "fn": "average", "range": "B2:B3", "cell": "D1"}))["value"] == "NT$21"
    _ok(do({"op": "formula", "fn": "sum", "range": "B:B"}))
    _ok(do({"op": "goto", "cell": "B3"}, {"op": "sort", "desc": True}))          # header and total stay in place
    assert _ok(do({"op": "read", "range": "A1:B5"}))["text"] == "Item\tPrice\n蛋糕\tNT$100\nTea\tNT$30\nCoffee\tNT$12\n\tNT$142"
    _ok(do({"op": "insert_row", "at": 2, "count": 2}, {"op": "delete_row", "at": 2}))
    assert _ok(do({"op": "read", "range": "A2:A3"}))["text"] == "蛋糕"
    assert _ok(do({"op": "replace", "find": "tea", "with": "Green Tea"}))["cell"] == "A4"
    assert do({"op": "replace", "find": "zzz", "with": "y", "all": True})["error"] == "not_found"
    assert _ok(do({"op": "col_width", "col": "B", "width": 50}))["value"] == "50"
    _ok(do({"op": "clear_cells", "range": "A1:B9"}))
    assert do({"op": "read", "range": "A1:B9"})["error"] == "empty"


def test_impress_slides(editor):
    do = editor("Impress")
    _ok(do({"op": "set_title", "text": "我的報告"}))
    _ok(do({"op": "insert_text", "text": "First line"}))                         # goes into the body, not behind the title
    assert _ok(do({"op": "read"}))["text"] == "我的報告\nFirst line"
    _ok(do({"op": "format", "bold": True, "size": {"abs": 20}}))
    assert _ok(do({"op": "format", "size": {"mul": 2}}))["value"] == "40"
    _ok(do({"op": "undo"}))
    assert _ok(do({"op": "info", "what": "size"}))["value"] == "20"
    assert _ok(do({"op": "new_slide", "title": "Points", "body": "one\ntwo"}))["value"] == "2"
    _ok(do({"op": "para", "target": "body", "list": "bullet", "align": "center"}))
    assert _ok(do({"op": "read"}))["text"] == "Points\none\ntwo"
    _ok(do({"op": "new_slide", "layout": "blank"}, {"op": "set_title", "text": "T"}, {"op": "set_body", "text": "B"}))
    assert _ok(do({"op": "read"}))["text"] == "T\nB"
    assert _ok(do({"op": "goto_slide", "to": "first"}))["value"] == "1"
    assert do({"op": "goto_slide", "to": "prev"})["error"] == "not_found"
    _ok(do({"op": "delete_slide", "at": 2}))
    assert _ok(do({"op": "goto_slide", "to": "last"}))["value"] == "2"
    _ok(do({"op": "undo"}))                                                      # the deleted slide is back
    assert _ok(do({"op": "goto_slide", "to": 2}, {"op": "read"}))["text"] == "Points\none\ntwo"


def test_impress_undo_is_exact(editor):
    """Text changes through the API are not recorded by Impress itself: each step must come back one by one."""
    do = editor("Impress")
    _ok(do({"op": "set_title", "text": "My title"}))
    _ok(do({"op": "insert_text", "text": "First line"}))
    _ok(do({"op": "insert_text", "text": "voice"}))
    _ok(do({"op": "format", "size": {"abs": 40}}))
    for text, size in (("My title\nFirst line voice", "18"), ("My title\nFirst line", "18"), ("My title", "40")):     # at last the body is empty: size of the title
        _ok(do({"op": "undo"}))
        assert _ok(do({"op": "read"}))["text"] == text
        assert _ok(do({"op": "info", "what": "size"}))["value"] == size
    _ok(do({"op": "undo"}))
    assert do({"op": "read"})["error"] == "empty"
    _ok(do({"op": "redo", "count": 4}))
    assert _ok(do({"op": "read"}))["text"] == "My title\nFirst line voice"
    _ok(do({"op": "new_slide", "title": "Sales"}))
    _ok(do({"op": "undo"}))
    assert _ok(do({"op": "goto_slide", "to": "last"}))["value"] == "1"           # no empty slide left behind


def test_impress_while_typing(editor):
    """An open text edit must not swallow what the voice command writes."""
    do = editor("Impress")
    _ok(do({"op": "set_title", "text": "My title"}))
    do.page.locator("iframe.vv-office-frame").dblclick(position={"x": 290, "y": 293})
    do.page.wait_for_timeout(700)
    do.page.keyboard.type("XY", delay=30)
    do.page.wait_for_timeout(700)
    typed = _ok(do({"op": "read"}))["text"]
    if "XY" not in typed:
        pytest.skip("the click did not open a box")
    _ok(do({"op": "insert_text", "text": "voice"}))
    do.page.keyboard.press("Escape")
    do.page.wait_for_timeout(500)
    assert _ok(do({"op": "read", "target": "all"}))["text"] == typed + " voice"
    do.page.locator("iframe.vv-office-frame").dblclick(position={"x": 290, "y": 293})
    do.page.wait_for_timeout(700)
    do.page.keyboard.type("QQ", delay=30)
    do.page.wait_for_timeout(700)
    assert "QQ" in _ok(do({"op": "read", "target": "all"}))["text"]
    _ok(do({"op": "undo"}))                                                      # takes back the typing, nothing else
    assert _ok(do({"op": "read", "target": "all"}))["text"] == typed + " voice"


def test_calc_while_typing(editor):
    """What is being typed into a cell is entered first; it must not overwrite the voice command's value afterwards."""
    do = editor("Calc")
    _ok(do({"op": "set_cell", "cell": "A1", "value": 1}))
    do.page.locator("iframe.vv-office-frame").click(position={"x": 280, "y": 300})
    do.page.wait_for_timeout(700)
    cell = _ok(do({"op": "info", "what": "cell"}))["value"]
    do.page.keyboard.type("77", delay=30)
    do.page.wait_for_timeout(700)
    assert _ok(do({"op": "set_cell", "value": 5}))["cell"] == cell
    _ok(do({"op": "goto", "cell": "A1"}))
    assert _ok(do({"op": "read", "range": f"{cell}:{cell}"}))["text"] == "5"
    do.page.locator("iframe.vv-office-frame").click(position={"x": 280, "y": 320})
    do.page.wait_for_timeout(700)
    other = _ok(do({"op": "info", "what": "cell"}))["value"]
    assert other not in (cell, "A1")
    do.page.keyboard.type("88", delay=30)
    do.page.wait_for_timeout(700)
    _ok(do({"op": "undo"}))                                                      # ended the editor session before prepare()
    assert do({"op": "read", "range": f"{other}:{other}"})["error"] == "empty"
    assert _ok(do({"op": "read", "range": f"{cell}:{cell}"}))["text"] == "5"
