# Settings panel v4: planned designs (not built yet)

The Conversations 對話紀錄 and Memory 記憶 tabs are placeholders ("Coming soon"). Today nothing is stored: the
conversation lives only in the login session's memory (text only, capped) and is dropped on logout, timeout or
"New chat". This file describes the intended design so it can be reviewed before any storage is added.

## Common rules
- Per user, on this server only, under `data/` (git-ignored), 0600 files, `fcntl.flock` around writes, atomic
  replace. Nothing goes to external services, nothing is written to logs except sizes/ids.
- Text only. Never images, audio or camera frames.
- Off by default; each feature has its own switch in the tab, with a plain explanation of what is kept and for how
  long. Turning a feature off deletes its stored data (with a confirmation).
- The user sees, exports (JSON / plain text) and deletes their own data; nobody else's. The owner can delete a
  user's data with a script (and removing a user with add_web_user.sh --remove also deletes it).
- The privacy text in the panel and README is updated in the same change that turns storage on.

## Conversations 對話紀錄
- Storage: `data/history/<user>/<yyyy-mm>.jsonl`, one line per turn `{ts_utc, conv_id, role, text, lang}`. A
  conversation = turns between two "New chat" presses (or a 30-minute gap).
- Opt-in switch "Keep my conversation history". Retention setting per user: 7 / 30 / 90 days (default 30); a daily
  cleanup in the server deletes older lines/files. A hard cap per user (e.g. 5 MB) drops the oldest first.
- Tab UI: list of conversations (date, first line, number of turns), search box, open one (read-only view),
  "Continue this conversation" (loads its last N turns into the session history), delete one, "Delete all".
- API (session required, per-user only): `GET /api/history?before=&limit=`, `GET /api/history/<conv_id>`,
  `DELETE /api/history/<conv_id>`, `DELETE /api/history`, `GET /api/history/export`, `POST /api/history/settings
  {enabled, retention_days}`.
- Music-only turns and errors are not stored. The current page's turns are still kept in memory as today when the
  switch is off.

## Memory 記憶
- Storage: `data/memory/<user>.json` `{"version": 1, "enabled": false, "items": [{id, text, created_utc,
  source: "command"|"manual"}]}`, max 50 items, each <= 200 characters.
- Opt-in switch "Let the assistant remember things I ask it to". When on, the items are added to the system prompt
  as a short "Things the user asked you to remember" list (bounded in tokens).
- Only explicit commands create items, detected by rules before the LLM (like the music intent):
  "remember that …", "please remember …", 「記住…」, 「幫我記得…」, 「你要記得…」. The assistant confirms what it
  saved ("OK, I'll remember that your daughter's name is Mei."). "Forget that …" / 「忘記…」 deletes the closest
  match after confirmation; "what do you remember about me?" / 「你記得我什麼？」 lists them.
- No automatic extraction of facts from ordinary conversation.
- Tab UI: list of items with edit and delete, "Add" (manual), "Delete all", and the switch.
- API: `GET /api/memory`, `POST /api/memory {text}`, `PATCH /api/memory/<id> {text}`, `DELETE /api/memory/<id>`,
  `DELETE /api/memory`, `POST /api/memory/settings {enabled}`.

## Open questions for the owner
- Default retention (30 days?) and whether the owner should be able to read users' histories (proposed: no).
- Should memory items also apply to 台語 turns (yes, proposed) and to the music classifier (no, proposed)?
