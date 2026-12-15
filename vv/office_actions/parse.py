from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Parsed:
    kind: str                                    # actions | compose | ask | confirm | cancel
    app: str | None
    actions: list = field(default_factory=list)
    compose: dict | None = None
    question: str | None = None


def parse(text: str, app: str | None, pending: bool = False) -> Parsed | None:
    return None
