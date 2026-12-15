#!/usr/bin/env bash
# One-time (and re-runnable) setup of vision-voice in a RunPod pod. Run as root inside the pod:
#
#   bash /workspace/vision-voice/scripts/setup_runpod.sh [--skip-selftest]
#
# Everything lives under the project folder on the network volume (/workspace/vision-voice): uv, the uv-managed
# Python 3.12, the .venv, the models and all caches (Hugging Face, vLLM/Triton kernels). A pod restart or a new
# pod on the same volume therefore needs no reinstall. Finished steps are skipped when the script runs again.
#
# Steps: GPU check -> LibreOffice headless (apt) -> uv (pinned, sha256) -> Python 3.12 -> .venv with the pinned
#        packages -> models (pinned) -> Breeze-ASR-26 download + fp16 conversion -> users file check -> selftest.
# LibreOffice (writer/calc/impress -nogui, ~113 MB download, ~375 MB installed, MPL-2.0) converts Office files to
# PDF for the Documents library. It lives on the container disk, which is reset on pod start, so this step runs on
# every setup run (skipped when soffice is already there). VV_SKIP_LIBREOFFICE=1 skips it: then only PDF, TXT and
# images can be uploaded to the library.
# CUDA: the pinned stack (vLLM 0.34.0, torch 2.14.0) needs a driver with CUDA >= 13.0. On a CUDA 12.9 host the
# script falls back to vLLM 0.32.0 (+cu129) with the other packages at the pinned versions (UNTESTED fallback;
# the selftest checks it). Below CUDA 12.9 it stops: pick a pod with a newer driver (RunPod "CUDA version" filter).
set -euo pipefail

APP="$(cd "$(dirname "$0")/.." && pwd)"
cd "$APP"
# shellcheck source=scripts/runpod_env.sh
source scripts/runpod_env.sh
UV_VERSION="0.13.10"
UV_SHA256="bf65ac1a0af10f92c522d91ac096c7c0a39657647b155577e7836c2cbbb4526c"
SKIP_SELFTEST=0
[[ "${1:-}" == "--skip-selftest" ]] && SKIP_SELFTEST=1

step() { echo; echo "==> $*"; }
die() { echo "error: $*" >&2; exit 1; }

# ---------------------------------------------------------------- 1. GPU
step "GPU"
command -v nvidia-smi >/dev/null || die "nvidia-smi not found: is this a GPU pod?"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
CUDA_VER="$(nvidia-smi | sed -n 's/.*CUDA Version: *\([0-9][0-9]*\.[0-9]*\).*/\1/p' | head -1)"
[[ -n "$CUDA_VER" ]] || die "could not read the CUDA version from nvidia-smi"
CUDA_MAJOR="${CUDA_VER%%.*}"; CUDA_MINOR="${CUDA_VER##*.}"
MEM_MIB="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | head -1 | tr -d ' ')"
echo "driver CUDA version: $CUDA_VER; GPU memory: ${MEM_MIB} MiB"
if (( CUDA_MAJOR >= 13 )); then VARIANT="cu130"
elif (( CUDA_MAJOR == 12 && CUDA_MINOR >= 9 )); then VARIANT="cu129-fallback"
else die "driver CUDA $CUDA_VER is too old (need >= 12.9, best >= 13.0); deploy the pod with a newer CUDA version"
fi
if [[ "${VV_PROFILE:-default}" == small ]]; then
  (( MEM_MIB >= 15000 )) || echo "warning: less than 16 GB GPU memory; the small profile needs about 10 GB plus headroom"
else
  (( MEM_MIB >= 18000 )) || echo "warning: less than 18 GB GPU memory; the app needs about 12 GB (16 GB card: VV_PROFILE=small)"
fi
echo "package variant: $VARIANT"

# ---------------------------------------------------------------- 1b. LibreOffice headless (Documents library)
step "LibreOffice headless (Office -> PDF for the Documents library)"
LO_PKGS=(libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui fonts-noto-cjk)
if [[ "${VV_SKIP_LIBREOFFICE:-0}" == 1 ]]; then
  echo "skipped (VV_SKIP_LIBREOFFICE=1): only PDF, TXT and images can be uploaded to the Documents library"
elif command -v soffice >/dev/null 2>&1; then
  echo "already installed: $(command -v soffice)"
elif ! command -v apt-get >/dev/null 2>&1; then
  echo "warning: apt-get not found; install LibreOffice headless by hand (Office uploads are disabled until then)"
