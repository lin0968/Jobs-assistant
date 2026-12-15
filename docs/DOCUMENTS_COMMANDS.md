# Document voice commands (docs-commands, contract C2)

Code: `vv/commands/docs.py` (parser + executor), `vv/commands/docs_match.py` (name matching). Rules only; numbers,
pages and copies by code; the model never picks a file and the server never prints.

| Intent | zh examples | en examples | Action (`command` event, kind `docs`) |
|---|---|---|---|
| print by name | 列印季報、把季報印出來、请打印季度报告 | print the quarterly report | `print_confirm` (or `choose` / not found -> `list`) |
| print last upload | 把剛剛上傳的檔案印兩份 | print the file I just uploaded, two copies | `print_confirm` |
| print focus | 印這個、印第 3 到 5 頁，雙面 | print this, print pages 3 to 5 | `print_confirm` |
| options | 第2頁、第3到5頁、N份、雙面/單面、黑白/彩色 | page 2, pages 3 to 5, N copies, double-/single-sided, black and white / in colour | in `opts` |
| list | 我有哪些文件、顯示我的文件清單 | show my documents, what documents do I have | `list` |
| open | 打開合約、開啟季報 | open the contract | `open` |
| summarize | 幫我摘要這份報告 | summarize this document | spoken summary via `qa.summarize` |
| ask | 這份合約的付款期限是什麼時候？ | in this document, when is the payment due? | spoken answer via `qa.ask` |
| printer status | 列印機狀態、印表機狀態、現在用哪台印表機 | which printer is selected, printer status | `printer_status` |
| delete all | 刪除我所有的文件 | delete all my documents | `delete_confirm`, then `list` after "yes" |

- open/summarize/ask need a document word (合約, 報告, report, contract, document, …), an explicit reference
  (這份/this document) or one of the user's titles in the sentence (`known=`), so 「打開燈」 or "summarize the history
  of Rome" stay normal chat.
- Pending state (per user, 90 s): after `print_confirm`, `delete_confirm` or `choose`, short answers are routed to
  the documents executor: 好 / yes / 印吧 / OK -> confirm; 不要 / cancel / 算了 -> cancel; 第二個 / the second one /
  number 2 -> pick. Without a pending state these words are normal chat.
- Matching: NFKC, case, extension, separators, Traditional -> Simplified (small office-word map), difflib + substring
  + token cover + pinyin (pypinyin, optional), a few en<->zh synonyms (contract/合約, quarterly report/季報), recency
  bonus (up to +0.05, gone after 30 days). One clear match -> confirm; 2-3 within 0.08 -> choose; none (< 0.55) ->
  「找不到叫『…』的文件，要看文件清單嗎？」.
- Turn form: optional `printer` field (desktop default printer) is used in the confirmation line and printer status.
- Tests: tests/test_docs_commands.py (blind sets tests/commands_data/docs_zh.jsonl, docs_en.jsonl), tests/test_docs_match.py.
