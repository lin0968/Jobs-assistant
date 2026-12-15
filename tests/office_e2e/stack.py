"""One app (fake models, temp users file, temp data) and one Collabora for a test module."""
from __future__ import annotations

import os
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import odf

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from office_voice_try import Session  # noqa: E402

PORT = int(os.environ.get("VV_E2E_PORT", "7877"))
OFFICE_PORT = int(os.environ.get("VV_E2E_OFFICE_PORT", "9987"))
BROWSERS = "/workspace/vision-voice-ui/.cache/ms-playwright"
if os.path.isdir(BROWSERS):
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", BROWSERS)
USERS = ("writer1", "writer2", "calc1", "impress1")     # the command limit is per user

LOADED = """() => { const f = [...document.querySelectorAll('iframe.vv-office-frame')].pop();
  try { return !!f.contentWindow.app.map && f.contentWindow.app.map._docLoaded === true; } catch { return false; } }"""


def _up(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            return r.status == 200
    except urllib.error.HTTPError:
        return True
    except OSError:
        return False


class Stack:
    def __enter__(self):
        for p in (PORT, OFFICE_PORT):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", p)) == 0:
                    raise RuntimeError(f"port {p} is in use")
        self.tmp = tempfile.TemporaryDirectory(prefix="vv-office-e2e-")
        self.dir, self.procs, self.password = Path(self.tmp.name), [], secrets.token_urlsafe(18)
        data = self.dir / "data"
        data.mkdir(mode=0o700)
        env = {k: v for k, v in os.environ.items() if not k.startswith("VV_")}
        env.update(VV_OFFICE="1", VV_OFFICE_PORT=str(OFFICE_PORT), VV_PORT=str(PORT), VV_TEST_PASSWORD=self.password,
                   VV_DATA_DIR=str(data), VV_OFFICE_TLS="false", PYTHONDONTWRITEBYTECODE="1")
        try:
            self._start("collabora", [str(ROOT / "scripts" / "start_collabora.sh"), str(PORT), str(OFFICE_PORT)], env)
            self._start("app", [sys.executable, "-I", str(ROOT / "tests" / "office_e2e" / "fake_server.py"), str(PORT),
                                str(data / "users.json"), *USERS], env)
            self._wait(1, f"http://127.0.0.1:{PORT}/api/health", 60)
            self._wait(0, f"http://127.0.0.1:{OFFICE_PORT}/office/hosting/discovery", 60)
        except BaseException:
            self.__exit__()
            raise
        return self

    def _start(self, name: str, cmd: list[str], env: dict) -> None:
        with open(self.dir / f"{name}.log", "wb") as log:
            self.procs.append(subprocess.Popen(cmd, env=env, cwd=ROOT, stdout=log, stderr=log, start_new_session=True))

    def _wait(self, i: int, url: str, seconds: float) -> None:
        end = time.monotonic() + seconds
        while not _up(url):
            if self.procs[i].poll() is not None or time.monotonic() > end:
                raise RuntimeError(f"{url} did not start:\n{self.log(('collabora', 'app')[i])}")
            time.sleep(0.2)

    def log(self, name: str) -> str:
        return (self.dir / f"{name}.log").read_text("utf-8", "replace")[-3000:]

    def __exit__(self, *_):
        for sig, seconds in ((signal.SIGINT, 10), (signal.SIGKILL, 5)):
            for p in reversed(self.procs):
                if p.poll() is None:
                    os.killpg(p.pid, sig)
            for p in self.procs:
                try:
                    p.wait(seconds)
                except subprocess.TimeoutExpired:
                    pass
        self.tmp.cleanup()

    def stored(self, user: str, file_id: str) -> Path:
        return next((self.dir / "data" / "office" / user).glob(f"{file_id}_*"))


class Office(Session):
    """A Session of one test user that can also read back what was stored."""

    def __init__(self, browser, stack: Stack, user: str):
        self.stack, self.user = stack, user
        super().__init__(browser, f"http://127.0.0.1:{PORT}", user, stack.password)

    def do(self, text: str, *ops: str):
        """say() that must succeed (and, when given, send exactly these ops)."""
        t = self.say(text)
        assert t.ok, (t, self.stack.log("app"))
        if ops:
            assert tuple(t.ops) == ops, t
        return t

    def uno(self, command: str, **args: str) -> None:
        """An editor command that does not go through the code under test (string arguments only)."""
        v = {"Command": f".uno:{command}", **({"Args": {k: {"type": "string", "value": x} for k, x in args.items()}} if args else {})}
        self.page.evaluate("""m => [...document.querySelectorAll('iframe.vv-office-frame')].pop()
            .contentWindow.postMessage(JSON.stringify(m), location.origin)""", {"MessageId": "Send_UNO_Command", "Values": v})

    def empty_writer(self) -> None:
        """The open Writer document without text and formatting; a new document when none is open."""
        if self.file_id is None or not self.page.query_selector("iframe.vv-office-frame"):
            self.reload()
            self.do("open Writer")
            self.page.wait_for_function(LOADED, timeout=60000)
            return
        for c in ("SelectAll", "Delete", "RemoveBullets", "LeftPara", "ResetAttributes"):
            self.uno(c)
        self.uno("StyleApply", Style="Default Paragraph Style", FamilyName="ParagraphStyles")
        self.page.wait_for_timeout(250)

    def read(self):
        self.page.wait_for_function(LOADED, timeout=60000)      # a save before that is never answered
        self.save()
        return self.read_stored()

    def read_stored(self):
        return odf.load(self.stack.stored(self.user, self.file_id))
