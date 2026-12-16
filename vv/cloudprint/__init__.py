"""Printing at 7-ELEVEN (ibon), guided: prepares the file, keeps the pickup code the user tells us (contract C1).

    from vv.cloudprint import CloudPrint, CloudPrintError
The person uploads the file on 7-ELEVEN's page; nothing in this package opens a network connection. See docs/IBON.md.
"""
from .errors import CloudPrintError
from .provider import CloudPrintProvider, IbonGuidedProvider
from .service import CloudPrint

__all__ = ["CloudPrint", "CloudPrintError", "CloudPrintProvider", "IbonGuidedProvider"]
