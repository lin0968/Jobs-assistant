"""Voice editing scripts (scripts/collabora): catalogue checks, limits and colours without an editor; the Writer actions
in a real Collabora with a headless browser. The real part is skipped when coolwsd, our installed scripts or the browser
are missing. `Editor` is the reusable harness: it starts the app with fake models and Collabora, opens a blank document
and sends action lists the way the page does."""
import io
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
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts/collabora/pythonpath"), str(ROOT / "scripts/collabora")]
import vv_common as c  # noqa: E402
import vv_office  # noqa: E402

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


class FakeDoc:
    """Just enough of a document for the dispatcher: logs what happens, in order."""

    def __init__(self, log):
        self.log = log

    def supportsService(self, name):
        return name.endswith("SpreadsheetDocument")

    def getUndoManager(self):
        return self

    def isUndoPossible(self):
        return True

    isRedoPossible = isUndoPossible

    def __getattr__(self, name):
        return lambda *a: self.log.append(name)


@pytest.fixture
def dispatch(monkeypatch):
    log = []
    mod = SimpleNamespace(prepare=lambda doc, ctx: log.append("prepare"), run=lambda doc, ctx, a: log.append(a["op"]))
    monkeypatch.setitem(sys.modules, "vv_calc", mod)
    monkeypatch.setattr(vv_office, "XSCRIPTCONTEXT", SimpleNamespace(getDocument=lambda: FakeDoc(log), getComponentContext=lambda: None), raising=False)

    def go(*actions):
        log.clear()
        return json.loads(vv_office.run(json.dumps({"v": 1, "id": "a", "actions": list(actions)})))
    return SimpleNamespace(run=go, log=log, mod=mod)


def test_dispatcher_prepares_first(dispatch):
    new, undo = {"op": "set_cell", "value": 1}, {"op": "undo"}
    assert dispatch.run(undo)["ok"] and dispatch.log == ["prepare", "undo"]
    assert dispatch.run({"op": "redo"})["ok"] and dispatch.log == ["prepare", "redo"]
    assert dispatch.run({"op": "read"})["ok"] and dispatch.log == ["read"]            # reading never ends the user's typing
    assert dispatch.run(new, new, undo, new)["ok"]                                    # no undo inside an open undo step
    assert dispatch.log == ["prepare", "enterUndoContext", "set_cell", "set_cell", "leaveUndoContext", "undo", "enterUndoContext",
                            "set_cell", "leaveUndoContext"]
    assert dispatch.run(new, {"op": "nope"})["error"] == "bad_action" and not dispatch.log


@pytest.mark.parametrize("error", [RuntimeError("secret text"), AttributeError("x"), ValueError("x")])
def test_dispatcher_failure_in_prepare(dispatch, error):
    def fail(*_):
        raise error
    dispatch.mod.prepare = fail
    out = dispatch.run({"op": "undo"})
    assert out["ok"] is False and out["error"] == "failed" and out["results"] == [{"op": "undo", "ok": False}] and not dispatch.log
    assert "secret" not in json.dumps(out)


