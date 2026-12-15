"use strict";
// Voice editing in static/office.js: the page's own action check, the script messages, and run() with a fake editor.
const test = require("node:test");
const assert = require("node:assert/strict");
const O = require("../../static/office.js");

const ID = "0123456789abcdef", FILE = "fedcba9876543210";
const COMMAND = "vnd.sun.star.script:vv_office.py$run?language=Python&location=share";
const answer = (body, commandName = COMMAND, extra = {}) => JSON.stringify({ MessageId: "CallPythonScript-Result",
  Values: { commandName, success: true, result: { type: "string", value: typeof body === "string" ? body : JSON.stringify(body) }, ...extra } });

test("checkActions: catalogue actions pass", () => {
  const good = {
    writer: [{ op: "insert_text", text: "hello 你好", where: "cursor" }, { op: "new_paragraph", count: 2 }, { op: "delete", target: "last_paragraph" },
      { op: "select", target: "text", find: "abc" }, { op: "replace", find: "a", with: "", all: false },
      { op: "format", target: "auto", bold: true, size: { mul: 2 }, color: "#FF0000", highlight: "none", font: "Carlito" },
      { op: "para", target: "title", align: "center", style: "heading1", list: "none", spacing: 1.15 }, { op: "clear_format", target: "all" },
      { op: "insert_table", rows: 3, cols: 4 }, { op: "page_break" }, { op: "insert_date", kind: "date", lang: "zh" }, { op: "undo", count: 1 },
      { op: "redo" }, { op: "read", target: "all" }, { op: "info", what: "words" }, { op: "save" }, { op: "close" }],
    calc: [{ op: "goto", cell: "B2" }, { op: "set_cell", cell: null, value: 5 }, { op: "set_cell", cell: "A1", value: "Total" },
      { op: "formula", fn: "sum", range: "B:B", cell: null }, { op: "number_format", range: "A1:B10", kind: "twd", decimals: null },
      { op: "col_width", col: "B", width: "auto" }, { op: "sort", range: null, by: "B", desc: true, header: "auto" },
      { op: "insert_row", at: null, count: 1 }, { op: "delete_col", at: "C", count: 2 }, { op: "clear_cells", range: "3:3" },
      { op: "format", range: "A1:C1", bold: true, size: { abs: 14 } }, { op: "read", range: null }],
    impress: [{ op: "new_slide", layout: "title_content", title: "Plan", body: "a\nb" }, { op: "set_title", text: "Hi" }, { op: "goto_slide", to: "next" },
      { op: "goto_slide", to: 3 }, { op: "delete_slide", at: null }, { op: "format", target: "title", size: { add: 4 } }],
  };
  for (const [app, list] of Object.entries(good)) for (const a of list) assert.equal(O.checkActions([a], app), null, JSON.stringify(a));
});

test("checkActions: anything else refuses the whole list", () => {
  const fine = { op: "undo", count: 1 };
  for (const a of [null, 5, [], {}, { op: "run_macro" }, { op: "constructor" }, { op: "__proto__" }, { op: "undo", count: 21 }, { op: "undo", extra: 1 },
    { op: "insert_text" }, { op: "insert_text", text: "" }, { op: "insert_text", text: "x".repeat(8001) }, { op: "insert_text", text: "a\u0000" },
    { op: "format", target: "auto" }, { op: "format", target: "auto", size: { abs: 500 } }, { op: "format", size: { abs: 12, mul: 2 } },
    { op: "format", color: "red" }, { op: "format", color: "none" }, { op: "format", font: "Evil" }, { op: "format", bold: "yes" }, { op: "format", target: "everything", bold: true },
    { op: "select", target: "text" }, { op: "select", target: "all", find: "x" }, { op: "insert_table", rows: 0, cols: 2 }, { op: "para", spacing: 3 }]) {
    assert.equal(O.checkActions([fine, a], "writer"), "bad_action", JSON.stringify(a));
  }
  for (const v of ["=1+1", " =HYPERLINK(1)", NaN, Infinity, true, null, {}]) assert.equal(O.checkActions([{ op: "set_cell", cell: "A1", value: v }], "calc"), "bad_action");
  for (const range of ["A0", "a1", "A1;B2", "A1:B", "$A$1", "Sheet2.A1", "AAAA1"]) assert.equal(O.checkActions([{ op: "clear_cells", range }], "calc"), "bad_action", range);
  assert.equal(O.checkActions([{ op: "new_slide" }], "writer"), "unsupported");
  assert.equal(O.checkActions([], "writer"), "bad_action");
  assert.equal(O.checkActions([fine], "draw"), "bad_action");
  assert.equal(O.checkActions(Array(21).fill(fine), "writer"), "bad_action");
});

test("splitActions: save and close alone, the rest together", () => {
  const [a, b, c] = [{ op: "undo" }, { op: "redo" }, { op: "page_break" }];
  assert.deepEqual(O.splitActions([a, b, { op: "save" }, c, { op: "close" }]), [{ actions: [a, b] }, { page: "save" }, { actions: [c] }, { page: "close" }]);
});

test("scriptMessage and scriptAnswer", () => {
  const m = JSON.parse(O.scriptMessage(ID, [{ op: "undo" }]));
  assert.deepEqual([m.MessageId, m.ScriptFile, m.Function, m.Values.request.type], ["CallPythonScript", "vv_office.py", "run", "string"]);
  assert.deepEqual(JSON.parse(m.Values.request.value), { v: 1, id: ID, actions: [{ op: "undo" }] });
  const ok = { v: 1, id: ID, ok: true, error: null, results: [{ op: "info", ok: true, value: 12, deep: { a: 1 }, text: "x".repeat(9000) }] };
  const a = O.scriptAnswer(answer(ok), ID);
  assert.equal(a.ok, true); assert.equal(a.error, null);
  assert.deepEqual(Object.keys(a.results[0]), ["op", "ok", "value", "text"]); assert.equal(a.results[0].text.length, 2000);
  assert.deepEqual(O.scriptAnswer(answer({ ...ok, ok: false, error: "not_found", results: [] }), ID), { ok: false, error: "not_found", results: [] });
  assert.equal(O.scriptAnswer(answer({ ...ok, ok: false, error: "<b>" }), ID).error, "failed");
  assert.equal(O.scriptAnswer(answer({ ...ok, id: FILE }), ID), "other");
  assert.equal(O.scriptAnswer(answer(ok, ".uno:Save"), ID), "other");
  assert.equal(O.scriptAnswer(answer("probe"), ID).error, "failed");
  assert.equal(O.scriptAnswer(JSON.stringify({ MessageId: "CallPythonScript-Result", Values: { commandName: COMMAND, success: false } }), ID).error, "failed");
  for (const other of [null, 5, "", "CallPythonScript-Result", JSON.stringify({ MessageId: "App_LoadingStatus", x: "CallPythonScript-Result" })]) assert.equal(O.scriptAnswer(other, ID), null);
});
