# Handoff: ops-deploy-fix (S1, safe deploys and health checks)

## What changed
- `scripts/deploy_update.sh`: the temp-copy path and app dir are passed as arguments, never as exported
  variables (the old `_VV_DEPLOY_COPY`/`VV_DEPLOY_APP` leaked into the test command, so a nested run acted on the
  live repo). Leaked markers in the environment are unset and ignored. `--app DIR` to deploy another checkout;
  without it only the script's own repo. After the restart: `GET http://127.0.0.1:$PORT/internal/smoke` must be
  200, else rollback (after a rollback to a version without the endpoint, 404 counts as OK).
- `scripts/start_runpod.sh`: pid files hold `pid starttime`; a pid is trusted only if its start time matches
  (legacy pid-only files: supervisor cmdline / app parent check). Unverified pids are never killed or reported as
  running; a held `run/supervisor.lock` also counts as running.
- `scripts/runpod_env.sh`: runpod.env is parsed with an allow-list (`VV_*` keys only), values literal, no eval.
- `scripts/setup_serving_pod.sh`: `VV_LOCAL_VENV=1` on network storage (fuse/mfs/nfs/ceph), 0 on a local disk;
  inside a pod (`RUNPOD_POD_ID` set) the selftest is skipped by default (`--selftest` forces it).
- `scripts/selftest.sh`: e2e refuses when :7870 answers OR the supervisor lock is held; e2e uses
  `start_runpod.sh _python`; fast tests (= the deploy gate) now include the JS unit tests (`node --test tests/js`,
  Playwright's bundled node), `tests/test_runpod_env.sh`, `tests/test_selftest_guard.sh`.
- `scripts/pod_autostart.sh`: logs every exit reason to `/tmp/vv-autostart.log` and `logs/autostart.log`;
  missing .venv -> detached background wait (up to 6 h, `VV_AUTOSTART_WAIT_S`); deploy key from
  `VV_DEPLOY_KEY_B64` or `/workspace/.deploy/github_ro` copied to `~/.ssh/vv_deploy_key` (mode 600).
- `vv/health.py` (new): `/healthz` (no session; `{"ok":true}` 200 / `{"ok":false}` 503) and `/internal/smoke`
  (direct loopback only; 403 with X-Forwarded-For / Forwarded / X-Real-IP; 4-token LLM + one-word TTS).
- `vv/limits.py` (new) + one `elif` in the server's header middleware: anonymous `/api/*` POSTs (except
  `/api/login`) get 401 before the body is parsed; Content-Length capped per path (login 8 KB, turn ~18.3 MB,
  others 256 KB), chunked bodies without length 411.
- `vv/server.py` (small hunks): router mount, `/robots.txt` (Disallow: /), headers nosniff, HSTS,
  X-Robots-Tag noindex, Referrer-Policy `no-referrer` everywhere except `/` (keeps
  `strict-origin-when-cross-origin`: the embedded YouTube player refuses to play without a referrer).
- `vv/auth.py`: /proc/mounts octal escapes decoded (`\043` -> `#`), so MooseFS (`mfs#...`) is detected.
- `tests/test_ui_v3_static.py`: the "no Referrer-Policy" assertion now checks `/` keeps
  strict-origin-when-cross-origin (needed because all other paths now send no-referrer).

## Notes for the integrator / other sessions
- server.py conflicts: the header middleware block (one `elif` + four header lines), two imports, and the
  router mount + `/robots.txt` right after the account router include. Keep them when merging S3/S4.
- `core.sshCommand` on the serving pod still points at `/workspace/.deploy/github_ro`; to use the
  mode-600 copy, change it to `-i ~/.ssh/vv_deploy_key` (operator step, not done by a script).
- `VV_TRUST_PROXY=1`: if uvicorn rewrites `client.host` from X-Forwarded-For, the smoke endpoint still refuses
  because the header itself is present.

## How to deploy this safely to the serving pod (first deploy with the fixed script)
The pod still has the OLD deploy_update.sh, which exports the leaky markers. During the first deploy the OLD
script runs (from its temp copy), but after the fast-forward the gate runs the NEW selftest and the NEW
`tests/test_deploy_update.sh`, which unsets the markers first, so the nested run cannot touch the live repo.
Still, do the first one by hand to be certain:

```bash
cd /workspace/vision-voice
bash scripts/start_runpod.sh status                      # note the running commit/app state
git fetch origin master && git log --oneline HEAD..FETCH_HEAD   # review what comes in
bash scripts/deploy_update.sh --check                    # must NOT say "packages or models change"
# 1. fast-forward and run the new gate WITHOUT the deploy script (the app keeps running)
git merge --ff-only FETCH_HEAD
bash scripts/selftest.sh --quick                         # needs SELFTEST PASSED (incl. JS tests); else:
#    git reset --hard ORIG_HEAD   (back to the previous commit; nothing was restarted)
# 2. restart (the new start_runpod.sh recognises the old pid-only files of the running supervisor)
bash scripts/start_runpod.sh restart
bash scripts/start_runpod.sh status                      # wait for "ready: yes" (~1.5 min)
curl -s http://127.0.0.1:7870/healthz                    # {"ok":true}
curl -s http://127.0.0.1:7870/internal/smoke             # {"ok":true,"llm_ms":..,"tts_ms":..}
curl -s -o /dev/null -w '%{http_code}\n' https://<RUNPOD_POD_ID>-7870.proxy.runpod.net/internal/smoke   # must be 403
#    if anything fails: git reset --hard ORIG_HEAD && bash scripts/start_runpod.sh restart
# 3. check runpod.env survived the allow-list (only VV_* lines are read; others are now ignored with a warning)
bash -c 'APP=$PWD; source scripts/runpod_env.sh; echo $VV_PROFILE $VV_LOCAL_VENV'
```
From then on `bash scripts/deploy_update.sh` is the normal path (gate, restart, smoke check, rollback).

## Deferred
- Running byte counter for streamed bodies (Content-Length cap + h11 covers normal clients); stopping audio
  decoding at the duration limit (still decoded first, then checked); TMPDIR on tmpfs.
- `setup_serving_pod.sh` has no automated test (needs GPU/nvidia-smi); the skip-default was checked by reading.
