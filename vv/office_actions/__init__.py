"""Voice editing of the open Writer / Calc / Impress document: action catalogue and rule parser (contracts C1, C2).

    cmd = parse(text, app, pending=False)     # rules only; None -> not a document command
    actions = validate(actions, app)          # the only things that may be executed; raises ActionError
"""
from .parse import Parsed, parse
from .schema import ActionError, OPS, is_destructive, validate

__all__ = ["ActionError", "OPS", "Parsed", "is_destructive", "parse", "validate"]
