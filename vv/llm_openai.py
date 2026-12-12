"""LLM backend for any OpenAI-compatible chat server (e.g. vLLM `vllm serve` on a rented GPU).

Selected with VV_LLM_BACKEND=openai (see vv/config.py and docs/LLM_BACKENDS.md). It has the same interface as
vv.llm.VisionLLM (start, shutdown, stream, complete, answer), so the pipeline does not care which one runs.
Nothing is loaded on the local GPU. Requests go to {VV_LLM_BASE_URL}/chat/completions with streaming (SSE);
the current image, if any, is sent inline as a base64 JPEG data URL and is never stored.
The API key is read once at start from the file named by VV_LLM_API_KEY_FILE; it is never logged.
"""
from __future__ import annotations

import base64
import io
import json
import time
from typing import AsyncIterator

from PIL import Image

from .config import CONFIG, Config
from .llm import Turn, build_system, prepare_image
from .textnorm import to_taiwan


class LLMBackendError(RuntimeError):
    """The remote LLM server failed (connection, HTTP status or a malformed reply). Never contains the key."""


def image_data_url(img: Image.Image, max_side: int, quality: int = 90) -> str:
    buf = io.BytesIO()
    prepare_image(img, max_side).save(buf, format="JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def read_api_key(path: str) -> str:
    if not path:
        return ""
    with open(path, encoding="utf-8") as f:
        return f.read().strip()


class OpenAICompatLLM:
    def __init__(self, cfg: Config = CONFIG):
        self.cfg = cfg
        self.base_url = (cfg.llm_base_url or "").rstrip("/")
        self.model = cfg.llm_model
        self._key = ""
        self._client = None  # httpx.AsyncClient, created lazily inside the running event loop

    # --- lifecycle ---
    def start(self) -> None:
        if not self.base_url:
            raise LLMBackendError("VV_LLM_BACKEND=openai needs VV_LLM_BASE_URL (e.g. https://host/v1)")
        self._key = read_api_key(self.cfg.llm_api_key_file)
        if not self.model:
            self.model = self._first_model()

    def shutdown(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            try:
                import asyncio
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    loop.create_task(client.aclose())
                else:
                    loop.run_until_complete(client.aclose())
            except Exception:
                pass

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self._key:
            h["Authorization"] = f"Bearer {self._key}"
        return h

    def _first_model(self) -> str:
        import httpx
        try:
            r = httpx.get(f"{self.base_url}/models", headers=self._headers(), timeout=self.cfg.llm_timeout_s)
        except httpx.HTTPError as e:
            raise LLMBackendError(f"LLM server unreachable: {type(e).__name__}") from None
        if r.status_code != 200:
            raise LLMBackendError(f"LLM server /models returned HTTP {r.status_code}")
        data = r.json().get("data") or []
        if not data:
            raise LLMBackendError("LLM server lists no models; set VV_LLM_MODEL")
        return data[0]["id"]

    def _http(self):
        import httpx
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(self.cfg.llm_timeout_s, connect=10.0))
        return self._client

    # --- request building ---
    def build_messages(self, text: str, history: list[Turn], image: Image.Image | None,
                       language: str | None = None, memory: str = "") -> list[dict]:
        msgs: list[dict] = [{"role": "system", "content": build_system(language, memory)}]
        for t in history[-2 * self.cfg.history_turns:]:
            msgs.append({"role": t.role, "content": t.text})
        if image is not None:
            content: list[dict] | str = [
                {"type": "image_url", "image_url": {"url": image_data_url(image, self.cfg.image_max_side)}},
                {"type": "text", "text": text},
            ]
        else:
            content = text
        msgs.append({"role": "user", "content": content})
        return msgs

    def _body(self, messages: list[dict], max_tokens: int, temperature: float, stream: bool,
              chat: bool) -> dict:
        body = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": stream,
            # Qwen3.5 chat template: thinking off unless VV_LLM_THINKING=1 (vLLM passes this to the template).
            "chat_template_kwargs": {"enable_thinking": self.cfg.llm_enable_thinking if chat else False},
        }
        if chat:  # same sampling as the local backend
            body.update(top_p=0.8, top_k=20, presence_penalty=1.5)
        return body

    async def _sse(self, body: dict) -> AsyncIterator[str]:
        """POST a streaming chat request and yield the content deltas (reasoning deltas are dropped)."""
        import httpx
        assert self.model, "call start() first"
        try:
            async with self._http().stream("POST", f"{self.base_url}/chat/completions",
                                           headers=self._headers(), json=body) as r:
                if r.status_code != 200:
                    await r.aread()
                    raise LLMBackendError(f"LLM server returned HTTP {r.status_code}")
                async for line in r.aiter_lines():
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except ValueError:
                        raise LLMBackendError("malformed stream event from LLM server") from None
                    if obj.get("error"):
                        raise LLMBackendError("LLM server reported an error in the stream")
                    for ch in obj.get("choices") or []:
                        piece = (ch.get("delta") or {}).get("content")
                        if piece:
                            yield piece
        except httpx.HTTPError as e:
            raise LLMBackendError(f"LLM server request failed: {type(e).__name__}") from None

    # --- the VisionLLM interface ---
    async def stream(self, text: str, image: Image.Image | None = None,
                     history: list[Turn] | None = None, language: str | None = None,
                     memory: str = "") -> AsyncIterator[str]:
        """Yield text deltas (already converted to Taiwan Traditional where Chinese), like VisionLLM.stream."""
        body = self._body(self.build_messages(text, history or [], image, language, memory),
                          self.cfg.llm_max_new_tokens, self.cfg.llm_temperature, stream=True, chat=True)
        raw, sent, full = "", "", ""
        async for piece in self._sse(body):
            raw += piece
            full = to_taiwan(raw)
            # OpenCC is per-character/phrase; re-convert the full text and emit the new tail.
            if len(full) > len(sent) and full.startswith(sent):
                yield full[len(sent):]
                sent = full
        if full != sent and full.startswith(sent):
            yield full[len(sent):]

    async def complete(self, system: str, user: str, max_tokens: int = 32) -> str:
        """Short text-only answer at temperature 0, no history, no image, thinking off. Raw text, stripped."""
        body = self._body([{"role": "system", "content": system}, {"role": "user", "content": user}],
                          max_tokens, 0.0, stream=True, chat=False)
        return "".join([p async for p in self._sse(body)]).strip()

    async def answer(self, text: str, image: Image.Image | None = None,
                     history: list[Turn] | None = None, language: str | None = None) -> tuple[str, dict]:
        t0 = time.perf_counter()
        first = None
        parts: list[str] = []
        async for d in self.stream(text, image, history, language):
            if first is None:
                first = time.perf_counter() - t0
            parts.append(d)
        total = time.perf_counter() - t0
        return "".join(parts).strip(), {"first_token_s": first, "total_s": total}
