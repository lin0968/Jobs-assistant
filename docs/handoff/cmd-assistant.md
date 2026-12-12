# Handoff: cmd-assistant (S10, assistant commands)

What this branch adds: `vv/commands/` (rules, catalogue, executors, Open-Meteo weather, per-user timer state),
`static/commands.js` (timer/stopwatch badge and alert in the page), tests (`tests/test_commands.py`,
`tests/js/commands.test.js`, blind set `tests/commands_data/commands_blind.json`) and `docs/COMMANDS.md`.
The hook into the turn path touches files this session does not own, so here are the exact patches.

## 1. vv/server.py (turn path) — `git apply` this

Why: commands are matched by rules **before** the music intent (so no LLM call is spent on "set a timer"), the
reply is a fixed spoken line through `a.say(...)` exactly like music, and the page gets a structured
`{"type":"command","kind":...,"action":...,"data":...,"say":...}` event before the text/audio events.
`commands.js` must be served with a session (PRIVATE_STATIC). `VV_COMMANDS=0` switches matching off.
Checked with `git apply --check` against master 540f17f.

```diff
--- a/vv/server.py
+++ b/vv/server.py
@@ -17,6 +17,7 @@
 import ipaddress
 import json
 import logging
+import os
 import time
 from contextlib import asynccontextmanager
 from pathlib import Path
@@ -30,6 +31,8 @@
 from .config import CONFIG
 from .images import ImageError, make_image_source
 from .llm import Turn
+from .commands import Executor as CommandExecutor, parse as parse_command
+from .commands.lists import ListStore
 from .music import MusicService, classify_music, clean_query, detect_music_intent, make_music_service, spoken_control, spoken_line
 from .pipeline import Assistant
 from .tts import has_chinese, to_wav_bytes
@@ -47,6 +50,7 @@
 PRIVATE_STATIC = {"app.js", "core.js", "music.js", "music.css", "sections.js", "sections.css", "wake.js",
                   "wake-worklet.js"}
 PRIVATE_STATIC |= {"panel.js", "panel.css", "devices.js", "clock.js"}  # settings-v4
+PRIVATE_STATIC |= {"commands.js"}  # assistant commands: timer/stopwatch badge and alert
 # Section modules (static/sections/): one file per section; integrations are added here later.
 SECTION_STATIC = {"cloud_camera.js", "cloud_drive.js", "documents.js", "smart_butler.js"}
 # Vendored voice-activity detection (static/vendor/, see LICENSES.md): session required, explicit MIME types
@@ -68,6 +72,8 @@
     limiter = RateLimiter(CONFIG.login_fail_limit, CONFIG.login_fail_window_s)
     music = MusicService(None)  # replaced at start: the YouTube provider when an API key is configured
     music_on = CONFIG.music_enabled  # VV_MUSIC=0: no music detection at all (no card, no search)
+    commands = CommandExecutor(lists=ListStore(data_dir_for(CONFIG.users_file)))  # vv/commands: timers, clock, calc, weather, lists
+    commands_on = os.environ.get("VV_COMMANDS", "1") == "1"  # VV_COMMANDS=0: no command matching at all
     wake = WakeSpotter()  # wake-word spotter (UI v4); loaded on the first /api/wake connection
     wake_conns = 0
     wake_users: dict[str, int] = {}
@@ -410,7 +416,7 @@
 
     async def events():
         t0 = time.perf_counter()
-        user_text, reply, intent = text, "", None
+        user_text, reply, intent, cmd = text, "", None, None
         try:
             if pcm is not None:
                 tr = await a.transcribe(pcm, lang or None)
@@ -424,8 +430,13 @@
                 # typed text: Chinese characters -> reply in Chinese, otherwise English
                 reply_lang = "zh" if has_chinese(text) else "en"
             music_lang = "en" if reply_lang == "en" else "zh"   # 台語 is answered in Mandarin
-            intent = await _music_intent(a, user_text) if S.music_on else None
-            if intent is not None and intent.kind == "control":
+            cmd = parse_command(user_text) if S.commands_on else None   # rules only, no LLM call
+            intent = None if cmd is not None else (await _music_intent(a, user_text) if S.music_on else None)
+            if cmd is not None:
+                result = await S.commands.run(cmd, music_lang, sess.user)
+                yield _line(result.to_event())
+                gen = a.say(result.say, music_lang, speak=want_audio, t0=t0)
+            elif intent is not None and intent.kind == "control":
                 say = spoken_control(intent.action, music_lang, music_active)
                 yield _line({"type": "music_control", "action": intent.action if music_active else "none", "say": say})
                 gen = a.say(say, music_lang, speak=want_audio, t0=t0)
@@ -446,8 +457,9 @@
                     reply = ev.text
                     tm = {k: round(v, 2) for k, v in ev.timings.items() if isinstance(v, float)}
                     yield _line({"type": "done", "text": reply, "timings": tm})
-                    log.info("turn: lang=%s voice=%s image=%s music=%s in_chars=%d out_chars=%d timings=%s",
+                    log.info("turn: lang=%s voice=%s image=%s music=%s command=%s in_chars=%d out_chars=%d timings=%s",
                              lang or "auto", pcm is not None, frame is not None, intent is not None,
+                             cmd.kind if cmd is not None else "-",
                              len(user_text), len(reply), tm)
         except asyncio.CancelledError:  # client went away
             raise
```

