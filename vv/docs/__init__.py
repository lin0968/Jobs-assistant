"""Personal document library: storage, conversion to PDF, text layer, print links (contract C1).

    from vv.docs import DocStore, DocMeta, DocError
See docs/DOCUMENTS.md.
"""
from .errors import DocError
from .store import DocMeta, DocStore

__all__ = ["DocError", "DocMeta", "DocStore"]
