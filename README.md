# vision-voice

Voice + vision assistant on a web page: hold to talk (國語 / 台語 / English), optional camera frame or photo,
spoken reply. Models: Qwen3.5-2B (vLLM), Whisper large-v3-turbo + Breeze-ASR-26 (台語), MeloTTS (Chinese)
and Kokoro (English) via sherpa-onnx. Runs on 127.0.0.1:7870 behind Caddy at
https://vision.104-155-230-247.sslip.io with an in-app login.

> Full README (Phase 5: run/stop/logs, IP camera adapter, privacy notes) is still to be written.
> Deployment: RunPod (current target) [docs/RUNPOD.md](docs/RUNPOD.md); Google Cloud VM [deploy/DEPLOY.md](deploy/DEPLOY.md).

## Status (save point, 2026-11-28 ~04:15 UTC)

| Phase | State |
|---|---|
| 0 Plan | done |
| 1 Vision chat (Qwen3.5-2B, pinned) | done: 0.2–0.7 s per short reply |
| 2 Speech in/out | done: first audio ~1.0–1.9 s after speech ends |
| 3 Web page (camera, upload, hold-to-talk, text fallback) | done; browser-tested at desktop and phone sizes |
| 4 Deployment (systemd + Caddy) | done and live: `vision-voice.service` (not enabled at boot) |
| 台語 input (Breeze-ASR-26, fp16) | done; technical path tested; **waiting for real 台語 recordings** in `data/taigi_clips/` |
| In-app login with 登出 | done and live: service restarted 04:10 UTC, Caddy basic_auth removed from the vision site |
| 5 README | **open** |
| V2 RunPod move (EU-RO-1, RTX A4500 20 GB / L4 / 4090) | scripts and docs done and tested on the VM (setup, supervisor, selftest, proxy support); **pod not created yet** |
| V3 Serving pod (RTX 2000 Ada 16 GB, always on) | scripts and docs done; `VV_PROFILE=small` measured on a simulated 16 GB card: 10.9 GB at rest, 11.4 GB peak, first audio 1.3–2.3 s; **pod not created yet** |

Live state: GPU ~11.7 GB for this app (+1.8 GB grade9-chat); users `vision`, `Jobs` in `data/users.json`
(0600, not in git; managed with `bash scripts/add_web_user.sh`, no sudo).

Open items / ideas: Phase 5 README; content-free per-request logging (audio format, device type, step
timings) proposed but not built; fp16 vs int8 for Breeze to decide once real 台語 clips exist; test on a real
iPhone (Safari records mp4/aac).

## RunPod (V2)

`scripts/setup_runpod.sh` (install everything under /workspace/vision-voice), `scripts/start_runpod.sh
start|stop|status|restart|logs`, `scripts/selftest.sh [--quick]`. App memory on RunPod: ~11.5 GB (fixed 1 GiB KV
cache, set in `scripts/runpod_env.sh`). Details: [docs/RUNPOD.md](docs/RUNPOD.md).

**Serving pod** (always on, RTX 2000 Ada 16 GB, `VV_PROFILE=small`): `scripts/setup_serving_pod.sh` (one-command
setup), `scripts/pod_autostart.sh` (start at pod start), `scripts/deploy_update.sh` (update from GitHub with
rollback). Details: [docs/SERVING_POD.md](docs/SERVING_POD.md).

## Quick reference (Google Cloud VM)

```bash
sudo systemctl start|stop|restart vision-voice      # ~80 s to load; stop ~5 s frees all GPU memory
journalctl -u vision-voice -n 100 --no-pager
bash scripts/add_web_user.sh [--list | --check <u> | --remove <u>]
.venv/bin/python -m pytest -q tests/                 # fast tests (no GPU)
bash tests/test_add_web_user.sh                      # users file / migration / Caddy script tests
```
Real-model and browser tests run against a scratch instance on port 7871, never the live service
(see `tests/test_voice_http.py` and `scripts/phase3_browser_test.py`).
