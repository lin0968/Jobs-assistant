"""Voice editing scripts (scripts/collabora): catalogue checks, limits and colours without an editor; the Writer actions
in a real Collabora with a headless browser. The real part is skipped when coolwsd, our installed scripts or the browser
are missing. `Editor` is the reusable harness: it starts the app with fake models and Collabora, opens a blank document
and sends action lists the way the page does."""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts/collabora/pythonpath"))
import vv_common as c  # noqa: E402

INSTALLED = Path("/opt/collaboraoffice/share/Scripts/python")
BROWSERS = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/workspace/vision-voice-ui/.cache/ms-playwright"))


# ---- without an editor
def code(action, app="writer"):
    try:
        c.check(action, app)
    except c.ActionError as e:
        return e.code
    return None


def test_check_fills_defaults():
    a = c.check({"op": "format", "bold": True, "size": {"mul": 2}}, "writer")
    assert a["target"] == "auto" and a["bold"] is True and a["italic"] is None and a["size"] == {"mul": 2}
    assert c.check({"op": "undo"}, "calc") == {"op": "undo", "count": 1}
    assert c.check({"op": "insert_text", "text": "a\r\nb"}, "writer")["text"] == "a\nb"


@pytest.mark.parametrize("action", [
    {"op": "run_macro"}, {"op": None}, [], {"op": "format"}, {"op": "format", "bold": 1}, {"op": "format", "color": "red"},
    {"op": "format", "size": {"abs": 200}}, {"op": "format", "size": {"mul": 9}}, {"op": "format", "size": {"abs": 12, "mul": 2}},
    {"op": "format", "size": {"mul": float("nan")}}, {"op": "format", "bold": True, "font": "Evil Font"},
    {"op": "format", "bold": True, "url": "x"}, {"op": "undo", "count": True}, {"op": "undo", "count": 99},
    {"op": "insert_text"}, {"op": "insert_text", "text": ""}, {"op": "insert_text", "text": "x" * 8001},
    {"op": "insert_table", "rows": 51, "cols": 2}, {"op": "delete", "target": "text"}, {"op": "para", "spacing": 1.3}])
def test_check_refuses(action):
    assert code(action) == "bad_action"


def test_check_app_and_formula():
    assert code({"op": "goto", "cell": "A1"}) == "unsupported" and code({"op": "goto", "cell": "a1"}, "calc") is None
    assert code({"op": "set_cell", "value": " =1+1"}, "calc") == "bad_action"
    assert code({"op": "insert_table", "rows": 2, "cols": 2}, "impress") == "unsupported"


def test_sizes_colours_spacing():
    assert c.new_size(12, {"mul": 2}) == 24 and c.new_size(100, {"mul": 2}) == 144 and c.new_size(8, {"add": -8}) == 6
    assert c.new_size(None, {"add": 2}) == 14 and c.new_size(11, {"mul": 0.5}) == 6 and c.new_size(10.5, {"abs": 24}) == 24
    assert c.rgb("#FF0000") == 0xFF0000 and c.rgb("none") == -1 and c.hex_color(255) == "#0000FF" and c.hex_color(-1) == "auto"
    assert c.need_space("o", "w") and c.need_space(".", "W") and not c.need_space(" ", "w") and not c.need_space("o", "!")
    assert not c.need_space("好", "w") and not c.need_space("o", "你") and not c.need_space("", "w")
    t = time.struct_time((2026, 12, 5, 9, 7, 0, 0, 1, 0))
    assert c.date_text("date", "zh", t) == "2026年12月5日" and c.date_text("datetime", "en", t) == "5 December 2026 09:07"


