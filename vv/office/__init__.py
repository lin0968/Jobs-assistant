"""LibreOffice Writer / Calc / Impress in the chat (Collabora Online on 127.0.0.1): see docs/OFFICE.md."""
from .intent import parse_library, parse_office
from .library import LibraryVoice, OfficeLibrary, SavedDoc, save_open_document
from .service import OfficeService

__all__ = ["LibraryVoice", "OfficeLibrary", "OfficeService", "SavedDoc", "parse_library", "parse_office", "save_open_document"]
