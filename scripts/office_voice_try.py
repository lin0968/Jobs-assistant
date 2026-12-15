#!/usr/bin/env python3
"""Type voice-editing commands into a running instance (headless Chromium) and show what happened.

    VV_TRY_PASSWORD=... PLAYWRIGHT_BROWSERS_PATH=... python scripts/office_voice_try.py --user NAME \\
        [--url http://127.0.0.1:7870] [--shots DIR] [--lang zh] "write hello" "make it bold" 「字放大兩倍」

Per command: the assistant's answer, the office_actions ops sent to the page, and ok / error from the page. A screenshot
after each command goes to --shots. Commands can also come from a file (--file, one per line, # = comment). The exit code
is 1 when a command failed. The documents stay in the user's data folder, like after normal use.
tests/test_office_voice_e2e.py drives the page with the same Session class.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

# Notes every /api/turn and its NDJSON events in window.__vvTurns; the page itself is not changed.
HOOK = """
(() => {
  if (window.top !== window || window.__vvTurns) return;
  const turns = window.__vvTurns = [], real = window.fetch.bind(window);
  const read = async (r, turn) => {
    try {
      const rd = r.body.getReader(), dec = new TextDecoder(); let buf = '';
      for (;;) {
        const { value, done } = await rd.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        for (let nl; (nl = buf.indexOf('\\n')) >= 0; buf = buf.slice(nl + 1)) {
          const line = buf.slice(0, nl).trim();
          if (!line) continue;
          const ev = JSON.parse(line);
          if (ev.type !== 'audio') turn.events.push(ev);
        }
      }
    } catch (e) { turn.error = String(e); }
    turn.end = true;
  };
  window.fetch = async (url, opts) => {
    if (!String((url && url.url) || url).includes('/api/turn')) return real(url, opts);
    const b = opts && opts.body, turn = { text: b.get('text'), office: b.get('office'), events: [], status: 0, end: false };
    turns.push(turn);
    try {
      const r = await real(url, opts);
      turn.status = r.status; read(r.clone(), turn);
      return r;
    } catch (e) { turn.error = String(e); turn.end = true; throw e; }
  };
})();
"""

# Saves the newest open document and waits until our server has stored it -> "stored" | "unmodified" | an error text.
SAVE = """
async (id) => {
  const f = [...document.querySelectorAll('iframe.vv-office-frame')].pop();
  if (!f) return 'no document is open';
  const count = async () => (await fetch('/api/office/saves/' + id, { cache: 'no-store' })).json();
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const before = await count();
  const answer = await new Promise((res) => {
    const done = (v) => { window.removeEventListener('message', on); res(v); };
    const on = (e) => {
      if (e.source !== f.contentWindow || typeof e.data !== 'string' || !e.data.includes('Action_Save_Resp')) return;
      const v = JSON.parse(e.data).Values || {};
      done(v.result === 'unmodified' || (v.result && v.result.value === 'unmodified') ? 'unmodified' : v.success ? 'sent' : 'failed');
    };
    window.addEventListener('message', on);
    for (const m of [{ MessageId: 'Host_PostmessageReady' },
                     { MessageId: 'Action_Save', Values: { DontTerminateEdit: true, DontSaveIfUnmodified: true, Notify: true } }]) {
      f.contentWindow.postMessage(JSON.stringify(m), location.origin);
    }
    setTimeout(() => done('no answer to the save'), 15000);
  });
  if (answer !== 'sent') return answer;
  for (let i = 0; i < 100; i++) {
    const now = await count();
    if (now.stored > before.stored) return 'stored';
    if (now.failed > before.failed) return 'the upload failed';
    await wait(100);
  }
  return 'the upload did not arrive';
}
"""

LOGIN = """
async ([username, password, uiLang, speak]) => {
  localStorage.setItem('vv.settings.v1', JSON.stringify({ uiLang, speak }));
  return (await fetch('/api/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                      body: JSON.stringify({ username, password }) })).status;
}
"""


class Turn:
    """One command: its events, and the result the page reported for the office actions (if any)."""

    def __init__(self, raw: dict, results: dict, seconds: float):
        self.text, self.events, self.status, self.seconds = raw["text"], raw["events"], raw["status"], seconds
        self.office_field = json.loads(raw["office"]) if raw.get("office") else None
        self.sent = [e for e in self.events if e["type"] == "office_actions"]
        self.opened = next((e for e in self.events if e["type"] == "office"), None)
        self.actions = [a for e in self.sent for a in e["actions"]]
        self.ops = [a["op"] for a in self.actions]
        self.results = [results[e["id"]] for e in self.sent if e["id"] in results]
        done = [e for e in self.events if e["type"] == "done"]
        self.answer = done[-1]["text"] if done else ""
        self.error = raw.get("error") or next((e.get("message") for e in self.events if e["type"] == "error"), None) \
            or next((r.get("error") or "failed" for r in self.results if not r.get("ok")), None) \
            or ("no result from the page" if len(self.results) < len(self.sent) else None)
        self.ok = self.status == 200 and self.error is None and bool(done)

    def __repr__(self):
        return f"<{self.text!r} -> {self.answer!r} ops={self.actions} error={self.error}>"


class Session:
    """A logged-in page. `page` is the Playwright page; close() ends it."""

    def __init__(self, browser, url: str, user: str, password: str, lang: str = "en", speak: bool = False):
        self.url, self.results, self.file_id, self.errors = url.rstrip("/"), {}, None, []
        self.ctx = browser.new_context(viewport={"width": 1280, "height": 900}, ignore_https_errors=True)
        self.ctx.add_init_script(HOOK)
        self.page = self.ctx.new_page()
        self.page.on("request", self._request)
        self.page.on("pageerror", lambda e: self.errors.append(str(e)) if "/static/" in (e.stack or "") else None)
        self.page.goto(self.url + "/")                                # the login page
        status = self.page.evaluate(LOGIN, [user, password, lang, speak])
        if status != 200:
            raise RuntimeError(f"login failed: {status}")
        self.reload()

    def _request(self, req):
        if req.url.endswith("/api/office/result"):
            try:
                body = json.loads(req.post_data or "")
                self.results[body["id"]] = body
            except (ValueError, KeyError, TypeError):
                pass

    def reload(self):
        """A new page: nothing open."""
        self.file_id = None
        self.page.goto(self.url + "/")
        self.page.wait_for_function("() => !document.querySelector('#sendBtn').disabled", timeout=120000)

    def say(self, text: str, timeout: float = 90) -> Turn:
        """Type one command and wait for the end of the turn."""
        p, t0 = self.page, time.monotonic()
        n = p.evaluate("() => window.__vvTurns.length")
        p.fill("#textInput", text)
        p.press("#textInput", "Enter")
        p.wait_for_function("n => window.__vvTurns.length > n && window.__vvTurns[n].end", arg=n, timeout=timeout * 1000)
        turn = Turn(p.evaluate("n => window.__vvTurns[n]", n), self.results, time.monotonic() - t0)
        if turn.opened and not turn.opened.get("error"):
            self.file_id = turn.opened["file_id"]
        return turn

    def save(self) -> None:
        r = self.page.evaluate(SAVE, self.file_id)
        if r not in ("stored", "unmodified"):
            raise RuntimeError(f"save: {r}")

    def close(self):
        self.ctx.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("commands", nargs="*")
    ap.add_argument("--file", help="commands, one per line")
    ap.add_argument("--url", default="http://127.0.0.1:7870")
    ap.add_argument("--user", required=True)
    ap.add_argument("--password-env", default="VV_TRY_PASSWORD", help="name of the environment variable (default %(default)s)")
    ap.add_argument("--shots", help="folder for the screenshots")
    ap.add_argument("--lang", default="en", choices=["en", "zh"], help="interface language")
    ap.add_argument("--speak", action="store_true", help="also ask for the spoken answers")
    a = ap.parse_args()
    cmds = list(a.commands)
    if a.file:
        cmds += [s for s in (x.strip() for x in Path(a.file).read_text("utf-8").splitlines()) if s and not s.startswith("#")]
    password = os.environ.get(a.password_env)
    if not cmds or not password:
        ap.error("no commands" if not cmds else f"set the password in ${a.password_env}")
    shots = Path(a.shots) if a.shots else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    from playwright.sync_api import sync_playwright
    bad = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        s = Session(browser, a.url, a.user, password, a.lang, a.speak)
        for i, text in enumerate(cmds, 1):
            try:
                t = s.say(text)
            except Exception as e:  # noqa: BLE001
                print(f"{i:2} FAIL  {text}\n      {type(e).__name__}: {str(e).splitlines()[0]}")
                bad += 1
                s.reload()
                continue
            bad += not t.ok
            print(f"{i:2} {'ok  ' if t.ok else 'FAIL'}  {text}   ({t.seconds:.1f} s)\n      answer:  {t.answer}")
            if t.opened:
                print(f"      opened:  {t.opened.get('app')} {t.opened.get('error') or ''}")
            for x in t.actions:
                print(f"      action:  {json.dumps(x, ensure_ascii=False)}")
            for r in t.results:
                print(f"      result:  ok={r.get('ok')} error={r.get('error')} {json.dumps(r.get('results'), ensure_ascii=False)}")
            if t.error:
                print(f"      error:   {t.error}")
            if shots:
                s.page.wait_for_timeout(700)      # let the editor paint
                s.page.screenshot(path=str(shots / f"{i:02}.png"))
        s.close()
        browser.close()
    print(f"{len(cmds) - bad}/{len(cmds)} without an error" + (f"; screenshots in {shots}" if shots else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
