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
# Optional non-secret overrides (e.g. VV_PROFILE, VV_LOCAL_VENV, VV_TAIGI_COMPUTE) in runpod.env, read first so
# that VV_PROFILE there decides the defaults below. Variables already set in the environment win.
# Parsed, never sourced or eval'ed: only KEY=value lines whose key is on the allow-list (VV_* names) are taken;
# anything else (PATH, LD_PRELOAD, commands, ...) is ignored with a warning. One pair of surrounding quotes is
# stripped; the value is used literally ($, backticks and spaces are not expanded).
vv_env_allowed() { [[ "$1" =~ ^VV_[A-Z0-9_]+$ ]]; }
vv_load_env_file() {
  local _f="$1" _line _k _v
  [[ -f "$_f" ]] || return 0
  while IFS= read -r _line || [[ -n "$_line" ]]; do
    _line="${_line%$'\r'}"
    [[ "$_line" =~ ^[[:space:]]*(#|$) ]] && continue
    if [[ ! "$_line" =~ ^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]]; then
      echo "runpod.env: ignored a line that is not KEY=value" >&2; continue
    fi
    _k="${BASH_REMATCH[1]}"; _v="${BASH_REMATCH[2]}"
    if ! vv_env_allowed "$_k"; then echo "runpod.env: ignored $_k (only VV_* settings are read)" >&2; continue; fi
    if [[ "$_v" =~ ^\"(.*)\"$ || "$_v" =~ ^\'(.*)\'$ ]]; then _v="${BASH_REMATCH[1]}"; fi
    [[ -n "${!_k+x}" ]] || export "$_k=$_v"
  done < "$_f"
}
vv_load_env_file "$APP/runpod.env"
# GPU memory, default profile: a fixed 1 GiB KV cache instead of a fraction of the card, so the app needs about
# 11.5 GB on any card (RTX A4500 20 GB, L4 / RTX 4090 24 GB): Qwen ~5.8 GB (weights, activations, KV) + Whisper
# and Breeze fp16 ~5.7 GB. VV_PROFILE=small (16 GB cards) brings its own, smaller values (vv/config.py).
if [[ "${VV_PROFILE:-default}" != "small" ]]; then
  export VV_LLM_KV_CACHE_BYTES="${VV_LLM_KV_CACHE_BYTES:-1073741824}"
fi
