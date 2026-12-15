# Serving pod (always on): RunPod RTX 2000 Ada 16 GB, no network volume

The serving pod only runs the assistant. Development, training and `git push` stay on the development pod
(docs/RUNPOD.md). The serving pod pulls from GitHub with a **read-only deploy key** and is updated with one
command (`scripts/deploy_update.sh`). The app starts by itself whenever the pod (re)starts.

| | |
|---|---|
| GPU | RTX 2000 Ada, 16 GB (6 vCPU, 31 GB RAM) |
| Disks | container disk 20 GB (reset at every pod start; nothing of ours lives there); **volume disk 60 GB at `/workspace`** (local, kept across pod restarts; venv ~18 GB, models ~9.3 GB, caches) |
| Ports | **HTTP 7870** (the app, via RunPod's HTTPS proxy), **TCP 22** (SSH). No Jupyter (8888). The RunPod web terminal works without extra ports |
| Memory profile | `VV_PROFILE=small` in `runpod.env` (see "Memory" below) |
| Autostart | container start command → `scripts/pod_autostart.sh` → `scripts/start_runpod.sh start`, then the image's `/start.sh` |
| Public URL | `https://<POD_ID>-7870.proxy.runpod.net/` |

## 1. Create the pod (RunPod console)

1. **Pods → Deploy**, *Secure Cloud* or *Community Cloud*; any data center that has an RTX 2000 Ada.
   - GPU: **RTX 2000 Ada**, 1 GPU.
   - Additional filters → **CUDA version: 13.0 or newer**. The pinned stack (vLLM 0.34.0, torch 2.14.0) needs a
     CUDA 13 driver. On a 12.9 host the setup falls back to vLLM 0.32.0 (**untested**; the selftest checks it);
     below 12.9 it stops.
   - **No network volume.**
   - Template: **Runpod PyTorch 2.8.0** (`runpod/pytorch`; its `/start.sh` starts SSH and the web terminal side).
2. **Edit Template** (before deploying):
   - Container disk: **20 GB**.
   - Volume disk: **60 GB**, mount path **`/workspace`**.
   - Expose HTTP ports: **`7870`** only (remove `8888`).
   - Expose TCP ports: **`22`**.
   - **Uncheck "Start Jupyter Notebook"** (otherwise RunPod sets `JUPYTER_PASSWORD` and `/start.sh` starts
     JupyterLab, a root shell on a public URL).
   - Environment variables: **`PUBLIC_KEY`** = your SSH public key (one line, `ssh-ed25519 AAAA… you@laptop`), so
     `/start.sh` starts sshd. Nothing else; `RUNPOD_POD_ID` is set by RunPod.
   - **Container Start Command** (copy exactly):
     ```
     bash -c 'bash /workspace/vision-voice/scripts/pod_autostart.sh; exec /start.sh'
     ```
     On the very first start the repo is not there yet: `bash` prints "No such file" and `/start.sh` still runs,
     so SSH and the web terminal work as usual.
3. **Deploy**. Then **Connect → Web Terminal** (or `ssh root@<public IP> -p <mapped port>`, shown under Connect).
   You are root inside the pod; there is no sudo.

## 2. Read-only deploy key and clone

In the pod's terminal. The key lives on the volume disk (`/workspace/.deploy/`, outside the repo; `~/.ssh` is on
the container disk and would be lost at the next pod start):

```bash
mkdir -p /workspace/.deploy && chmod 700 /workspace/.deploy
ssh-keygen -t ed25519 -N "" -C "vision-voice serving pod (read-only)" -f /workspace/.deploy/github_ro
cat /workspace/.deploy/github_ro.pub
```

On GitHub: repository **lin0968/Jobs-assistant → Settings → Deploy keys → Add deploy key**: title
`serving pod`, paste the `.pub` line, **leave "Allow write access" unchecked** → Add key. This key can read only
this one repository and can never push.

GitHub's host key, pinned in a known_hosts file next to the key:

```bash
ssh-keyscan -t ed25519 github.com > /workspace/.deploy/known_hosts 2>/dev/null
ssh-keygen -lf /workspace/.deploy/known_hosts
#   must print SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU, the value GitHub publishes at
#   https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints
#   If it differs: stop, delete the file, and check again later.

export GIT_SSH_COMMAND="ssh -i /workspace/.deploy/github_ro -o IdentitiesOnly=yes -o UserKnownHostsFile=/workspace/.deploy/known_hosts -o StrictHostKeyChecking=yes"
git clone git@github.com:lin0968/Jobs-assistant.git /workspace/vision-voice
git -C /workspace/vision-voice config core.sshCommand "$GIT_SSH_COMMAND"
```

