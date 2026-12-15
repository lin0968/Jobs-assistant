# Handoff: docs-ui (team D3, Library UI)

Branch `docs-ui`. Contract: `/workspace/plans/23_INTERFACES.md` (C3 page, C4 `window.vvPrint`).

## Done by the helper
- pdf.js vendored: `pdfjs-dist@4.10.38`, legacy build (works on older Safari), unchanged, in `static/vendor/pdfjs/`
  (`pdf.min.mjs` 398 237 B, `pdf.worker.min.mjs` 1 417 586 B, `LICENSE` Apache-2.0; about 1.8 MB in total).
  Entry with sha256 in `static/vendor/LICENSES.md`.
- `static/panel.js`: Settings -> Device gets a "Printer" group (`#vvPrinterSection`) only when `window.vvPrint`
  exists when the panel is built. Printer select `#vvPrinterSel` (from `listPrinters()`, preselects
  `getSettings().printer`, else the default printer), sides `#vvPrinterDuplex` (simplex/long/short), colour
  `#vvPrinterColor`; every change calls `vvPrint.setSettings({printer, duplex, color})`. `#vvPrinterTest` calls
  `vvPrint.testPage()`; `#vvPrinterStatus` shows "Test page sent" / 「已送出測試頁」 or the error code; "No printers
  found" / 「找不到印表機」 when the list is empty. New i18n keys `vvp.prn.*` (en + zh). `node --test tests/js/` green.

## Server registration needed (vv/server.py)

Nothing below is committed; apply it in the branch that owns `vv/server.py`.

### 1. Page files (docs.js, docs.css)
`PRIVATE_STATIC` entries must exist on disk (`tests/test_ui_v3_static.py::test_allowlists_match_files`), so add this
line in the same commit that adds the files, next to the other `PRIVATE_STATIC |= ...` lines:
```python
PRIVATE_STATIC |= {"docs.js", "docs.css"}  # docs-ui: library page, print confirmation
```
`static_file()` uses `FileResponse` without `media_type`, so the MIME type is guessed from the extension
(`.js` -> `text/javascript`, `.css` -> `text/css`), as for the existing files. Nothing else needed.
`documents.js` is already in `SECTION_STATIC` (served as `text/javascript`).

### 2. pdf.js (.mjs, subdirectory)
`/static/vendor/{name}` matches one path segment only, so `/static/vendor/pdfjs/pdf.min.mjs` is a 404 today.
`.mjs` is also not guaranteed in Python's `mimetypes` table, so give the type explicitly (module scripts and module
workers are refused with a non-JavaScript MIME type because of `X-Content-Type-Options: nosniff`).
Add after `VENDOR_STATIC`:
```python
# Vendored pdf.js (static/vendor/pdfjs/, legacy build, Apache-2.0, see LICENSES.md): session required.
PDFJS_STATIC = {"pdf.min.mjs": "text/javascript", "pdf.worker.min.mjs": "text/javascript"}
```
and after `vendor_file()`:
```python
@app.get("/static/vendor/pdfjs/{name}")
async def pdfjs_file(name: str, request: Request):
    require_session(request)
    if name not in PDFJS_STATIC:
        raise HTTPException(status_code=404, detail="Not found.")
    return FileResponse(STATIC / "vendor" / "pdfjs" / name, media_type=PDFJS_STATIC[name],
                        headers={"Cache-Control": "no-cache"})
```
(`LICENSE` stays unserved, like `LICENSES.md`.) Module `import()` and `new Worker(url, {type: "module"})` send the
session cookie by default (credentials "same-origin"), so `require_session` works.

Page side (docs.js / documents.js):
```js
const pdfjs = await import("/static/vendor/pdfjs/pdf.min.mjs");
pdfjs.GlobalWorkerOptions.workerSrc = "/static/vendor/pdfjs/pdf.worker.min.mjs";
const doc = await pdfjs.getDocument({ url, isEvalSupported: false }).promise;  // no eval under our CSP
```

### 3. CSP
Current: `default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; ... frame-src https://www.youtube-nocookie.com;
object-src 'none'; ... frame-ancestors 'none'` plus `X-Frame-Options: DENY` on every response (middleware `headers()`).

- pdf.js module + worker: no change. `worker-src` is unset and falls back to `script-src 'self'`; the worker is a
  same-origin URL, no `blob:` needed. pdf.js 4.10 uses no WebAssembly; `'wasm-unsafe-eval'` is already there anyway.
  Use `isEvalSupported: false` (otherwise pdf.js probes `new Function` and the browser logs a CSP violation).
