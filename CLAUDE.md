# CLAUDE.md — vision-voice

Voice + vision assistant on a web page (Qwen3.5-2B, speech in, speech out, camera/photo input).

## Hard rules
- This project is separate. Never touch `~/grade9-tutor`, `~/localchat`, their services
  (`grade9-chat`, `localchat-llm`) or their Caddy blocks. Reading `/etc/caddy/Caddyfile` to copy the
  header style is fine; editing it is not done by Claude.
- Never run `sudo`. Print the exact sudo commands for the user to run instead.
- Never read `~/.secrets` (or any file inside it).
- No secrets in files or in git: passwords, hashes, tokens and keys live only in the environment or in
  files outside the repo that the user creates. Use placeholders in examples.
- Git remote: origin = private GitHub repo (set up by the user). Push to origin master only from the development
  pod and only when the user asks; the serving pod has a read-only deploy key and never pushes.
- All messages, code comments, commit messages and docs are in English.
- Plan first and wait for the user's OK before implementing a phase.
- Ask before any download over 1 GB and before long GPU runs (more than a few minutes).

## Privacy defaults
- No image or audio storage by default: only the current frame and the current utterance are kept in memory.
- The GPU is shared with `grade9-chat`: keep this app's GPU memory bounded (see config).

## Current status (save point 2026-11-28)
See README.md "Status". Live: vision-voice.service (in-app login, 台語 enabled), Caddy vision block without
basic_auth. Next: Phase 5 README; 台語 accuracy once the user adds recordings to data/taigi_clips/.
Testing rule: real-model/browser tests only against a scratch instance (port 7871, reduced memory env vars),
never the live service; tests must point VV_USERS_FILE at a temp file.

## RunPod (Task V2)
- Target pod: EU-RO-1, RTX A4500 20 GB (or L4 / RTX 4090), network volume at /workspace, project at
  /workspace/vision-voice, HTTPS via https://<RUNPOD_POD_ID>-7870.proxy.runpod.net. See docs/RUNPOD.md.
- In the pod you are root: there is no sudo to avoid, but the same care applies (ask before destructive or
  outward-facing actions). There is no systemd: the app runs under scripts/start_runpod.sh (supervisor).
- The rules above about ~/grade9-tutor, ~/localchat and Caddy concern the Google Cloud VM only.
- Keep all caches under /workspace/vision-voice (scripts/runpod_env.sh); the container disk is reset on pod start.
- GPU budget on the pod: the app ~11.5 GB of 20 GB; the scratch-instance testing rule still applies: stop the
  app (start_runpod.sh stop) before scripts/selftest.sh, or use --quick.

## Serving pod (Task V3)
- Always-on RunPod RTX 2000 Ada 16 GB, no network volume (local volume disk at /workspace), ports 7870 HTTP + 22
  TCP only (no Jupyter). It only serves; development and training stay on the development pod. See docs/SERVING_POD.md.
- VV_PROFILE=small (vv/config.py PROFILES) in its runpod.env; the default profile (L4 behaviour) must stay unchanged.
- Setup: scripts/setup_serving_pod.sh; autostart: template start command -> scripts/pod_autostart.sh, then /start.sh;
  updates: scripts/deploy_update.sh (fast-forward, fast tests, restart, rollback). Users are created on the pod with
  add_web_user.sh; users.json is never copied or committed.
