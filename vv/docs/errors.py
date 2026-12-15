"""DocError: the one exception type of the document library (contract C1)."""
from __future__ import annotations

CODES = ("too_large", "quota", "bad_type", "convert_failed", "not_found")
HTTP_STATUS = {"too_large": 413, "quota": 507, "bad_type": 415, "convert_failed": 422, "not_found": 404}


class DocError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code

    @property
    def status(self) -> int:
        return HTTP_STATUS.get(self.code, 400)
