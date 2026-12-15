"""「寫一段關於…的文字」 / "write a letter to …": the model writes plain text that is inserted as a draft (one undo step)."""
from __future__ import annotations

import asyncio
import logging
import re

from ..textnorm import to_taiwan

log = logging.getLogger("vision-voice.office")

MAX_TOKENS = 350
MAX_CHARS = 3000
TIMEOUT_S = 40

_SYSTEM = {
    "zh": "你替使用者撰寫要放進文件裡的文字。只輸出文件內容本身，使用繁體中文（台灣用語）。{shape}"
          "不要開場白、不要說明、不要加引號，也不要使用 Markdown 符號（例如 **、#、-）。不知道的姓名或日期請寫得通用一點，不要編造事實。",
    "en": "You write text that goes directly into the user's document. Output only the text itself, in English. {shape}"
          "No introduction, no explanation, no quotation marks, no Markdown symbols (such as **, #, -). "
          "Keep unknown names or dates generic and do not invent facts.",
}
_SHAPE = {
    "paragraph": ("寫一段完整的文字，大約 100 到 200 字。", "Write one complete paragraph of about 80 to 120 words. "),
    "letter": ("寫一封完整的短信：稱呼、內容、結尾問候和署名，各自分行。",
               "Write a short complete letter: greeting, body, closing and signature on separate lines, at most 150 words. "),
    "list": ("每行寫一個項目，不要編號，最多 10 項。", "Write one item per line, no numbers, at most 10 items. "),
    "short": ("寫得很短，一到三句。", "Keep it very short, one to three sentences. "),
}
_WHAT_EN = r"(?:paragraph|letter|e-?mail|poem|story|list|text|draft|summary|version|message|note|introduction|document|essay|speech)"
_LEAD = re.compile(
    r"^(?:(?:sure|certainly|of course|okay|ok|absolutely)\b[^\n:]{0,80}?[!.,]\s*)?"
    r"(?:here(?:'s|’s| is| are)|below is)\b(?:[^\n:]{0,160}:[ \t]*\n|[^\n:]{0,60}\b" + _WHAT_EN + r"\b[^\n:]{0,120}:)\s*", re.I)
_LEAD_LINE = re.compile(r"^(?:sure|certainly|of course|absolutely)\s*[!.,]\s*(?=\n|[A-Z])", re.I)
_LEAD_ZH = re.compile(r"^(?:(?:好的|當然|没问题|沒問題|当然)(?:可以)?[，,。！!：:\s]*)?(?:以下|下面|這裡|这里)(?:是|為|为)[^\n。：:]{0,60}[：:]\s*")
_LEAD_ZH_LINE = re.compile(r"^(?:好的|當然可以|當然|沒問題)[，,。！!]\s*")
_QUOTES = (("“", "”"), ("「", "」"), ("『", "』"), ('"', '"'), ("'", "'"))


def clean(text: str, lang: str = "en", length: str = "paragraph") -> str:
    """Plain text of the draft: no thinking block, lead-in, Markdown or quotes around it."""
    t = re.sub(r"<think>.*?(?:</think>|$)", "", text or "", flags=re.S).replace("\r", "").strip()
    t = re.sub(r"^\s*```.*$", "", t, flags=re.M).strip()
    t = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", t)
    for rx in ((_LEAD, _LEAD_LINE, _LEAD_ZH, _LEAD_ZH_LINE)):
        t = rx.sub("", t, count=1).strip()
    t = re.sub(r"^\s{0,3}#{1,6}\s+", "", t, flags=re.M)
    t = re.sub(r"^\s*>\s?", "", t, flags=re.M)
    t = re.sub(r"^\s*(?:[-*_]\s*){3,}$", "", t, flags=re.M)
    t = re.sub(r"^\s*[-*+•]\s+", "", t, flags=re.M)
    if length == "list":
        t = re.sub(r"^\s*\d{1,2}[.)、]\s*", "", t, flags=re.M)
    t = re.sub(r"\[([^\]\n]+)\]\(https?://[^)\s]*\)", r"\1", t)
    t = re.sub(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", r"\2", t, flags=re.S)
    t = re.sub(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])", r"\1", t)
    t = re.sub(r"`([^`\n]*)`", r"\1", t)
    t = "\n".join(line.strip() for line in t.split("\n")).strip()
    for a, b in _QUOTES:
        if len(t) > 2 and t.startswith(a) and t.endswith(b) and a not in t[1:-1] and b not in t[1:-1]:
            t = t[1:-1].strip()
    t = re.sub(r"\n{2,}", "\n\n" if length == "letter" else "\n", t)      # \n = new paragraph in the document
    if lang == "zh":
        t = to_taiwan(t)
    return t[:MAX_CHARS].strip()


def _whole(text: str, lang: str) -> str:
    """Cut at max_tokens in the middle of a sentence: end at the last complete one."""
    if len(text) < (350 if lang == "zh" else 1200) or re.search(r"[.!?。！？…」”\"]$", text):
        return text
    cut = max(m.end() for m in re.finditer(r"[.!?。！？]", text)) if re.search(r"[.!?。！？]", text) else 0
    return text[:cut] if cut > len(text) / 2 else text


async def compose(complete, spec: dict) -> str | None:
    """The draft text, or None (no model, failure, nothing usable)."""
    request = str(spec.get("request") or "").strip()[:1000]
    lang = "zh" if spec.get("lang") == "zh" else "en"
    length = spec.get("length") if spec.get("length") in _SHAPE else "paragraph"
    if complete is None or not request:
        return None
    if not re.match(r"(?:write|draft|compose|make|create)\b|[幫帮請请]?我?[寫写擬拟]", request, re.I):    # the parser gives "a letter to …"
        request = f"請寫{request}" if lang == "zh" else f"Write {request}"
    system = _SYSTEM[lang].format(shape=_SHAPE[length][0 if lang == "zh" else 1])
    try:
        raw = await asyncio.wait_for(complete(system, request, MAX_TOKENS), TIMEOUT_S)
        return _whole(clean(raw, lang, length), lang) or None
    except Exception as e:  # noqa: BLE001 - spoken as "I couldn't write that"
        log.warning("office voice: draft failed: %s", type(e).__name__)
        return None
