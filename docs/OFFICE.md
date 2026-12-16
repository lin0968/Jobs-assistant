# Writer, Calc and Impress in the chat (branch office-collabora)

「打開 Writer / Calc / Impress」 or "open Writer / Calc / Impress" opens a new blank document in a chat card. The editor is
Collabora Online Development Edition (CODE, MPL-2.0), installed from Collabora's signed packages, no Docker.

    scripts/install_collabora.sh                  # root; idempotent; packages cached in /workspace/.cache/collabora
    scripts/start_collabora.sh APP_PORT 9980      # foreground, 127.0.0.1 only; VV_OFFICE_TLS=false for a plain-http page
    VV_OFFICE=1 VV_OFFICE_PORT=9980               # environment of the app (off by default)

- `vv/office/service.py`: the WOPI host (`/wopi/files/...`, loopback and token only) and the proxy (`/office/...`, login needed;
  only the editor's static files, its page and the document socket pass).
- `vv/office/tokens.py`: one token per user and file, in memory; 30 min after the editor closes, 12 h at most.
- `vv/office/storage.py`: `OfficeStorage` is the interface (create/stat/read/write and the links to the library);
  `FolderStorage` keeps files in `data/office/<user>/`, 50 MB per file.
- `vv/office/library.py`: copies to and from the documents library, and the spoken commands for it (rules in `intent.py`).

On the pod, `VV_OFFICE=1` in `runpod.env` is enough: `start_runpod.sh` (also used by `pod_bootstrap.sh`) installs from the
cache if needed and starts Collabora before the app; log `logs/collabora.log`. Any failure is noted in `logs/app.log` and the
app starts without the feature. A stop ends Collabora first, so open documents can still be saved.

Closing a card shows "Saved" only after the editor confirms the upload to our server; on a failure, or after 20 s without
an answer, it shows "Not saved" and the editor stays open.

## Documents library

A document from the editor gets a name and then also lives in the user's documents (docs/DOCUMENTS.md): found by name, printed,
summarized, opened again. The editor works on its own file in `data/office/<user>/`; the library holds a copy.

| In the card | By voice (needs voice editing, `VV_OFFICE_VOICE`) |
|---|---|
| "Save to my documents" | 「儲存到文件庫」, "save to my documents" |
| name field in the card | 「存成季報」, "save it as quarterly report"; without a name the assistant asks and takes the next sentence (90 s; 「取消」/"cancel") |
| "Edit" on the documents page (`window.VVEditDoc(doc)`) | 「用 Writer 打開季報」, 「編輯合約」, "open the contract in Writer", "edit the budget"; several matches: a numbered choice |
| "Close" | 「關閉文件」, "close the document" |

- **Order.** The editor saves, our server confirms the stored file, only then the copy is made. "Saved" is said or shown after
  the copy exists. If only the copy fails, the answer says that: saved in the editor, not in the documents.
- **Formats.** New documents are OpenDocument files; the copy is docx / xlsx / pptx (LibreOffice, same sandbox as the PDF
  conversion) plus the printable PDF: about 4 s. A library document opened for editing keeps its format.
- **Always current.** The link office file <-> document is kept in `data/office/<user>/library.json` (file lock, atomic write,
  0600). Every stored change of a linked document updates the copy in place 4 s later, also an autosave or a closed browser tab:
  same id, title and upload date, new content and PDF (`DocStore.replace`). Plain 「存檔」/"save" does it at once. A document
  without a name stays out of the library until it is closed or saved there.
- **Close.** A new document asks for its name in the card (default filled in) and can be closed without a copy; an empty one just
  closes. The spoken "close" does not ask: the document goes to the library under its default name, and the answer says so.
- **Another name** ("save as") makes a new document; the one under the old name stays as it was. A name that is taken becomes
  「季報 (2)」, and the answer says so: nothing is overwritten.
- **Deleted meanwhile.** Library document deleted: the editor's file counts as new, an autosave does not bring it back. Office
  file deleted: "Edit" makes a new one from the library document.
- Opening without an app name (「打開季報」, "open the contract") still shows the preview; 「打開 Writer」 still opens a blank page.
  PDF, text and image files cannot be edited, and the assistant says so.

HTTP (own files only, errors `{"error","code"}`): `POST /api/office/{file_id}/library {"title": str|null}` -> `{"doc"}`, or 409
`{"code": "name_needed", "suggest", "blank"}`; `POST /api/office/open {"doc_id", "lang"}` -> the same event as a spoken "open
Writer"; `/api/health` has `"office"`. In a turn, `{"type": "office_saved", "file_id", "doc"|null, "code"}` tells the card what
became of the copy. Other features save an open card first with `save_open_document()` (`vv/office/library.py`).
Tests: `tests/test_office_library.py`, `tests/js/office_library.test.js`, `tests/test_office_library_e2e.py` (real editor).

Open items before wider use:
- **Separate origin for the editor.** Accepted for now (15 December 2026): it runs on the app's own origin.
- Check on the serving pod that the sandbox (Landlock) works there.

Known limits: an app restart invalidates open editors' tokens (edits since the last save are lost); the editor is served from
the app's own origin, so its scripts are trusted like ours; documents stay on disk with no total limit.
Not done: export/print/download inside the editor, a quota for `data/office`, idle close.

Isolation: RunPod's container blocks mount namespaces, so CODE falls back to its Landlock + seccomp sandbox (seen on this
pod: no privileges, `--require-landlock`). On a host kernel without Landlock it refuses to start; the package
`coolwsd-deprecated` (a helper with chroot capabilities) would then be needed.
