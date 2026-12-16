# Kids mode

A locked mode of the app for one child: the drawing pad, simple answers and, if the parent allows it, music. A parent
starts it, only a parent can end it. Contracts of the first version: `plans/26_KIDS_CONTRACTS.md` (C7, C8, C10, C11).

## For parents

**Set up once** (Settings → Kids 兒童):
1. Choose a parent PIN, 4 to 8 digits. You need your account password for this. PINs like 0000 or 1234 are refused.
2. Add a child: name, picture, language. Two switches are off until you turn them on: "Music allowed" and "May save
   drawings". Up to 6 children. A switch takes effect at once, also on a tablet that is in Kids mode already.

**Start:** "Start for Emma" in the same tab, or say "start kids mode for Emma" / 「幫安安開兒童模式」. No PIN needed.
A new conversation begins; your own one is not shown to the child.

**Leave:** the small lock button, then the PIN. "Exit kids mode" / 「離開兒童模式」 opens the same PIN pad; a voice alone never
unlocks anything.

**Forgotten PIN:** tap "Forgot PIN?" and type your account password, then set a new PIN in Settings → Kids. If that password
is lost too, the person who runs the server sets a new one (`scripts/add_web_user.sh`).

**Wrong tries:** 5 are free, then the pad waits 30 seconds, 1, 2 and at most 5 minutes. The account password is counted
separately (at most 15 minutes), so a child who plays with the PIN pad cannot keep you out. The waiting time belongs to your
account, not to the tablet: other devices do not give more tries.

| In Kids mode | |
|---|---|
| works | drawing pad, simple questions, clock and sums, the wake word |
| only if you allow it | music (YouTube), saving drawings |
| off | documents, printing, office files, weather and other web functions, lists, conversation history, memory, camera and photos, settings, log-out, account, problem reports |

"Off" does not only mean hidden: the server refuses these requests.

**The lock stays on** when the browser or the tablet is restarted, when the login expires, and after a new login with the same
account. Deleting the child's profile on your phone does not unlock the tablet either (music and saving are then off).

### What Kids mode cannot do
- **It does not lock the tablet.** The child can still leave the browser. Use *Guided Access* on an iPad (Settings →
  Accessibility → Guided Access, then press the top or Home button three times) or *screen pinning* on Android (Settings →
  Security → App pinning).
- The lock belongs to this browser. Another browser, a private window or the app icon on an iPad's home screen has its own
  login. Log out there, and do not let the tablet's browser remember your password.
- Somebody who logs in with a *different* account on the tablet is not in Kids mode.
- Deleting the browser's data removes the lock together with the login. The password is then needed to get in, and the app opens in
  normal mode.
- The answers come from a small language model with rules before and after it. They can be wrong. Stay nearby.
- If you allow music, the songs are search results from YouTube (with its strict safe search). Kids mode itself does not check titles, pictures
  or advertisements.

### What is stored, and where
Everything is on this server only, in files that only the app's user can read. Nothing is sent to anybody else, except a song
search, which goes to YouTube.

| What | Where (below the data folder) | Until |
|---|---|---|
| Name, picture, language, switches | `kids/<your account>.json` | you delete the child |
| Parent PIN, only as a bcrypt hash | same file | you change it |
| Locked devices: hash of a random cookie, time | same file, at most 20 | you leave Kids mode there |
| Voiceprint (optional): a list of numbers, never the recording | same file | you delete it or the child |
| Saved drawings, only if allowed and asked for | `drawings/<your account>/<child>/` | you delete them |

What the child says, and the answers, are kept in memory for the running conversation only. The log has operation names and
counts, no names, words or drawings.

### Voiceprint (optional, off until you record it)
The child's voice can switch Kids mode **on** by itself, never off. A parent or guardian confirms it and records three sentences
of at most 10 seconds; only the resulting numbers are stored. It is not a safety feature: it misses the child sometimes and can very rarely
take an adult for the child. Delete it in the same place. It needs a model that is not in the default download:
`scripts/download_models.py voiceprint` (about 28 MB).

## For developers

| File | Content |
|---|---|
| `vv/kids/store.py` | `KidsStore`: profiles, PIN, device locks, voiceprints |
| `vv/kids/guard.py` | `ALLOW` list, `allowed_request`, `KidsGuard` (ASGI middleware), `active`, `parse_kids_mode` |
| `vv/kids/routes.py` | `make_kids_router`, `PinLimiter`, the cookie |
| `vv/kids/turn.py`, `answers.py`, `safety.py` | what a spoken turn may do, and the answers |
| `vv/kids/voiceprint.py` | `VoicePrints` |
| `static/kids.js`, `static/kids.css` | PIN pad, the locked page, the parents' tab |

