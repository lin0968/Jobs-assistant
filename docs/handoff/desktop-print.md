# Handoff: desktop printing (team D4, branch desktop-print)

For D3 (page: `static/docs.js`, Settings → Device → Printer) and the coordinator. Contract C4 as written;
details in docs/DESKTOP_APP.md "Printing (0.3.0)".

## The bridge (desktop app 0.3.0)

`window.vvPrint` exists only in the desktop app's main window, top frame, when the page origin is the
configured server origin. Feature-detect with `if (window.vvPrint)`. All methods return Promises and never throw
for print errors (an IPC "not allowed" rejection is only possible from a page that should not have the bridge).

```js
vvPrint.version                 // 1
await vvPrint.listPrinters()    // [{name, displayName, isDefault, status}]  status: ready|offline|paper|error|unknown
await vvPrint.getSettings()     // {printer: "" | name, duplex: "simplex"|"long"|"short", color: true|false}
await vvPrint.setSettings(s)    // partial update ({printer}, {duplex}, {color}); returns the stored settings
await vvPrint.print(job)        // {ok: true} | {ok: false, error}
await vvPrint.testPage()        // {ok: true} | {ok: false, error}
```

`job = {url, title, copies, pages, duplex, color, printer?}`:
- **`url` must be absolute**: `location.origin + job.url` (the server returns `/api/docs/print/<token>`).
  Relative URLs, other origins, other paths, a query or fragment → `bad_origin`.
- `copies` 1–20 (default 1); `pages` `""` (all) or like `"3-5"` / `"1-3,5"`; `duplex` `simplex|long|short`
  (default: saved setting); `color` boolean (default: saved setting).
- `printer` optional: the job's printer, else the saved printer (`getSettings().printer`), else the system
  default. A named printer that does not exist → `no_printer`.
- `{ok: true}` means "sent to the printer queue", not "printed on paper".
- Printing is serialized: a second `print()` waits until the first has finished. Allow up to ~2–4 minutes
  (download 60 s + render 2 min + print 2 min timeouts) before showing a spinner timeout.
- A job token works once: retrying a failed print needs a new `POST /api/docs/{id}/print-job`.

## Errors and suggested messages

| error | zh | en |
|---|---|---|
| `no_printer` | 這台電腦找不到印表機，請先安裝或選擇印表機。 | No printer found on this PC. Please install or choose a printer. |
| `offline` | 印表機離線，請檢查電源和連線。 | The printer is offline. Please check its power and connection. |
| `download` | 無法下載文件（連結可能已過期），請再試一次。 | Could not download the document (the link may have expired). Please try again. |
| `not_pdf` | 這個文件無法列印（不是 PDF）。 | This document cannot be printed (not a PDF). |
| `too_large` | 文件太大，無法列印（上限 50 MB）。 | The document is too large to print (limit 50 MB). |
| `bad_origin` | 列印請求無效。 | Invalid print request. |
| `failed` | 列印失敗，請再試一次。 | Printing failed. Please try again. |

## Test fixtures (tests/desktop_fake_server.py)

`GET /api/docs/print/<token>` in the desktop fake server only, one-time (410 on reuse). Token prefixes:
`pdf-` → a 2-page A4 PDF (pages say "Page 1"/"Page 2"); `html-` → `text/html`; `fakepdf-` →
`application/pdf` without `%PDF-`; `redir-` → 302 to another origin. The route is inserted at position 0 of the
app's routes, so after merging D1 it shadows D1's real print route **in the fake server only** (the real
server is unchanged). Fake printer: `VV_FAKE_PRINTER_DIR=<dir>` (see DESKTOP_APP.md).

## Deferred (needs a real Windows PC and printer)

- Duplex and colour are passed to Chromium; whether the driver honours them is printer-specific.
- Offline detection is best effort (Windows `PRINTER_STATUS_*` flags); network printers often say "ready" while off.
- `pageRanges` together with `silent: true` on Windows (Chromium has had bugs there); copies on drivers that collate.
- Memory/time for large PDFs (each page is a 200 dpi PNG; 100+ page documents not measured).
- Paper-size handling when the PDF page size differs from the printer's paper (fit-to-page via CSS).

## Release 0.3.0 (not yet released; tag only on the user's OK)

`desktop/package.json` and `desktop/package-lock.json` are already at 0.3.0 on this branch. Per
docs/DESKTOP_APP.md "Publish a new version (one tag)", on the development pod after the merge into `master`:

```bash
cd /workspace/vision-voice
bash desktop/scripts/build.sh test          # unit tests
bash desktop/scripts/build.sh e2e           # e2e (flock /workspace/.locks/e2e.lock ...)
bash desktop/scripts/build.sh               # Windows app folder + checks
git push origin master                      # only when the user asks
git tag v0.3.0 && git push origin v0.3.0    # only on the user's OK: starts Actions → Desktop release (~10 min)
```

When the workflow is green the release is live; installed apps pick it up within 6 hours and install it at
their next quit. If it fails before publishing nothing is released (fix, then move the tag or use 0.3.1). Then
check on a real Windows PC: printer list, test page, a 2-page job, page range, duplex, an offline printer.
