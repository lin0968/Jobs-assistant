# Settings panel v4 + clock: integration note (merge with ui-v4-handsfree)

Everything is in new files. The shared files have only the lines below, each marked `settings-v4`.
For the merge: keep the ui-v4-handsfree version of each shared file, then re-apply these lines.

## New files (no conflicts expected)
- Server: `vv/clock.py` (Taipei date/time sentence), `vv/account.py` (router: `/api/me`, `/api/me/profile`,
  `/api/me/password`, `/api/report`), `vv/userfile.py` (users-file helpers: lock, atomic write, password rules),
  `scripts/list_reports.py` (owner reads the reports).
- Page: `static/clock.js` (VVClock), `static/devices.js` (VVDevices), `static/panel.js` (VVPanel), `static/panel.css`.
- Tests: `tests/test_clock.py`, `tests/test_account_api.py`, `tests/js/{clock,devices,panel}.test.js`,
  `tests/test_settings_v4_browser.py` + `scripts/settings_v4_screens.py` (port 7873, fake models, temp users/data).
- Docs: `docs/SETTINGS_V4_CONTRACTS.md` (API shapes), `docs/SETTINGS_V4_PLANNED.md` (Conversations/Memory design).

## vv/server.py (4 places)
```python
from .account import data_dir_for, get_display_name, make_router  # settings-v4
PRIVATE_STATIC |= {"panel.js", "panel.css", "devices.js", "clock.js"}  # settings-v4   (after PRIVATE_STATIC)
# settings-v4: account endpoints (vv/account.py); stores are looked up per request (tests swap them).
app.include_router(make_router(require_session, lambda: S.users, lambda: S.sessions, lambda: S.limiter,
                               lambda: S.users.path))                                   # (after require_session)
# /api/health return dict gains:
            "display_name": get_display_name(s.user, data_dir_for(S.users.path))}  # settings-v4
```
CSP: **no change needed** (all same-origin scripts/styles; no inline styles; getUserMedia/enumerateDevices/
setSinkId need no CSP entry). Permissions-Policy already allows camera and microphone for self. If ui-v4-handsfree
adds a `speaker-selection` policy, it must allow `self` for the speaker choice.

## static/panel.css
On small phones (<= 480 px) `.top h1` is hidden; the clock stays.

## static/index.html (4 lines)
```html
<link rel="stylesheet" href="/static/panel.css"><!-- settings-v4 -->      after music.css
<script src="/static/clock.js" defer></script><!-- settings-v4 -->        before app.js
<script src="/static/devices.js" defer></script><!-- settings-v4 -->
<script src="/static/panel.js" defer></script><!-- settings-v4 -->
```
panel.js transforms `<dialog id="settings">` at load: `#settingsForm` keeps its field names (app.js unchanged) and
becomes the Settings tab, regrouped into Language / Listening / Replies & voice / Music / Camera. If ui-v4-handsfree
adds fieldsets (wake words, voices, speed, reply length) to `#settingsForm`, they appear in the Settings tab; to
place them in a group, give the fieldset `data-vv-group="listening"` or `"voice"` (empty slots `#vvSlotWake`,
`#vvSlotVoice`), or call `VVPanel.addSettingsGroup(fieldset, afterEl)`. A group with only empty slots is hidden
and reappears when a fieldset lands in it. New fields stay inside `#settingsForm`, so
app.js's `input` listener sees them.

## static/app.js (2 lines)
```js
// mic start (getUserMedia): chosen microphone
navigator.mediaDevices.getUserMedia(window.VVDevices ? VVDevices.micConstraints(MIC_CONSTRAINTS) : MIC_CONSTRAINTS)
// playback chain end: chosen speaker (AudioContext.setSinkId where supported) + volume
st.analyser.connect(window.VVDevices ? VVDevices.attachContext(st.audioCtx) : st.audioCtx.destination)
```
If ui-v4-handsfree renames these, apply the same wrapping to its mic `getUserMedia` call and to the node that
connects to `audioCtx.destination`. `#who` needs no app.js change (panel.js keeps it on the display name).
Wake-word listening (if it opens its own mic stream) should also use `VVDevices.micConstraints(...)`.

## vv/llm.py (1 line)
`build_prompt`: `system = SYSTEM_PROMPT + LANGUAGE_HINT.get(...) + time_context()` (from `.clock`).
`tests/test_language.py` freezes `vv.clock._now` and expects `+ time_context()`; ui-v4-handsfree prompt changes must
keep `time_context()` at the end of the system text.

## Data and privacy
- `data/profiles.json` (display names), `data/reports/*.json` (feedback/problem reports), both 0600, under
  `data/` (git-ignored), or `$VV_DATA_DIR`. Users file lock: `data/users.json.lock`.
- Nothing is sent to external services. Logs: user names, ids, sizes only.
- Read reports: `.venv/bin/python -I scripts/list_reports.py [--user NAME] [--since 2026-12-01] [--json]`.
- The serving pod needs no setup step: `data/` exists already; `profiles.json` and `reports/` are created on first use.

## static/i18n.js (2 strings)
`set.privacy` and `footer.privacy` now mention that display names and reports are kept on this server only and
say "no audio, images or conversations" instead of "nothing is stored".
