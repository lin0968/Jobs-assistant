# Settings panel v4 + clock: shared contracts between the parts

Working notes for branch `ui-v4-settings` (worktree `/workspace/vision-voice-settings`). A parallel branch
`ui-v4-handsfree` owns `static/app.js`, `static/core.js`, `static/style.css`, `static/index.html`, `vv/server.py`
and the CSP: edits to those files here are limited to a few clearly marked lines (`// settings-v4` /
`# settings-v4`), listed in docs/SETTINGS_V4_INTEGRATION.md. Everything else lives in new files.

## Environment
- Python: `.venv/bin/python` (symlink, read-only: never pip install). Fast tests: `.venv/bin/python -m pytest -q tests/`.
- Node: `NODE=/workspace/vision-voice/.venv/lib/python3.12/site-packages/playwright/driver/node`; `$NODE --test tests/js/`.
- Chromium: `PLAYWRIGHT_BROWSERS_PATH=/workspace/vision-voice-ui/.cache/ms-playwright`.
- Scratch server port **7873** only. Never 7870 (live), never 7871/7884 (others). Tests point VV_USERS_FILE at temp files.
- Never touch /workspace/vision-voice (master), other worktrees, the live app; never push; never read ~/.secrets.

## Server (Python)
### vv/clock.py
- `TZ = ZoneInfo("Asia/Taipei")`; `now_taipei(clock=None) -> datetime` (`clock` = optional callable returning an aware
  datetime, for tests; module-level `_now` hook replaceable in tests).
- `time_context(now=None) -> str`: one English sentence for the system prompt, e.g.
  `" Current date and time in Taiwan (Asia/Taipei, UTC+8): Tuesday, 8 December 2026, 09:15 (2026年12月8日 星期二 上午9:15). Use this when asked about the date, day of the week or time."`
- `vv/llm.py VisionLLM.build_prompt` appends `time_context()` to the system text on every call (server clock, never
  the browser). The music classifier prompt (`build_text_prompt`) is unchanged.

### vv/account.py (new) — `make_router(get_session, users, sessions, limiter, users_file) -> APIRouter`
All endpoints need a session (401 `{"error": ...}` otherwise); POSTs are JSON and already CSRF-checked by the
server's Origin middleware. Errors: `{"error": "<English. 中文>"}` with 400/401/403/413/429.
- `GET  /api/me` -> `{"user": "alice", "display_name": "Alice" | ""}`
- `POST /api/me/profile` `{"display_name": "..."}` -> `{"ok": true, "display_name": "..."}`. Trimmed, 0–40 chars,
  no control characters ("" clears it).
- `POST /api/me/password` `{"old": "...", "new": "...", "new2": "..."}` -> `{"ok": true}`. Rules = scripts/add_web_user.sh:
  new >= 10 characters, <= 72 bytes, new == new2, new != old; old verified with the same code path as login;
  wrong old -> 403 and counts as a failed login for the rate limiter key `user:<name>` (429 when blocked). bcrypt
  cost 12. The users file is rewritten atomically (temp + rename, 0600, timestamped backup like users_cli.py) under
  an exclusive `fcntl.flock` on `<users_file>.lock`. Other sessions of the same user are ended; the current one stays.
- `POST /api/report` `{"kind": "feedback"|"problem", "text": "...", "turns": [{"role": "user"|"assistant", "text": "..."}]}`
  -> `{"ok": true, "id": "<id>"}`. text 1–4000 chars; turns optional, at most 5, each text <= 2000 chars. Stored as
  `<data_dir>/reports/<UTC yyyymmdd-HHMMSS>-<user>-<6 hex>.json` (0600) with `{id, user, kind, text, turns,
  created_utc, user_agent (<=200 chars), page_lang}`; at most 20 reports per user per hour (429). Nothing else is
  stored; nothing is sent anywhere. `scripts/list_reports.py` prints them for the owner.
- Per-user profile: `<data_dir>/profiles.json` `{"version": 1, "users": {"alice": {"display_name": "Alice"}}}`,
  0600, atomic writes under `fcntl.flock` on `<data_dir>/profiles.json.lock`.
- `data_dir` = `VV_DATA_DIR` env, else the users file's directory (so tests with a temp VV_USERS_FILE are isolated).
- `/api/health` gains `"display_name"` (one line in server.py).

### vv/server.py (minimal, marked lines)
- `from .account import make_router` + `app.include_router(make_router(...))`.
- `PRIVATE_STATIC` += `panel.js`, `panel.css`, `devices.js`, `clock.js`.

## Page (JS) — all UMD like core.js (pure parts testable in Node), strings registered with `VVI18n.add`
- `static/clock.js` -> `window.VVClock`: `format(date, lang)` pure: en `"Tue 8 Dec 2026 09:15"`,
  zh `"2026年12月8日 星期二 09:15"`, always Asia/Taipei (`Intl.DateTimeFormat(..., {timeZone: "Asia/Taipei"})`),
  24-hour. `mount(headerEl, getLang)` inserts `<time id="vvClock" class="vv-clock">` into `.top` before
  `.spacer`, updates every 15 s and on `VVI18n.onChange`.
- `static/devices.js` -> `window.VVDevices`: prefs in localStorage key `vv.devices` `{micId, speakerId, volume (0–1),
  cameraId}`; `micConstraints(base)` returns base with `deviceId: {exact: micId}` when set; `attachContext(ctx)`
  -> returns a GainNode connected to ctx.destination with the chosen volume and calls `ctx.setSinkId(speakerId)`
  where supported; `setSink(mediaEl)`; `listInputs()/listOutputs()/listCameras()`; `sinkSupported()`;
  `testSound()` (short beep through the chosen output); level meter helpers.
- `static/panel.js` + `static/panel.css` -> `window.VVPanel`: turns the existing `<dialog id="settings">` into a tabbed
  panel at load time (no index.html changes beyond the script/link tags). The existing `#settingsForm` (wired by
  app.js) stays in the DOM and becomes the Settings tab, regrouped into sub-sections; other tabs are siblings
  outside the form with their own forms. Tabs (order): Settings 設定, Device 裝置, User 使用者, Conversations
  對話紀錄 (Coming soon), Memory 記憶 (Coming soon), Report 回報. `VVPanel.open(tab)`, `VVPanel.addSettingsGroup(el,
  after?)` (slot for wake words / voices / speed / reply length from ui-v4-handsfree). Header `#who` shows the display
  name. Phone: tabs become a horizontally scrolling strip; dialog full screen.
