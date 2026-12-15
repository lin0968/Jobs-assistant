# Writer, Calc and Impress in the chat (branch office-collabora)

「打開 Writer / Calc / Impress」 or "open Writer / Calc / Impress" opens a new blank document in a chat card. The editor is
Collabora Online Development Edition (CODE, MPL-2.0), installed from Collabora's signed packages, no Docker.

    scripts/install_collabora.sh                  # root; idempotent; packages cached in /workspace/.cache/collabora
    scripts/start_collabora.sh APP_PORT 9980      # foreground, 127.0.0.1 only; VV_OFFICE_TLS=false for a plain-http page
    VV_OFFICE=1 VV_OFFICE_PORT=9980               # environment of the app (off by default)

- `vv/office/service.py`: the WOPI host (`/wopi/files/...`, loopback and token only) and the proxy (`/office/...`, login needed;
  only the editor's static files, its page and the document socket pass).
- `vv/office/tokens.py`: one token per user and file, in memory; 30 min after the editor closes, 12 h at most.
- `vv/office/storage.py`: `OfficeStorage` is the interface (create/stat/read/write) the documents library can implement;
  `FolderStorage` keeps files in `data/office/<user>/`, 50 MB per file.

On the pod, `VV_OFFICE=1` in `runpod.env` is enough: `start_runpod.sh` (also used by `pod_bootstrap.sh`) installs from the
cache if needed and starts Collabora before the app; log `logs/collabora.log`. Any failure is noted in `logs/app.log` and the
app starts without the feature. A stop ends Collabora first, so open documents can still be saved.

Closing a card shows "Saved" only after the editor confirms the upload to our server; on a failure, or after 20 s without
an answer, it shows "Not saved" and the editor stays open.

Open items before wider use:
- **Separate origin for the editor.** Accepted for now (15 December 2026): it runs on the app's own origin.
- Storage moves to the documents library when the branches are integrated (`OfficeStorage`).
- Check on the serving pod that the sandbox (Landlock) works there.

Known limits: an app restart invalidates open editors' tokens (edits since the last save are lost); the editor is served from
the app's own origin, so its scripts are trusted like ours; documents stay on disk with no total limit.
Not done: open by name, upload, export/print/download, quotas, idle close, browser tests in the suite.

Isolation: RunPod's container blocks mount namespaces, so CODE falls back to its Landlock + seccomp sandbox (seen on this
pod: no privileges, `--require-landlock`). On a host kernel without Landlock it refuses to start; the package
`coolwsd-deprecated` (a helper with chroot capabilities) would then be needed.
