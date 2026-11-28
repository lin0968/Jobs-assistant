"""Configuration. Non-secret values only; every value can be overridden by an environment variable.

This app needs no secrets: the login is done by Caddy (basic_auth) in front of 127.0.0.1.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Config:
    # --- paths ---
    models_dir: Path = Path(_env("VV_MODELS_DIR", str(ROOT / "models")))

    # --- LLM (Qwen3.5-2B, pinned revision) ---
    llm_repo: str = "Qwen/Qwen3.5-2B"
    llm_revision: str = "15852e8c16360a2fea060d615a32b45270f8a8fc"
    # Fraction of TOTAL GPU memory vLLM may use (L4 = 23 GB -> ~7.6 GB). Shared GPU: keep it bounded.
    llm_gpu_memory_utilization: float = float(_env("VV_LLM_GPU_MEM", "0.33"))
    llm_max_model_len: int = int(_env("VV_LLM_MAX_LEN", "8192"))
    llm_max_new_tokens: int = int(_env("VV_LLM_MAX_NEW_TOKENS", "384"))
    llm_temperature: float = float(_env("VV_LLM_TEMPERATURE", "0.7"))
    llm_enable_thinking: bool = _env("VV_LLM_THINKING", "0") == "1"
    history_turns: int = int(_env("VV_HISTORY_TURNS", "6"))
    image_max_side: int = int(_env("VV_IMAGE_MAX_SIDE", "768"))

    # --- image source: "browser" (camera frame / upload from the page) or "ipcam" (stub, later) ---
    image_source: str = _env("VV_IMAGE_SOURCE", "browser")
    ipcam_mode: str = _env("VV_IPCAM_MODE", "http_snapshot")  # rtsp | http_snapshot | relay_push
    ipcam_url: str = _env("VV_IPCAM_URL", "")  # credentials must NOT go here in git; use the env

    # --- web ---
    host: str = _env("VV_HOST", "127.0.0.1")
    port: int = int(_env("VV_PORT", "7870"))

    @property
    def llm_path(self) -> Path:
        return self.models_dir / "Qwen3.5-2B"


CONFIG = Config()
