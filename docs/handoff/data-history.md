# Handoff: data-history (S7) — patches for files owned by other sessions

All new modules are committed on this branch. The changes below touch shared files, so they are NOT applied here.

## 1. vv/server.py, vv/pipeline.py, vv/llm.py — exact patch

`docs/handoff/data-history.patch` (`git apply docs/handoff/data-history.patch` on top of master 540f17f).
It was applied and tested on this branch, then reverted:
`tests/test_history_integration.py` (3 tests, skipped until the patch is in) plus the fast suite pass with it.

What it does:
- server.py: imports; mounts `make_history_router(require_session, lambda: data_dir_for(S.users.path))` after the
  account router; `/api/reset` calls `reset_conv(s)` (New chat = new stored conversation).
- `/api/turn`: explicit memory commands are answered before the music intent (`memory_command_reply` → `a.say`);
  the capped memory block is passed to `a.reply(..., memory=block)` only when non-empty (so fakes without the
  kwarg still work); after a finished non-music, non-memory turn `record_turn(...)` stores it when the user opted in
  (`[image]` marker for image turns); the `turn:` log line gets
  `asr_s= tts_first_s= audio_fmt= client= music=` (content-free).
- `/api/wake`: `WAKE.detection(id(s))` per detection; `wake: closed detections_1h=…` log line on close.
- pipeline.py `reply(..., memory="")` → `llm.stream(..., memory=...)`; llm.py `stream`/`build_prompt` take
  `memory=""` and append it to the system prompt. **S8 (llm-backend)** edits llm.py too: if the backend switch moves
  `build_prompt`, keep the `memory` parameter on whichever backend builds the system prompt.
- Conflict risk: S10 (assistant commands) likely also inserts a rule-based branch before `_music_intent` in
  `/api/turn`; order proposed: memory command → assistant commands → music → LLM.

## 2. UI wiring (static/panel.js owned by S5/settings, static/index.html, vv/server.py)

(a) `static/index.html`: after the panel.css link add
`<link rel="stylesheet" href="/static/history_tabs.css">`, and before `<script src="/static/panel.js" defer>` add
`<script src="/static/history_tabs.js" defer></script>`.

(b) `static/panel.js` (~line 258), replace
```js
    buildSoon(S.panes.conversations, "vvp.conv.note");
    buildSoon(S.panes.memory, "vvp.mem.note");
```
with
```js
    const HT = typeof window !== "undefined" ? window.VVHistoryTabs : null;
    if (HT && HT.mountConversations && HT.mountMemory) {
      const mountHistory = () => { HT.mountConversations(S.panes.conversations, lang()); HT.mountMemory(S.panes.memory, lang()); };
      mountHistory();
      S.langRenders.push(mountHistory);   // rebuild in the new interface language
    } else {
      buildSoon(S.panes.conversations, "vvp.conv.note");
      buildSoon(S.panes.memory, "vvp.mem.note");
    }
```

(c) `vv/server.py` after the `PRIVATE_STATIC |= …` settings-v4 line:
`PRIVATE_STATIC |= {"history_tabs.js", "history_tabs.css"}  # data-history`

(d) `static/app.js` (optional): on `window` event `vv-history-continue` reload the visible chat (the session history
was replaced server-side); after a wake detection that the user cancels/stops within 2 s, send
`fetch("/api/metrics/wake", {method:"POST", headers:{"Content-Type":"application/json"}, body:'{"event":"stop"}'})`.
S9 (in-browser wake): post `{"event":"detection"}` for detections made in the browser.
The privacy line `vvp.privacy` in panel.js could add: "Conversation history and memory are off unless you turn
them on; see the Conversations and Memory tabs."

## 3. S3 (backups, maintenance loop) — APPLIED (integrate-dec12: backup_data.sh skips *.lock/*.tmp and covers data/history, memory, lists;
pod_maintenance.sh `prune` runs daily, failures logged, not fatal; keep 14 archives < 90 days)

- Backup list: add `data/history/` and `data/memory/` (exclude `*.lock`, `*.tmp`). Do not keep backups containing
  history for longer than 90 days.
- Daily maintenance: `.venv/bin/python -c "from vv.account import data_dir_for; from vv.history import HistoryStore; import os; print(HistoryStore(data_dir_for(os.environ.get('VV_USERS_FILE','data/users.json'))).prune_all())"`
  (prints only a count; never content).

## 4. S4 (security)

No endpoint takes a user name; tests assert this (`tests/test_routes_history.py::test_no_route_takes_a_user_name`).
Mutating routes go through the existing same-origin middleware.
