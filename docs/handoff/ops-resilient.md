# Handoff from S3 (branch ops-resilient) to the owners of S1's files

New S3 files: scripts/bootstrap_stub.sh, scripts/pod_bootstrap.sh, scripts/pod_maintenance.sh,
scripts/backup_data.sh, scripts/restore_backup.sh, deploy/github_known_hosts, docs/SERVING_TEMPLATE.md,
tests/test_pod_bootstrap.sh, tests/test_pod_maintenance.sh, tests/test_backup_restore.sh.
None of these edits S1's files; the hooks below connect them.

## 1. scripts/download_models.py: add `--check` (needed by pod_bootstrap.sh step 5)

Why: the bootstrap must verify models offline and only download when something is missing. Until this lands,
`download_models.py --check` exits 2 (argparse error), the bootstrap treats that as "missing" and runs the plain
download, which is idempotent (it skips present models), so nothing breaks — it is just not a pure check, and
it imports huggingface_hub/network paths for nothing.

Patch (in `main()`; `--check` = files present, no network, exit 0 ok / 1 missing):
```python
    ap.add_argument("--check", action="store_true",
                    help="only verify that the model files are present (offline); exit 1 if any is missing")
    a = ap.parse_args()
    if a.check:
        missing = []
        for k in ("llm", "asr"):
            if k in a.which and not present(*REQUIRED[k]):
                missing.append(k)
        if "tts" in a.which:
            missing += [n for n, (_, _, t) in TTS.items()
                        if not ((t / "tokens.txt").is_file() and (t / "model.onnx").is_file())]
        if "kws" in a.which and not ((CONFIG.kws_path / "tokens.txt").is_file()
                                     and (CONFIG.kws_path / "en.phone").is_file()):
            missing.append("kws")
        print("models: all present" if not missing else "models missing: " + ", ".join(missing))
        raise SystemExit(1 if missing else 0)
```
(sha256 is only known for the tarballs, not for the extracted files, so the check is presence-based, like
`present()` today. A test with a temp CONFIG path is advisable.)

## 2. scripts/pod_autostart.sh: delegate to pod_bootstrap.sh — APPLIED (integrate-dec12; tested in tests/test_deploy_update.sh)

Why: pods still started with the old start command (`bash .../pod_autostart.sh; exec /start.sh`) should get the
self-healing start too. Replace the `else` branch (the `timeout 60 bash start_runpod.sh start` line) with:
```bash
  elif [[ -f "$APP/scripts/pod_bootstrap.sh" && "${VV_BOOTSTRAP:-1}" != 0 ]]; then
    # Self-healing start (repair, start, wait for ready, maintenance loop); detached, so the pod start never waits.
    setsid bash "$APP/scripts/pod_bootstrap.sh" >> "$LOGDIR/autostart.log" 2>&1 < /dev/null &
    echo "  handed over to pod_bootstrap.sh (progress: run/bootstrap.json)"
  else
```
and keep the old `timeout 60 ... start` as the final `else`. Note: the existing ".venv missing -> do nothing"
branch must come AFTER the bootstrap branch (the bootstrap installs the venv), i.e. order:
VV_AUTOSTART=0 -> bootstrap present -> .venv missing -> old start. tests/test_deploy_update.sh's autostart cases
need `VV_BOOTSTRAP=0` (or VV_APP_CMD-aware equivalents) to keep testing the old path.

## 3. scripts/start_runpod.sh `status`: show bootstrap, maintenance and backup state — APPLIED (integrate-dec12; tested in tests/test_start_runpod.sh)

Why: plan 01 §3.3. Append to the status output (before the `log:` line):
```bash
  [[ -f "$RUN/bootstrap.json" ]] && echo "bootstrap:  $(sed -n 's/.*"phase": "\([a-z_]*\)".*"message": "\(.*\)"}/\1 \2/p' "$RUN/bootstrap.json")"
  mp="$(cat "$RUN/maintenance.pid" 2>/dev/null)"
  if [[ -n "$mp" ]] && kill -0 "$mp" 2>/dev/null; then echo "maintenance: running (pid $mp)"; else echo "maintenance: not running"; fi
  echo "last backup: $(cat "$RUN/last_backup" 2>/dev/null || echo never)"
```

## 4. scripts/selftest.sh: run the new shell tests with the fast tests — APPLIED (integrate-dec12)

After the `supervisor (start_runpod.sh)` line:
```bash
run_check "pod bootstrap / stub" bash tests/test_pod_bootstrap.sh
run_check "maintenance loop" bash tests/test_pod_maintenance.sh
run_check "backup / restore" bash tests/test_backup_restore.sh
```
(all use temp dirs only; test_pod_bootstrap.sh uses port 7875 — the integrator may want a port outside the
live range assignment, e.g. 17891, once the parallel sessions are over: change `PORT=` at its top.)

## 5. scripts/deploy_update.sh (optional): backup before every deploy — NOT APPLIED (deploy_update.sh outside this integration's file set)

Before the fast-forward:
```bash
bash scripts/backup_data.sh >/dev/null 2>&1 || echo "warning: pre-deploy backup failed"
```
Cheap (~KB) and gives a restore point if a deploy changes data formats.

Also applied (user decision, integrate-dec12): pod_bootstrap.sh calls `setup_serving_pod.sh --skip-selftest`
(not `setup_runpod.sh --skip-selftest`) when the venv is missing or stale.

## Deferred (not built in this hour)

- Auto-deploy from `production` in pod_maintenance.sh (10-min check, deploy window via `run/last_turn` written by
  the server on each turn — a hook in vv/server.py will be needed — hold file, bad-commit list, rewind,
  MAINTENANCE-NEEDED for lock/model changes).
- Age-encrypted off-site backup push to `Jobs-assistant-backup` (`VV_BACKUP_KEY_B64`, `deploy/backup_age_pubkey.txt`,
  restore of `.tgz.age` with the private key on stdin). `age` is not installed on the pod image: needs a decision
  (static binary in the repo vs. download in setup).
- `scripts/release.sh` (dev pod).
- `uv cache prune` after setup and the daily `du -s /workspace` > 85 % warning.
