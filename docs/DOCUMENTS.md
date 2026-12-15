# Documents library (backend)

Personal document library for printing, preview and questions (plan: 23_PLAN_DOCUMENTS_PRINTING.md, contract C1).
Code: `vv/docs/` (store.py, extract.py, convert.py, printjobs.py, routes.py), tests: `tests/test_docs_*.py`.

## Storage layout
```
data/docs/<user>/            mode 0700, one directory per user (user name checked: [A-Za-z0-9_][A-Za-z0-9_.@-]{0,63})
  index.json                 {"version": 1, "docs": {<id>: meta}}  atomic write (temp + fsync + rename) under .lock (flock)
  .lock                      lock file for read-modify-write of the index
  <id>.<type>                the original upload, bytes as received (0600)
  <id>.pdf                   printable PDF (converted; for PDFs the original <id>.pdf is used)
  <id>.txt                   text layer, UTF-8, pages separated by "\f" (only when not empty)
```
- `<id>` = first 16 hex chars of the sha256 of the upload: the same bytes uploaded again return the existing
  document (its `last_used` is updated). Ids are checked against `[0-9a-f]{16}`; file names from the client are
  never used as paths (only stored, cleaned, as `name`/`title`).
- Meta: `id, title, name, type (pdf|docx|xlsx|pptx|txt|jpg|png), pages, size, uploaded, last_used, tags, has_text,
  scope ("user"), sha256`.
- Retention: documents stay until the user deletes them (single delete or "delete all"). They are **not encrypted**
  at rest (like history). Backups: `scripts/backup_data.sh` archives all of `data/`, so `data/docs` is included.

## Limits and checks
| Setting | Env | Default |
|---|---|---|
| Max upload | `VV_DOCS_MAX_MB` | 25 MB (request gate in vv/limits.py: this + 256 KB multipart overhead, POST /api/docs only) |
| Quota per user | `VV_DOCS_QUOTA_MB` | 1024 MB (originals + converted PDFs + text) |
| Conversion timeout | `VV_DOCS_CONVERT_TIMEOUT` | 60 s (process group killed) |
| Parallel conversions | `VV_DOCS_CONVERT_PARALLEL` | 2 |
| Print link secret | `VV_DOCS_SECRET` | random per process (links are only valid 5 minutes anyway) |

- Type by content (magic bytes): `%PDF-`; PNG signature; JPEG SOI; ZIP with `[Content_Types].xml` declaring the
  main part of docx/xlsx/pptx (macro-enabled docm/xlsm/pptm and other ZIPs are refused; more than 5000 entries,
  300 MB uncompressed or a ratio above 200 is treated as a ZIP bomb); TXT only for `*.txt` that is valid UTF-8
  (optional BOM) or UTF-16 with BOM and has no NUL. Images above 40 Mpixel are refused.
- Anonymous `POST /api/docs` is refused with 401 by the middleware before any body is read (vv/limits.py).
- Logs (`vv.docs`) contain only ids, types, sizes, page counts and error codes; never titles, names or content.

## Conversion sandbox (vv/docs/convert.py)
- Office (docx/xlsx/pptx) and TXT: LibreOffice headless 24.x (`soffice --headless --norestore --nologo --nodefault
  --nolockcheck --convert-to pdf`) with:
  - a fresh temp profile (`-env:UserInstallation`) seeded with macro security level 3 (very high),
    `DisableMacrosExecution=true` and `BlockUntrustedRefererLinks=true`; no macro arguments;
  - a minimal environment (PATH, HOME/TMPDIR in the temp dir, no proxy variables), stdin/stdout closed;
  - its own process group, SIGKILLed on timeout; the temp dir is removed afterwards;
  - `setpriv` to user `nobody` when the server runs as root (the pods) and the drop works (probed once);
  - `unshare -n` (no network) when the kernel allows it. **In the RunPod containers it does not** (no
    CAP_SYS_ADMIN), so this layer is skipped there; the remaining protections are macros off, no remote links,
    the nobody user, the timeout and the fresh profile. `convert.sandbox_info()` reports what is active.
- TXT without LibreOffice: a simple Pillow renderer (Noto Sans CJK; no text layer in the PDF, but the text layer
  is taken from the TXT itself).
- Images: Pillow, one page, fitted to A4. No OCR (images and scanned PDFs have `has_text=false`).
- Text layer: pypdf, per page, joined with "\f"; page count from the PDF.
- Install at every pod start (the container disk is reset): `scripts/start_runpod.sh start` launches
  `scripts/install_libreoffice.sh` in the background, so the app never waits for it and starts even if it fails. It
  does nothing when the packages are there; otherwise it installs them from `.cache/apt-libreoffice/` on the volume
  (166 MB, sha256-checked, no network, ~15 s) or, without a usable cache, downloads them (~1 min) and stores the cache.
  Until it has finished, Office uploads return 422. Log: `logs/libreoffice.log`.
- Also run by `scripts/setup_runpod.sh` step 1b (`libreoffice-{writer,calc,impress}-nogui` + `fonts-noto-cjk`, about
  375 MB, MPL-2.0); skip with `VV_SKIP_LIBREOFFICE=1` (then Office uploads return 422 convert_failed).

## HTTP API
See contract C1 (`/workspace/plans/23_INTERFACES.md`). Errors are `{"error": message, "code": code}` with
413 too_large, 507 quota, 415 bad_type, 422 convert_failed, 404 not_found; bad options/requests are 400.
`GET /api/docs/print/{token}` needs no cookie: the token is HMAC-SHA256 signed, valid 5 minutes and works once
(pending jobs are held in memory, so a restart invalidates open links); 410 otherwise.
`vv.docs.printjobs.make_job(store, user, doc_id, opts)` raises `DocError("not_found")` or `ValueError` (bad
copies 1–20 / pages like "1-3,5" within the document / duplex simplex|long|short / color bool).

## Adding a shared library later
- `DocMeta.scope` is already stored ("user"); `DocStore.libraries(user)` returns the scopes a user can see.
- A shared library would live outside the per-user tree, e.g. `data/docs-shared/` (a user may be called
  `_shared`, so not inside `data/docs/`), with the same index format. `list/get/pdf_path` would merge the scopes
  returned by `libraries(user)`; ids would need a scope (`?scope=shared` or a prefixed id) in the routes, and write
  operations on the shared scope would need an admin role in users.json.
