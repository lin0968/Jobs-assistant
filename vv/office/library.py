"""The editor and the documents library (contract C0): a stored office file is copied into the user's library under a name
and kept up to date there; a library document is opened again in the editor.

    lib = OfficeLibrary(storage, docs)
    lib.save(user, file_id, title)         # -> DocMeta; docx / xlsx / pptx plus the printable PDF made by DocStore
    lib.open_copy(user, doc_id)            # -> OfficeFile for an editor card
    async for x in save_open_document(...) # the same for an open card: the editor saves first
    LibraryVoice                           # "save it as quarterly report", "open the contract in Writer"
Links (storage.links): office file id -> {"doc_id", "sha256": the library copy, "source": sha256 of the office file it was
made from, "title", "asked": the name that was asked for}.
Logs hold ids and codes only, never names or content.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from contextlib import aclosing
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncIterator, Awaitable, Callable

from ..commands.docs import parse_docs
from ..commands.docs_match import decide, match_docs, normalize
from ..docs import DocError, DocMeta, DocStore, convert
from ..docs.store import clean_title
from ..office_actions.session import ERRORS, GRACE_S, OfficeVoice, Say, _t, _Waiting
from .blank import blank
from .intent import LibraryCommand, parse_library, spoken_name
from .storage import OfficeFile, OfficeStorage

log = logging.getLogger("vision-voice.office")

OOXML = {"odt": "docx", "ods": "xlsx", "odp": "pptx"}     # the library does not take OpenDocument files
APPS = {"odt": "writer", "docx": "writer", "ods": "calc", "xlsx": "calc", "odp": "impress", "pptx": "impress"}
EDITABLE = tuple(OOXML.values())
ASK_S = 90                       # a question (name, which document) waits this long


def split_name(name: str) -> tuple[str, str]:
    """"Budget.v2.ods" -> ("Budget.v2", "ods")"""
    stem, _, ext = name.rpartition(".")
    return (stem, ext.lower()) if stem else (name, "")


def to_ooxml(data: bytes, ext: str) -> bytes:
    """docx / xlsx / pptx of an odt / ods / odp file: LibreOffice in the same sandbox as the conversion to PDF."""
    exe = convert.soffice_bin()
    if not exe:
        raise DocError("convert_failed", "Office conversion is not available on this server.")
    tmp = tempfile.mkdtemp(prefix="vv-office-")
    try:
        with convert._SEM:
            root, target = Path(tmp), OOXML[ext]
            (root / f"in.{ext}").write_bytes(data)
            (root / "profile" / "user").mkdir(parents=True)
            (root / "profile" / "user" / "registrymodifications.xcu").write_text(convert._PROFILE_XCU, encoding="utf-8")
            (root / "out").mkdir()
            prefix: list[str] = []
            if convert._can_drop_to_nobody():
                for p in (root, *root.rglob("*")):
                    os.chown(p, convert.NOBODY_UID, convert.NOBODY_UID)
                prefix = convert._drop_prefix()
            if convert._can_unshare_net():
                prefix = ["unshare", "-n", "--", *prefix]
            env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": tmp, "TMPDIR": tmp, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
                   "SAL_USE_VCLPLUGIN": "svp"}
            rc = convert._run([*prefix, exe, "--headless", "--norestore", "--nologo", "--nodefault", "--nolockcheck",
                               f"-env:UserInstallation={(root / 'profile').as_uri()}", "--convert-to", target,
                               "--outdir", str(root / "out"), str(root / f"in.{ext}")], env, tmp)
            out = root / "out" / f"in.{target}"
            if rc != 0 or not out.is_file() or not (b := out.read_bytes()):
                raise DocError("convert_failed", "The document could not be converted.")
            return b
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class OfficeLibrary:
    def __init__(self, storage: Callable[[], OfficeStorage], docs: Callable[[], DocStore]):
        self.storage, self.docs = storage, docs      # looked up per call (tests swap the data folder)
        self._locks: dict[str, threading.Lock] = {}

    def _lock(self, user: str) -> threading.Lock:
        """One save at a time per user: a slow older conversion must not overwrite a newer one."""
        return self._locks.setdefault(user, threading.Lock())

    def _link(self, user: str, file_id: str) -> tuple[dict, DocMeta | None]:
        link = self.storage().links(user).get(file_id) or {}
        doc = self.docs().get(user, str(link.get("doc_id", ""))) if link else None
        # the same id with other content: deleted and uploaded again, not our copy any more
        return link, doc if doc is not None and doc.sha256 == link.get("sha256") else None

    def linked(self, user: str, file_id: str) -> DocMeta | None:
        return self._link(user, file_id)[1]

    def suggest(self, user: str, file_id: str) -> str:
        """The name a new library document gets when nobody says one."""
        f = self.storage().stat(user, file_id)
        if f is None:
            raise DocError("not_found", "The document is no longer there.")
        return clean_title(self._link(user, file_id)[0].get("title") or split_name(f.name)[0]) or "document"

    def is_blank(self, user: str, file_id: str) -> bool:
        """Nothing was ever stored in this new document."""
        f = self.storage().stat(user, file_id)
        ext = split_name(f.name)[1] if f else ""
        try:
            return ext in OOXML and self.storage().read(user, file_id) == blank(ext)
        except FileNotFoundError:
            return False

    def _free_title(self, user: str, title: str) -> str:
        """Never two documents with the same name by our doing: 季報, 季報 (2), ..."""
        taken, n, out = {m.title.casefold() for m in self.docs().list(user)}, 1, title
        while out.casefold() in taken:
            n += 1
            out = f"{title} ({n})"
        return out

    def save(self, user: str, file_id: str, title: str | None = None) -> DocMeta:
        """The stored office file -> its library document, updated in place; a new document when there is none yet or when
        `title` is another name ("save as": the document under the old name stays as it is). Blocking, takes seconds."""
        return self._save(user, file_id, title)

    def _save(self, user: str, file_id: str, title: str | None, create: bool = True) -> DocMeta | None:
        with self._lock(user):
            st, docs = self.storage(), self.docs()
            f = st.stat(user, file_id)
            if f is None:
                raise DocError("not_found", "The document is no longer there.")
            link, doc = self._link(user, file_id)
            title = clean_title(title or "")
            same = {normalize(doc.title)} if doc is not None else set()
            if doc is not None and doc.title == link.get("title"):
                same.add(normalize(str(link.get("asked", ""))))       # asked for 季報 and got 季報 (2): still this document
            if title and normalize(title) not in same:
                doc = None
            try:
                data = st.read(user, file_id)
            except FileNotFoundError:
                raise DocError("not_found", "The document is no longer there.") from None
            source = hashlib.sha256(data).hexdigest()
            if doc is not None and link.get("source") == source:
                return docs.touch(user, doc.id) if create else doc      # the copy is already current
            if doc is None and not create:
                return None
            stem, ext = split_name(f.name)
            if ext in OOXML:
                data, ext = to_ooxml(data, ext), OOXML[ext]
            if doc is not None:
                m = docs.replace(user, doc.id, doc.name, data)
            else:
                asked = title or self.suggest(user, file_id)
                title = self._free_title(user, asked)
                name = re.sub(r"[/\\]+", " ", title)
                m = docs.add(user, f"{name}.{ext}", data, title=title, dedup=False)
                link = {"asked": asked}
            self._set_link(user, file_id, m, source, str(link.get("asked", "")))
            log.info("office: library copy file=%s doc=%s", file_id, m.id)
            return m

    def _set_link(self, user: str, file_id: str, m: DocMeta, source: str, asked: str = "") -> None:
        with self.storage().edit_links(user) as links:
            for k in [k for k, v in links.items() if v.get("doc_id") == m.id or self.storage().stat(user, k) is None]:
                del links[k]          # one office file per library document; nothing for deleted files
            links[file_id] = {"doc_id": m.id, "sha256": m.sha256, "source": source, "title": m.title, "asked": asked or m.title}

    def refresh(self, user: str, file_id: str) -> None:
        """After any stored change (also an autosave): the library copy of a linked document follows."""
        try:
            if self.linked(user, file_id) is not None:
                self._save(user, file_id, None, create=False)
        except (DocError, OSError) as e:
            log.warning("office: library copy not updated file=%s: %s", file_id, getattr(e, "code", type(e).__name__))

    def open_copy(self, user: str, doc_id: str) -> OfficeFile:
        """The office file of a library document: the linked one, or a new copy of the document."""
        with self._lock(user):
            st, docs = self.storage(), self.docs()
            m = docs.get(user, doc_id)
            if m is None:
                raise DocError("not_found", "Document not found.")
            if m.type not in EDITABLE:
                raise DocError("bad_type", "Only Word, Excel and PowerPoint documents can be edited.")
            for file_id, v in st.links(user).items():
                if v.get("doc_id") == m.id and v.get("sha256") == m.sha256 and (f := st.stat(user, file_id)):
                    return f
            p = docs.original_path(user, doc_id)
            if p is None:
                raise DocError("not_found", "Document not found.")
            data = p.read_bytes()
            stem = re.sub(r'[\x00-\x1f/\\:*?"<>|]+', " ", m.title).strip(" .")[:70]
            f = st.create(user, f"{stem or 'document'}.{m.type}", data)
            self._set_link(user, f.id, m, hashlib.sha256(data).hexdigest())
            return f


# ---------------------------------------------------------------- an open editor card
@dataclass
class SavedDoc:
    doc: DocMeta | None
    error: str | None = None         # a line to say, in the user's language: what did not work and what did


REASONS = {
    "quota": ("文件庫已經滿了，請先刪除一些文件。", "Your document library is full. Please delete some documents first."),
    "too_large": ("檔案太大了。", "The file is too large."),
    "not_found": ("找不到這份文件。", "The document is no longer there."),
    "bad_type": ("只有 Word、Excel 和 PowerPoint 文件可以編輯。", "Only Word, Excel and PowerPoint documents can be edited."),
    "convert_failed": ("轉換沒有成功，請再試一次。", "The conversion didn't work. Please try again."),
}
NOT_STORED = ("沒有存到文件庫：編輯器還沒把文件存好。", "Not saved to your documents: the editor couldn't save the document.")
NOT_COPIED = ("文件在編輯器裡存好了，但是沒有存到文件庫：", "It's saved in the editor, but not in your documents. ")


def _saved_event(file_id: str, m: DocMeta | None, code: str | None = None) -> dict:
    """For the card: its new name, or why there is no library copy."""
    return {"type": "office_saved", "file_id": file_id, "doc": m.to_dict() if m else None, **({"code": code} if code else {})}


async def _copy(library: OfficeLibrary, user: str, file_id: str, title: str | None) -> tuple[DocMeta | None, str]:
    """(document, "") or (None, error code)."""
    try:
        return await asyncio.to_thread(library.save, user, file_id, title), ""
    except DocError as e:
        log.warning("office: no library copy file=%s: %s", file_id, e.code)
        return None, e.code
    except Exception as e:  # noqa: BLE001 - a full disk etc.: the person must hear that it did not work
        log.error("office: no library copy file=%s: %s", file_id, type(e).__name__)
        return None, "convert_failed"


async def save_open_document(voice: OfficeVoice, library: OfficeLibrary, *, token: str, user: str, doc: dict, lang: str,
                             title: str | None = None) -> AsyncIterator[dict | SavedDoc]:
    """An open editor card -> library. Yields the events for the page (the "save" action; "office_saved" at the end), then
    one SavedDoc. The library copy is made only after the page has reported that our server stored the document."""
    cid, file_id, timeout = secrets.token_hex(8), doc["file_id"], voice._timeout_ms(token, doc["file_id"])
    voice._waiting[cid] = w = _Waiting(token, asyncio.get_running_loop().create_future())
    try:
        yield {"type": "office_actions", "id": cid, "app": doc["app"], "file_id": file_id, "actions": [{"op": "save"}],
               "timeout_ms": timeout}
        try:
            res = await asyncio.wait_for(w.future, timeout / 1000 + GRACE_S)
        except asyncio.TimeoutError:
            res = {"ok": False, "error": "timeout"}
    finally:
        voice._waiting.pop(cid, None)
    if not res["ok"]:
        log.info("office: save for the library failed file=%s: %s", file_id, res["error"])
        reason = _t(ERRORS[res["error"]], lang) if res["error"] in ("no_document", "timeout") else ""
        yield SavedDoc(None, _t(NOT_STORED, lang) + ("" if lang == "zh" or not reason else " ") + reason)
        return
    m, code = await _copy(library, user, file_id, title)
    yield _saved_event(file_id, m, code)
    yield SavedDoc(m, None) if m else SavedDoc(None, _t(NOT_COPIED, lang) + _t(REASONS.get(code, REASONS["convert_failed"]), lang))


# ---------------------------------------------------------------- voice
@dataclass
class _Question:
    kind: str                        # name | choose
    until: float
    doc: dict | None = None          # name: the open document
    found: list | None = None        # choose: DocMeta


class LibraryVoice:
    """Spoken library commands for the editor. A question (which name, which document) ends with the next sentence."""

    def __init__(self, library: OfficeLibrary, voice: OfficeVoice, clock: Callable[[], float] = time.monotonic):
        self.library, self.voice, self.clock = library, voice, clock
        self._asked: dict[str, _Question] = {}           # session token -> question

    def match(self, token: str, user: str, text: str) -> LibraryCommand | None:
        """Every sentence goes through here first: it answers an open question, or ends it."""
        now = self.clock()
        self._asked = {k: q for k, q in self._asked.items() if q.until > now}
        q = self._asked.pop(token, None)
        cmd = parse_library(text)
        if cmd is not None and (cmd.op == "save" or cmd.sure):      # 「存成季報」 is also an answer to the name question
            return cmd
        if q is not None:
            r = parse_docs(text, pending=True)
            op = r.op if r is not None else ""
            if op == "cancel":
                return LibraryCommand("cancel", kind=q.kind)
            if q.kind == "choose" and op == "pick":
                n = len(q.found) if r.index == -1 else r.index or 0
                if 1 <= n <= len(q.found):
                    return LibraryCommand("pick", doc=q.found[n - 1])
                self._asked[token] = q
                return LibraryCommand("range", count=len(q.found))
            if q.kind == "name":
                if op == "confirm":
                    return LibraryCommand("save", title="", doc=q.doc, named=True)       # "yes": the suggested name
                if (name := spoken_name(text)) is not None:
                    return LibraryCommand("save", title=name, doc=q.doc, named=True)
        if cmd is not None and not self._find(user, cmd)[1]:
            return None               # "edit the garden": no such document, so it is not about the library
        return cmd

    def _find(self, user: str, cmd: LibraryCommand) -> tuple[str, list]:
        """("one"|"choose", documents) | ("other", [one that cannot be edited]) | ("none", [])."""
        docs = self.library.docs().list(user)
        for pool in ([m for m in docs if cmd.app and APPS.get(m.type) == cmd.app], [m for m in docs if m.type in EDITABLE]):
            how, found = decide(match_docs(cmd.query, pool))
            if found:
                return how, found
        how, found = decide(match_docs(cmd.query, docs))
        return ("other", found[:1]) if found else ("none", [])

    async def run(self, cmd: LibraryCommand, *, token: str, user: str, lang: str, doc: dict | None,
                  open_doc: Callable[[str], Awaitable[dict]]) -> AsyncIterator[dict | Say]:
        """open_doc(doc_id) -> the "office" event; may raise DocError."""
        zh = lang == "zh"
        say = lambda z, e: Say(z if zh else e, lang)  # noqa: E731
        if cmd.op == "cancel":
            yield say("好，沒有存到文件庫。文件還開著。", "OK, not saved to your documents. The document is still open.") \
                if cmd.kind == "name" else say("好，取消了。", "OK, cancelled.")
        elif cmd.op == "range":
            yield say(f"請說 1 到 {cmd.count} 之間的號碼。", f"Please say a number from 1 to {cmd.count}.")
        elif cmd.op in ("open", "pick"):
            how, found = ("one", [cmd.doc]) if cmd.op == "pick" else await asyncio.to_thread(self._find, user, cmd)
            if how == "none":
                yield say(f"在文件庫裡找不到叫『{cmd.query}』的文件。", f"I couldn't find a document called “{cmd.query}” in your documents.")
            elif how == "other":
                yield say(f"『{found[0].title}』是 {found[0].type.upper()} 檔，不能在編輯器裡修改。",
                          f"“{found[0].title}” is a {found[0].type.upper()} file. It can't be edited here.")
            elif how == "choose":
                self._asked[token] = _Question("choose", self.clock() + ASK_S, found=found)
                names = ("；" if zh else "; ").join(f"{i}. {m.title}" for i, m in enumerate(found, 1))
                yield say(f"找到 {len(found)} 個文件：{names}。第幾個？", f"I found {len(found)} documents: {names}. Which one?")
            else:
                try:
                    ev = await open_doc(found[0].id)
                except DocError as e:
                    yield Say(_t(REASONS.get(e.code, REASONS["not_found"]), lang), lang)
                    return
                yield ev
                yield Say(ev["say"], lang)
        else:
            doc = cmd.doc or doc
            if doc is None:
                yield say("現在沒有打開的文件可以儲存。", "There is no open document to save.")
                return
            linked = await asyncio.to_thread(self.library.linked, user, doc["file_id"])
            if linked is None and not cmd.title and not cmd.named:
                self._asked[token] = _Question("name", self.clock() + ASK_S, doc=doc)
                yield say("這份文件要叫什麼名字？", "What should I call this document?")
                return
            saved = SavedDoc(None, _t(NOT_STORED, lang))
            async with aclosing(save_open_document(self.voice, self.library, token=token, user=user, doc=doc, lang=lang,
                                                   title=cmd.title or None)) as steps:
                async for ev in steps:
                    if isinstance(ev, SavedDoc):
                        saved = ev
                    else:
                        yield ev
            if saved.doc is None:
                yield Say(saved.error, lang)
            elif cmd.title and saved.doc.title != cmd.title and (linked is None or saved.doc.id != linked.id):
                yield say(f"已經有一份『{cmd.title}』，所以存成『{saved.doc.title}』，在你的文件庫裡。",
                          f"There already is a “{cmd.title}”, so I saved it as “{saved.doc.title}” in your documents.")
            else:
                yield say(f"已存到文件庫，名稱是『{saved.doc.title}』。", f"Saved to your documents as “{saved.doc.title}”.")

    async def edit(self, steps: AsyncIterator[dict | Say], *, user: str, lang: str) -> AsyncIterator[dict | Say]:
        """Passes on a voice editing command (OfficeVoice.run). After "save" the library copy of a linked document is
        updated too; "close" also makes one for a new document, under its default name: the text must not disappear."""
        sent, line = None, None
        async with aclosing(steps):
            async for ev in steps:
                if isinstance(ev, Say):
                    line = ev
                    continue
                sent = ev if ev.get("type") == "office_actions" else sent
                yield ev
        ops = {a["op"] for a in sent["actions"]} & {"save", "close"} if sent else set()
        if ops and line.text not in {t for pair in ERRORS.values() for t in pair}:
            file_id = sent["file_id"]
            linked = await asyncio.to_thread(self.library.linked, user, file_id)
            if linked is not None or ("close" in ops and not await asyncio.to_thread(self.library.is_blank, user, file_id)):
                m, code = await _copy(self.library, user, file_id, None)
                yield _saved_event(file_id, m, code)
                if m is None:
                    line = Say(_t(NOT_COPIED, lang) + _t(REASONS.get(code, REASONS["convert_failed"]), lang), lang)
                elif linked is None:
                    line = Say(f"已關閉，存到文件庫，名稱是『{m.title}』。" if lang == "zh" else
                               f"Closed. It's in your documents as “{m.title}”.", lang)
        yield line
