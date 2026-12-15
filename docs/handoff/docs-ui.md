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
