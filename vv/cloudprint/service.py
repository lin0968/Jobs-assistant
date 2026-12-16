"""CloudPrint: prepared print files and 7-ELEVEN pickup codes per user (contract C1; docs/IBON.md).

Layout (one directory per user, mode 0700, files 0600):
    data/cloudprint/<user>/index.json         {"version": 1, "consent": epoch|null, "jobs": {…}, "codes": {…}}
    data/cloudprint/<user>/<job id>-<n>.pdf   prepared files, deleted 72 h after they were prepared, or with the document
    data/cloudprint/<user>/<code id>.png      the QR image the user added, deleted with the code
Every access runs under the user's file lock and cleans up first; files the index does not know are removed.
A pickup code only ever comes from the user. Nothing here talks to 7-ELEVEN. Logs: ids, sizes and page counts only.
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import secrets
import tempfile
import threading
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

from PIL import Image, ImageOps

from ..docs.errors import DocError
from ..docs.store import _USER_RE, DocStore, valid_id
from ..userfile import atomic_write_json, locked
from .confidential import looks_confidential
from .errors import CloudPrintError
from .provider import CloudPrintProvider, IbonGuidedProvider

log = logging.getLogger("vv.cloudprint")

MAX_JOBS = 50
MAX_CODES = 50
MAX_COPIES = 99
MAX_STORED = 300 * 1024 * 1024      # prepared files per user; the oldest go first
MAX_QR_BYTES = 4 * 1024 * 1024
MAX_QR_PIXELS = 25_000_000
QR_SIDE = 1600                      # stored QR images are at most this wide and high
REMINDERS = ("12h", "2h")
VISIT_S = 3600                      # openings of the upload page less than this apart are one hand-over
SWEEP_EVERY_S = 3600
_SEM = threading.BoundedSemaphore(2)     # preparing big files takes CPU and memory


class CloudPrint:
    def __init__(self, data_dir: Callable[[], Path], docs: Callable[[], DocStore],
                 provider: CloudPrintProvider | None = None, clock: Callable[[], float] = time.time):
        self._data_dir, self._docs, self.clock = data_dir, docs, clock
        self.provider = provider or IbonGuidedProvider()
        self._swept: tuple[Path | None, float] = (None, 0.0)

    def facts(self) -> dict:
        return self.provider.facts()

    # ------------------------------------------------------------ storage
    def _dir(self, user: str) -> Path:
        if not _USER_RE.fullmatch(user or "") or ".." in user:
            raise ValueError("bad user name")
        return Path(self._data_dir()) / "cloudprint" / user

    @contextmanager
    def _index(self, user: str, create: bool = False) -> Iterator[tuple[Path, dict]]:
        """The user's cleaned index under the lock. Changes are saved at the end, then unknown files are removed."""
        d = self._dir(user)
        if not d.is_dir():
            if not create:
                yield d, _empty()
                return
            d.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            d.mkdir(exist_ok=True, mode=0o700)
        with locked(d / "index.json"):
            idx = _read(d / "index.json")
            before = json.dumps(idx, sort_keys=True)
            self._clean(user, idx)
            yield d, idx
            if json.dumps(idx, sort_keys=True) == before:
                return
            self._cap(idx)
            atomic_write_json(d / "index.json", idx)
            keep = {_pdf(j["id"], f["n"]) for j in idx["jobs"].values() if j["stored"] for f in j["files"]}
            keep |= {f"{c['id']}.png" for c in idx["codes"].values() if c["has_qr"]}
            for p in d.iterdir():
                if p.suffix in (".pdf", ".png", ".tmp") and p.name not in keep:
                    p.unlink(missing_ok=True)

    def _ttl(self) -> float:
        return self.facts()["validity_hours"] * 3600

    def _clean(self, user: str, idx: dict) -> None:
        now, ttl = self.clock(), self._ttl()
        known = {m.id for m in self._docs().list(user)} if any(j["stored"] for j in idx["jobs"].values()) else set()
        for jid, j in list(idx["jobs"].items()):
            if now >= _handed_over(j) + ttl:
                del idx["jobs"][jid]
            elif now >= j["created"] + ttl or j["doc_id"] not in known:
                j["stored"] = False
        for cid, c in list(idx["codes"].items()):
            if now >= c["expires"]:
                del idx["codes"][cid]

    @staticmethod
    def _cap(idx: dict) -> None:
        for kind, key, most in (("jobs", "created", MAX_JOBS), ("codes", "added", MAX_CODES)):
            for x in sorted(idx[kind].values(), key=lambda x: x[key])[:max(0, len(idx[kind]) - most)]:
                del idx[kind][x["id"]]
        used = 0
        for j in sorted(idx["jobs"].values(), key=lambda j: j["created"], reverse=True):
            used += sum(f["size"] for f in j["files"]) if j["stored"] else 0
            j["stored"] = j["stored"] and used <= MAX_STORED

    def _sweep(self) -> None:
        """Expired files of users who do not come back: all users, at most once an hour."""
        root, now = Path(self._data_dir()) / "cloudprint", self.clock()
        if self._swept[0] == root and abs(now - self._swept[1]) < SWEEP_EVERY_S:
            return
        self._swept = (root, now)
        for d in sorted(root.iterdir()) if root.is_dir() else ():
            if d.is_dir() and _USER_RE.fullmatch(d.name) and ".." not in d.name:
                with self._index(d.name):
                    pass

    # ------------------------------------------------------------ consent
    def has_consent(self, user: str) -> bool:
        with self._index(user) as (_, idx):
            return bool(idx["consent"])

    def give_consent(self, user: str) -> None:
        with self._index(user, create=True) as (_, idx):
            idx["consent"] = idx["consent"] or self.clock()

    # ------------------------------------------------------------ print files
    def prepare(self, user: str, doc_id: str, *, color: bool | None = None, copies: int = 1, pages: str = "") -> dict:
        if isinstance(copies, bool) or not isinstance(copies, int) or not 1 <= copies <= MAX_COPIES:
            raise CloudPrintError("bad_request", f"copies must be 1-{MAX_COPIES}.")
        if color is not None and not isinstance(color, bool):
            raise CloudPrintError("bad_request", "color must be true, false or null.")
        if not isinstance(pages or "", str):
            raise CloudPrintError("bad_request", "pages must be a text such as 1-3,5.")
        self._dir(user)
        self._sweep()
        docs = self._docs()
        m, path = docs.get(user, doc_id), docs.pdf_path(user, doc_id)
        if m is None or path is None:
            raise CloudPrintError("not_found", "Document not found.")
        with _SEM:
            got = self.provider.prepare(path, m.title, pages or "")
        text = docs.text(user, doc_id)
        sheets = text.split("\f")
        if len(sheets) == m.pages:      # only the pages that leave the house
            text = "\n".join(sheets[i - 1] for i in got.selected)
        job = {"id": secrets.token_hex(8), "doc_id": doc_id, "title": m.title, "provider": self.provider.name,
               "files": [{"n": n, "name": p.name, "pages": p.pages, "size": len(p.data)}
                         for n, p in enumerate(got.parts, 1)],
               "pages": got.pages, "cost": self._cost(got.pages, copies), "color": color, "copies": copies,
               "notes": got.notes, "warnings": ["confidential"] if looks_confidential(m.title, text) else [],
               "created": self.clock(), "opened": None, "opened_last": None, "stored": True}
        with self._index(user, create=True) as (d, idx):
            for n, p in enumerate(got.parts, 1):
                _write(d / _pdf(job["id"], n), p.data)
            idx["jobs"][job["id"]] = job
        try:
            docs.touch(user, doc_id)
        except DocError:
            pass
        log.info("cloudprint: prepared job=%s doc=%s pages=%d files=%d size=%d notes=%s", job["id"], doc_id, got.pages,
                 len(got.parts), sum(len(p.data) for p in got.parts), ",".join(got.notes) or "-")
        return self._job(job)

    def _cost(self, pages: int, copies: int) -> dict:
        p = self.facts()["prices"]
        return {"bw": p["A4"]["bw"] * pages * copies, "color": p["A4"]["color"] * pages * copies,
                "currency": p["currency"]}

    def _job(self, j: dict) -> dict:
        f = self.facts()
        out = {k: v for k, v in j.items() if k not in ("opened", "opened_last", "stored")}
        out["files"] = [{**x, "url": f"/api/cloudprint/jobs/{j['id']}/files/{x['n']}"} for x in j["files"]]
        return {**out, "upload_url": f["upload_url"], "lookup_url": f["lookup_url"]}

    def job(self, user: str, job_id: str) -> dict | None:
        with self._index(user) as (_, idx):
            j = idx["jobs"].get(job_id)
            return self._job(j) if j and j["stored"] else None

    def waiting_job(self, user: str) -> dict | None:
        """The newest job that still needs a code (a split job needs one per part), at most 72 h old."""
        with self._index(user) as (_, idx):
            j = self._waiting(idx)
            return self._job(j) if j else None

    @staticmethod
    def _waiting(idx: dict) -> dict | None:
        jobs = [j for j in idx["jobs"].values() if j["stored"] and _free_parts(idx, j)]
        return max(jobs, key=lambda j: j["created"], default=None)

    def file(self, user: str, job_id: str, n: int) -> tuple[Path, str] | None:
        """(path, download name) of a prepared file."""
        with self._index(user) as (d, idx):
            j = idx["jobs"].get(job_id)
            f = next((f for f in j["files"] if f["n"] == n), None) if j and j["stored"] else None
            p = d / _pdf(job_id, n) if f else None
            return (p, f["name"]) if p is not None and p.is_file() else None

    def opened(self, user: str, job_id: str) -> bool:
        """The user goes to 7-ELEVEN's page now: 72 h are counted from here. The start of a visit counts (a second tap,
        or the next part a few minutes later, must not make an earlier upload look fresher than it is)."""
        with self._index(user) as (_, idx):
            j = idx["jobs"].get(job_id)
            if j is None:
                return False
            now = self.clock()
            if j["opened"] is None or now - j["opened_last"] >= VISIT_S:
                j["opened"] = now
            j["opened_last"] = now
            return True

    # ------------------------------------------------------------ pickup codes
    def clean_code(self, text: str) -> str:
        c = re.sub(r"[\s.,·・、。_\-‐-―−]+", "", unicodedata.normalize("NFKC", str(text or ""))).upper()
        rule = self.facts()["code"]
        if not re.fullmatch(f"[A-Z0-9]{{{rule['min']},{rule['max']}}}", c):
            raise CloudPrintError("bad_code", f"A pickup code has {rule['min']} to {rule['max']} letters or digits.")
        return c

    def _check(self, code: str) -> bool:
        return not re.fullmatch(rf"[0-9]{{{self.facts()['code']['usual_digits']}}}", code)

    def add_code(self, user: str, code: str, job_id: str | None = None, source: str = "typed",
                 part: int | None = None) -> dict:
        """Keep a code the user read on 7-ELEVEN's page. The same code again gives the entry we already have."""
        code = self.clean_code(code)
        if source not in ("typed", "spoken"):
            raise CloudPrintError("bad_request", "source must be typed or spoken.")
        with self._index(user, create=True) as (_, idx):
            job = idx["jobs"].get(job_id) if job_id else self._waiting(idx)
            if job_id and job is None:
                raise CloudPrintError("not_found", "This print job is no longer there.")
            old = next((c for c in idx["codes"].values() if c["code"] == code), None)
            if old and (not job_id or old["job_id"] == job_id):
                return self._pickup(old)
            now = self.clock()
            c = old or {"id": secrets.token_hex(8), "code": code, "added": now, "source": source, "has_qr": False,
                        "reminded": []}
            c.update(job_id=None, doc_id=None, title="", pages=0, cost=None, part=None, parts=0,
                     expires=c["added"] + self._ttl())
            if job:
                free = _free_parts(idx, job)
                n = part if part in [f["n"] for f in job["files"]] else (free[0] if free else None)
                pages = next((f["pages"] for f in job["files"] if f["n"] == n), job["pages"])
                c.update(job_id=job["id"], doc_id=job["doc_id"], title=job["title"], pages=pages,
                         cost=self._cost(pages, job["copies"]), part=n, parts=len(job["files"]),
                         expires=_handed_over(job) + self._ttl())
            idx["codes"][c["id"]] = c
            log.info("cloudprint: code added id=%s job=%s source=%s", c["id"], c["job_id"] or "-", source)
            return self._pickup(c)

    def _pickup(self, c: dict) -> dict:
        out = {k: v for k, v in c.items() if k != "job_id"}
        return {**out, "check": self._check(c["code"]), "qr_url": f"/api/cloudprint/codes/{c['id']}/qr",
                "expires_known": c["job_id"] is not None}

    def codes(self, user: str) -> list[dict]:
        self._sweep()
        with self._index(user) as (_, idx):
            return [self._pickup(c) for c in sorted(idx["codes"].values(), key=lambda c: c["added"], reverse=True)]

    def code(self, user: str, code_id: str) -> dict | None:
        with self._index(user) as (_, idx):
            c = idx["codes"].get(code_id)
            return self._pickup(c) if c else None

    def change_code(self, user: str, code_id: str, code: str) -> dict:
        """Correct a mistyped code: the upload is the same, so the validity and the QR image stay."""
        code = self.clean_code(code)
        with self._index(user) as (_, idx):
            c = _entry(idx, code_id)
            c["code"] = code
            return self._pickup(c)

    def delete_code(self, user: str, code_id: str) -> bool:
        with self._index(user) as (_, idx):
            return idx["codes"].pop(code_id, None) is not None

    def set_qr(self, user: str, code_id: str, image: bytes) -> dict:
        if self.code(user, code_id) is None:
            raise CloudPrintError("not_found", "This pickup code is no longer there.")
        png = _qr_png(image)            # outside the lock
        with self._index(user) as (d, idx):
            c = _entry(idx, code_id)
            _write(d / f"{code_id}.png", png)
            c["has_qr"] = True
            log.info("cloudprint: qr image id=%s size=%d", code_id, len(png))
            return self._pickup(c)

    def qr_path(self, user: str, code_id: str) -> Path | None:
        with self._index(user) as (d, idx):
            c = idx["codes"].get(code_id)
            p = d / f"{code_id}.png" if c and c["has_qr"] else None
            return p if p is not None and p.is_file() else None

    def mark_reminded(self, user: str, code_id: str, mark: str) -> bool:
        """True for the first caller only, so that one open page shows the reminder."""
        if mark not in REMINDERS:
            raise CloudPrintError("bad_request", "mark must be 12h or 2h.")
        with self._index(user) as (_, idx):
            c = _entry(idx, code_id)
            if mark in c["reminded"]:
                return False
            c["reminded"] = [*c["reminded"], mark]
            return True