# ---- in the real editor
def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Editor:
    """With Editor(tmp) as ed: page = ed.open("Writer"); ed.run([{"op": …}, …]) -> answer of the script."""

    pw, users = None, 0

    def __init__(self, tmp, app_port=None, port=None, env=None, blank=None, start="scripts/start_collabora.sh"):
        """blank: bytes to serve as the "new" document; start: another start script (both only for the macro test)"""
        self.blank, self.start = blank, str(start)
        self.tmp, self.app_port, self.port, self.env = Path(tmp), app_port or free_port(), port or free_port(), env or {}
        self.procs, self.n = [], 0

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        env = {**os.environ, "VV_TEST_PASSWORD": "x", "VV_OFFICE": "1", "VV_OFFICE_TLS": "false", "VV_OFFICE_PORT": str(self.port),
               "VV_PORT": str(self.app_port), "VV_FAKE_THINK_S": "0.1", "VV_FAKE_SPEAK_S": "0.1", **self.env}
        for port in (self.app_port, self.port):          # never join, and never clean up, somebody else's instance
            assert socket.socket().connect_ex(("127.0.0.1", port)), f"port {port} is in use"
        (self.tmp / "data").mkdir(parents=True, exist_ok=True)
        app = [sys.executable, "-I", "tests/ui_fake_server.py", str(self.app_port), str(self.tmp / "data/users.json")]
        if self.blank is not None:
            (self.tmp / "blank.odt").write_bytes(self.blank)
            env["VV_USERS_FILE"] = app[-1]
            app[1:3] = ["-c", f"import runpy, sys; sys.path.insert(0, {str(ROOT)!r}); import vv.office.service as s; "
                              f"s.blank = lambda ext: open({str(self.tmp / 'blank.odt')!r}, 'rb').read(); "
                              "runpy.run_path('tests/ui_fake_server.py', run_name='__main__')"]
        for name, cmd in (("collabora", [self.start, str(self.app_port), str(self.port)]), ("app", app)):
            self.procs.append(subprocess.Popen(cmd, cwd=ROOT, env=env, start_new_session=True, stdout=open(self.tmp / f"{name}.log", "w"),
                                               stderr=subprocess.STDOUT))
        try:
            end = time.time() + 60
            for port in (self.app_port, self.port):
                while socket.socket().connect_ex(("127.0.0.1", port)):
                    assert time.time() < end and all(p.poll() is None for p in self.procs), "app or Collabora did not start"
                    time.sleep(0.2)
            if Editor.pw is None:       # editors open at the same time share one Playwright; the last one stops it
                os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(BROWSERS))
                Editor.pw = sync_playwright().start()
            self.browser = Editor.pw.chromium.launch()
            Editor.users += 1
        except BaseException:
            self._stop()
            raise
        return self

    def __exit__(self, *exc):
        self.browser.close()
        Editor.users -= 1
        if not Editor.users:            # or other test files cannot start their own
            Editor.pw.stop()
            Editor.pw = None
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
def test_hand_edits_and_selection(ed):
    ed.run({**W, "text": "alpha beta gamma"})
    ed.page.keyboard.press("Shift+Control+ArrowLeft")
    ed.page.wait_for_timeout(700)
    assert ed.run({"op": "read", "target": "selection"})["results"][0]["text"] == "gamma"
    ed.run({**F, "size": {"mul": 2}})
    ed.run({**W, "text": "delta"})                      # after the selection, not instead of it
    assert ed.text() == "alpha beta gamma delta" and ed.info("size") == "24"
    ed.run({"op": "delete", "target": "last"})
    ed.run({"op": "delete", "target": "word"})
    assert ed.text() == "alpha beta"
    ed.page.keyboard.press("Home")
    ed.page.wait_for_timeout(700)
    ed.run({**W, "text": "first"})
    assert ed.text() == "first alpha beta"
    ed.run({"op": "delete", "target": "all"})
    ed.run({**W, "text": "hello"})
    ed.page.keyboard.type(" there")
    ed.page.wait_for_timeout(700)
    assert ed.run({"op": "read"})["results"][0]["text"].lower() == "hello there"        # typed on: now the paragraph counts
    assert ed.run({"op": "read", "target": "last"}, ok=False)["error"] == "not_found"


@real
def test_undo_right_after_typing(ed):
    ed.run({**W, "text": "hello"})
    ed.page.keyboard.type(" typed by hand")             # no pause: the undo arrives while the typing is still being handled
    ed.run({"op": "undo"})
    ed.run({**W, "text": "ok"})
    assert ed.text().lower().startswith("hello") and ed.text().endswith("ok")
    ed.run({"op": "undo", "count": 20})
    assert ed.text() == ""


@real
def test_list_labels(ed):
    ed.run({**W, "text": "one\ntwo"}, {"op": "para", "list": "number"})
    assert ed.info("words") == "4"                      # Writer counts the visible labels "1." and "2." as words
    ed.run({"op": "para", "target": "all", "list": "none"})
    assert ed.info("words") == "2"


