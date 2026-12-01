# Shared environment for the RunPod scripts (sourced, not run). Non-secret settings only.
# Keeps every cache inside the project folder on the network volume, so it survives pod restarts.
: "${APP:?APP must be set by the calling script}"
export VV_TOOLS="$APP/.tools"
export XDG_CACHE_HOME="$APP/.cache"
export UV_CACHE_DIR="$APP/.cache/uv"
export UV_PYTHON_INSTALL_DIR="$APP/.cache/uv-python"
export UV_PYTHON_BIN_DIR="$APP/.tools/python-bin"   # uv puts python3.12 launchers here, not in ~/.local/bin
export HF_HOME="$APP/.cache/huggingface"
export TRITON_CACHE_DIR="$APP/.cache/triton"
export VLLM_CACHE_ROOT="$APP/.cache/vllm"
export FLASHINFER_WORKSPACE_BASE="$APP/.cache"
export VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
export PATH="$VV_TOOLS:$PATH"
# GPU memory: a fixed 1 GiB KV cache instead of a fraction of the card, so the app needs about 12 GB on any
# card (RTX A4500 20 GB, L4 / RTX 4090 24 GB): Qwen ~5.8 GB (weights, activations, KV) + Whisper and
# Breeze fp16 ~5.7 GB. Override in runpod.env if needed.
export VV_LLM_KV_CACHE_BYTES="${VV_LLM_KV_CACHE_BYTES:-1073741824}"
# Optional non-secret overrides (e.g. VV_LLM_KV_CACHE_BYTES, VV_TAIGI_COMPUTE) in runpod.env.
if [[ -f "$APP/runpod.env" ]]; then set -a; source "$APP/runpod.env"; set +a; fi
