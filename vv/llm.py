"""Qwen3.5-2B vision chat, run by vLLM inside this process.

Input per turn: optional current image + user text + short text-only history.
Only the current turn carries an image; earlier images are never kept.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass
from typing import AsyncIterator

from PIL import Image

from .clock import time_context
from .config import CONFIG, Config
from .textnorm import to_taiwan

SYSTEM_PROMPT = (
    "You are a helpful voice assistant that can see images from the user's camera or photos. "
    "Your reply will be spoken aloud, so answer briefly and naturally: 1 to 3 short, complete sentences "
    "(never a single word), no lists, no markdown, no emoji. "
    "When an image is provided, describe only what is actually visible in it; do not invent details. "
    "If you are unsure, or you do not know a fact, say so plainly instead of guessing. "
    "The user's words come from speech recognition and may contain errors: if the question is unclear or "
    "contains words that make no sense, briefly ask the user to repeat instead of guessing what they meant. "
    "When replying in Chinese, always use Traditional Chinese characters and Taiwan usage (繁體中文、台灣用語)."
)

# Added when the language is unknown (None or not in LANGUAGE_HINT).
UNKNOWN_LANGUAGE_HINT = " Reply in the user's language; if the language is unclear, reply in English."

# Added when the spoken language is known (speech recognition detects it, or the typed text decides).
LANGUAGE_HINT = {
    "en": " The user is speaking English: reply in English.",
    "zh": " The user is speaking Mandarin: reply in Traditional Chinese (Taiwan usage).",
    "nan": " The user is speaking Taiwanese Hokkien (台語). Their words were transcribed automatically into "
           "Mandarin characters and may contain errors or Taiwanese expressions. Reply in Mandarin, in "
           "Traditional Chinese (Taiwan usage). If the meaning is unclear, ask them to say it again.",
    "es": " The user is speaking Spanish: reply in Spanish (español).",
    "hi": " The user is speaking Hindi: reply in Hindi written in Devanagari script (हिन्दी), not in "
          "Latin letters and not in English.",
}


def reply_language_instruction(language: str | None) -> str:
    """The reply-language part of the system prompt: the ONE place that decides which language the model
    answers in ("zh" | "en" | "nan" | "es" | "hi"; anything else or None -> the user's language, else English)."""
    return LANGUAGE_HINT.get(language or "", UNKNOWN_LANGUAGE_HINT)


def build_system(language: str | None = None, memory: str = "") -> str:
    """The full system prompt of a chat turn, shared by every backend (local and openai): the base prompt,
    the reply-language instruction and the server's current Taiwan date and time (vv/clock.py).
    Keep all reply-language logic here so both backends stay in step."""
    system = SYSTEM_PROMPT + reply_language_instruction(language) + time_context()
    if memory:   # data-history: the user's explicit memory items, capped at ~800 tokens (vv/memory.py)
        system += "\n\n" + memory
    return system


@dataclass
class Turn:
    role: str  # "user" | "assistant"
    text: str


def prepare_image(img: Image.Image, max_side: int) -> Image.Image:
    img = img.convert("RGB")
    w, h = img.size
    scale = max_side / max(w, h)
    if scale < 1:
        img = img.resize((round(w * scale), round(h * scale)), Image.Resampling.LANCZOS)
    return img


class VisionLLM:
    def __init__(self, cfg: Config = CONFIG):
        self.cfg = cfg
        self._engine = None
        self._processor = None

    def start(self) -> None:
        from transformers import AutoProcessor
        from vllm import AsyncEngineArgs, AsyncLLMEngine

        path = str(self.cfg.llm_path)
        self._processor = AutoProcessor.from_pretrained(path)
        args = AsyncEngineArgs(
            model=path,
            gpu_memory_utilization=self.cfg.llm_gpu_memory_utilization,
            max_model_len=self.cfg.llm_max_model_len,
            limit_mm_per_prompt={"image": 1, "video": 0},
            max_num_seqs=self.cfg.llm_max_num_seqs,
            disable_log_stats=True,
            **({"max_num_batched_tokens": self.cfg.llm_max_batch_tokens} if self.cfg.llm_max_batch_tokens else {}),
            **({"kv_cache_memory_bytes": self.cfg.llm_kv_cache_bytes} if self.cfg.llm_kv_cache_bytes else {}),
        )
        self._engine = AsyncLLMEngine.from_engine_args(args)

    def shutdown(self) -> None:
        if self._engine is not None:
            try:
                self._engine.shutdown()
            finally:
                self._engine = None

    def build_prompt(self, text: str, history: list[Turn], has_image: bool, language: str | None = None,
                     memory: str = "") -> str:
        # The server's current Taiwan date and time, on every call (vv/clock.py).
        system = build_system(language, memory)
        msgs: list[dict] = [{"role": "system", "content": [{"type": "text", "text": system}]}]
        for t in history[-2 * self.cfg.history_turns:]:
            msgs.append({"role": t.role, "content": [{"type": "text", "text": t.text}]})
        content: list[dict] = []
        if has_image:
            content.append({"type": "image"})
        content.append({"type": "text", "text": text})
        msgs.append({"role": "user", "content": content})
        return self._processor.apply_chat_template(
            msgs, tokenize=False, add_generation_prompt=True,
            enable_thinking=self.cfg.llm_enable_thinking,
        )

    async def stream(self, text: str, image: Image.Image | None = None,
                     history: list[Turn] | None = None, language: str | None = None,
                     memory: str = "") -> AsyncIterator[str]:
        """Yield text deltas (already converted to Taiwan Traditional where Chinese)."""
        from vllm import SamplingParams

        assert self._engine is not None, "call start() first"
        prompt: dict = {"prompt": self.build_prompt(text, history or [], image is not None, language, memory)}
        if image is not None:
            prompt["multi_modal_data"] = {"image": prepare_image(image, self.cfg.image_max_side)}
        params = SamplingParams(
            max_tokens=self.cfg.llm_max_new_tokens,
            temperature=self.cfg.llm_temperature, top_p=0.8, top_k=20,
            presence_penalty=1.5,
        )
        sent = ""
        async for out in self._engine.generate(prompt, params, request_id=uuid.uuid4().hex):
            full = to_taiwan(out.outputs[0].text)
            # OpenCC is per-character/phrase; re-convert the full text and emit the new tail.
            if len(full) > len(sent) and full.startswith(sent):
                yield full[len(sent):]
                sent = full
        # final text may differ only if a phrase conversion changed earlier characters
        if full != sent and full.startswith(sent):
            yield full[len(sent):]

    def build_text_prompt(self, system: str, user: str) -> str:
        """Prompt for a one-off text-only call: no history, no image, thinking disabled."""
        msgs = [{"role": "system", "content": [{"type": "text", "text": system}]},
                {"role": "user", "content": [{"type": "text", "text": user}]}]
        return self._processor.apply_chat_template(
            msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False)

    async def complete(self, system: str, user: str, max_tokens: int = 32) -> str:
        """Short text-only answer (e.g. music-intent classification): temperature 0, no history, no image,
        thinking disabled. Returns the raw text, stripped (no Taiwan conversion)."""
        from vllm import SamplingParams

        assert self._engine is not None, "call start() first"
        params = SamplingParams(max_tokens=max_tokens, temperature=0.0)
        text = ""
        async for out in self._engine.generate({"prompt": self.build_text_prompt(system, user)}, params,
                                               request_id=uuid.uuid4().hex):
            text = out.outputs[0].text
        return text.strip()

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


def make_llm(cfg: Config = CONFIG):
    """The LLM for cfg.llm_backend: "local" -> VisionLLM (in-process vLLM), "openai" -> OpenAICompatLLM
    (remote OpenAI-compatible server; nothing is loaded on this GPU). Both have start/shutdown/stream/
    complete/answer with the same signatures."""
    backend = (cfg.llm_backend or "local").lower()
    if backend == "local":
        return VisionLLM(cfg)
    if backend == "openai":
        from .llm_openai import OpenAICompatLLM
        return OpenAICompatLLM(cfg)
    raise ValueError(f"unknown VV_LLM_BACKEND {cfg.llm_backend!r}; choose local or openai")


def run_sync(coro):
    return asyncio.get_event_loop().run_until_complete(coro)
