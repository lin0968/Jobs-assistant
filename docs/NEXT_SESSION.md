# Next session: handover (written 2026-12-01)

## Current state

**Server (RunPod pod, NVIDIA L4 24 GB, EU-RO-1)**
- Live: `scripts/start_runpod.sh` (supervisor), public URL `https://mwfah3s79bjfuo-7870.proxy.runpod.net/`.
  Restarted 2026-12-01 02:57 UTC from a shell (not by Claude), now **running from the fast-start copy**
  (`/root/.vv-local`): models loaded in **77 s** (was 603 s from the volume). GPU ~11.4 GB for the app.
- Repo `/workspace/vision-voice` (network volume), branch `master`, local git only.

**Done today (all committed)**

| Commit | What |
|---|---|
| `c82fc84` | `add_web_user.sh`: root allowed inside a RunPod pod (`RUNPOD_POD_ID`); tests for the root guard |
| `d1957f1` | Network volume ignores chmod: one honest warning in the app, explained in `docs/RUNPOD.md`; Jupyter (8888) checked: token required; remove the port when unused |
| `6593b10` | Fast start: the app runs from a copy of `.venv` on the container disk (`scripts/local_venv.py`, `/root/.vv-local`), falls back to the volume; supervisor test fixed |
| `2f92e26` | Windows desktop app (`desktop/`, Electron 45.3.3) and per-user installer built on Linux without Wine |
| (this commit) | Real-Windows test recorded; this handover |

**Desktop app**
- Installer: `dist/VisionVoice-Setup-0.1.0.exe` (108,248,639 bytes; sha256
  `4f93a02962c63fe3fdae641356eaf319197315aca224488a5d5e0d5b496440d2`; unsigned; not in git).
- **Tested on real Windows by the user: install, login, voice with camera, logout all work.**
- Build: `bash desktop/scripts/build.sh [dist|test|e2e|all]`; docs: `docs/DESKTOP_APP.md`.
- Tests: unit 9/9, end-to-end 5/5, installer checks 19/19.

## Open items (carry over)

1. Task 0c is closed: the live restart at 02:57 UTC measured 77 s with the copy vs 603 s before (recorded in
   `docs/RUNPOD.md`). Still unmeasured: the first start after a **pod** restart (copy ~2.5 min + ~77 s).
2. After a **pod restart** the container disk is reset: the venv copy is remade automatically at the next app
   start (~2.5 min extra once); the apt packages for the desktop e2e tests (xvfb, Electron libraries) and
   `/root/.vv-desktop-build` are gone (rebuild ~2 min; apt list in `docs/DESKTOP_APP.md`).
3. Desktop app, not yet checked on Windows: login kept after an app restart, microphone-blocked warning,
   external links, settings screen, uninstall. Placeholders (name, icon) still to replace:
   `desktop/app.config.json`, `desktop/build/icon.ico` + `icon.png`.
4. The default server in the app is this pod's address; with a new pod, change it in the app's Settings or
   rebuild with a new `defaultServer`.
5. Older open items: Phase 5 README; 台語 accuracy once recordings are in `data/taigi_clips/`.
   `README.md` "Status" and `CLAUDE.md` "Current status" still describe the 2026-11-28 state.

## Next step: Task 2, server on/off control

The user gives the brief tomorrow. Nothing has been planned or built yet. Per the project rules: read the
brief, propose a plan, and wait for the user's OK before building. Relevant facts for planning:

- Today the app is started/stopped only from a shell in the pod (`scripts/start_runpod.sh start|stop|status`);
  it does not start by itself when the pod starts.
- GPU billing continues while the pod runs, even with the app stopped; only stopping the pod (RunPod
  console/API) stops GPU billing. Anything using the RunPod API needs an API key (secrets only in the
  environment or user-created files outside the repo; never read `~/.secrets`).
- The desktop app already shows "The assistant is offline" with automatic retry while the server is down or
  starting.
- Ask before anything that costs money, creates external accounts, or restarts/stops the live service.
