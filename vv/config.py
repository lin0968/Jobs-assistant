"""Configuration. Non-secret values only; every value can be overridden by an environment variable.

This app needs no secrets in its configuration: the login users live in data/users.json (not in git).
VV_PROFILE selects a memory profile (see PROFILES below).
The only secret the app may use is the optional YouTube Data API key: it is never in this file or in git.
It is read at start from $VV_YOUTUBE_API_KEY or from the file named by $VV_YOUTUBE_API_KEY_FILE (see vv/music.py).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


# Memory profiles: defaults per card size. An explicitly set VV_* variable always wins over the profile.
#   default  L4 / RTX A4500 / RTX 4090 (20-24 GB): the settings used so far.
#   small    16 GB cards (RTX 2000 Ada serving pod, 6 vCPU): smaller fixed KV cache, shorter context, smaller
#            prefill steps, 2 parallel sequences, 4 TTS threads. Whisper and Breeze stay fp16; if memory gets
#            tight, VV_TAIGI_COMPUTE=int8_float16 saves ~1.7 GB. See docs/SERVING_POD.md.
PROFILES: dict[str, dict[str, str]] = {
    "default": {},
    "small": {
        "VV_LLM_GPU_MEM": "0.40",
        "VV_LLM_MAX_LEN": "4096",
        "VV_LLM_KV_CACHE_BYTES": str(512 * 1024 * 1024),
        "VV_LLM_MAX_BATCH_TOKENS": "2048",
        "VV_LLM_MAX_SEQS": "2",
        "VV_TTS_THREADS": "4",
    },
}
PROFILE = os.environ.get("VV_PROFILE", "default") or "default"
if PROFILE not in PROFILES:
    raise ValueError(f"unknown VV_PROFILE {PROFILE!r}; choose one of {sorted(PROFILES)}")


def _env(name: str, default: str) -> str:
    """Explicit environment value, else the profile's default, else the built-in default."""
    return os.environ.get(name, PROFILES[PROFILE].get(name, default))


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
    # Fixed KV-cache size in bytes (0 = derive it from llm_gpu_memory_utilization). Used to squeeze a scratch
    # test instance next to the live service.
    llm_kv_cache_bytes: int = int(_env("VV_LLM_KV_CACHE_BYTES", "0"))
    # Tokens per prefill step (0 = vLLM default). Lower values shrink peak activation memory.
    llm_max_batch_tokens: int = int(_env("VV_LLM_MAX_BATCH_TOKENS", "0"))
    # Parallel sequences in the vLLM engine (concurrent turns).
    llm_max_num_seqs: int = int(_env("VV_LLM_MAX_SEQS", "4"))
    llm_max_new_tokens: int = int(_env("VV_LLM_MAX_NEW_TOKENS", "384"))
    llm_temperature: float = float(_env("VV_LLM_TEMPERATURE", "0.7"))
    llm_enable_thinking: bool = _env("VV_LLM_THINKING", "0") == "1"
    history_turns: int = int(_env("VV_HISTORY_TURNS", "6"))
    # LLM backend: "local" (Qwen3.5-2B in-process via vLLM, the default) or "openai" (any OpenAI-compatible
    # /v1/chat/completions endpoint, e.g. a rented vLLM server; the local model is then not loaded).
    # See docs/LLM_BACKENDS.md. The API key is never here: only the path of a file the user creates (0600).
    llm_backend: str = _env("VV_LLM_BACKEND", "local")
    llm_base_url: str = _env("VV_LLM_BASE_URL", "")            # e.g. https://<host>/v1
    llm_api_key_file: str = _env("VV_LLM_API_KEY_FILE", "")    # one line with the key; empty = no key
    llm_model: str = _env("VV_LLM_MODEL", "")                  # model name on the server; empty = first listed
    llm_timeout_s: float = float(_env("VV_LLM_TIMEOUT_S", "120"))
    image_max_side: int = int(_env("VV_IMAGE_MAX_SIDE", "768"))

    # --- speech recognition (faster-whisper large-v3-turbo, CTranslate2, pinned revision) ---
    asr_repo: str = "deepdml/faster-whisper-large-v3-turbo-ct2"
    asr_revision: str = "4df90f75321148c3a29a9e2351b7ddf8f5b115a8"
    asr_compute: str = _env("VV_ASR_COMPUTE", "float16")  # float16 | int8_float16

    # --- Taiwanese (台語) speech input: MediaTek Breeze-ASR-26 (Apache-2.0), Taigi speech -> Mandarin text.
    # Converted to CTranslate2 fp16 (scripts/convert_breeze.py). ~3.5 GB GPU (fp16) or ~1.8 GB (int8_float16).
    taigi_repo: str = "MediaTek-Research/Breeze-ASR-26"
    taigi_revision: str = "7b992682e7f5ceedd0a41ebec240f01ba469d19e"
    taigi_enabled: bool = _env("VV_TAIGI", "1") == "1"
    taigi_compute: str = _env("VV_TAIGI_COMPUTE", "float16")  # float16 | int8_float16

    # --- text-to-speech (MeloTTS zh_en via sherpa-onnx, CPU) ---
    tts_threads: int = int(_env("VV_TTS_THREADS", "8"))
    tts_speed: float = float(_env("VV_TTS_SPEED", "1.0"))
    # English replies use Kokoro v1.1 (Apache-2.0). Voice 1 = af_sol (American female): closest in pitch
    # and contour to the single MeloTTS female voice, so both sound like one assistant.
    tts_english_voice: int = int(_env("VV_TTS_EN_VOICE", "1"))
    # Spanish / Hindi reply voices. The installed Kokoro v1.1-zh (kokoro-multi-lang-v1_1) has NO Spanish or Hindi
    # speaker (103 voices: 3 English + 100 Chinese), so these replies are text-only by default. With the optional
    # Kokoro v1.0 multi-lang model in models/tts/kokoro-multi-lang-v1_0 (download_models.py tts-ml; Apache-2.0;
    # ids verified from its metadata: 28 ef_dora, 29 em_alex, 53 em_santa, 31 hf_alpha, 32 hf_beta, 33 hm_omega,
    # 34 hm_psi). Kept at -1 (text only): sherpa-onnx >= 2.0 no longer phonemizes with espeak-ng, and its lexicons
    # are en/zh only, so es/hi words are dropped as OOV without an external phonemizer (docs/LANGUAGES_ES_HI.md).
    tts_es_voice: int = int(_env("VV_TTS_ES_VOICE", "-1"))
    tts_hi_voice: int = int(_env("VV_TTS_HI_VOICE", "-1"))

    # --- wake word (server-side keyword spotting while the assistant is busy; see vv/wake.py, docs/WAKE_WORD.md) ---
    # sherpa-onnx KWS zipformer zh-en 3M (Apache-2.0), CPU only. Audio is never stored or logged.
    wake_enabled: bool = _env("VV_WAKE", "1") == "1"
    kws_model_name: str = _env("VV_KWS_MODEL", "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20")
    kws_threads: int = int(_env("VV_KWS_THREADS", "1"))
    kws_int8: bool = _env("VV_KWS_INT8", "1") == "1"          # int8 encoder + joiner (smaller, faster)
    kws_chunk: int = int(_env("VV_KWS_CHUNK", "16"))           # 16 or 8 (model chunk size, 8 = lower latency)
    # Detection thresholds (0..1, higher = stricter). "busy" applies while music plays or the reply is spoken.
    # Chosen from scripts/wake_measure.py (docs/WAKE_WORD.md "Measurements", 2026-12-08).
    wake_threshold: float = float(_env("VV_WAKE_THRESHOLD", "0.2"))
    wake_threshold_busy: float = float(_env("VV_WAKE_THRESHOLD_BUSY", "0.3"))
    wake_keywords_score: float = float(_env("VV_WAKE_SCORE", "1.0"))  # boost of the keyword path

    # --- image source: "browser" (camera frame / upload from the page) or "ipcam" (stub, later) ---
    image_source: str = _env("VV_IMAGE_SOURCE", "browser")
    ipcam_mode: str = _env("VV_IPCAM_MODE", "http_snapshot")  # rtsp | http_snapshot | relay_push
    ipcam_url: str = _env("VV_IPCAM_URL", "")  # credentials must NOT go here in git; use the env

    # --- language ---
    # Automatic speech language: Mandarin only when the Chinese score (zh + yue) reaches this and beats English;
    # anything less clear is treated as English.
    lang_zh_min: float = float(_env("VV_LANG_ZH_MIN", "0.5"))
    # Extra languages automatic detection may pick (comma-separated Whisper codes; "" = Mandarin/English only).
    # Each is chosen only when its probability reaches lang_extra_min and beats English and Chinese.
    lang_auto_extra: tuple = tuple(x.strip() for x in _env("VV_LANG_AUTO_EXTRA", "es,hi").split(",")
                                   if x.strip() in ("es", "hi"))
    lang_extra_min: float = float(_env("VV_LANG_EXTRA_MIN", "0.5"))

    # --- music (YouTube Data API v3, server-side search; the page embeds the official player) ---
    # Key file: one line with the key, created by the user outside the repo (0600). Path only here, never the key.
    youtube_api_key_file: Path = Path(_env("VV_YOUTUBE_API_KEY_FILE", "/workspace/vv-secrets/youtube_api_key"))
    music_enabled: bool = _env("VV_MUSIC", "1") == "1"
    music_region: str = _env("VV_MUSIC_REGION", "TW")
    music_cache_s: int = int(_env("VV_MUSIC_CACHE_S", str(6 * 3600)))       # same query within 6 h: no API call
    music_cache_max: int = int(_env("VV_MUSIC_CACHE_MAX", "500"))
    music_rate_per_hour: int = int(_env("VV_MUSIC_RATE_PER_HOUR", "30"))      # searches per login session
    music_quota_backoff_s: int = int(_env("VV_MUSIC_QUOTA_BACKOFF_S", "600"))  # after a quota/API error
    music_timeout_s: float = float(_env("VV_MUSIC_TIMEOUT_S", "6"))

    # --- web ---
    # Bind address: 127.0.0.1 behind Caddy (default); 0.0.0.0 on RunPod (its HTTPS proxy reaches the pod).
    host: str = _env("VV_BIND", _env("VV_HOST", "127.0.0.1"))
    port: int = int(_env("VV_PORT", "7870"))
    # Behind a reverse proxy that is not on 127.0.0.1 (RunPod): take the client IP from X-Forwarded-For
    # (right-most public address) and accept the forwarded host for the Origin check. Off by default.
    trust_proxy: bool = _env("VV_TRUST_PROXY", "0") == "1"
    # Public origin of the page for the Origin (CSRF) check, e.g. https://abc123-7870.proxy.runpod.net.
    # On RunPod it defaults to this pod's own proxy origin, built from RUNPOD_POD_ID and the port.
    public_origin: str = _env("VV_PUBLIC_ORIGIN", "")
    runpod_pod_id: str = _env("RUNPOD_POD_ID", "")
    # Accept ANY https://*.proxy.runpod.net origin. Unsafe (other pods are the "same site" for browsers,
    # because proxy.runpod.net is not a public suffix); only for debugging.
    allow_any_runpod_origin: bool = _env("VV_ALLOW_ANY_RUNPOD_ORIGIN", "0") == "1"

    @property
    def allowed_origins(self) -> set[str]:
        out = set()
        if self.public_origin:
            out.add(self.public_origin.rstrip("/").lower())
        if self.runpod_pod_id:
            out.add(f"https://{self.runpod_pod_id}-{self.port}.proxy.runpod.net".lower())
        return out

    # --- login (in-app; users file outside git, see vv/auth.py and scripts/add_web_user.sh) ---
    users_file: Path = Path(_env("VV_USERS_FILE", str(ROOT / "data" / "users.json")))
    session_idle_s: int = int(_env("VV_SESSION_IDLE_S", str(30 * 60)))     # 30 minutes
    session_max_s: int = int(_env("VV_SESSION_MAX_S", str(12 * 3600)))     # 12 hours
    login_fail_limit: int = int(_env("VV_LOGIN_FAIL_LIMIT", "30"))
    login_fail_window_s: int = int(_env("VV_LOGIN_FAIL_WINDOW_S", str(15 * 60)))

    @property
    def llm_path(self) -> Path:
        return self.models_dir / "Qwen3.5-2B"

    @property
    def asr_path(self) -> Path:
        return self.models_dir / "whisper-large-v3-turbo"

    @property
    def taigi_path(self) -> Path:
        return self.models_dir / "breeze-asr-26-ct2"

    @property
    def tts_melo_path(self) -> Path:
        return self.models_dir / "tts" / "vits-melo-tts-zh_en"

    @property
    def tts_kokoro_path(self) -> Path:  # English reply voice (and test clips)
        return self.models_dir / "tts" / "kokoro-multi-lang-v1_1"

    @property
    def tts_multilang_path(self) -> Path:  # optional Kokoro v1.0 multi-lang (Spanish/Hindi voices), may be absent
        return Path(_env("VV_TTS_MULTILANG_DIR", str(self.models_dir / "tts" / "kokoro-multi-lang-v1_0")))

    @property
    def kws_path(self) -> Path:  # wake-word keyword spotter
        return self.models_dir / "kws" / self.kws_model_name


CONFIG = Config()