# ---------------------------------------------------------------- helpers

def _empty() -> dict:
    return {"version": 1, "consent": None, "jobs": {}, "codes": {}}


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {**_empty(), "consent": data["consent"],
                **{kind: {k: v for k, v in data[kind].items() if valid_id(k) and v["id"] == k}
                   for kind in ("jobs", "codes")}}
    except FileNotFoundError:
        return _empty()
    except (ValueError, KeyError, TypeError, AttributeError):       # an OSError is not caught: nothing may be lost
        log.error("cloudprint: damaged index set aside, starting empty")
        path.replace(path.with_name("index.bad.json"))
        return _empty()


def _pdf(job_id: str, n: int) -> str:
    return f"{job_id}-{n}.pdf"


def _handed_over(job: dict) -> float:
    """The last known moment before which the file cannot have been uploaded."""
    return job["opened"] or job["created"]


def _free_parts(idx: dict, job: dict) -> list[int]:
    mine = [c for c in idx["codes"].values() if c["job_id"] == job["id"]]
    used = {c["part"] for c in mine}
    return [f["n"] for f in job["files"] if f["n"] not in used]


def _entry(idx: dict, code_id: str) -> dict:
    c = idx["codes"].get(code_id)
    if c is None:
        raise CloudPrintError("not_found", "This pickup code is no longer there.")
    return c


