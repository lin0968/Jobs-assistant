#!/usr/bin/env bash
# One-command setup of an always-on SERVING pod (RunPod RTX 2000 Ada 16 GB, no network volume; the pod's own
# volume disk at /workspace). Run as root inside the pod, after cloning the repo with the read-only deploy key
# (docs/SERVING_POD.md):
#
#   bash /workspace/vision-voice/scripts/setup_serving_pod.sh [--selftest | --skip-selftest]
#
# What it does (re-runnable; finished steps are skipped):
#   1. checks: GPU, /workspace is a local disk, git origin + deploy key reach GitHub (read only)
#   2. runpod.env (non-secret, not in git): VV_PROFILE=small (16 GB memory profile), VV_LOCAL_VENV=0 on a local
#      disk (fast, no container-disk copy of the venv) or VV_LOCAL_VENV=1 on network storage (FUSE/MooseFS/NFS:
#      a cold start from there is slow); an existing runpod.env is kept
#   3. scripts/setup_runpod.sh: detects the host's CUDA driver and installs the matching package variant
#      (cu130 = pinned stack; CUDA 12.9 = cu129 fallback), Python, .venv, pinned models, Breeze conversion;
#      it also installs LibreOffice headless via apt (writer/calc/impress -nogui, ~375 MB, MPL-2.0; Office -> PDF
#      for the Documents library; skipped when soffice exists; VV_SKIP_LIBREOFFICE=1 skips it)
#   4. full selftest under the small profile (end to end on a temporary instance; the app must not be running).
#      Inside a RunPod pod (RUNPOD_POD_ID set) it is skipped by default: next to a running app it cannot fit on
#      the GPU. Run it in a maintenance window (start_runpod.sh stop && selftest.sh && start_runpod.sh start) or
#      pass --selftest.
#   5. prints the next steps (users, start command, start)
set -euo pipefail

APP="$(cd "$(dirname "$0")/.." && pwd)"
cd "$APP"
SKIP_SELFTEST=0; [[ -n "${RUNPOD_POD_ID:-}" ]] && SKIP_SELFTEST=1
for a in "$@"; do
  case "$a" in
    --skip-selftest) SKIP_SELFTEST=1 ;;
    --selftest) SKIP_SELFTEST=0 ;;
    *) echo "usage: $0 [--selftest | --skip-selftest]" >&2; exit 2 ;;
  esac
done
step() { echo; echo "==> $*"; }
die() { echo "error: $*" >&2; exit 1; }
warn() { echo "warning: $*" >&2; }

# ---------------------------------------------------------------- 1. checks
step "serving pod checks"
command -v nvidia-smi >/dev/null || die "nvidia-smi not found: is this a GPU pod?"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
fstype="$(df -PT "$APP" | awk 'NR==2 {print $2}')"
echo "project disk: $(df -Ph "$APP" | awk 'NR==2 {print $1" ("$2" total, "$4" free)"}'), type $fstype"
LOCAL_VENV=0
case "$fstype" in
  fuse*|nfs*|mfs*|ceph*|moosefs*)
    LOCAL_VENV=1
    warn "this looks like a network volume ($fstype): the app will run from a venv copy on the container disk (VV_LOCAL_VENV=1)" ;;
esac
free_gb="$(df -P -BG "$APP" | awk 'NR==2 {gsub("G","",$4); print $4}')"
if [[ ! -x .venv/bin/python ]] && (( free_gb < 40 )); then
  warn "only ${free_gb} GB free; a fresh install needs ~35 GB (venv ~18, models ~9.3, caches)"
fi
if git remote get-url origin >/dev/null 2>&1; then
  echo "origin: $(git remote get-url origin)"
  if timeout 30 git ls-remote --heads origin >/dev/null 2>&1; then echo "deploy key: GitHub reachable (read)"
  else warn "git ls-remote origin failed: check the deploy key and core.sshCommand (docs/SERVING_POD.md)"; fi
else
  warn "no git origin: deploy_update.sh will not work (docs/SERVING_POD.md, 'deploy key')"
fi
if [[ -n "${RUNPOD_POD_ID:-}" ]] && curl -s -o /dev/null -m 2 http://127.0.0.1:8888/ 2>/dev/null; then
  warn "Jupyter answers on port 8888: the serving pod should not expose it (remove 8888 from the template's HTTP ports)"
fi

# ---------------------------------------------------------------- 2. runpod.env
step "runpod.env"
if [[ -f runpod.env ]]; then
  echo "kept the existing runpod.env:"; grep -vE '^\s*(#|$)' runpod.env | sed 's/^/  /' || true
  grep -qE '^\s*VV_PROFILE=small' runpod.env || warn "runpod.env does not set VV_PROFILE=small (needed on a 16 GB card)"
  if (( LOCAL_VENV )) && grep -qE '^\s*VV_LOCAL_VENV=0' runpod.env; then
    warn "runpod.env has VV_LOCAL_VENV=0 on network storage: set VV_LOCAL_VENV=1 (much faster app start)"
  fi
else
  umask 022
  if (( LOCAL_VENV )); then venv_note="# Network storage: run from a copy of .venv on the container disk (fast start)."
  else venv_note="# The volume disk is local and fast: run straight from .venv, no copy to the container disk."; fi
  cat > runpod.env <<EOF
# Non-secret settings of this serving pod (not in git). Read by scripts/runpod_env.sh (only VV_* lines).
# 16 GB memory profile (vv/config.py PROFILES); add single VV_* lines below to override one value.
VV_PROFILE=small
$venv_note
VV_LOCAL_VENV=$LOCAL_VENV
# VV_AUTOSTART=0 here stops scripts/pod_autostart.sh from starting the app at pod start.
EOF
  echo "wrote runpod.env (VV_PROFILE=small, VV_LOCAL_VENV=$LOCAL_VENV)"
fi
# shellcheck source=scripts/runpod_env.sh
source scripts/runpod_env.sh
echo "profile: ${VV_PROFILE:-default}"

# ---------------------------------------------------------------- 3. install (CUDA variant, venv, models)
step "install (scripts/setup_runpod.sh; includes LibreOffice headless unless VV_SKIP_LIBREOFFICE=1)"
bash scripts/setup_runpod.sh --skip-selftest

# ---------------------------------------------------------------- 4. selftest
if (( SKIP_SELFTEST )); then
  echo; echo "selftest skipped (run it in a maintenance window: start_runpod.sh stop && selftest.sh && start_runpod.sh start)"
else
  step "selftest (profile ${VV_PROFILE:-default})"
  bash scripts/selftest.sh
fi

# ---------------------------------------------------------------- 5. next steps
users="$(bash scripts/add_web_user.sh --list 2>/dev/null | tr '\n' ' ' || true)"
cat <<EOF

==> serving pod setup done. Next steps:
  1. login users ${users:+(now: $users)}
       bash scripts/add_web_user.sh            (once per person; the password is typed here, never copied)
  2. autostart: the pod template's "Container Start Command" must be
       bash -c 'bash /workspace/vision-voice/scripts/pod_autostart.sh; exec /start.sh'
  3. start now (or restart the pod):
       bash scripts/start_runpod.sh start
       bash scripts/start_runpod.sh status     (ready after ~1.5 min)
  4. later updates:
       bash scripts/deploy_update.sh
  Public URL: https://${RUNPOD_POD_ID:-<POD_ID>}-7870.proxy.runpod.net/
EOF