- Canvas preview: no change (`img-src` already has `blob:` and `data:` if a canvas is turned into an image).
- Hidden print iframe (`<iframe src="/api/docs/{id}/pdf">`): **blocked today** by `frame-src` (YouTube only).
  Change the `frame-src` part of `CSP` to:
  ```python
         f"frame-src 'self' {YT_EMBED_ORIGIN}; object-src 'none'; base-uri 'none'; "
  ```
- The PDF response itself is then refused inside the iframe by its own `X-Frame-Options: DENY` and
  `frame-ancestors 'none'` (the middleware overwrites whatever the route sets). **Note for D1** (owner of
  `/api/docs/{id}/pdf`): the response must be `Content-Type: application/pdf`, `Content-Disposition: inline`, and
  same-origin framable. Suggested middleware change, at the end of `headers()` after the existing header lines:
  ```python
      if request.url.path.startswith("/api/docs/") and request.url.path.endswith("/pdf"):
          # same-origin hidden iframe for browser printing (docs-ui); still not framable by other sites
          resp.headers["X-Frame-Options"] = "SAMEORIGIN"
          resp.headers["Content-Security-Policy"] = "frame-ancestors 'self'; object-src 'self'; base-uri 'none'"
  ```
  A full-page PDF is a plugin document in Chrome; `object-src 'none'` on the PDF response can stop the built-in
  viewer, hence the narrow CSP for this one path. Verify in the browser e2e (Chrome, Firefox) that the iframe loads
  and `iframe.contentWindow.print()` opens the dialog. `/api/docs/print/<token>` (desktop download) needs no change.
- `object-src 'none'` for the app page stays (no `<object>/<embed>` used).

## Deferred / open questions

### 4. Notes for D1 (C1 API) and D2 (server wiring)
- The Origin check (`_same_origin`, CSRF) in the middleware covers POST only. The library also sends
  `PATCH /api/docs/{id}`, `DELETE /api/docs/{id}` and `DELETE /api/docs`: extend the check to
  `request.method in ("POST", "PATCH", "PUT", "DELETE")`.
- The page sends `lang` in the JSON body of `POST /api/docs/{id}/summary` and `/ask` (C5 can use or ignore it).
- Turn form: `printer` (desktop default printer name) is appended only when `window.vvPrint` exists.
- app.js routes a `command` event whose `action.type === "docs"` to `VVDocs.apply(action)`; other command
  actions still go to commands.js.

- Coordinator addition (done): Cancel / closing the print card calls `DELETE /api/docs/pending` (fire-and-forget);
  a server `print_cancel` does not. `delete_confirm` (count) shows a hint card (say yes/no) with a Cancel button that
  also calls `DELETE /api/docs/pending`. `op: "none"` (summary/ask answers) needs no UI.

## Page summary (C3)
- `static/sections/documents.js`: library (list, search, sort recent/name, upload by drop and 📎 with progress and
  413/415/422/507 texts, rename, delete, delete all, download, print, summary, ask).
- `static/docs.js` (`window.VVDocs`): C2 actions, the confirmation card (title, pages, printer, copies, pages,
  sides, colour, Print/Cancel), printing (desktop bridge / hidden iframe / phone new tab with a Share -> Print hint),
  pdf.js preview overlay (page nav, zoom, fit width), toasts, uploads. Its strings (`docs.*`, en + zh; es/hi fall
  back to English) are registered from docs.js with `VVI18n.add` (base keys in i18n.js must have es/hi).
- 📎 in the composer and drag-and-drop on the chat upload to the library (the photo button is unchanged).
- Footer privacy text (en/zh) now says documents stay until deleted, unencrypted on the server disk.

## Tests
- `node --test tests/js/`: 132 pass (18 in tests/js/docs.test.js).
- `tests/test_docs_ui_browser.py`: 9 browser tests (fake models, port 7875, fake /api/docs via route interception,
  static docs/pdf.js files served from disk and `'self'` added to frame-src in the test only, until the server
  registration above is merged). Full pytest: 952 passed, 25 skipped, 1 xfailed.
- Screenshots: `python scripts/docs_screens.py` -> `screens-docs/` (git-ignored).

## Deferred / open questions (filled in)
- pdf.js `cmaps/` and `standard_fonts/` not vendored: Chinese PDFs with non-embedded CID fonts may preview with
  wrong glyphs. Adding them needs `cMapUrl`/`cMapPacked` and another route.
- Browser print path: headless Chromium has no PDF viewer, so `iframe.contentWindow.print()` after load is not
  verified in the e2e (only the iframe src). Check by hand in Chrome/Firefox/Edge once the server headers land.
- Upload error toasts for 413/415/422/507 are unit-covered (keys) but not exercised in the browser test.
- es/hi texts for docs.* fall back to English; the footer privacy line mentions documents in en/zh only.
- Rename and the delete confirmations use window.prompt/confirm (simple; a styled dialog later).
