# Editing Writer / Calc / Impress by voice

Say or type a command in the chat; it runs in the document card that was used last. English, 國語 and Simplified Chinese.
Every command is one undo step: 「復原」 / "undo" takes it back.

| | English | 中文 |
|---|---|---|
| Open | "open Writer", "open Calc", "open Impress" | 「打開 Writer」 |
| Write | "write hello" (opens Writer if nothing is open), "new paragraph" | 「寫 你好世界」、「換行」 |
| Draft by the assistant | "write a short paragraph about summer" | 「寫一段關於夏天的文字」、「寫一封信給…」 |
| Style | "make it bold", "italic", "underline the title" | 「加粗」、「斜體」、「標題加底線」 |
| Size | "font size 24", "make the text twice as big", "half the size", "bigger" | 「字體大小24」、「字放大兩倍」、「字縮小一半」、「大一點」 |
| Colour | "make the title red", "highlight it yellow" | 「標題改成紅色」 |
| Paragraph | "center the text", "heading 1", "bullet list", "line spacing 1.5" | 「置中」、「標題一」、「項目符號」 |
| Change | "replace cat with dog", "delete the last paragraph" | 「把貓改成狗」、「刪除最後一段」 |
| Several at once | "write hello in red and bold" | 「寫 hello，加粗，置中」 |
| Undo, save | "undo", "redo", "save", "close the document" | 「復原」、「重做」、「儲存」、「關閉文件」 |
| **Calc** | "put 50 in A2", "sum column A", "make A1 bold", "format A1 as US dollars", "sort by column B" | 「A1 輸入 100」、「A1到A10加總」、「A1改成台幣格式」 |
| **Impress** | "add a slide titled Sales", "set the title to Plan", "next slide" | 「新增投影片，標題是…」、「下一張投影片」 |

Without a target, a command changes the selection, else the text just written, else the current paragraph (Calc: the
current cell). Questions, music, timers and small talk go to the assistant as before.

It asks first ("yes" / 「好」 within 60 s; any other sentence drops it) before: replace all, deleting everything, rows, columns
or a slide, and clearing more than one cell.

## How it works

1. The page sends the open document (`office` field) with the turn. `vv/office_actions/parse.py` (rules only, no model) turns
   the sentence into actions of a fixed catalogue (`schema.py`); numbers, sizes, colours and cells are read by code. For a draft
   the language model writes the text only; it goes in as one `insert_text`.
2. The server streams an `office_actions` event. `static/office.js` waits for the editor, checks the actions again and calls
   the script `vv_office.py` in Collabora through its postMessage API (`CallPythonScript`).
3. The script (`scripts/collabora/`) checks once more, makes the change as one undo step and answers. The page posts that to
   `/api/office/result`; only then does the assistant say "Done" / 「好了」. Without an answer it says that it did not work.

## Settings

| Variable | |
|---|---|
| `VV_OFFICE=1` | the editor and everything here (default off), see OFFICE.md |
| `VV_OFFICE_VOICE=0` | editor on, voice editing off |

`scripts/install_collabora.sh` also installs the two Python packages of Collabora and our scripts (machine-wide, in
`/opt/collaboraoffice/share/Scripts/python`); restart Collabora after a change. `scripts/start_collabora.sh` allows macros.

Versions are pinned in `scripts/install_collabora.sh` (`OFFICE_VERSION`, `SERVER_VERSION`) and in apt: no pod start upgrades them.
At each start `start_runpod.sh` runs `install_collabora.sh check`; if the scripting interface is missing, `logs/app.log` gets
"office: voice editing is OFF, the editor itself works: <reason>" and the editor runs without voice editing.

## Security

- Only catalogue actions run; an unknown action, field or value refuses the whole command. No model output is ever a command.
- Collabora runs installed, trusted scripts only (`macro_security_level=3`): macros inside a document do not run. Its sample
  scripts are removed.
- A result is accepted only from the session that owns the command; 40 commands per minute and user. Text starting with `=` is
  not written to a cell as a formula. Logs hold the action names, never document text.

## Known limits

- The document must be open in the page; the command goes to the document used last. Text only in our catalogue: no images,
  charts, columns, comments or tracked changes by voice.
- Chinese drafts and names heard by speech recognition can be wrong: look, then say 「復原」.
- Other Impress layouts and free text boxes, and formulas other than sum / average / min / max / count, are typed by hand.
- The second document after each Collabora start takes about 20 s to open (its process starter miscounts at startup and is reset
  after that time); a command sent before it is open can end with "the document did not answer" (12 s limit): nothing
  was changed, say it again. Later documents open in about a second.
- Our Collabora scripts use the `com.sun.star` UNO API, which Collabora marks as legacy and may remove in a later release. The
  editor's own notice about it is hidden (`hide_legacy_script_warning`), so nothing in the page will warn us: after every
  Collabora version change run `tests/test_office_scripts_*.py` and `tests/test_office_voice_e2e.py` before deploying.

## Tests

    python -m pytest tests/test_office_voice_e2e.py -q        # fake models, real Collabora + browser; VV_E2E_PORT, VV_E2E_OFFICE_PORT
    VV_TRY_PASSWORD=... python scripts/office_voice_try.py --user NAME --shots DIR "write hello" "make it bold"   # any instance
