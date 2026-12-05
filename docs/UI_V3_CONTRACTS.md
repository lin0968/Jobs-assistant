# UI v3: shared contracts between the parts

Working notes for the UI v3 build (branch `ui-v3`). Each part owns its own files; these are the interfaces
between them. All code, comments and docs in English.

## Environment
- Repo: `/workspace/vision-voice-v3` (git worktree, branch `ui-v3`). Python: `.venv/bin/python` (symlink to the
  main checkout's venv, read-only: never pip install). Node (for `node --test`):
  `/workspace/vision-voice/.venv/lib/python3.12/site-packages/playwright/driver/node`.
  Headless Chromium for Playwright: `PLAYWRIGHT_BROWSERS_PATH=/workspace/vision-voice-ui/.cache/ms-playwright`.
- Never touch `/workspace/vision-voice` (master) or the live app on port 7870. Never read
  `/workspace/vv-secrets/youtube_api_key` or `~/.secrets`.
- Fast tests: `.venv/bin/python -m pytest -q tests/`; JS: `$NODE --test tests/js/`.

## Interface language (static/i18n.js, window.VVI18n; UMD like core.js so Node can require it)
- `uiLang` setting in core.js SCHEMA: `"en"` (default) or `"zh"`.
- `VVI18n.add({key: {en: "...", zh: "..."}})`: each module registers its own strings.
- `VVI18n.t(key, lang)`: bilingual label. `en` -> `"English 中文"`, `zh` -> `"中文 English"`. Unknown key -> key.
- `VVI18n.one(key, lang)`: only one language (for short chips or spoken text).
- `VVI18n.apply(root, lang)`: fills `[data-i18n]` (textContent), `[data-i18n-aria]` (aria-label),
  `[data-i18n-title]` (title), `[data-i18n-placeholder]` (placeholder); sets `<html lang>` ("en" / "zh-Hant-TW").
- `VVI18n.onChange(fn)`: callbacks after the language changes (`VVI18n.setLang(lang)` calls apply + callbacks).

## Server -> page: music in the /api/turn stream (NDJSON)
When the user's words (speech transcript or typed text) are a music request, the turn stream sends:
```
{"type":"transcript", ...}                      (voice only, as before)
{"type":"music", "status": "ok"|"no_key"|"error"|"quota"|"rate_limited"|"empty",
 "query": "yellow coldplay", "lang": "en"|"zh",
 "search_url": "https://www.youtube.com/results?search_query=yellow+coldplay",
 "results": [{"id": "<11 chars>", "title": "...", "channel": "...", "duration_s": 269 | null,
              "thumb": "https://i.ytimg.com/vi/<id>/mqdefault.jpg", "url": "https://www.youtube.com/watch?v=<id>"}],
 "say": "Playing Yellow by Coldplay."}
{"type":"delta", "text": <say>}  {"type":"audio", ...}  {"type":"done", "text": <say>, "timings": {...}}
```
`results` has up to 3 items (first = the one to play) and is empty unless status is "ok".
`POST /api/music/search` JSON `{"query": "...", "lang": "en"|"zh"}` -> the same object without "say"
(session required, same rate limit).

## Backend (vv/music.py)
- `detect_music_intent(text) -> Intent(kind="music"|"none"|"maybe", query)`; rules only, no I/O.
- `MAYBE` cases go to `await classify_music(text, complete)` where `complete(system, user, max_tokens) -> str`
  is an async text-only LLM call; returns an `Intent` with kind "music" or "none".
- `MusicService(provider | None, cfg, clock)`: `await service.search(query, lang, user) -> SearchOutcome`
  (`.to_event()` gives the dict above without "say"); `service.enabled`.
- `spoken_line(outcome, lang) -> str`. `youtube_search_url(query) -> str`. `load_api_key(cfg) -> str | None`.
- Providers: `YouTubeProvider(api_key, http_client=None, ...)`, `FakeProvider(results=None)`.

## Page modules
- `static/music.js` (window.VVMusic) + `static/music.css`: card, fallback card, embedded player, now-playing pill.
- `static/sections.js` (window.VVSections) + `static/sections/*.js` + `static/sections.css`: launcher and pages.
- `static/app.js` wires them together (owned by the lead).

## Page mount points (static/index.html)
- `#home` (main.stage, data-section="home"): the assistant. `#sectionsRoot`: launcher + section pages.
- `#sectionsBtn` (header): opens the launcher. `#nowPlaying` (header): music pill.
- The chat log is `#log` (ol); a bot message is `li.msg.bot` with `span.body`.