Notes:
- Order: the command rules are narrow (timers need "timer"/計時/倒數…, weather words skip "play"/播放/歌), so
  music requests are not taken; `tests/test_commands.py::test_not_commands` covers "play Yellow", 「下一首」, 「暫停」.
- `cmd` is set to None at the top of `events()` so the log line is safe on early returns.
- The weather call is server-side (Open-Meteo, no key, 10 min cache), so the page CSP needs no change.

## 2. static/index.html — load the page part

After the clock.js line:
```html
  <script src="/static/commands.js" defer></script><!-- assistant commands -->
```

## 3. static/app.js — carry out the action

Near the other page modules (after `const music = VVMusic.create({...})`):
```js
const cmdPage = self.VVCommands ? VVCommands.mount(document.body, () => I.getLang()) : null;
```
In the turn stream loop, next to `ev.type === "music_control"`:
```js
        } else if (ev.type === "command") {
          if (cmdPage && ev.action) cmdPage.apply(ev.action);   // timers/stopwatch; the spoken line follows as usual
```
CSS (style.css or panel.css, owner's choice):
```css
.vv-cmd-badge { position: fixed; right: 12px; bottom: 84px; padding: 6px 12px; border-radius: 16px;
  background: var(--card, #222); color: var(--fg, #fff); font-variant-numeric: tabular-nums; z-index: 20; }
.vv-cmd-badge.ringing { outline: 3px solid #e5484d; }
```

## 4. Suggested server test (tests/test_server_smoke.py or a new tests/test_commands_api.py)

With the fake assistant, POST `/api/turn` text="set a timer for 5 minutes" and assert the stream contains
`{"type":"command","kind":"timer_start","action":{"type":"timer","op":"start","seconds":300}}` and the
`done` text "Timer set for 5 minutes."; text="今天天氣如何" with `S.commands = Executor(weather=WeatherService(fetch=<canned>))`
so no network is used.

`data_dir_for` is already imported in server.py (settings-v4). Lists are stored in `<data dir>/lists/<user>.json`
(0600, file-locked); if S7 (data-history) adds a per-user data layout or a "delete my data" action, include
`lists/<user>.json` there.

## Not done / open
- Reminders are a per-user to-do list read out in the briefing; they do not fire at a time (timed alerts = timers,
  only while a page is open). Timed reminders would need a scheduler plus page/app notifications.
- Exchange rates (deferred), air quality (Open-Meteo air-quality API, not wired), LLM chooser for borderline
  phrasings (only rules today; the catalogue is ready for it), Spanish/Hindi phrasings (after S6).
- Location is fixed to Taipei (DEFAULT_PLACE in vv/commands/catalogue.py); a per-user setting would be the next step.