`core.sshCommand` is stored in the repo's `.git/config` on the volume disk, so `git pull` and
`deploy_update.sh` keep using the deploy key after every pod restart.

## 3. Setup (one command)

```bash
bash /workspace/vision-voice/scripts/setup_serving_pod.sh
```

It checks the GPU, the disk and the deploy key, writes `runpod.env` (`VV_PROFILE=small`, `VV_LOCAL_VENV=0`; not
in git; an existing one is kept), reads the driver's CUDA version and installs the matching package variant
(`scripts/setup_runpod.sh`: uv, Python 3.12, `.venv` from `requirements.lock.txt`; LibreOffice headless via apt,
writer/calc/impress `-nogui`, ~375 MB, MPL-2.0, for Office -> PDF conversion in the Documents library, skippable
with `VV_SKIP_LIBREOFFICE=1`, then only PDF/TXT/images can be uploaded), downloads the pinned models,
converts Breeze-ASR-26 to fp16, runs the **full selftest** under the small profile, and prints the next steps.
Duration: about **20–30 minutes**, mostly downloads (~20 GB packages, ~16 GB models incl. the Breeze original);
the selftest's first model start compiles GPU kernels once (~4 min). Re-running it skips finished steps.

## 4. Login users

`data/users.json` is not in git and is **not copied** from the development pod. Create the accounts on the
serving pod itself:

```bash
cd /workspace/vision-voice
bash scripts/add_web_user.sh                 # once per person: username, password (typed hidden, twice)
bash scripts/add_web_user.sh --list
```

The password is typed only into the serving pod's terminal (SSH or web terminal, both encrypted); only its bcrypt
hash is stored, in `data/users.json` (mode 0600; on this local disk the mode is really enforced, unlike on the
network volume). To keep the same logins as on the development pod, type the same passwords again: no hash file
travels anywhere. Remove a user: `bash scripts/add_web_user.sh --remove <name>` (ends that user's sessions at
once). The running app re-reads the file; no restart is needed.

## 5. Start, autostart, status, logs

```bash
bash scripts/start_runpod.sh start      # now (the start command does this at every pod start)
bash scripts/start_runpod.sh status     # supervisor, app, ready?, GPU memory, public URL
bash scripts/start_runpod.sh logs       # follow logs/app.log (Ctrl+C to leave)
bash scripts/start_runpod.sh restart | stop
```

- Ready about 1.5 min after the start (models load; no venv copy on this pod).
- **Autostart**: at every pod start the template's start command runs `scripts/pod_autostart.sh`, which launches
  the supervisor in the background and always returns at once, then hands over to the image's `/start.sh`
  (SSH, web terminal, keeps the container alive). A broken setup therefore never locks you out. Its log:
  `logs/autostart.log`. To keep the app off at the next pod start, add `VV_AUTOSTART=0` to `runpod.env`.
- The supervisor restarts a crashed app (pauses 10 s … 5 min) and gives up after 5 crashes in 10 minutes
  (`logs/app.log` then says so; fix, then `start_runpod.sh start`).
- Logs: `logs/app.log` (rotated at each start, 5 kept; timings, sizes and login events, never content,
  passwords or tokens), `logs/autostart.log`, `logs/deploy.log`, `logs/deploy_tests.log`.
- GPU: `nvidia-smi`. The app uses about **10.9 GB** of the 16 GB at rest, **11.4 GB** at peak (see "Memory").

## 6. Update

On the development pod: commit and `git push origin master` as usual. Then on the serving pod:

```bash
cd /workspace/vision-voice
bash scripts/deploy_update.sh --check   # what would be deployed
bash scripts/deploy_update.sh
```

It fetches `origin/master`, refuses local changes in the work tree, fast-forwards, runs the fast tests
(`selftest.sh --quick`, ~1 min, no GPU work), restarts the app and waits until it answers (up to 10 min).
- Tests fail → back to the previous commit; the running app is not touched.
- The new version does not start → back to the previous commit, restart, wait again.
- Every run adds a line to `logs/deploy.log` (`OK`, `ROLLBACK …`, `SKIPPED …`).

**Maintenance update.** If a commit changes `requirements.lock.txt` or the pinned models (revisions in
`vv/config.py`, `scripts/download_models.py`, `scripts/convert_breeze.py`), `deploy_update.sh` stops with exit
code 3 and prints these steps (app offline ~5–15 min; a package install cannot be rolled back cleanly):

```bash
bash scripts/start_runpod.sh stop
git merge --ff-only <commit it printed>
bash scripts/setup_serving_pod.sh
bash scripts/start_runpod.sh start
```

## 7. Memory (16 GB card)