# ---- in the real editor
def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Editor:
    """With Editor(tmp) as ed: page = ed.open("Writer"); ed.run([{"op": …}, …]) -> answer of the script."""

    def __init__(self, tmp, app_port=None, port=None, env=None):
        self.tmp, self.app_port, self.port, self.env = Path(tmp), app_port or free_port(), port or free_port(), env or {}
        self.procs, self.n = [], 0

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        env = {**os.environ, "VV_TEST_PASSWORD": "x", "VV_OFFICE": "1", "VV_OFFICE_TLS": "false", "VV_OFFICE_PORT": str(self.port),
               "VV_PORT": str(self.app_port), "VV_FAKE_THINK_S": "0.1", "VV_FAKE_SPEAK_S": "0.1", **self.env}
        for port in (self.app_port, self.port):          # never join, and never clean up, somebody else's instance
            assert socket.socket().connect_ex(("127.0.0.1", port)), f"port {port} is in use"
        (self.tmp / "data").mkdir(parents=True, exist_ok=True)
        for name, cmd in (("collabora", ["scripts/start_collabora.sh", str(self.app_port), str(self.port)]),
                          ("app", [sys.executable, "-I", "tests/ui_fake_server.py", str(self.app_port), str(self.tmp / "data/users.json")])):
            self.procs.append(subprocess.Popen(cmd, cwd=ROOT, env=env, start_new_session=True, stdout=open(self.tmp / f"{name}.log", "w"),
                                               stderr=subprocess.STDOUT))
        try:
            end = time.time() + 60
            for port in (self.app_port, self.port):
                while socket.socket().connect_ex(("127.0.0.1", port)):
                    assert time.time() < end and all(p.poll() is None for p in self.procs), "app or Collabora did not start"
                    time.sleep(0.2)
            os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(BROWSERS))
            self.pw = sync_playwright().start()
            self.browser = self.pw.chromium.launch()
        except BaseException:
            self._stop()
            raise
        return self

    def __exit__(self, *exc):
        self.browser.close()
        self.pw.stop()
        self._stop()

    def _stop(self):
        for p in self.procs:
            try:
                os.killpg(p.pid, signal.SIGINT)
                p.wait(10)
            except ProcessLookupError:
                pass
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
        shutil.rmtree(f"/tmp/vv-collabora-{self.port}", ignore_errors=True)

    def open(self, app="Writer"):
        self.page = p = self.browser.new_context(viewport={"width": 1200, "height": 900}).new_page()
        url = f"http://127.0.0.1:{self.app_port}/"
        p.goto(url)
        assert p.evaluate("""async () => (await fetch('/api/login', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({username: 'tester', password: 'x'})})).status""") == 200
        p.goto(url)
        p.wait_for_timeout(500)
        p.evaluate("() => { window.__m = []; addEventListener('message', e => __m.push(typeof e.data === 'string' ? e.data : JSON.stringify(e.data))) }")
        p.fill("textarea, input[type=text]", "open " + app)
        p.keyboard.press("Enter")
        p.wait_for_function("() => __m.some(x => x.includes('Document_Loaded'))", timeout=90000)
        return p

    def post(self, msg):
        self.page.evaluate("o => document.querySelector('iframe.vv-office-frame').contentWindow.postMessage(JSON.stringify(o), location.origin)", msg)

    def run_raw(self, request, timeout=15000):
        self.page.evaluate("() => { __m.length = 0 }")
        self.post({"MessageId": "CallPythonScript", "ScriptFile": "vv_office.py", "Function": "run",
                   "Values": {"request": {"type": "string", "value": request}}})
        h = self.page.wait_for_function("""() => __m.map(x => { try { return JSON.parse(x) } catch { return {} } }).find(m =>
            m.MessageId === 'CallPythonScript-Result' && (m.Values.commandName || '').startsWith('vnd.sun.star.script:vv_office.py$run'))""", timeout=timeout)
        return json.loads(h.json_value()["Values"]["result"]["value"])

    def run(self, *actions, ok=True):
        self.n += 1
        req = {"v": 1, "id": f"{self.n:016x}", "actions": list(actions)}
        out = self.run_raw(json.dumps(req, ensure_ascii=False))
        assert out["v"] == 1 and out["id"] == req["id"]
        if ok is not None:
            assert out["ok"] is ok, out
        return out

    def text(self):
        out = self.run({"op": "read", "target": "all"}, ok=None)
        return out["results"][0]["text"] if out["ok"] else ""

    def info(self, what):
        return self.run({"op": "info", "what": what})["results"][0]["value"]


def stale():
    """Installed scripts must be the ones of this checkout, else the test would test something else."""
    ours = ROOT / "scripts/collabora"
    return any(not (INSTALLED / f.relative_to(ours)).is_file() or (INSTALLED / f.relative_to(ours)).read_bytes() != f.read_bytes()
               for f in [ours / "vv_office.py", ours / "pythonpath/vv_common.py", ours / "pythonpath/vv_writer.py"])


