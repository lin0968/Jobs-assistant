# vision-voice on RunPod

This page covers the development pod (network volume). The always-on serving pod (RTX 2000 Ada 16 GB, local
volume disk, autostart, updates from GitHub) is described in [SERVING_POD.md](SERVING_POD.md).

Target: a RunPod pod in **EU-RO-1** with an **RTX A4500 (20 GB, Ampere)**; if none is free, an **L4** or
**RTX 4090** (24 GB). Network volume mounted at `/workspace`; the app is reached through RunPod's HTTPS proxy
on port 7870. Template: **Runpod PyTorch 2.8.0** (the app brings its own Python 3.12 and packages; the
template's PyTorch is not used).

GPU memory: the app needs about **11.5 GB** (measured: Qwen engine 5.7 GB with a fixed 1 GiB KV cache, Whisper +
Breeze fp16 5.7 GB). `scripts/runpod_env.sh` sets this for every card size; override in `runpod.env` if needed.

## 1. Create the network volume and the pod (RunPod console)

1. **Storage → Network Volumes → New**: data center **EU-RO-1**, size **60 GB** (venv ~10 GB, models ~15 GB,
   caches and headroom), any name (e.g. `vision-voice`).
2. **Pods → Deploy**:
   - Network volume: the one from step 1 (this pins the pod to EU-RO-1).
   - GPU: **RTX A4500**; otherwise L4 or RTX 4090.
   - Additional filters → **CUDA version: 13.0** (or newer). The pinned stack (vLLM 0.34.0, torch 2.14.0) needs
     a CUDA 13 driver. On a 12.9 host `setup_runpod.sh` falls back to vLLM 0.32.0 (untested; the selftest
     checks it); below 12.9 it stops.
   - Template: **Runpod PyTorch 2.8.0**. Container disk: 20 GB or more (the app's fast-start copy of the venv,
     ~11 GB, lives there; everything else of ours is on the volume).
   - Volume mount path: **/workspace**.
   - **Expose HTTP ports: 7870** (keep the template's 8888 only if you use Jupyter). Expose TCP 22 if you want
     SSH/scp.
   - No environment variables are needed (`RUNPOD_POD_ID` is set by RunPod; the app uses it for its Origin check).
3. Open the pod's **web terminal** (or SSH). You are root inside the pod; no sudo is needed.

## 2. Transfer the project

The package `~/handover/vision-voice-runpod.tar.gz` (on the Google Cloud VM) contains the repo with its git
history and `data/users.json` (password hashes only); no models, venv or caches.

**With runpodctl** (built into every pod; on the VM install it once from
https://github.com/runpod/runpodctl/releases into `~/.local/bin`):

```bash
# on the Google Cloud VM
runpodctl send ~/handover/vision-voice-runpod.tar.gz      # prints a one-time code
# in the pod
cd /workspace && runpodctl receive <code>
```

**Or with scp** (pod with TCP 22 exposed; IP and port are on the pod's "Connect" page):

```bash
scp -P <port> ~/handover/vision-voice-runpod.tar.gz root@<pod-ip>:/workspace/
```

Then in the pod:

```bash
cd /workspace
sha256sum vision-voice-runpod.tar.gz          # compare with the sha256 from the handover report
tar xzf vision-voice-runpod.tar.gz            # creates /workspace/vision-voice
cd vision-voice && git status && git log --oneline | head -3
```

(No `chmod` needed: the network volume ignores file modes, see "Users file permissions" in section 5.)

## 3. Setup (once; safe to re-run)

```bash
cd /workspace/vision-voice
bash scripts/setup_runpod.sh 2>&1 | tee logs-setup.txt
```

It checks the GPU and CUDA version, installs LibreOffice headless via apt (writer/calc/impress `-nogui`, ~375 MB,
MPL-2.0; Office -> PDF conversion for the Documents library; skippable with `VV_SKIP_LIBREOFFICE=1`, then only
PDF/TXT/images can be uploaded), installs uv (pinned, sha256-checked) and Python 3.12, creates `.venv` with
the pinned packages, downloads the pinned models (Qwen3.5-2B, Whisper large-v3-turbo, MeloTTS, Kokoro;
~6.5 GB), downloads Breeze-ASR-26 (~6 GB) and converts it to fp16, then runs the selftest. Everything,
including all caches, stays under `/workspace/vision-voice`, so a pod restart or a new pod on the same volume
needs no reinstall. Duration: roughly 20–30 minutes, mostly downloads; the selftest's first model start
compiles GPU kernels (~4 min, only once).

Selftest again at any time (stop the app first, two copies do not fit in 20 GB):

```bash
bash scripts/selftest.sh            # full, ~3 min
bash scripts/selftest.sh --quick    # without the GPU end-to-end run
```

## 4. Start, status, logs, stop

```bash
bash scripts/start_runpod.sh start     # background; see "Start time" below
bash scripts/start_runpod.sh status    # supervisor/app state, readiness, GPU memory, public URL
bash scripts/start_runpod.sh logs      # follow logs/app.log (Ctrl+C)
bash scripts/start_runpod.sh restart   # after code changes (logs everybody out)
bash scripts/start_runpod.sh stop      # clean stop (~6 s), frees the GPU
```

The page: **`https://<POD_ID>-7870.proxy.runpod.net/`** (shown by `status`). The app listens on 0.0.0.0:7870
with `VV_TRUST_PROXY=1`; a crash restarts it automatically (pauses 10 s … 5 min; it gives up after 5 crashes
within 10 minutes and says so in the log). Logs: `logs/app.log`, rotated at each start (5 kept); they contain
timings, sizes and login events, never content, passwords or tokens.

The app does not start by itself when the pod starts; run `start_runpod.sh start` after each pod start.

**Start time.** The network volume is slow for many small files (~9 ms per file open; large files read at
~600 MB/s), and Python/vLLM opens tens of thousands of files at start, in two processes. Measured on an L4
pod (2026-12-01) with the app running from `.venv` on the volume: **603 s** until "models loaded". So
`start_runpod.sh` runs the app from a copy of `.venv` and its Python on the container disk
(`/root/.vv-local`, ~11 GB of the 20+ GB container disk), made by `scripts/local_venv.py`:

- made once per pod start (the container disk is reset then): ~2.5 min (copy ~2 min, byte-compile ~25 s);
  app restarts reuse it; it is remade automatically when `.venv` changes (after `setup_runpod.sh`);
- measured on the L4 pod (2026-12-01): **77 s** from start to "models loaded" with the copy, vs **603 s**
  from the volume; importing torch + vLLM + transformers + faster-whisper: 4 s vs 91 s;
- if the copy cannot be made (e.g. the container disk is too small) the app starts from the volume as before
  (slow); the log says which Python is used (`[supervisor] app python: ...`), and `status` shows the copy's
  state. `VV_LOCAL_VENV=0` in `runpod.env` turns the copy off; `python3 scripts/local_venv.py drop` deletes it.

Container disk: keep it at 20 GB or more (section 1).

## 5. Users

The users from the Google Cloud copy (`vision`, `Jobs`) come along in `data/users.json`; their passwords keep
working. Manage users without a restart (the app re-reads the file):

```bash
bash scripts/add_web_user.sh                    # add a user / change a password (hidden, twice, >= 10 chars)
bash scripts/add_web_user.sh --check <name>     # check a password
bash scripts/add_web_user.sh --remove <name>    # remove (ends that user's sessions)
bash scripts/add_web_user.sh --list
```

You are root in the pod; `add_web_user.sh` allows that because `RUNPOD_POD_ID` is set (on the Google Cloud VM
it still refuses sudo).

**Users file permissions.** `/workspace` is a MooseFS network filesystem (FUSE) that **ignores `chmod`**:
`data/users.json` and its backups stay mode 0666 whatever the scripts set. The app notices this and logs one
explanatory warning at start instead of the usual "run: chmod 600" advice. What that means:

- The file holds usernames and bcrypt hashes only (cost 12-14), never passwords.
- Everyone who can get a shell in this pod (web terminal, SSH, Jupyter) or attach the network volume to a pod
  of this RunPod account can read it. In the pod everything runs as root anyway, so file modes would not
  protect against those people even on a normal disk.
- Keep it on the volume: the container disk is reset at every pod start, so users stored there would be lost.
- So the protection is access to the RunPod account and to the pod: keep the account login safe, expose only
  the ports you need (see Jupyter below), and use long passwords for the web users (at least 10 characters
  are enforced).

## 6. Claude Code on the pod

```bash
curl -fsSL https://claude.ai/install.sh | bash           # native installer, no Node.js needed
# keep the login and settings on the network volume (the container disk is reset on every pod start):
mkdir -p /workspace/.claude-home/.claude
[ -e ~/.claude ] && [ ! -L ~/.claude ] && cp -a ~/.claude/. /workspace/.claude-home/.claude/ && rm -rf ~/.claude
ln -sfn /workspace/.claude-home/.claude ~/.claude
[ -e /workspace/.claude-home/.claude.json ] || { [ -f ~/.claude.json ] && mv ~/.claude.json /workspace/.claude-home/; }
ln -sfn /workspace/.claude-home/.claude.json ~/.claude.json
export PATH="$HOME/.local/bin:$PATH"
cd /workspace/vision-voice && claude                      # first time: /login, open the link, paste the code
```

After a pod restart the binary is gone (container disk) but the login is kept: re-run the installer line and
the two `ln -sfn` lines. The project rules for Claude Code are in `CLAUDE.md` in the repo.

## 7. Stop vs terminate, and cost

- **Stop the app** (`start_runpod.sh stop`) frees the GPU but the pod keeps billing while it runs.
- **Stop the pod** (console): GPU billing stops; `/workspace` (network volume) is kept; the container disk is
  reset. Start it again later (a GPU of the same type must be free in EU-RO-1).
- **Terminate the pod**: the pod is deleted; the network volume stays and keeps everything. Deploy a new pod
  on the same volume to continue (setup is then skipped step by step in a few seconds).
- **Delete the network volume** (Storage) only when you are done for good; that deletes models, venv, logs
  and `data/users.json`.
- Cost: the GPU is billed per hour while the pod runs; the network volume is billed per GB per month even
  while no pod runs. See https://www.runpod.io/pricing for the current EU-RO-1 prices of the RTX A4500, L4 and
  RTX 4090 and of network storage.

Security notes: the app has its own login (HttpOnly/Secure/SameSite=Strict cookie, rate limit) and accepts
POSTs only from this pod's own proxy origin, because every `*.proxy.runpod.net` page counts as the "same site"
for browsers.

**Jupyter (port 8888).** The template starts JupyterLab as root with a terminal, i.e. a root shell in the pod.
Checked on 2026-12-01: it requires a token (20 characters, generated by RunPod, also in the pod's
`JUPYTER_PASSWORD` variable and shown in the RunPod console); without it the API answers 403 locally and through
the public proxy. It is still a full root login on a public URL, so **remove port 8888 from the pod** (Pods →
Edit → Expose HTTP ports: only 7870) when you do not use Jupyter, and never share the token.

## 8. Retire the Google Cloud copy (after the pod works)

On the Google Cloud VM (sudo commands for the user):

```bash
cd ~/vision-voice
sudo systemctl stop vision-voice
sudo bash scripts/gcloud_remove_vision_block.sh     # backup, remove the vision site block, validate, reload;
                                                    # restores the backup automatically on failure
sudo rm /etc/systemd/system/vision-voice.service && sudo systemctl daemon-reload
```

Rollback of the Caddy change: `sudo cp -a /etc/caddy/Caddyfile.bak-<timestamp printed by the script>
/etc/caddy/Caddyfile`, then `sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile && sudo
systemctl reload caddy`.

Afterwards, to free ~19 GB on the VM (no sudo): `rm -rf ~/vision-voice/models ~/vision-voice/.venv
~/vision-voice/.cache ~/vision-voice/.tools`. The other sites and services on the VM (grade9, localchat) are
not affected by any of this.
