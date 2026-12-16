"""Saved drawings on disk (contract C4): <data_dir>/drawings/<user>/<child id or "_me">/<id>.json and <id>.png.

Directories 0700, files 0600, atomic writes under a per-folder .lock; index.json holds the titles so that listing does
not read every drawing. User names, child ids and drawing ids are checked against strict patterns: nothing a client sends
can leave the folder. The PNG is checked and re-encoded with PIL, the document is a bounded JSON object. Logs: ids only.
"""
from __future__ import annotations

import base64
import binascii
import fcntl
import io
import json
import logging
import os
import re
import secrets
import tempfile
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

log = logging.getLogger("vv.draw")

MB = 1024 * 1024
MAX_ITEMS = 200                 # per child
MAX_PNG = 2 * MB
MAX_DOC = 2 * MB
MAX_POST = 5 * MB               # the JSON request: base64 of the PNG (4/3) + the document
MAX_SIDE, MAX_PIXELS = 2600, 5_000_000    # checked before the pixels are decoded
MAX_DEPTH, MAX_NODES = 12, 600_000
MAX_TITLE = 80
ME = "_me"                      # the account's own folder (no child id can have this name)

_USER_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.@-]{0,63}")
_CHILD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,63}")
_ID_RE = re.compile(r"[0-9a-f]{16}")
_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 '\-]{0,39}")