real = pytest.mark.skipif(not shutil.which("coolwsd") or os.geteuid() != 0 or not BROWSERS.is_dir() or stale(),
                          reason="needs Collabora with the current scripts (scripts/install_collabora.sh, as root) and the test browser")


@pytest.fixture(scope="module")
def editor(tmp_path_factory):
    pytest.importorskip("playwright")
    with Editor(tmp_path_factory.mktemp("office")) as ed:
        yield ed


@pytest.fixture
def ed(editor):
    editor.open("Writer")
    yield editor
    editor.page.context.close()


W = {"op": "insert_text"}
F = {"op": "format"}


@real
def test_write_format_undo(ed):
    ed.run({**W, "text": "hello"}, {**F, "bold": True, "color": "#FF0000"})
    ed.run({**W, "text": "world"})
    assert ed.text() == "hello world"
    ed.run({**F, "size": {"abs": 24}})                  # only the word inserted last
    assert ed.info("size") == "24"
    ed.run({"op": "undo"})
    ed.run({"op": "undo"})
    assert ed.text() == "hello" and ed.info("color") == "#FF0000"
    ed.run({"op": "undo"})                              # text and format of one request = one step
    assert ed.text() == ""
    assert ed.run({"op": "undo"}, ok=False)["error"] == "empty"
    ed.run({"op": "redo", "count": 2})
    assert ed.text() == "hello world"


@real
def test_relative_sizes_and_chinese(ed):
    ed.run({**W, "text": "我愛台灣"}, {**F, "size": {"abs": 20}, "bold": True})
    ed.run({"op": "insert_text", "text": "很美"}, {**F, "size": {"abs": 10}})
    ed.run({"op": "format", "target": "all", "size": {"mul": 2}})
    ed.run({"op": "select", "target": "all"})
    assert ed.info("size") == "20, 40"                  # each portion scales from its own size
    ed.run({"op": "format", "size": {"mul": 4}})
    assert ed.info("size") == "80, 144"
    ed.run({**W, "text": "!"})                          # a selection is never overwritten
    assert ed.text() == "我愛台灣很美!"


@real
def test_paragraph_targets_and_structure(ed):
    ed.run({"op": "para", "style": "heading1"}, {**W, "text": "My title"}, {"op": "new_paragraph"}, {**W, "text": "one\ntwo"})
    assert ed.text() == "My title\none\ntwo"
    ed.run({"op": "para", "target": "title", "align": "center"}, {"op": "para", "list": "bullet", "spacing": 1.5})
    ed.run({"op": "replace", "find": "two", "with": "three", "all": False})
    assert ed.run({"op": "read", "target": "last_paragraph"})["results"][0]["text"] == "three"
    assert ed.run({"op": "format", "target": "text", "find": "nope", "bold": True}, ok=False)["error"] == "not_found"
    ed.run({"op": "delete", "target": "last_paragraph"})
    assert ed.text() == "My title\none"
    ed.run({"op": "delete", "target": "all"})
    assert ed.text() == ""


@real
def test_format_before_writing(ed):
    ed.run({**F, "size": {"mul": 2}, "bold": True, "color": "#0000FF"})
    ed.run({**W, "text": "你好"})
    assert ed.info("size") == "24" and ed.info("color") == "#0000FF"


@real
def test_tables_pages_dates(ed):
    ed.run({**W, "text": "a"}, {"op": "page_break"}, {**W, "text": "b"}, {"op": "insert_table", "rows": 2, "cols": 3}, {**W, "text": "cell"},
           {"op": "insert_text", "text": "end", "where": "end"}, {"op": "insert_date", "kind": "date", "lang": "zh"})
    t = ed.text()
    assert t.startswith("a\nb") and "cell" in t and "年" in t.split("end")[1]


@real
def test_bad_requests(ed):
    assert ed.run({**W, "text": "x"}, {"op": "shell", "cmd": "id"}, ok=False)["error"] == "bad_action"
    assert ed.text() == ""                              # checked as a whole before anything runs
    for raw in ("", "{", "[]", '{"v":1,"actions":[]}', '{"v":2,"actions":[{"op":"undo"}]}'):
        assert ed.run_raw(raw)["error"] == "bad_action"
