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

## Playlists (UI v3.1): automatic song lists
**Intent** (`vv/music.py`): `Intent(kind, query, mode="single", action="")`.
- `kind="music"`: `mode="single"` ("play Yellow") or `mode="list"` ("play songs by X", "play some X songs", "X greatest
  hits", "X playlist", 「播放周杰倫的歌」, 「我想聽X的歌曲」, 「來幾首X」, 「播放X的歌單」, 「X的精選」). List queries are
  built for a song-list search (e.g. "Coldplay songs" / "周杰倫 歌曲"). Generic "play some music" -> list.
- `kind="control"`, `action` in `next | previous | stop | pause | resume`: "next song", "skip", 「下一首」, 「換一首」,
  "previous song", 「上一首」, "stop the music", 「停止音樂」, 「不要聽了」, "pause the music", 「暫停音樂」,
  "resume", 「繼續播放」.
- `classify_music` may return mode "list" too.

**Search**: `MusicService.search(query, lang, user, mode="single")`: up to 3 results for single, up to 10 for list (one
search.list call with maxResults 10 + one videos.list); the cache key includes the mode. `YouTubeProvider.search(query,
lang, max_results=3)`. `FakeProvider` honours max_results (first id "yKNxeF4KMsY", then "Fake000000N"-style ids).

**Turn form field**: the page sends `music=1` when a song is active (playing or paused), else `music=0`.

**Events**:
- `music` event gains `"mode": "single" | "list"`; `results` up to 10 in list mode.
- New: `{"type": "music_control", "action": "next"|"previous"|"stop"|"pause"|"resume", "say": "..."}`, followed by the
  usual delta/audio/done carrying `say`. With `music=0` the server sends `"action": "none"` and a "nothing is playing"
  line. `spoken_control(action, lang, active) -> str`.
- `spoken_line` for list mode: en "Playing {n} songs, starting with {title}." / zh 「為你播放 {n} 首歌，先播〈{title}〉。」

**Page** (`static/music.js`): `VVMusic.create(opts)` gains `opts.autoNext()` (returns the setting, default true);
controller gains `next()`, `previous()`, `hasNext()`, `hasPrevious()`. List cards show a numbered queue (current song
highlighted, tap to jump, folded after 5 with "Show all"), ⏮ ⏸ ⏭ ⏹ controls; the header pill gets ⏭ in list mode.
When a song ends: list mode + autoNext -> next song (onPlayEnd("replaced") then onPlayStart); end of list or autoNext
off -> onPlayEnd("ended"). In list mode a refused video (player error 101/150/153) is skipped to the next one the same
way; only the last one reports onPlayEnd("error"). Pure helpers for Node: `queueNext(i, n)`, `queuePrev(i, n)`.

**Ducking (UI v4, hands-free wake word)**: the controller gains `duck(level = 20) -> bool`, `unduck() -> bool`,
`isDucked() -> bool`. `duck` sends the IFrame API command `setVolume([level])` to the player and remembers the volume to
restore (the last `volume` the player reported in infoDelivery / initialDelivery, default 100; reports are ignored while
ducked). Ducking again keeps the first remembered volume (only the level changes). No player -> `duck` returns false and
does nothing; not ducked -> `unduck` returns false. The duck belongs to the controller, not to one player: next /
previous / auto-next / tapping another song keep it (the new player gets `setVolume(level)` at once and again when it
first answers) until `unduck()` restores the remembered volume. pause / resume leave it alone. stop, the end of the
last song, a player error and a removed card clear it (the player is sent the normal volume first). Pure helper:
`cleanVolume(v)`; `parsePlayerMessage` adds `volume` to infoDelivery / initialDelivery results (`{kind: "volume"}`
when it comes alone). The fake player (tests/fake_yt_player.html) handles `setVolume`: `window.fakeVolume`,
`window.fakeVolumeLog`, `<body data-volume>`.
Setting `autoNext` (core.js SCHEMA, default true): "Autoplay next song 自動播放下一首".
