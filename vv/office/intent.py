"""「打開 Writer」 / "open Calc": rules only, whole sentence only (anything else is a normal chat turn)."""
from __future__ import annotations

import re

_APP = r"(?:libre\s*office\s*)?(?P<app>writer|calc|impress)"
_EN = re.compile(r"^(?:(?:hey|ok|okay|please|can you|could you|would you)[\s,]+)*(?:open|start|launch)\s+(?:up\s+)?"
                 r"(?:(?:a|the)\s+)?(?:new\s+)?" + _APP + r"(?:\s+(?:document|app|for me))*(?:[\s,]+(?:please|now))*$", re.I)
_ZH = re.compile(r"^(?:請|麻煩|幫我|你|可以|能|能不能|可不可以|给我|給我|请|麻烦|帮我|[\s,，])*"
                 r"(?:打開|開啟|啟動|開|打开|开启|启动|开)\s*(?:一個|一个)?\s*(?:新的)?\s*" + _APP +
                 r"\s*(?:文件|程式)?\s*(?:好嗎|好吗|吧|嗎|吗|謝謝|谢谢)?$", re.I)


def parse_office(text: str) -> str | None:
    """"writer" | "calc" | "impress", or None."""
    t = re.sub(r"[\s。．.!！?？]+$", "", (text or "").strip())
    if len(t) > 80:
        return None
    m = _EN.match(t) or _ZH.match(t)
    return m.group("app").lower() if m else None