`VV_PROFILE=small` (in `vv/config.py`, `PROFILES`) sets: fixed vLLM KV cache 512 MiB (default profile: 1 GiB),
max model length 4096 tokens (8192), prefill steps of at most 2048 tokens (lower activation peak), 2 parallel
sequences (4), vLLM GPU share cap 0.40, TTS threads 4 (8; the pod has 6 vCPU). Whisper large-v3-turbo and
Breeze-ASR-26 stay fp16. Any single value can be overridden in `runpod.env` (e.g. `VV_LLM_MAX_LEN=6144`). If memory
ever gets tight, `VV_TAIGI_COMPUTE=int8_float16` saves ~1.7 GB (accuracy for 台語 not yet compared).

**Measured on 2026-12-05** on the development pod, simulating the serving pod: L4 with a "ballast" process
holding 6.6 GB so that exactly 16.4 GB stayed free (the RTX 2000 Ada reports 16,380 MiB), the app pinned to
6 CPU cores (`taskset -c 0-5`), `VV_PROFILE=small`, scratch instance on port 7871, two rounds of four voice turns
with an image each (the selftest's HTTP turns):

| | small profile (16 GB) | default profile (L4, for comparison) |
|---|---|---|
| GPU memory at rest (after start) | **10.9 GB** (10,880 MiB) | 11.4 GB |
| GPU memory peak during turns | **11.4 GB** (11,410 MiB) | – |
| Headroom on a 16 GB card | **~4.9 GB** | – |
| App RAM (all processes) | 7.7 GB of 31 GB | – |
| Ready after start | 73–83 s (local disk) | ~77 s |

First audio after the end of speech (seconds; first round includes warm-up, second round warm):

| turn | round 1 | round 2 |
|---|---|---|
| 國語 (zh) | 2.22 | 1.65 |
| English | 2.31 | 1.68 |
| 台語 (Breeze-ASR-26) | 1.89 | 1.80 |
| auto (no language, English clip) | 1.44 | 1.31 |

So the 16 GB card is enough, with about 30 % of the card free. Not covered by the test: several users
talking at the same time (at most 2 parallel LLM sequences; the ASR models are shared).

## 8. Recovery: the host fails and the pod is lost

Without a network volume the pod and its volume disk live on one machine. If that host dies (or the pod is
terminated), everything on the pod is gone: venv, models, `runpod.env`, logs and **`data/users.json`**. The code
is safe on GitHub. Rebuild from scratch:

1. Section 1: deploy a new RTX 2000 Ada pod with the same template settings (or reuse the saved template).
2. Section 2: new deploy key (the old one sits on the lost disk). On GitHub, **delete the old `serving pod`
   deploy key** and add the new one.
3. Section 3: `setup_serving_pod.sh` (~20–30 min).
4. Section 4: recreate the users with `add_web_user.sh` (everyone gets the password they had, typed again, or a
   new one).
5. `bash scripts/start_runpod.sh start`; the new pod has a **new URL** (`https://<new POD_ID>-7870.proxy.runpod.net/`):
   send it to the users.

Total: about **30–45 minutes**, of which ~10 minutes of your own work (console, deploy key, users). Faster
next time: save the pod settings as a private template (**Templates → New Template**, or "Save as template" when
editing), so step 1 is a single click.

## 9. Pod lifecycle and cost

- **Stop the app** (`start_runpod.sh stop`): frees the GPU; the pod keeps billing.
- **Stop the pod** (console): GPU billing stops, the volume disk is kept (billed per GB while stopped). The pod is
  tied to its host machine: a stopped pod can only start again when a GPU on **that** machine is free, which
  may take a while. For an always-on service, do not stop it; restart it (Pods → ⋮ → Restart) when needed.
- **Restart the pod**: the container disk is reset; the volume disk keeps everything; the app comes back by
  itself (~1.5 min after the container is up).
- **Terminate the pod**: deletes the volume disk too (see section 8 to rebuild).
- Prices: https://www.runpod.io/pricing (RTX 2000 Ada, per hour; volume disk per GB and month).

## 10. Security notes

- Public entry points: the app on 7870 (own login: HttpOnly/Secure/SameSite=Strict cookie, rate limit, Origin
  check against this pod's proxy origin) and SSH on 22 (key only, from `PUBLIC_KEY`). No Jupyter.
  `setup_serving_pod.sh` warns if something answers on 8888.
- The deploy key is read-only and limited to one repository; the serving pod cannot push. Revoke it on GitHub at
  any time (Settings → Deploy keys).
- No secrets in the repo: `runpod.env` holds only non-secret settings; `data/users.json` (bcrypt hashes), logs
  and models are git-ignored and stay on the pod.