def _write(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp.", suffix=".tmp")     # mkstemp: mode 0600
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _qr_png(data: bytes) -> bytes:
    """The user's picture as a new PNG: pixels only, no metadata, bounded size."""
    if len(data) > MAX_QR_BYTES:
        raise CloudPrintError("too_large", f"The picture is larger than {MAX_QR_BYTES // (1024 * 1024)} MB.")
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as im:
            if im.width * im.height > MAX_QR_PIXELS:
                raise CloudPrintError("bad_image", "The picture has too many pixels.")
            im = ImageOps.exif_transpose(im)
            if im.mode not in ("RGB", "L"):      # transparent parts become white: black on black cannot be scanned
                rgba = im.convert("RGBA")
                im = Image.new("RGB", rgba.size, "white")
                im.paste(rgba, mask=rgba.getchannel("A"))
            im.thumbnail((QR_SIDE, QR_SIDE), Image.LANCZOS)
            clean, buf = Image.frombytes(im.mode, im.size, im.tobytes()), io.BytesIO()
            clean.save(buf, "PNG", optimize=True)
            return buf.getvalue()
    except CloudPrintError:
        raise
    except Exception:  # noqa: BLE001 - any decoder error means "not a usable picture"
        raise CloudPrintError("bad_image", "This is not a readable PNG, JPEG or WebP picture.") from None
