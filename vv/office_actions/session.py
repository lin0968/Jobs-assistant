"""One voice editing command, server side: questions before destructive actions, the action list for the page, the page's
answer and the spoken line (contract C3).

    cmd = voice.match(token, text, doc, ...)               # None -> not a document command
    async for ev in voice.run(cmd, ...):                   # dict = event line for the page, Say = the line to speak (last)
Logs hold op names, codes and times only, never text of the user or of the document.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from typing import AsyncIterator, Awaitable, Callable

from fastapi import APIRouter, HTTPException, Request, Response

from .choose import choose, sounds_like_edit
from .compose import compose
from .parse import Parsed, parse
from .schema import APPS, ActionError, is_destructive, validate

log = logging.getLogger("vision-voice.office")

CONFIRM_S = 60                   # a question waits this long for "yes"
TIMEOUT_MS, OPEN_TIMEOUT_MS = 12_000, 45_000
FRESH_S = 60                     # a document opened this recently may still be loading: OPEN_TIMEOUT_MS
GRACE_S = 2.0                    # the page reports its own timeout first
RATE_LIMIT, RATE_WINDOW_S = 40, 60.0
MAX_RESULT_BYTES = 64 * 1024
MAX_SPOKEN = 1500
_FILE_ID = re.compile(r"[0-9a-f]{16}")

# (zh, en)
ERRORS = {
    "no_document": ("沒有打開的文件。", "No document is open."),
    "timeout": ("文件沒有回應，請再試一次。", "The document didn't respond. Please try again."),
    "not_found": ("在文件裡找不到。", "I couldn't find that in the document."),
    "empty": ("這裡沒有內容。", "There is nothing there."),
    "unsupported": ("這個文件不支援這個動作。", "That isn't possible in this kind of document."),
    "bad_action": ("這個動作我做不到。", "I can't do that."),
    "failed": ("沒有成功，請再試一次。", "That didn't work. Please try again."),
}
DONE = ("好了。", "Done.")
DRAFT = ("草稿寫好了，說「復原」可以刪掉。", "Draft inserted. Say undo to remove it.")
NO_DRAFT = ("我寫不出這段文字，請換個說法再試一次。", "I couldn't write that text. Please try again.")
CANCELLED = ("好，不做了。", "OK, I won't.")
TOO_MANY = ("指令太多了，請稍等一下。", "That's a lot of commands. Please wait a moment.")
UNCLEAR = ("我沒聽懂要怎麼改，請換個說法。", "I didn't catch that edit. Please say it another way.")
# system note for a normal chat turn while a document is open: the chat model cannot edit and must not claim it did
CHAT_NOTE = (
    "使用者在編輯器裡開著一份文件。你看不到這份文件，也不能修改它。絕對不要說你已經修改、新增、刪除或將要修改文件裡的任何東西。"
    "如果使用者像是要你修改文件，只要簡短回答：「" + UNCLEAR[0] + "」其他問題照常回答。",
    "The user has a document open in the editor. You cannot see it and you cannot change it. Never say that you changed, added or "
    "removed anything in it, or that you will. If the user seems to ask for a change in the document, only answer briefly: "
    "\"" + UNCLEAR[1] + "\" Answer all other questions normally.")
YES_NO = ("請說「好」或「取消」。", "Say yes or no.")

_FN = {"sum": ("總和", "sum"), "average": ("平均", "average"), "min": ("最小值", "minimum"), "max": ("最大值", "maximum"),
       "count": ("個數", "count")}
_COLORS = {"#FF0000": ("紅色", "red"), "#0000FF": ("藍色", "blue"), "#00A933": ("綠色", "green"), "#FFFF00": ("黃色", "yellow"),
           "#FF8000": ("橘色", "orange"), "#800080": ("紫色", "purple"), "#FF66CC": ("粉紅色", "pink"), "#000000": ("黑色", "black"),
           "#FFFFFF": ("白色", "white"), "#808080": ("灰色", "gray"), "#7B3F00": ("咖啡色", "brown")}


def _t(pair: tuple[str, str], lang: str) -> str:
    return pair[0 if lang == "zh" else 1]


@dataclass
class Say:
    text: str
    lang: str


@dataclass
class Pending:
    app: str
    file_id: str
    actions: list
    created: float


@dataclass
class Command:
    parsed: Parsed
    pending: Pending | None = None


@dataclass
class _Waiting:
    token: str
    future: asyncio.Future = field(repr=False)


def question(actions: list, lang: str) -> str:
    """Names what a destructive command will do."""
    zh, out = lang == "zh", []
    for a in actions:
        op, at, n = a["op"], a.get("at"), a.get("count", 1)
        if op == "replace" and a.get("all"):
            f, w = a["find"], a["with"]
            out.append((f"把全部的「{f}」換成「{w}」" if w else f"刪除全部的「{f}」") if zh else
                       (f"replace every “{f}” with “{w}”" if w else f"remove every “{f}”"))
        elif op == "delete" and a.get("target") == "all":
            out.append("刪除文件的全部內容" if zh else "delete everything in the document")
        elif op == "delete_row":
            if zh:
                out.append(f"刪除{'目前這' if at is None else f'第 {at} '}列" if n == 1 else
                           f"刪除{'從目前這列' if at is None else f'從第 {at} 列'}開始的 {n} 列")
            else:
                out.append(("delete the current row" if at is None else f"delete row {at}") if n == 1 else
                           f"delete {n} rows starting at {'the current row' if at is None else f'row {at}'}")
        elif op == "delete_col":
            if zh:
                out.append(f"刪除{'目前這' if at is None else f' {at} '}欄" if n == 1 else
                           f"刪除{'從目前這欄' if at is None else f'從 {at} 欄'}開始的 {n} 欄")
            else:
                out.append(("delete the current column" if at is None else f"delete column {at}") if n == 1 else
                           f"delete {n} columns starting at {'the current column' if at is None else f'column {at}'}")
        elif op == "delete_slide":
            out.append(f"刪除{'目前這' if at is None else f'第 {at} '}張投影片" if zh else
                       ("delete the current slide" if at is None else f"delete slide {at}"))
        elif op == "clear_cells":
            r = a.get("range")
            out.append(f"清除{f' {r} ' if r else '選取的儲存格'}的內容" if zh else f"clear {r or 'the selected cells'}")
    if not out:
        return ("確定嗎？" if zh else "Are you sure? ") + _t(YES_NO, lang)
    return f"要{'，並'.join(out)}嗎？{YES_NO[0]}" if zh else f"Shall I {' and '.join(out)}? {YES_NO[1]}"


def draft(app: str, text: str) -> list:
    """A model-written text. In Writer its own plain paragraph: it must not take over the look of the line above."""
    if app != "writer":
        return [{"op": "insert_text", "text": text}]
    return [{"op": "insert_text", "text": text, "where": "new_paragraph"}, {"op": "para", "target": "last", "style": "normal"},
            {"op": "clear_format", "target": "last"}]


def _num(v) -> str:
    if isinstance(v, float):
        return f"{v:.12g}"
    v = str(v).strip()
    return v[:-2] if re.fullmatch(r"-?\d+\.0", v) else v


def spoken(actions: list, results: list, lang: str) -> Say:
    """What to say after ok: the answer of read / info / formula, else "done"."""
    zh, out = lang == "zh", []
    for i, r in enumerate(results):
        op = r.get("op")
        a = actions[i] if len(results) == len(actions) else next((x for x in actions if x["op"] == op), {})
        v = r.get("value")
        v = None if v is None or v == "" else _num(v)
        if op == "read":
            out.append(r.get("text") or _t(ERRORS["empty"], lang))
        elif op == "info":
            what = a.get("what")
            if v is None or v.lower() == "mixed":
                mixed = ("這段文字的格式不只一種。", "The text has more than one format.")
                out.append(_t(mixed if what in ("size", "color", "font") else ERRORS["empty"], lang))
            elif what == "size":
                out.append(f"字體大小是 {v}。" if zh else f"The font size is {v}.")
            elif what == "color":
                v = _t(_COLORS[v.upper()], lang) if v.upper() in _COLORS else v
                out.append(f"文字顏色是{v}。" if zh else f"The text colour is {v}.")
            elif what == "font":
                out.append(f"字型是 {v}。" if zh else f"The font is {v}.")
            elif what == "words":
                out.append(f"總共 {v} 個字。" if zh else f"There {'is 1 word' if v == '1' else f'are {v} words'}.")
            else:
                name = r.get("cell") if r.get("cell") not in (None, v) else None
                out.append(f"{f'{name} ' if name else '儲存格'}是 {v}。" if zh else f"{name or 'The cell'} is {v}.")
        elif op == "formula" and v is not None:
            fn, c = _t(_FN.get(a.get("fn"), ("結果", "result")), lang), r.get("cell")
            if v.startswith(("#", "Err:")):
                out.append("這個公式算不出結果。" if zh else "That formula has no result.")
            else:
                out.append(f"{fn}是 {v}{f'，在 {c}' if c else ''}。" if zh else f"The {fn} is {v}{f', in {c}' if c else ''}.")
    if not out:     # a question without an answer is not "done"
        return Say(_t(ERRORS["failed"] if any(a["op"] in ("read", "info") for a in actions) else DONE, lang), lang)
    text = ("" if zh else " ").join(out)[:MAX_SPOKEN]
    return Say(text, "zh" if re.search(r"[㐀-鿿]", text) else lang)     # an English voice cannot read Chinese


def _clean_result(body: dict) -> dict:
    """The page's answer with known keys and bounded values. ok only when everything says ok."""
    results = []
    for r in (body.get("results") if isinstance(body.get("results"), list) else [])[:20]:
        if not isinstance(r, dict):
            continue
        c = {"ok": r.get("ok") is True}
        for k, n in (("op", 40), ("text", MAX_SPOKEN), ("value", 200), ("cell", 20)):
            v = r.get(k)
            if isinstance(v, str):
                c[k] = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", v)[:n]
            elif k == "value" and isinstance(v, (int, float)) and not isinstance(v, bool):
                c[k] = v
        results.append(c)
    ok = body.get("ok") is True and all(r["ok"] for r in results)
    err = body.get("error")
    return {"ok": ok, "error": None if ok else (err if isinstance(err, str) and err in ERRORS else "failed"), "results": results}


