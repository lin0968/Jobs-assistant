# Handoff: I0, office <-> library (branch ibon-i0-library)

How it works and the HTTP routes: docs/OFFICE.md, "Documents library". Contract C0 is implemented as written.

## For the other teams
- **I2**, "this document" with an open card: `from vv.office import SavedDoc, save_open_document`, then

      async for x in save_open_document(S.office_voice, S.office.library, token=..., user=..., doc=doc, lang=lang):
          if isinstance(x, SavedDoc): saved = x
          else: yield x            # events for the page: pass all of them on ("office_actions", then "office_saved")

  `doc` is the `doc` of `events()` (`{"app", "file_id"}`). `SavedDoc.error` is a full sentence in `lang`: say it as it is. A new
  document gets its default title ("Document 2026-12-16 0100"). Takes about 4 s when something changed, else no conversion.
- **I2**, order in `events()`: the library commands (`S.office_library.match`) see every sentence before `parse_docs` and voice
  editing, because an open name question takes the next sentence whatever it is. Keep `match()` first: it also ends the question.
- **I3**: `window.VVEditDoc(doc)` needs `doc.id` only, goes to Home, returns true / false, and shows its own errors. Show "Edit" for
  docx / xlsx / pptx when `/api/health` says `office: true`.
- **I1**: a document's content can change under its id (`DocStore.replace`). Anything prepared or cached per document must compare
  `DocMeta.sha256`, not the id. An id can also come back with other content after a delete and a new upload.

## Checked
- vv/docqa: the summary cache keys on the hash of the text: no change needed. Print links resolve the id when they are redeemed,
  so they always serve the current PDF. `/api/` answers are `no-store`, so no browser keeps an old PDF.

## Small patches in files that are not mine (optional, nothing depends on them)
- vv/docs/convert.py: `to_ooxml()` in vv/office/library.py repeats the sandbox of `office_to_pdf()` through its private helpers. A
  shared `convert_office(data, ext, target)` in convert.py would remove the copy.
- vv/office_actions/session.py: `save_open_document()` uses `_waiting`, `_Waiting` and `_timeout_ms` of OfficeVoice. A public
  method "send these actions and wait for the page" would be cleaner.
- docs/DOCUMENTS.md: ids are not "the hash of the content" any more after a replace; dedup goes by the stored sha256.
