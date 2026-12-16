"""CloudPrintError: the one exception type of the 7-ELEVEN printing helper (contract C1)."""
from __future__ import annotations

HTTP_STATUS = {"not_found": 404, "not_printable": 422, "too_large": 413, "bad_code": 400, "bad_image": 415,
               "bad_request": 400, "consent_needed": 403}


class CloudPrintError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code

    @property
    def status(self) -> int:
        return HTTP_STATUS.get(self.code, 400)