@real
def test_tables_pages_dates(ed):
    ed.run({**W, "text": "a"}, {"op": "page_break"}, {**W, "text": "b"}, {"op": "insert_table", "rows": 2, "cols": 3}, {**W, "text": "cell"},
           {"op": "insert_text", "text": "end", "where": "end"}, {"op": "insert_date", "kind": "date", "lang": "zh"})
    t = ed.text()
    assert t.startswith("a\nb") and "cell" in t and "年" in t.split("end")[1]


def macro_document():
    """An ODT whose own Python and Basic macros write into the text when it is loaded."""
    ns = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
          'xmlns:script="urn:oasis:names:tc:opendocument:xmlns:script:1.0" xmlns:xlink="http://www.w3.org/1999/xlink" '
          'xmlns:ooo="http://openoffice.org/2004/office" xmlns:dom="http://www.w3.org/2001/xml-events" office:version="1.3"')
    head = '<?xml version="1.0" encoding="UTF-8"?>'
    event = '<script:event-listener script:language="ooo:script" script:event-name="{}" xlink:type="simple" xlink:href="vnd.sun.star.script:{}"/>'
    lib = 'xmlns:library="http://openoffice.org/2000/library" library:name="Standard" library:readonly="false" library:passwordprotected="false"'
    files = {
        "content.xml": f"{head}<office:document-content {ns}><office:scripts><office:event-listeners>"
                       + event.format("dom:load", "evil.py$go?language=Python&amp;location=document")
                       + event.format("office:load-finished", "Standard.Module1.Go?language=Basic&amp;location=document")
                       + "</office:event-listeners></office:scripts><office:body><office:text><text:p>start</text:p></office:text></office:body>"
                         "</office:document-content>",
        "Scripts/python/evil.py": "def go(*a):\n    d = XSCRIPTCONTEXT.getDocument()\n    d.getText().insertString(d.getText().getEnd(), ' PYTHON-RAN', False)\n",
        "Basic/script-lc.xml": f'{head}<library:libraries xmlns:library="http://openoffice.org/2000/library" xmlns:xlink="http://www.w3.org/1999/xlink">'
                               '<library:library library:name="Standard" library:link="false"/></library:libraries>',
        "Basic/Standard/script-lb.xml": f'{head}<library:library {lib}><library:element library:name="Module1"/></library:library>',
        "Basic/Standard/Module1.xml": f'{head}<script:module xmlns:script="http://openoffice.org/2000/script" script:name="Module1" script:language="StarBasic">'
                                      "Sub Go\n  ThisComponent.Text.insertString(ThisComponent.Text.End, &quot; BASIC-RAN&quot;, False)\nEnd Sub\n</script:module>",
    }
    mime = "application/vnd.oasis.opendocument.text"
    entries = "".join(f'<manifest:file-entry manifest:full-path="{n}" manifest:media-type="{"" if n.endswith(".py") else "text/xml"}"/>' for n in files)
    files["META-INF/manifest.xml"] = (f'{head}<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">'
                                      f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{mime}"/>{entries}</manifest:manifest>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", mime, zipfile.ZIP_STORED)
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


@real
@pytest.mark.parametrize("level", [3, 0])
def test_document_macros_never_run(tmp_path, level):
    """With our settings (level 3) macros inside a document do not run. Level 0 is the control: there the same file's macros
    do run, so the test can tell the difference."""
    script = (ROOT / "scripts/start_collabora.sh").read_text()
    assert script.count("macro_security_level=3") == 1
    start = tmp_path / "start.sh"
    start.write_text(script.replace("macro_security_level=3", f"macro_security_level={level}"))
    start.chmod(0o755)
    with Editor(tmp_path, blank=macro_document(), start=start) as ed:
        ed.open("Writer")
        ed.page.wait_for_timeout(3000)
        text = ed.text()
        assert text.startswith("start")                 # our own script works at both levels
        assert ("RAN" in text) is (level == 0), text


@real
def test_bad_requests(ed):
    assert ed.run({**W, "text": "x"}, {"op": "shell", "cmd": "id"}, ok=False)["error"] == "bad_action"
    assert ed.text() == ""                              # checked as a whole before anything runs
    for raw in ("", "{", "[]", '{"v":1,"actions":[]}', '{"v":2,"actions":[{"op":"undo"}]}'):
        assert ed.run_raw(raw)["error"] == "bad_action"
