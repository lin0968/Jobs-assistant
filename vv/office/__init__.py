"""LibreOffice Writer / Calc / Impress in the chat (Collabora Online on 127.0.0.1): see docs/OFFICE.md."""
from .intent import parse_office
from .service import OfficeService

__all__ = ["OfficeService", "parse_office"]
