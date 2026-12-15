# Handoff from D1 (docs-library)

## For D3 (UI)
- Privacy/footer text: add that **uploaded documents stay on the server until you delete them, unencrypted on the
  server disk** (like history), and that "delete all my documents" exists (Documents section).
- Browser print fallback (hidden iframe with `/api/docs/{id}/pdf`): the server middleware sets
  `X-Frame-Options: DENY` and CSP `frame-ancestors 'none'` on every response, and the page CSP has
  `frame-src` = YouTube only. An iframe of the PDF is therefore blocked. Needed in vv/server.py `headers()`
  (owner: coordinator/D3, not changed by D1): for paths matching `^/api/docs/[0-9a-f]{16}/pdf$` send
  `X-Frame-Options: SAMEORIGIN` and `frame-ancestors 'self'`; add `'self'` to `frame-src` of the page CSP.
  Alternative without CSP changes: fetch the PDF as a blob and print it with pdf.js, or open it in a new tab.
- Upload errors are JSON `{"error", "code"}`; anonymous upload gets 401 before the body is read.
- Sort: `sort=recent` orders by last_used (then uploaded); `GET /api/docs/{id}/pdf` also touches the document.

## For D2 (commands)
- `make_job` raises `ValueError` for bad options (copies 1–20, pages "1-3,5" inside 1..pages, duplex
  simplex|long|short, color bool) and `DocError("not_found")` for an unknown document. It touches the document.

## For ops / coordinator
- LibreOffice is installed by `scripts/setup_runpod.sh` (step 1b). The container disk is reset on pod start, and
  `scripts/pod_bootstrap.sh` / `pod_autostart.sh` only run setup when the venv is missing or stale, so after a
  normal restart **soffice is gone** until setup runs again. Needed (not in D1's files): run the same idempotent
  step on every start (e.g. call a small `scripts/install_libreoffice.sh` from pod_bootstrap.sh, or run
  `setup_runpod.sh` step 1b on boot). Without it Office uploads return 422 and TXT uses the Pillow renderer.
- `unshare -n` is not permitted in the RunPod containers: no network isolation for LibreOffice there
  (docs/DOCUMENTS.md lists the remaining layers). Conversion does run as `nobody` (verified on the dev pod).
- Optional env: `VV_DOCS_SECRET` (else per-process random), `VV_DOCS_MAX_MB`, `VV_DOCS_QUOTA_MB`,
  `VV_DOCS_CONVERT_TIMEOUT`, `VV_DOCS_CONVERT_PARALLEL`.
- requirements.lock.txt has no `--hash` lines, so pypdf/pypinyin are plain pins like the rest.
- vv/limits.py got a 3-line addition (POST /api/docs limit); it is the request-size gate used by server.py.
