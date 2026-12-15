"""Where the documents live. The WOPI host only uses OfficeStorage; FolderStorage keeps them in
<data>/office/<user>/<id>_<name>.<ext>. The documents library (branch docs-library) can implement the same methods."""
from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..auth import USERNAME_RE

FILE_ID_RE = re.compile(r"^[0-9a-f]{16}$")
MAX_FILE_BYTES = 50 * 1024 * 1024


class TooLarge(Exception):
    pass


@dataclass(frozen=True)
class OfficeFile:
    id: str
    name: str        # with extension
    size: int
    mtime: float


class OfficeStorage(Protocol):
    """Every method takes the user; a file of somebody else is simply not found (None / FileNotFoundError)."""
    def create(self, user: str, name: str, data: bytes) -> OfficeFile: ...
    def stat(self, user: str, file_id: str) -> OfficeFile | None: ...
    def read(self, user: str, file_id: str) -> bytes: ...
    def write(self, user: str, file_id: str, data: bytes) -> OfficeFile: ...


class FolderStorage:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _dir(self, user: str) -> Path:
        if not USERNAME_RE.match(user):
            raise FileNotFoundError("user")
        return self.root / user

    def _find(self, user: str, file_id: str) -> Path | None:
        if not FILE_ID_RE.match(file_id):
            return None
        return next((p for p in self._dir(user).glob(f"{file_id}_*") if p.is_file() and not p.is_symlink()), None)

    @staticmethod
    def _info(p: Path) -> OfficeFile:
        st = p.stat()
        file_id, name = p.name.split("_", 1)
        return OfficeFile(file_id, name, st.st_size, st.st_mtime)

    @staticmethod
    def _replace(path: Path, data: bytes) -> None:
        if len(data) > MAX_FILE_BYTES:
            raise TooLarge
        tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def create(self, user: str, name: str, data: bytes) -> OfficeFile:
        name = re.sub(r'[\x00-\x1f/\\:*?"<>|]', " ", name).strip()[:80]
        d = self._dir(user)
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        p = d / f"{secrets.token_hex(8)}_{name}"
        self._replace(p, data)
        return self._info(p)

    def stat(self, user: str, file_id: str) -> OfficeFile | None:
        p = self._find(user, file_id)
        return self._info(p) if p else None

    def read(self, user: str, file_id: str) -> bytes:
        p = self._find(user, file_id)
        if p is None:
            raise FileNotFoundError(file_id)
        return p.read_bytes()

    def write(self, user: str, file_id: str, data: bytes) -> OfficeFile:
        p = self._find(user, file_id)
        if p is None:
            raise FileNotFoundError(file_id)
        self._replace(p, data)
        return self._info(p)
