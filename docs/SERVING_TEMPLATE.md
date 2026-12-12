# Serving pod on a network volume: template, secrets, self-healing start, backups

Target design from plan 01 §2, §3, §6. It replaces the single-host volume disk of docs/SERVING_POD.md with a
network volume, so a new pod on any free GPU in EU-RO-1 comes up by itself. Status: scripts and tests are done
(`scripts/bootstrap_stub.sh`, `scripts/pod_bootstrap.sh`, `scripts/pod_maintenance.sh`, `scripts/backup_data.sh`,
`scripts/restore_backup.sh`); auto-deploy, encrypted off-site backups and `release.sh` are **not built yet** (see
"Not yet" at the end).

## 1. Network volume

Storage → Network Volumes → New:
- Data centre **EU-RO-1**, name **`vv-serving`**, size **60 GB** (venv ~11 GB, models ~9.4 GB, caches; headroom).
- A pod with a network volume can only be terminated, not stopped. Every new pod has a **new pod ID**, so the
  public URL `https://<POD_ID>-7870.proxy.runpod.net/` changes until address publishing (plan 01 §4) exists.

## 2. RunPod Secrets (Settings → Secrets)

| Secret | Content |
|---|---|
| `vv_deploy_key` | the existing **read-only** deploy key of `lin0968/Jobs-assistant`, base64 on one line: `base64 -w0 <private key file>` |
| `vv_youtube_key` | the YouTube Data API key |
| `vv_backup_key` | later (off-site backups, not built yet): a write deploy key for the backup repo only |

Secrets reach the pod as environment variables, so they never sit on the shared volume.

## 3. Template (Templates → New)

- **Image:** the same image as the current pod (Pod → Edit shows it), with its exact tag; never `latest`.
- **Container disk:** 30 GB (the local venv copy needs ~11 GB; it is reset on every start).
- **Volume:** none in the template; attach `vv-serving` when deploying, mount path **`/workspace`**.
- **HTTP ports:** `7870` only (remove 8888). **TCP ports:** `22`.
- **Do not set `JUPYTER_PASSWORD`** and untick "Start Jupyter".
- **Environment variables:**
  ```
  VV_PROFILE=small
  VV_LOCAL_VENV=1
  VV_AUTOSTART=1
  VV_DEPLOY_BRANCH=production
  PUBLIC_KEY=<your ssh public key>
  VV_DEPLOY_KEY_B64={{ RUNPOD_SECRET_vv_deploy_key }}
  VV_YOUTUBE_API_KEY={{ RUNPOD_SECRET_vv_youtube_key }}
  ```
  (`VV_AUTODEPLOY` and `VV_BACKUP_KEY_B64` come with the later auto-deploy / off-site backup work.)
- **Container start command:** the stub `scripts/bootstrap_stub.sh`, inlined as base64 (the repo may not exist
  yet on an empty volume, so the stub cannot be read from it). Generate the exact command on the dev pod:
  ```
  printf "bash -c 'echo %s | base64 -d > /tmp/vv-stub.sh; bash /tmp/vv-stub.sh; exec /start.sh'\n" \
    "$(base64 -w0 scripts/bootstrap_stub.sh)"
  ```
  and paste the output (about 2.8 KB) into the field. Regenerate it whenever `bootstrap_stub.sh` changes. If
  the console rejects the length, use the short form below instead and accept that an empty volume needs one
  manual `git clone`:
  ```
  bash -c 'bash /workspace/vision-voice/scripts/bootstrap_stub.sh; exec /start.sh'
  ```

## 4. What happens at every pod start

1. The stub returns at once (so `/start.sh`, SSH and the web terminal always come up) and continues in the
   background: waits up to 6 h for `/workspace` to be mounted and writable, writes the deploy key to
   `/root/.ssh/github_ro` (0600) with the pinned GitHub host keys (`deploy/github_known_hosts`,
   `StrictHostKeyChecking=yes`), clones `VV_DEPLOY_BRANCH` if `/workspace/vision-voice` is missing, then runs
   `scripts/pod_bootstrap.sh` detached.
