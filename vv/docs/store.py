"""Per-user document library on disk (contract C1 in /workspace/plans/23_INTERFACES.md).

Layout (one directory per user, mode 0700, files 0600):
    data/docs/<user>/index.json      {"version": 1, "docs": {<id>: meta dict}}  (atomic write, under .lock)
    data/docs/<user>/<id>.<type>     the original upload (bytes as received)
    data/docs/<user>/<id>.pdf        the printable PDF (for type pdf the original itself is used)
    data/docs/<user>/<id>.txt        the text layer (UTF-8, pages separated by "\f"); absent when empty
<id> is the first 16 hex chars of the upload's sha256, so the same bytes map to the same document (dedup).
User names are checked against a strict pattern and ids against [0-9a-f]{16}: no path can leave data/docs/<user>.
Nothing here logs titles, file names or content.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import re
import tempfile
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterator

from . import convert, extract
from .errors import DocError

log = logging.getLogger("vv.docs")

MB = 1024 * 1024
TYPES = ("pdf", "docx", "xlsx", "pptx", "txt", "jpg", "png")
_USER_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@-]{0,63}$")
_ID_RE = re.compile(r"^[0-9a-f]{16}$")
MAX_TITLE = 200


def max_bytes() -> int:
    return _env_mb("VV_DOCS_MAX_MB", 25) * MB


def quota_bytes() -> int:
    return _env_mb("VV_DOCS_QUOTA_MB", 1024) * MB


def _env_mb(name: str, default: int) -> int:
    try:
        v = int(os.environ.get(name, "") or default)
        return v if v > 0 else default
    except ValueError:
        return default


def valid_id(doc_id: str) -> bool:
    return bool(_ID_RE.match(doc_id or ""))


def clean_title(s: str) -> str:
    s = unicodedata.normalize("NFC", s or "")
    s = "".join(ch for ch in s if unicodedata.category(ch)[0] != "C")
    return " ".join(s.split())[:MAX_TITLE]


def _clean_name(name: str) -> str:
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    return clean_title(base)[:MAX_TITLE] or "document"


@dataclass
class DocMeta:
    id: str
    title: str
    name: str
    type: str
    pages: int = 0
    size: int = 0
    uploaded: float = 0.0
    last_used: float = 0.0
    tags: list = field(default_factory=list)
    has_text: bool = False
    scope: str = "user"            # "shared" reserved for a later shared library
    sha256: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "DocMeta":
        known = {k: d[k] for k in cls.__dataclass_fields__ if k in d}
        return cls(**known)


class DocStore:
    def __init__(self, data_dir: Path | str):
        self.root = Path(data_dir) / "docs"

    # ------------------------------------------------------------ paths, lock, index
    def _dir(self, user: str) -> Path:
        if not _USER_RE.match(user or "") or ".." in user:
            raise ValueError("bad user name")
        return self.root / user

    @contextmanager
    def _locked(self, user: str) -> Iterator[Path]:
        d = self._dir(user)
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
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
    def _read_index(d: Path) -> dict:
        try:
            data = json.loads((d / "index.json").read_text(encoding="utf-8"))
            docs = data.get("docs") if isinstance(data, dict) else None
            return docs if isinstance(docs, dict) else {}
        except (OSError, ValueError):
            return {}

    @staticmethod
    def _write_atomic(path: Path, data: bytes) -> None:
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

    def _write_index(self, d: Path, docs: dict) -> None:
        body = json.dumps({"version": 1, "docs": docs}, ensure_ascii=False, indent=1, sort_keys=True)
        self._write_atomic(d / "index.json", body.encode("utf-8"))

    def _metas(self, user: str) -> list[DocMeta]:
        try:
            d = self._dir(user)
        except ValueError:
            return []
        out = []
        for k, v in self._read_index(d).items():
            if valid_id(k) and isinstance(v, dict):
                try:
                    out.append(DocMeta.from_dict(v))
                except TypeError:
                    continue
        return out

    @staticmethod
    def _files(d: Path, m: DocMeta) -> list[Path]:
        return [d / f"{m.id}.{m.type}", d / f"{m.id}.pdf", d / f"{m.id}.txt"]

    # ------------------------------------------------------------ hooks for a later shared library
    def libraries(self, user: str) -> list[str]:
        """Scopes visible to `user`. Only "user" today; a shared library would add "shared" here."""
        return ["user"]

    # ------------------------------------------------------------ queries
    def list(self, user: str) -> list[DocMeta]:
        return sorted(self._metas(user), key=lambda m: m.uploaded, reverse=True)

    def get(self, user: str, doc_id: str) -> DocMeta | None:
        if not valid_id(doc_id):
            return None
        for m in self._metas(user):
            if m.id == doc_id:
                return m
        return None

    def focus(self, user: str) -> DocMeta | None:
        ms = self._metas(user)
        return max(ms, key=lambda m: (m.last_used, m.uploaded)) if ms else None

    def last_upload(self, user: str) -> DocMeta | None:
        ms = self._metas(user)
        return max(ms, key=lambda m: m.uploaded) if ms else None

    def text(self, user: str, doc_id: str) -> str:
        m = self.get(user, doc_id)
        if m is None or not m.has_text:
            return ""
        try:
            return (self._dir(user) / f"{m.id}.txt").read_text(encoding="utf-8")
        except OSError:
            return ""

    def pdf_path(self, user: str, doc_id: str) -> Path | None:
        m = self.get(user, doc_id)
        if m is None:
            return None
        p = self._dir(user) / f"{m.id}.pdf"
        return p if p.is_file() else None

    def original_path(self, user: str, doc_id: str) -> Path | None:
        m = self.get(user, doc_id)
        if m is None:
            return None
        p = self._dir(user) / f"{m.id}.{m.type}"
        return p if p.is_file() else None

    def usage(self, user: str) -> tuple[int, int]:
        used = 0
        try:
            d = self._dir(user)
            if d.is_dir():
                for p in d.iterdir():
                    if p.is_file() and not p.name.startswith(".") and p.name != "index.json":
                        used += p.stat().st_size
        except (ValueError, OSError):
            pass
        return used, quota_bytes()

    # ------------------------------------------------------------ changes
    def add(self, user: str, filename: str, data: bytes) -> DocMeta:
        self._dir(user)  # validates the user name
        if len(data) > max_bytes():
            raise DocError("too_large", f"The file is larger than {max_bytes() // MB} MB.")
        if not data:
            raise DocError("bad_type", "The file is empty.")
        sha = hashlib.sha256(data).hexdigest()
        doc_id = sha[:16]
        now = time.time()
        with self._locked(user) as d:  # dedup: same bytes -> the existing document
            docs = self._read_index(d)
            if doc_id in docs:
                docs[doc_id]["last_used"] = now
                self._write_index(d, docs)
                log.info("docs: dedup id=%s", doc_id)
                return DocMeta.from_dict(docs[doc_id])
        typ = extract.detect_type(filename, data)
        used, limit = self.usage(user)
        if used + 2 * len(data) > limit:  # original + converted PDF (estimate)
            raise DocError("quota", "Your document library is full; delete some documents first.")
        # conversion runs outside the lock (it can take seconds)
        text = ""
        if typ == "pdf":
            pdf = data
        elif typ in ("png", "jpg"):
            pdf = convert.image_to_pdf(data)
        elif typ == "txt":
            text = extract.decode_text(data) or ""
            pdf = convert.text_to_pdf(text)
        else:
            pdf = convert.office_to_pdf(data, typ)
        name = _clean_name(filename)
        stem = name.rsplit(".", 1)[0] if "." in name else name
        with self._locked(user) as d:
            docs = self._read_index(d)
            if doc_id in docs:  # a parallel upload of the same bytes won
                return DocMeta.from_dict(docs[doc_id])
            used, limit = self.usage(user)
            if used + len(data) + (len(pdf) if typ != "pdf" else 0) > limit:
                raise DocError("quota", "Your document library is full; delete some documents first.")
            self._write_atomic(d / f"{doc_id}.{typ}", data)
            pdf_p = d / f"{doc_id}.pdf"
            if typ != "pdf":
                self._write_atomic(pdf_p, pdf)
            pages, pdf_text = extract.pdf_info(pdf_p)
            if typ != "txt":
                text = pdf_text
            if typ in ("png", "jpg"):
                text = ""  # no OCR
            if text.strip():
                self._write_atomic(d / f"{doc_id}.txt", text.encode("utf-8"))
            m = DocMeta(id=doc_id, title=stem or "document", name=name, type=typ, pages=pages, size=len(data),
                        uploaded=now, last_used=now, has_text=bool(text.strip()), sha256=sha)
            docs[doc_id] = m.to_dict()
            self._write_index(d, docs)
        log.info("docs: added id=%s type=%s size=%d pages=%d", doc_id, typ, len(data), pages)
        return m

    def _update(self, user: str, doc_id: str, **changes) -> DocMeta:
        if not valid_id(doc_id):
            raise DocError("not_found", "Document not found.")
        with self._locked(user) as d:
            docs = self._read_index(d)
            if doc_id not in docs:
                raise DocError("not_found", "Document not found.")
            docs[doc_id].update(changes)
            self._write_index(d, docs)
            return DocMeta.from_dict(docs[doc_id])

    def rename(self, user: str, doc_id: str, title: str) -> DocMeta:
        t = clean_title(title)
        if not t:
            raise ValueError("empty title")
        return self._update(user, doc_id, title=t)

    def touch(self, user: str, doc_id: str) -> DocMeta:
        return self._update(user, doc_id, last_used=time.time())

    def delete(self, user: str, doc_id: str) -> bool:
        if not valid_id(doc_id):
            return False
        with self._locked(user) as d:
            docs = self._read_index(d)
            v = docs.pop(doc_id, None)
            if v is None:
                return False
            self._write_index(d, docs)
            for p in self._files(d, DocMeta.from_dict(v)):
                try:
                    p.unlink()
                except FileNotFoundError:
                    pass
        log.info("docs: deleted id=%s", doc_id)
        return True

    def delete_all(self, user: str) -> int:
        d = self._dir(user)
        if not d.is_dir():
            return 0
        with self._locked(user) as d:
            n = len(self._read_index(d))
            self._write_index(d, {})
            for p in d.iterdir():
                if p.is_file() and p.name not in ("index.json", ".lock"):
                    try:
                        p.unlink()
                    except FileNotFoundError:
                        pass
        log.info("docs: deleted all n=%d", n)
        return n
