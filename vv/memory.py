"""Explicit per-user memory: only "remember …" / 「記住…」 commands (or the Memory tab) create items.

Storage: <data dir>/memory/<user>.json {"version": 1, "enabled": false, "items": [{id, text, created_utc, source}]}
with an fcntl lock (<user>.json.lock) and atomic writes. Max 50 items of 200 characters. No automatic extraction.
prompt_block() renders the items for the system prompt, newest first, capped at about 800 tokens.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import secrets
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

MAX_ITEMS = 50
MAX_CHARS = 200
PROMPT_TOKENS = 800

_USER_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@-]{0,63}$")
_ID_RE = re.compile(r"^[a-f0-9]{8,32}$")
_CJK = re.compile(r"[　-鿿豈-﫿＀-￯]")


def estimate_tokens(text: str) -> int:
    """Rough count: one token per CJK character, one per 4 other characters."""
    cjk = len(_CJK.findall(text))
    return cjk + (len(text) - cjk + 3) // 4


# ---------------------------------------------------------------- command detection (rules, before the LLM)
@dataclass
class MemoryCommand:
    kind: str   # "add" | "forget" | "list"
    text: str = ""
    lang: str = "en"


_P = r"[\s,，、:：。.!！?？]*"
_ZH_ADD = re.compile(r"^(?:請|请|麻煩|麻烦)?(?:你)?(?:幫我|帮我|要)?(?:記住|记住|記得|记得)" + _P + r"(.+)$")
_ZH_FORGET = re.compile(r"^(?:請|请)?(?:你)?(?:忘記|忘记|忘掉)" + _P + r"(.+)$")
_ZH_LIST = re.compile(r"^(?:你)?(?:記得|记得)(?:我)?(?:什麼|什么|哪些)|^(?:列出|顯示|显示)(?:你的)?(?:記憶|记忆)")
_EN_ADD = re.compile(r"^(?:please\s+)?remember(?:\s+that)?" + _P + r"(.+)$", re.I)
_EN_FORGET = re.compile(r"^(?:please\s+)?forget(?:\s+that)?" + _P + r"(.+)$", re.I)
_EN_LIST = re.compile(r"^what\s+do\s+you\s+remember\b|^(?:list|show)\s+(?:your\s+|my\s+)?memor(?:y|ies)\b", re.I)


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().rstrip("。.!！").strip()[:MAX_CHARS]


def parse_command(text: str) -> MemoryCommand | None:
    t = (text or "").strip()
    if not t or len(t) > 400:
        return None
    # list first: 「你記得我什麼？」 must not become "add 我什麼"
    if _ZH_LIST.search(t):
        return MemoryCommand("list", lang="zh")
    if _EN_LIST.search(t):
        return MemoryCommand("list", lang="en")
    for rx, kind, lang in ((_ZH_ADD, "add", "zh"), (_ZH_FORGET, "forget", "zh"),
                           (_EN_ADD, "add", "en"), (_EN_FORGET, "forget", "en")):
        m = rx.match(t)
        if m:
            body = _clean(m.group(1))
            if lang == "en" and kind == "forget" and body.lower() in ("it", "about it", "everything"):
                return None  # too vague; deleting everything is done in the Memory tab
            if len(body) < 2 or t.endswith(("?", "？", "嗎", "吗")):
                return None  # 「你記得嗎？」 is a question, not a command
            return MemoryCommand(kind, body, lang)
    return None


# ---------------------------------------------------------------- storage
class MemoryStore:
    def __init__(self, data_dir: Path | str):
        self.root = Path(data_dir) / "memory"

    def _path(self, user: str) -> Path:
        if not _USER_RE.match(user or "") or ".." in user:
            raise ValueError("bad user name")
        return self.root / f"{user}.json"

    @contextmanager
    def _locked(self, user: str) -> Iterator[Path]:
        p = self._path(user)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(str(p) + ".lock", "a") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            try:
                yield p
            finally:
                fcntl.flock(lf, fcntl.LOCK_UN)

    def _load(self, p: Path) -> dict:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        items = [i for i in data.get("items", []) if isinstance(i, dict) and isinstance(i.get("text"), str)]
        return {"version": 1, "enabled": data.get("enabled") is True, "items": items[:MAX_ITEMS]}

    def _save(self, p: Path, data: dict) -> None:
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)

    def get(self, user: str) -> dict:
        with self._locked(user) as p:
            return self._load(p)

    def set_enabled(self, user: str, enabled: bool) -> dict:
        with self._locked(user) as p:
            d = self._load(p)
            d["enabled"] = bool(enabled)
            self._save(p, d)
            return d

    def add(self, user: str, text: str, source: str = "manual") -> dict:
        t = _clean(text or "")
        if not t:
            raise ValueError("empty item")
        with self._locked(user) as p:
            d = self._load(p)
            for it in d["items"]:
                if it["text"].lower() == t.lower():
                    return it
            if len(d["items"]) >= MAX_ITEMS:
                raise OverflowError(f"at most {MAX_ITEMS} items")
            it = {"id": secrets.token_hex(6), "text": t,
                  "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  "source": "command" if source == "command" else "manual"}
            d["items"].append(it)
            self._save(p, d)
            return it

    def edit(self, user: str, item_id: str, text: str) -> dict | None:
        t = _clean(text or "")
        if not t or not _ID_RE.match(item_id or ""):
            return None
        with self._locked(user) as p:
            d = self._load(p)
            for it in d["items"]:
                if it.get("id") == item_id:
                    it["text"] = t
                    self._save(p, d)
                    return it
        return None

    def delete(self, user: str, item_id: str) -> bool:
        with self._locked(user) as p:
            d = self._load(p)
            keep = [i for i in d["items"] if i.get("id") != item_id]
            if len(keep) == len(d["items"]):
                return False
            d["items"] = keep
            self._save(p, d)
            return True

    def delete_all(self, user: str) -> int:
        with self._locked(user) as p:
            d = self._load(p)
            n = len(d["items"])
            d["items"] = []
            self._save(p, d)
            return n

    def forget_closest(self, user: str, query: str) -> dict | None:
        """Delete the item that best matches `query` (substring, then shared words/characters)."""
        q = _clean(query).lower()
        if not q:
            return None
        with self._locked(user) as p:
            d = self._load(p)

            def score(it):
                t = it["text"].lower()
                if q in t or t in q:
                    return 1000 + len(q)
                qs = set(re.findall(r"\w+", q)) | set(_CJK.findall(q))
                ts = set(re.findall(r"\w+", t)) | set(_CJK.findall(t))
                return len(qs & ts)

            best = max(d["items"], key=score, default=None)
            if best is None or score(best) < 2:
                return None
            d["items"].remove(best)
            self._save(p, d)
            return best

    def prompt_block(self, user: str, max_tokens: int = PROMPT_TOKENS) -> str:
        """Lines for the system prompt (empty when memory is off or empty), newest first, within the cap."""
        try:
            d = self.get(user)
        except ValueError:
            return ""
        if not d["enabled"] or not d["items"]:
            return ""
        head = "Things the user asked you to remember:"
        used, lines = estimate_tokens(head), []
        for it in reversed(d["items"]):
            line = "- " + it["text"]
            cost = estimate_tokens(line) + 1
            if used + cost > max_tokens:
                break
            lines.append(line)
            used += cost
        return head + "\n" + "\n".join(lines) if lines else ""


# ---------------------------------------------------------------- spoken replies
def run_command(store: MemoryStore, user: str, cmd: MemoryCommand) -> str:
    """Apply a command and return the short spoken confirmation (zh or en)."""
    zh = cmd.lang == "zh"
    if not store.get(user)["enabled"]:
        return ("記憶功能目前是關閉的。請到設定的「記憶」分頁開啟。" if zh
                else "Memory is off. You can turn it on in Settings, Memory.")
    if cmd.kind == "add":
        try:
            store.add(user, cmd.text, source="command")
        except OverflowError:
            return (f"記憶已滿（最多 {MAX_ITEMS} 項）。請先刪除一些。" if zh
                    else f"My memory is full ({MAX_ITEMS} items). Please delete some first.")
        return f"好的，我會記住：{cmd.text}" if zh else f"OK, I'll remember: {cmd.text}"
    if cmd.kind == "forget":
        gone = store.forget_closest(user, cmd.text)
        if gone is None:
            return "我沒有找到相符的記憶。" if zh else "I couldn't find a matching memory."
        return f"好的，我忘記了：{gone['text']}" if zh else f"OK, I forgot: {gone['text']}"
    items = store.get(user)["items"]
    if not items:
        return "你還沒有請我記住任何事。" if zh else "You haven't asked me to remember anything yet."
    shown = [i["text"] for i in reversed(items[-5:])]
    more = len(items) - len(shown)
    if zh:
        s = "我記得：" + "；".join(shown)
        return s + (f"；還有 {more} 項，請看記憶分頁。" if more else "。")
    s = "I remember: " + "; ".join(shown)
    return s + (f"; and {more} more in the Memory tab." if more else ".")