class OfficeVoice:
    def __init__(self, clock: Callable[[], float] = time.monotonic, enabled: bool | None = None):
        self.enabled = os.environ.get("VV_OFFICE_VOICE", "1") != "0" if enabled is None else enabled
        self.clock = clock               # same clock as DocsExecutor: which question is newer
        self._pending: dict[str, Pending] = {}          # session token -> the destructive command waiting for "yes"
        self._waiting: dict[str, _Waiting] = {}         # command id -> the turn waiting for the page
        self._opened: dict[str, tuple[str, float]] = {}  # file id -> (session, time opened) until its first answer
        self._used: dict[str, deque] = {}               # user -> times of the last commands

    # ---------------------------------------------------------------- state
    def take_pending(self, token: str) -> Pending | None:
        """Every new sentence ends the question; the caller runs it only for "yes"."""
        now = self.clock()
        for k in [k for k, p in self._pending.items() if now - p.created > CONFIRM_S]:
            del self._pending[k]
        return self._pending.pop(token, None)

    def opened(self, token: str, file_id: str) -> None:
        now = self.clock()
        self._opened = {k: v for k, v in self._opened.items() if now - v[1] < FRESH_S}
        self._opened[file_id] = (token, now)

    def _timeout_ms(self, token: str, file_id: str) -> int:
        owner, t = self._opened.get(file_id, ("", 0.0))
        return OPEN_TIMEOUT_MS if owner == token and self.clock() - t < FRESH_S else TIMEOUT_MS

    def allow(self, user: str) -> bool:
        now, q = self.clock(), self._used.setdefault(user, deque())
        while q and now - q[0] >= RATE_WINDOW_S:
            q.popleft()
        if len(q) >= RATE_LIMIT:
            return False
        q.append(now)
        return True

    def resolve(self, token: str, body: dict) -> bool:
        """The page's answer; False when the id is unknown, finished or belongs to another session."""
        w = self._waiting.get(body.get("id")) if isinstance(body.get("id"), str) else None
        if w is None or not secrets.compare_digest(w.token, token) or w.future.done():
            return False
        w.future.set_result(_clean_result(body))
        return True

    # ---------------------------------------------------------------- matching
    def match(self, text: str, doc: dict | None, pending: Pending | None = None, docs_since: float | None = None) -> Command | None:
        """docs_since: the sentence is an answer to a question of the document library, asked at that time."""
        if docs_since is not None and (pending is None or pending.created <= docs_since):
            return None
        try:
            p = parse(text, doc["app"] if doc else None, pending=pending is not None)
        except Exception as e:  # noqa: BLE001 - a parser bug must not break the chat
            log.error("office voice: parser failed: %s", type(e).__name__)
            return None
        if p is None or (p.kind in ("confirm", "cancel") and pending is None):
            return None
        return Command(p, pending if p.kind == "confirm" else None)

    async def choose(self, text: str, doc: dict, complete) -> Command | None:
        """No rule matched, but the sentence talks about editing: the model picks one of our own candidates (or none)."""
        actions = await choose(text, doc["app"], complete)
        return Command(Parsed("actions", doc["app"], actions)) if actions else None

    @staticmethod
    def unclear(text: str, doc: dict) -> Command | None:
        """Nothing matched, but it sounds like an edit: say so instead of letting the chat model claim a change."""
        return Command(Parsed("ask", doc["app"])) if sounds_like_edit(text) else None

    @staticmethod
    def chat_memory(block: str, lang: str) -> str:
        """The memory block of a normal chat turn plus the note about the open document."""
        return "\n\n".join(x for x in (block, _t(CHAT_NOTE, lang)) if x)

    # ---------------------------------------------------------------- running
    async def run(self, cmd: Command, *, token: str, user: str, lang: str, doc: dict | None,
                  open_new: Callable[[str], Awaitable[dict]], complete) -> AsyncIterator[dict | Say]:
        p = cmd.parsed
        say = lambda pair: Say(_t(pair, lang), lang)  # noqa: E731
        if p.kind == "cancel":
            yield say(CANCELLED)
            return
        if p.kind == "ask":
            yield Say(p.question, lang) if p.question else say(UNCLEAR)
            return
        if not self.allow(user):
            log.info("office voice: rate limit")
            yield say(TOO_MANY)
            return
        timeout, done = None, None
        if p.kind == "confirm":
            app, file_id, actions = cmd.pending.app, cmd.pending.file_id, cmd.pending.actions
        else:
            app = p.app or (doc["app"] if doc else "writer")
            try:
                actions = validate(p.actions if p.kind == "actions" else draft(app, "x"), app)
            except ActionError as e:
                log.warning("office voice: refused: %s", e)
                yield say(ERRORS["bad_action" if p.kind == "actions" else "unsupported"])
                return
            if doc is not None and doc["app"] == app:
                file_id = doc["file_id"]
                if is_destructive(actions):
                    self._pending[token] = Pending(app, file_id, actions, self.clock())
                    log.info("office voice: app=%s ops=%s asked", app, _ops(actions))
                    yield Say(question(actions, lang), lang)
                    return
            else:
                ev = await open_new(app)
                yield ev
                if not ev.get("file_id"):
                    yield Say(ev.get("say") or _t(ERRORS["no_document"], lang), lang)
                    return
                file_id, timeout = ev["file_id"], OPEN_TIMEOUT_MS
            if p.kind == "compose":
                text = await compose(complete, p.compose or {})
                if not text:
                    yield say(NO_DRAFT)
                    return
                actions, done = validate(draft(app, text), app), say(DRAFT)
        timeout = timeout or self._timeout_ms(token, file_id)
        cid, t0 = secrets.token_hex(8), time.perf_counter()
        self._waiting[cid] = w = _Waiting(token, asyncio.get_running_loop().create_future())
        try:
            yield {"type": "office_actions", "id": cid, "app": app, "file_id": file_id, "actions": actions, "timeout_ms": timeout}
            try:
                res = await asyncio.wait_for(w.future, timeout / 1000 + GRACE_S)
            except asyncio.TimeoutError:
                res = {"ok": False, "error": "timeout", "results": []}
        finally:
            self._waiting.pop(cid, None)
        if res["error"] != "timeout":
            self._opened.pop(file_id, None)      # loaded
        log.info("office voice: app=%s ops=%s result=%s wait=%.2fs", app, _ops(actions), res["error"] or "ok", time.perf_counter() - t0)
        yield say(ERRORS[res["error"]]) if not res["ok"] else done or spoken(actions, res["results"], lang)

    # ---------------------------------------------------------------- route
    def router(self, require_session, active: Callable[[], bool]) -> APIRouter:
        r = APIRouter()

        @r.post("/api/office/result")
        async def office_result(request: Request):
            s = require_session(request)
            if not active():
                raise HTTPException(404, "Not found.")
            raw = bytearray()
            async for chunk in request.stream():
                raw += chunk
                if len(raw) > MAX_RESULT_BYTES:
                    raise HTTPException(413, "Too large.")
            try:
                body = json.loads(raw)
            except (ValueError, RecursionError):
                raise HTTPException(400, "Bad request.") from None
            if not isinstance(body, dict):
                raise HTTPException(400, "Bad request.")
            if not self.resolve(s.token, body):
                raise HTTPException(404, "Not found.")
            return Response(status_code=204)

        return r


def _ops(actions: list) -> str:
    return ",".join(a["op"] for a in actions)


def open_document(raw: str, user: str, storage) -> dict | None:
    """The `office` field of a turn: {"app", "file_id"} of the user's own document, anything else is ignored."""
    if not raw or len(raw) > 300:
        return None
    try:
        d = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    app, fid = (d.get("app"), d.get("file_id")) if isinstance(d, dict) else (None, None)
    if not isinstance(app, str) or app not in APPS or not isinstance(fid, str) or not _FILE_ID.fullmatch(fid):
        return None
    return {"app": app, "file_id": fid} if storage.stat(user, fid) is not None else None