class SaveError(Exception):
    """A refusal with a message for the page (English. 中文) and an HTTP status."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message, self.status = message, status


def valid_id(i: str) -> bool:
    return isinstance(i, str) and _ID_RE.fullmatch(i) is not None


def valid_child(c: str) -> bool:
    return isinstance(c, str) and _CHILD_RE.fullmatch(c) is not None


def clean_title(s) -> str:
    s = unicodedata.normalize("NFC", s) if isinstance(s, str) else ""
    return " ".join("".join(" " if c in "\t\r\n" else c for c in s if c in "\t\r\n" or unicodedata.category(c)[0] != "C").split())[:MAX_TITLE]


def check_doc(doc) -> bytes:
    """The document as compact JSON; SaveError when it is not a JSON object, too deep or too large."""
    bad = SaveError("Bad drawing. 圖畫格式錯誤。")
    if not isinstance(doc, dict):
        raise bad
    level, nodes, depth = [doc], 0, 0
    while level:                # breadth first, no recursion
        depth += 1
        nodes += len(level)
        if depth > MAX_DEPTH or nodes > MAX_NODES:
            raise bad
        nxt: list = []
        for v in level:
            vals = v.values() if isinstance(v, dict) else v
            nodes += len(v)
            nxt += [x for x in vals if isinstance(x, (dict, list))]
        level = nxt
    try:
        raw = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, RecursionError):
        raise bad from None
    if len(raw) > MAX_DOC:
        raise SaveError("This drawing is too large to save. 這張圖太大，無法儲存。", 413)
    return raw


def check_png(b64) -> bytes:
    """Decoded, verified and re-encoded PNG (RGB, no metadata)."""
    from PIL import Image
    bad = SaveError("The picture could not be read. 無法讀取圖片。")
    if not isinstance(b64, str):
        raise bad
    if b64.startswith("data:image/png;base64,"):
        b64 = b64[22:]
    if len(b64) > MAX_PNG * 4 // 3 + 4:
        raise SaveError("This drawing is too large to save. 這張圖太大，無法儲存。", 413)
    try:
        data = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise bad from None
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise bad
    try:
        with Image.open(io.BytesIO(data), formats=("PNG",)) as im:
            w, h = im.size
            if not (1 <= w <= MAX_SIDE and 1 <= h <= MAX_SIDE and w * h <= MAX_PIXELS):
                raise bad
            im.load()
            rgba = im.convert("RGBA")
        out = Image.new("RGB", rgba.size, "white")
        out.paste(rgba, mask=rgba.getchannel("A"))
        buf = io.BytesIO()
        out.save(buf, "PNG", compress_level=6)
    except SaveError:
        raise
    except Exception:  # noqa: BLE001 - PIL raises many types for broken files
        raise bad from None
    return buf.getvalue()


class SavedDrawings:
    """`data_dir` is a path or a zero-argument getter (the tests swap the users file at run time)."""

    def __init__(self, data_dir: Callable[[], Path | str] | Path | str):
        self._data_dir = data_dir if callable(data_dir) else lambda: data_dir

    # ---------------------------------------------------------------- files
    def _dir(self, user: str, child: str | None) -> Path:
        if not isinstance(user, str) or not _USER_RE.fullmatch(user) or ".." in user:
            raise ValueError("bad user name")
        if child is not None and not valid_child(child):
            raise ValueError("bad child id")
        return Path(self._data_dir()) / "drawings" / user / (child or ME)

    @contextmanager
    def _locked(self, user: str, child: str | None) -> Iterator[Path]:
        d = self._dir(user, child)
        for p in (d.parent.parent, d.parent, d):
            p.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(d / ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield d
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    @staticmethod
    def _write(path: Path, data: bytes) -> None:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def _index(self, d: Path) -> dict[str, dict]:
        """{id: {"title", "word", "created"}}; rebuilt from the drawings when index.json is missing or damaged."""
        try:
            items = json.loads((d / "index.json").read_text(encoding="utf-8"))["items"]
            return {k: v for k, v in items.items() if valid_id(k) and isinstance(v, dict)}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            log.warning("drawings: damaged index; reading the files")
        out = {}
        for p in d.glob("*.json") if d.is_dir() else ():
            if valid_id(p.stem) and (d / f"{p.stem}.png").is_file():
                try:
                    v = json.loads(p.read_text(encoding="utf-8"))
                    out[p.stem] = {"title": clean_title(v.get("title")), "word": str(v.get("word") or "")[:40],
                                   "created": float(v.get("created") or 0)}
                except (OSError, ValueError, TypeError, AttributeError):
                    continue
        return out

    def _write_index(self, d: Path, items: dict) -> None:
        self._write(d / "index.json", json.dumps({"version": 1, "items": items}, ensure_ascii=False).encode("utf-8"))

    # ---------------------------------------------------------------- API
    def list(self, user: str, child: str | None = None) -> list[dict]:
        """[{"id", "title", "word", "created"}], newest first."""
        try:
            items = self._index(self._dir(user, child))
        except ValueError:
            return []
        rows = [{"id": k, "title": v.get("title", ""), "word": v.get("word", ""), "created": v.get("created", 0)}
                for k, v in items.items()]
        return sorted(rows, key=lambda r: (r["created"], r["id"]), reverse=True)

    def get(self, user: str, child: str | None, drawing_id: str) -> dict | None:
        """{"id", "title", "word", "created", "doc"} or None."""
        if not valid_id(drawing_id):
            return None
        try:
            v = json.loads((self._dir(user, child) / f"{drawing_id}.json").read_text(encoding="utf-8"))
            return v if isinstance(v, dict) and isinstance(v.get("doc"), dict) else None
        except (OSError, ValueError):
            return None

    def png(self, user: str, child: str | None, drawing_id: str) -> bytes | None:
        if not valid_id(drawing_id):
            return None
        try:
            return (self._dir(user, child) / f"{drawing_id}.png").read_bytes()
        except (OSError, ValueError):
            return None

    def add(self, user: str, child: str | None, *, title, word, doc, png) -> str:
        """Store a drawing (png: base64) and return its id. SaveError with a message when it is refused."""
        self._dir(user, child)
        raw, pic = check_doc(doc), check_png(png)
        word = word if isinstance(word, str) and _WORD_RE.fullmatch(word) else ""
        meta = {"title": clean_title(title) or word, "word": word, "created": round(time.time(), 3)}
        with self._locked(user, child) as d:
            items = self._index(d)
            if len(items) >= MAX_ITEMS:
                raise SaveError("The drawing album is full. Please delete some drawings first. 畫冊滿了，請先刪掉一些畫。", 409)
            i = secrets.token_hex(8)
            while i in items:
                i = secrets.token_hex(8)
            head = json.dumps({"version": 1, "id": i, **meta}, ensure_ascii=False).encode("utf-8")
            self._write(d / f"{i}.png", pic)
            self._write(d / f"{i}.json", head[:-1] + b', "doc": ' + raw + b"}")
            self._write_index(d, {**items, i: meta})
        log.info("drawings: saved id=%s png=%d doc=%d", i, len(pic), len(raw))
        return i

    def delete(self, user: str, child: str | None, drawing_id: str) -> bool:
        if not valid_id(drawing_id) or not self._dir(user, child).is_dir():
            return False
        with self._locked(user, child) as d:
            items = self._index(d)
            if items.pop(drawing_id, None) is None:
                return False
            self._write_index(d, items)
            for ext in ("json", "png"):
                (d / f"{drawing_id}.{ext}").unlink(missing_ok=True)
        log.info("drawings: deleted id=%s", drawing_id)
        return True
