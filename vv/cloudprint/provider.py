"""What a print service has to offer, and the one we have: 7-ELEVEN's ibon, guided.

7-ELEVEN's terms do not allow automated uploads (docs/IBON_STEP0.md), so IbonGuidedProvider never opens a network
connection: it prepares the file and says that the PERSON has to upload it. A later provider with an official
interface implements the same three methods; everything that 7-ELEVEN may change is in ibon.json.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Protocol

from .prepare import Prepared, prepare_pdf

MARGIN = 0.95        # share of the official size limit we use (their MB may be counted differently)


class CloudPrintProvider(Protocol):
    name: str

    def facts(self) -> dict: ...

    def prepare(self, pdf: Path, title: str, pages: str = "") -> Prepared:
        """Print-ready files within the service's limits. CloudPrintError: not_printable, too_large, bad_request."""

    def submit(self, job: dict) -> dict:
        """{"uploaded": bool, "next": "user_uploads"|None, "code": str|None}: never a code the service did not give."""

    def status(self, code: str) -> dict:
        """{"known": bool, "lookup_url": str}; known=False: we cannot tell, the user can look it up."""


class IbonGuidedProvider:
    name = "ibon-guided"

    def __init__(self, facts_file: Path | None = None):
        path = facts_file or Path(__file__).with_name("ibon.json")
        self._facts = json.loads(Path(path).read_text(encoding="utf-8"))

    def facts(self) -> dict:
        return copy.deepcopy(self._facts)

    def prepare(self, pdf: Path, title: str, pages: str = "") -> Prepared:
        limit = int(self._facts["limits"]["max_total_mb"] * 1_000_000 * MARGIN)
        return prepare_pdf(Path(pdf), title, pages, limit)

    def submit(self, job: dict) -> dict:
        return {"uploaded": False, "next": "user_uploads", "code": None, "upload_url": self._facts["upload_url"]}

    def status(self, code: str) -> dict:
        return {"known": False, "lookup_url": self._facts["lookup_url"]}