else
  export DEBIAN_FRONTEND=noninteractive
  # apt-get update only when the package lists are missing (the container disk starts without them).
  if ! apt-cache show "${LO_PKGS[0]}" >/dev/null 2>&1; then
    apt-get update -qq || echo "warning: apt-get update failed"
  fi
  if apt-get install -y -qq --no-install-recommends "${LO_PKGS[@]}"; then
    echo "installed: $(command -v soffice || echo 'soffice not on PATH?')"
  else
    echo "warning: LibreOffice install failed; Office uploads are disabled (PDF, TXT and images still work)"
  fi
fi

# ---------------------------------------------------------------- 2. uv (pinned release, sha256-checked)
step "uv $UV_VERSION"
if [[ ! -x "$VV_TOOLS/uv" ]] || ! "$VV_TOOLS/uv" --version | grep -q " $UV_VERSION"; then
  tmp="$(mktemp -d)"
  curl -fsSL -o "$tmp/uv.tar.gz" \
    "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-x86_64-unknown-linux-gnu.tar.gz"
  echo "$UV_SHA256  $tmp/uv.tar.gz" | sha256sum -c --quiet || die "uv download: sha256 mismatch"
  tar xzf "$tmp/uv.tar.gz" -C "$tmp"
  mkdir -p "$VV_TOOLS"
  install -m 755 "$tmp/uv-x86_64-unknown-linux-gnu/uv" "$tmp/uv-x86_64-unknown-linux-gnu/uvx" "$VV_TOOLS/"
  rm -rf "$tmp"
fi
"$VV_TOOLS/uv" --version
UV="$VV_TOOLS/uv"

# ---------------------------------------------------------------- 3. Python 3.12
step "Python 3.12"
"$UV" python install 3.12

# ---------------------------------------------------------------- 4. .venv with pinned packages
step ".venv ($VARIANT)"
LOCK_SHA="$(sha256sum requirements.lock.txt | cut -c1-16)"
MARK=".venv/.vv-installed"
WANT="$VARIANT $LOCK_SHA"
if [[ -f "$MARK" && "$(cat "$MARK")" == "$WANT" ]]; then
  echo "already installed ($WANT)"
else
  [[ -d .venv ]] || "$UV" venv --python 3.12 .venv
  if [[ "$VARIANT" == "cu130" ]]; then
    "$UV" pip install --python .venv/bin/python -r requirements.lock.txt
  else
    # vLLM 0.34.0 is published for CUDA 13 only; 0.32.0 is the newest with a CUDA 12.9 build.
    # torch/vllm/transformers/nvidia-* are resolved for cu129; everything else keeps the pinned version.
    pins="$(grep -E '^(faster-whisper|ctranslate2|sherpa-onnx|opencc-python-reimplemented|fastapi|uvicorn|python-multipart|soundfile|av|bcrypt|pillow|huggingface-hub|pytest|pyflakes|httpx)==' requirements.lock.txt \
            | sed 's/^uvicorn==/uvicorn[standard]==/')"
    # shellcheck disable=SC2086
    "$UV" pip install --python .venv/bin/python --torch-backend=cu129 \
      --extra-index-url https://wheels.vllm.ai/0.32.0/cu129 --index-strategy unsafe-best-match \
      "vllm==0.32.0" "nvidia-cublas-cu12==12.9.3.13" $pins
  fi
  echo "$WANT" > "$MARK"
fi
.venv/bin/python -c "import torch, vllm; print('torch', torch.__version__, '| vllm', vllm.__version__, '| cuda ok:', torch.cuda.is_available())"

# ---------------------------------------------------------------- 5. models
step "models (pinned)"
.venv/bin/python scripts/download_models.py llm asr tts
step "Breeze-ASR-26 (台語): download + fp16 conversion"
.venv/bin/python scripts/convert_breeze.py

# ---------------------------------------------------------------- 6. users
step "login users"
if [[ -s data/users.json ]]; then
  chmod 600 data/users.json
  echo "users: $(bash scripts/add_web_user.sh --list | tr '\n' ' ')"
else
  echo "warning: data/users.json is missing: add a user with  bash scripts/add_web_user.sh"
fi

# ---------------------------------------------------------------- 7. selftest
if (( SKIP_SELFTEST )); then
  echo; echo "setup done (selftest skipped). Start with: bash scripts/start_runpod.sh start"
else
  step "selftest"
  bash scripts/selftest.sh
  echo; echo "setup done. Start with: bash scripts/start_runpod.sh start"
fi
