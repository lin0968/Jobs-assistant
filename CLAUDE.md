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
- Local git repo only; never add a remote, never push.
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
