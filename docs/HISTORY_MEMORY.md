# Conversation history, memory and content-free metrics

Modules: `vv/history.py`, `vv/memory.py`, `vv/metrics.py`, `vv/routes_history.py` (API and turn-path hooks),
`static/history_tabs.js` / `.css` (Conversations and Memory tabs). Server wiring: `docs/handoff/data-history.md`.

## Privacy (text shown to users; the tabs show a short version)

- **Conversation history is OFF by default.** Nothing is saved until you switch on "Keep my conversation history"
  in Settings → Conversations.
- **Text only.** The server never stores your voice or your photos/camera frames. If a turn included an image,
  only the marker `[image]` and your words are saved.
- **Kept 7, 30 or 90 days** (you choose; default 30). Older days are deleted automatically. A hard cap of 5 MB
  per user drops the oldest days first.
- **Only you can see it.** There is no admin page, no API and no command-line tool that shows another user's
  history or memory, including for the server operator. The files are stored on the server disk (not encrypted);
  whoever administers the machine could technically open them, as with any server-side file.
  Decision (2026-12-12): unencrypted storage at rest is accepted for now; per-user encryption may come later.
- You can open, continue, export, delete one conversation, or delete everything at any time.
- Music requests, memory commands and failed turns are not saved in the history.
- **Memory is explicit only.** The assistant only remembers what you ask it to ("remember …", 「記住…」) or what
  you add in the Memory tab. It never extracts facts from ordinary conversation. Memory has its own switch (off by
  default); at most 50 items of 200 characters each. "forget …" / 「忘記…」 deletes the closest match;
  "what do you remember?" / 「你記得我什麼？」 lists them.
- When memory is on, your items (newest first) are added to the assistant's instructions, capped at about 800
  tokens; older items beyond the cap are kept but not sent.

## Storage

Under the data dir (`vv.account.data_dir_for`: `VV_DATA_DIR`, else the folder of the users file):

| Path | Content |
|---|---|
| `history/<user>/settings.json` | `{"version":1,"enabled":false,"retention_days":30}` |
| `history/<user>/<yyyymmdd>.jsonl` | one line per message `{ts_utc, conv_id, role, text, lang}` (UTC day) |
| `history/<user>/.lock` | fcntl lock; every read/write of that user holds it |
| `memory/<user>.json` | `{"version":1,"enabled":false,"items":[{id,text,created_utc,source}]}` |
| `memory/<user>.json.lock` | fcntl lock |

Files are written 0600 (temp file + rename for rewrites, `O_APPEND` for new turns). A torn line is skipped on read.
A conversation is the turns between two "New chat" presses (`/api/reset` calls `reset_conv`); its id is kept on the
login session (`sess.conv_id`). User names are validated before any path is built.

## API (session required, always the logged-in user)

| Method and path | Purpose |
|---|---|
| `GET /api/history?limit=&before=&q=` | `{settings, conversations:[{id, started_utc, last_utc, first, turns}]}` |
| `GET /api/history/<conv_id>` | `{id, messages}` (404 if not yours) |
| `POST /api/history/<conv_id>/continue` | loads its last 6 turn pairs into the session; `{ok, turns}` |
| `DELETE /api/history/<conv_id>` / `DELETE /api/history` | delete one / all |
| `GET /api/history/export` | JSON download of your history |
| `POST /api/history/settings` | `{enabled?, retention_days? (7/30/90)}` |
| `GET /api/memory` | `{enabled, items, max_items, max_chars}` |
| `POST /api/memory` `{text}` / `PATCH /api/memory/<id>` `{text}` / `DELETE /api/memory/<id>` / `DELETE /api/memory` | CRUD |
| `POST /api/memory/settings` `{enabled}` | memory switch |
| `POST /api/metrics/wake` `{event: "detection"\|"stop"}` | content-free wake counters (below) |

## Retention pruning

`HistoryStore(data_dir).prune_all()` applies each user's retention and returns only a count. It runs when a user
changes the retention; the daily run belongs in the maintenance loop (handoff to S3). Backups must apply the same
retention (a backup older than 90 days must not contain history).

## Content-free metrics (`vv/metrics.py`)

Appended to the existing `turn:` log line: `asr_s` (speech recognition time), `tts_first_s` (first audio minus first
token, i.e. the TTS share), `audio_fmt` (webm/ogg/wav/mp4/aac/mp3/other/none, from magic bytes), `client`
(web/desktop/mobile from the User-Agent or an `X-VV-Client` header), `music` (0/1). No text, no user name.

Wake counters (in memory, per process, last 24 h): detections, quick stops (a `stop` within 2 s after a detection,
a likely false trigger) and the median time from detection to the next voice turn. Logged as
`wake: closed detections_1h=… quick_stops_1h=… …` when a `/api/wake` connection closes. The page reports a user
stop/cancel right after a wake (and in-browser detections, S9) with `POST /api/metrics/wake`.

## Backups (handoff to S3)

Include in the data backup: `data/history/` and `data/memory/` (exclude `*.lock`, `*.tmp`). Prune history in the
backup with the same retention, or keep backups no longer than 90 days.