2. `pod_bootstrap.sh` (single instance via `flock /tmp/vv-autostart.lock`) repeats the idempotent checks, then:
   - runs `setup_serving_pod.sh --skip-selftest` (runpod.env defaults such as `VV_PROFILE=small`, then
     `setup_runpod.sh`) when `.venv` is missing or `.venv/.vv-installed` does not match
     `requirements.lock.txt` (20–40 min on a fresh volume);
   - runs `download_models.py --check` and downloads missing models (up to ~9.4 GB, unattended; the "ask before
     >1 GB" rule is for Claude sessions, not for the pod);
   - restores `data/users.json` from the newest `/workspace/backups/vv-data-*.tgz` when it is missing or empty
     (`RESTORED users.json from …` in the log), or logs a loud WARNING when there is no backup;
   - starts the app (`start_runpod.sh start`), waits up to 10 min for `/login`, then starts the maintenance loop.
3. Progress: `run/bootstrap.json` (`phase` = `repo`, `installing`, `models`, `users`, `starting`, `ready`,
   `stopped` or `error`, plus `commit`, `pod`, `message`). Logs: `/tmp/vv-autostart.log` and
   `logs/autostart.log`. Every exit path writes its reason.
4. `VV_AUTOSTART=0` (template or `runpod.env`): the repair steps still run, the app is not started.

## 5. Maintenance loop and backups

`scripts/pod_maintenance.sh loop` (started by the bootstrap; RunPod has no cron), one pass per hour:
- **Log size cap:** every `logs/*.log` above 20 MB is copied to `.1` and truncated; 5 old files are kept.
- **Daily backup** at or after 19:00 UTC (03:00 Taipei): `scripts/backup_data.sh` writes
  `/workspace/backups/vv-data-YYYYMMDD.tgz` (`data/` and `runpod.env`, mode 0600, folder 0700) and keeps 14.
  Last success: `run/last_backup`; failures appear as `BACKUP FAILED` in `logs/maintenance.log`.
- Turn it off with `VV_MAINTENANCE=0`.

This local copy protects against mistakes (a broken users file), **not** against losing the volume.

Restore by hand (stop the app first):
```
bash scripts/start_runpod.sh stop
bash scripts/restore_backup.sh latest            # lists the archive; refuses if data/ exists
bash scripts/restore_backup.sh latest --force    # current data/ and runpod.env are kept as *.before-restore-<time>
bash scripts/start_runpod.sh start
```

## 6. Migration from the current serving pod (operator, one time)

1. On the old pod: `bash scripts/backup_data.sh --dest /root/vv-backup` and copy the archive to your PC
   (`scp -P <port> root@<ip>:/root/vv-backup/vv-data-*.tgz .`).
2. Create the volume, secrets and template above; make sure branch `production` exists on GitHub
   (until `release.sh` exists: `git push origin master:production` from the dev pod).
3. Deploy one pod from the template in EU-RO-1 with `vv-serving` attached. The first start builds everything
   (~30–40 min); watch `tail -f /tmp/vv-autostart.log` and `cat /workspace/vision-voice/run/bootstrap.json`.
4. Copy the archive to `/workspace/backups/` on the new pod, then
   `bash scripts/restore_backup.sh latest --force` and `bash scripts/start_runpod.sh restart`
   (or put it there before step 3's bootstrap reaches the users step: then it restores `users.json` itself).
5. Log in through the new URL, check a voice turn, update the desktop app / bookmarks with the new pod ID,
   then terminate the old pod.

## 7. GPU fallbacks

Deploy on **RTX 2000 Ada**; if none is free, any ≥16 GB card in EU-RO-1 (RTX A4000, A4500, L4, RTX 4090).
`VV_PROFILE=small` fits all of them. CUDA 13 hosts preferred (see docs/SERVING_POD.md for the 12.9 fallback).

## Not yet (deferred)

- Auto-deploy from branch `production` (10-min check, deploy window via `run/last_turn`, hold file, bad-commit
  list, rewind, MAINTENANCE-NEEDED for lock/model changes).
- Age-encrypted off-site backup to the private repo `Jobs-assistant-backup` (`VV_BACKUP_KEY_B64`,
  `deploy/backup_age_pubkey.txt`), and restore of `.tgz.age` files.
- `scripts/release.sh` (dev pod: fast-forward `production` to `master` after tests).
- `uv cache prune` after setup and the daily `du -s /workspace` warning (plan 01 §3.5).