`Session.kids` (`vv/auth.py`) is the id of the active child, `None` in normal mode. `active(session, store)` returns that child with
the permissions of this moment. If the profile is gone or the file cannot be read, it returns a child without any permission: the
session stays locked.

### The guard
`KidsGuard` sees every HTTP and WebSocket request before the routes do:

```python
app.add_middleware(KidsGuard, child=lambda conn: _kids_child(conn))   # before @app.middleware("http"), so refusals get its headers

def _kids_child(conn):
    s = current_session(conn)
    return kids_active(s, S.kids) if s is not None else None
```

A request of a locked session passes only if its method and its **whole** path match an entry of `ALLOW`. Everything else gets
403 `{"error": …, "kids": true}`; a WebSocket is refused before it opens. The path is the one the router uses (`scope["path"]`,
decoded once). It is never repaired: a trailing or double slash, `..`, `;`, `%`, upper case, an unknown method, `HEAD` and
`OPTIONS` are refused. Method-override headers have no effect. The parents' endpoints in `routes.py` check the session again themselves.

Static files are allowed by pattern (one path segment with an extension; the routes have their own lists of names). They are program
code without personal data, and a missing script would break the page in Kids mode only.

### A new route
It is refused in Kids mode until somebody allows it. `tests/test_kids_guard.py::test_every_route_has_a_verdict` lists every route
of the app and fails for an unknown one:
1. Add it to `REFUSED` in that test. Done, unless a child really needs it.
2. Otherwise add `("GET", r"/api/x", None)` to `ALLOW` in `guard.py`, or the name of a permission (`"music"`, `"save"`) in place of `None`, and
   the route to `ALLOWED` or `WITH_PERMISSION` in the test. Write the full path, with a narrow pattern for an id.
3. Check the answer: in Kids mode it must not contain anything of the parent or of the other children.

A new feature of the spoken turn is separate: `vv/kids/turn.py` has its own path, nothing of the normal turn is reachable from there.

### The device lock
Enter sets the cookie `__Host-vv_kids` (random 256 bits; HttpOnly, Secure, SameSite=Strict, Path=/, one year) and stores its sha256 with the
profile id. `POST /api/login` asks `store.device_profile(user, cookie)` and puts the result into `Session.kids`. If the cookie got lost on the
way, the next `GET /api/kids` of that session sends it again. Leave removes both. The
21st device pushes out the oldest lock: that tablet is open after its *next login*. If the profile file is damaged, every device that sends a
cookie counts as locked; the account password still works, and the next change writes a new file and keeps the damaged one as `.bak-…`.

Only an HTTP answer can set the cookie. "Start kids mode" in a turn therefore sends `{"type":"kids","op":"enter","profile":id}`, and the page calls
`POST /api/kids/enter`.

### PIN and password
bcrypt with cost 12, in a thread. Without a PIN the same work is done, so the time tells nothing. `PinLimiter` counts per user and per kind
(PIN, password), in memory, and counts a try *before* checking it: parallel requests do not get more tries. The right password clears both
counts, the right PIN only its own (otherwise somebody who knows only the PIN could guess the password without a limit). It is separate from
the login limiter. A 4-digit PIN protects against a child at the tablet, not against somebody who can read the server's files.

### API
All need a login session. In Kids mode only `GET /api/kids` and `POST /api/kids/leave` answer.

| Request | Answer |
|---|---|
| `GET /api/kids` | `{"active":null,"pin_set","voice_available","profiles","avatars","max_profiles"}`; in Kids mode only `{"active":{"id","name","avatar","lang","music","save"}}` |
| `POST /api/kids/pin {"password","pin"}` | 400 bad PIN, 403 wrong password, 429 |
| `POST /api/kids/profiles {"id"?,"name","avatar","lang","music","save"}` | with an id only the given fields change; `{"ok","profile","profiles"}` |
| `POST /api/kids/profiles/delete {"id"}` | also the voiceprint; `on_delete(user, id)` is for the drawings |
| `POST /api/kids/profiles/voice` (multipart `id`, `clip1`…`clip3`) | at most 10 s and 2 MB each; 503 without the model. Body limit in `vv/limits.py` |
| `POST /api/kids/profiles/voice/delete {"id"}` | |
| `POST /api/kids/enter {"profile"}` | 409 without a PIN, 404 unknown child; again for the same child: no change |
| `POST /api/kids/leave {"pin"}` or `{"password"}` | 403 wrong, 429 `{"error","retry_s"}` |

### Tests
`tests/test_kids_store.py`, `test_kids_guard.py`, `test_kids_routes.py` (also raw requests to a real HTTP server: escapes, override headers,
two session cookies, odd methods), `test_kids_integration.py` (the wired server), `test_kids_answers.py`, `test_kids_voiceprint.py`,
`tests/js/kids.test.js`, `scripts/kids_screens.py`.
