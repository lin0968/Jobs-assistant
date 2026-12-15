# Handoff from docs-commands (D2)

## Coordinator / merge
- `vv/server.py`: only the turn-flow block (marked `# docs-commands`): import, `S.docs`, `_docs_executor()`, the
  `printer` form field, and the parse/run lines in `events()`. `_docs_executor()` imports `vv.docs.DocStore` lazily and
  returns None (document commands off) while `vv.docs` is missing, so this branch is green without D1. After the D1
  merge it builds `DocsExecutor(DocStore(data_dir_for(users)), qa=DocQA(store, S.assistant.llm.complete))` when
  `vv.docqa` (D5) is importable; otherwise qa=None ("not available yet" line).
- Confirm uses `vv.docs.printjobs.make_job(store, user, doc_id, opts)` (guarded import). opts sent:
  `{"copies", "pages", "duplex": "simplex|long|short", "color": bool}`. When the user said nothing about duplex/colour,
  the action `opts` has `duplex: ""` and `color: null` (= printer default), but make_job gets "simplex"/true because
  C1 lists only those values. D1/D4: if you prefer "use the printer default", accept "" / null and I'll pass them through.
- `parse_docs(text, pending, known=())`: extra optional `known` (the user's titles) so a question naming a title
  counts as a document reference. `DocCommand` has an extra `index` field and op `pick` (choice resolution).

## D3 (page, static/docs.js)
- Extra actions beyond C2: `{"type":"docs","op":"delete_confirm","count":n}` (spoken "yes" deletes; the page may show
  a card), and after a confirmed delete-all: `{"type":"docs","op":"list","q":""}` with `data.deleted`.
- Summary/ask answers come as `op:"none"` with `data.doc_id`; the answer is the spoken/done text.
- A tap on Print/Cancel in the confirmation card does not clear the server's pending state (it expires after 90 s);
  saying "yes" after a tap would issue a second job. Suggest the card, on tap, also send nothing by voice; or ask
  the coordinator for a `POST /api/docs/pending/cancel` later.
