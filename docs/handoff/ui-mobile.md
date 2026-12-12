# Handoff: ui-mobile (S5)

## index.html (one line, applied on this branch; please keep when merging)
`static/index.html`: `<script src="/static/mobile.js" defer></script><!-- ui-mobile -->` directly before
`/static/app.js`. app.js works without it (no caps, no keyboard handling), so the order is the only requirement.
Why: app.js uses `window.VVMobile` (bounded replay audio / photo previews, visualViewport keyboard height).

## vv/server.py (one line, applied on this branch; please keep when merging)
After the settings-v4 `PRIVATE_STATIC |= {...}` line: `PRIVATE_STATIC |= {"mobile.js"}  # ui-mobile`.
Why: static files are allow-listed; without it /static/mobile.js is a 404 and app.js silently runs without the caps.

## i18n (S6 owns static/i18n.js)
No new keys so far: the phone bottom sheet reuses `music.showAll` / `music.showLess` / `music.queue` (in music.js).

## Notes for the integrator
- Queue rows got extra classes `mc-qtext`, `mc-qtitle`, `mc-qsub`, `mc-qdur-inline`; the old `mc-otext`/`mc-otitle`/
  `mc-osub` stay on them for existing selectors and tests.
- Phones (<= 480 px): the queue folds to 3 (desktop stays 5); "Show all" opens `.mc-queue.is-sheet` (fixed bottom
  sheet with a `.mc-scrim`; Escape, the scrim or "Show less" closes it).
