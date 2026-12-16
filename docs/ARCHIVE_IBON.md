# Archived: printing at 7-ELEVEN (ibon cloud print)

Stopped on 16 December 2026 after about 35 minutes of work, because it is not needed for now. Nothing was merged into
master. No file was ever uploaded to 7-ELEVEN. Every branch starts at master `fdf1aa3` and is saved as it was, unfinished
parts included.

## Why there is no automatic upload (step 0)
Details and quotes: docs/IBON_STEP0.md.

- **Terms:** no sentence names bots. But the site "only offers services that consumers use by logging in" and threatens legal
  action against anyone who enters "in any other way" (§15), and every uploader must accept a consent form. We read that as a
  no to browser automation, on the server and in the desktop app.
- **Cloudflare Turnstile** (human check) is part of the upload page. It did not appear up to the upload button; what happens
  after pressing it is unknown, and so is the result page.
- The page loads from the EU pod. Limits: 8 files, 15 MB together, kept 72 hours.
- **Official way 1, e-mail:** send the file to `ibon@ibon.com.tw` (up to 10 attachments, 10 MB together); the answer contains the
  pickup code. The assistant would need its own mailbox. Not tested.
- **Official way 2, Open API** (https://print.ibon.com.tw/openapi): company application with tax number, signature and stamp,
  review of usually 2-3 working days, then client id and key; allow-list of up to 5 addresses.

So the build was a **guided flow**: the assistant prepares the PDF, the person uploads it on 7-ELEVEN's page and tells the
assistant the pickup code, which it keeps, shows and reminds about.

## What was built and what works
Tested on each branch alone, with fake models. The parts were never joined and never ran with the real models.

| Branch | Content | State |
|---|---|---|
| `archive/ibon-i0-library` | Writer / Calc / Impress documents get into the library under a name, stay current there and reopen by name (buttons and voice) | Built. Full suite: 1642 pass, 1 fails; JS 160 of 160. See below |
| `archive/ibon-i1-backend` | `vv/cloudprint/`: print-ready PDFs (page choice, compressing, splitting, cost, warning for private content), pickup codes with expiry, HTTP routes | Built. Its 172 tests pass. Missing: docs/IBON.md, a full suite run |
| `archive/ibon-i2-commands` | `vv/commands/cloudprint.py`: spoken commands in Chinese and English | Unfinished, **not connected to the server**. Its 252 tests pass. Blind sets, first attempt: zh 55/70, en 53/70; 26 of 27 sentences that are not commands were left alone |
| `archive/ibon-i3-ui` | Cards, reminders, "7-ELEVEN" and "Edit" buttons in the library | Stopped in the middle of a rework: 5 of 11 browser tests and 1 of 159 JS tests fail. `bf63479` is the last state its author committed |
| `archive/integrate-ibon` | This note, docs/IBON_STEP0.md, a recognition hint (below), `tests/test_cloudprint_e2e.py` (written for the joined parts, never run) | Nothing merged here |

**I0 is useful without 7-ELEVEN** and merges into master `fdf1aa3` without conflicts. Before merging it:
- `test_buttons_and_the_name_form` (tests/test_office_library_e2e.py) fails every time: words typed while the card asks for
  a name never reach the editor. The library copy itself loses nothing. Open: does the test click in the wrong place, or does
  the page block typing while the question is open?
- `test_close_asks_for_a_name…` ran into its 60 s limit once on a busy machine and passed alone.
- Not checked: real speech, the real models, and how the last button changes look on a phone.

**The recognition hint** (`vv/asr.py`, commit `da8b439`) is independent too: Chinese speech recognition writes 取件碼 / 取件編號
correctly in 20 of 20 synthesized clips instead of 1 of 20; ten other sentences, silence and noise did not change.

## How to resume
1. Decide first: guided flow, e-mail or Open API. A new way is a second provider next to `IbonGuidedProvider`
   (`vv/cloudprint/provider.py`). Read the terms and prices again; the facts are in `vv/cloudprint/ibon.json`.
2. Join the parts in this order:

       git worktree add -b integrate-ibon-2 /workspace/vv-ibon-int archive/integrate-ibon
       cd /workspace/vv-ibon-int && ln -s /root/.vv-local/venv .venv
       git merge archive/ibon-i0-library
       git merge archive/ibon-i1-backend       # small conflict in vv/server.py: keep both sides
       git merge archive/ibon-i2-commands
       git merge archive/ibon-i3-ui

3. Open work: the points on I0 above; connect I2 to `events()` in vv/server.py (order and `save_open_document`: see
   docs/handoff/ibon-i0-library.md); finish I3's rework; write docs/IBON.md; run `tests/test_cloudprint_e2e.py`.
4. Then a test instance with the real models, and at the end a real print in a store.

On the development pod, not in git: the plan (`/workspace/plans/25_PLAN_IBON_CLOUD_PRINT.md`), the interfaces between the parts
(`/workspace/plans/26_IBON_CONTRACTS.md`), and in `/workspace/plans/ibon_blind/` the blind sets, their scorer, the speech
comparison and the check for a real-model instance (the scripts contain paths that need adjusting).
