"use strict";
// Unit tests for the pure helpers of static/office.js. Run: $NODE --test tests/js/
const test = require("node:test");
const assert = require("node:assert/strict");
const O = require("../../static/office.js");

const ORIGIN = "https://vv.example";
const ACTION = "/office/browser/abc123/cool.html?WOPISrc=https%3A%2F%2Fvv.example%2Fwopi%2Ffiles%2F1&lang=zh-TW";

test("safeAction: only same-origin /office/browser/.../cool.html", () => {
  assert.equal(O.safeAction(ACTION, ORIGIN), ACTION);
  for (const bad of [undefined, null, 5, "", "https://evil.example" + ACTION, "//evil.example" + ACTION, "javascript:alert(1)",
    "/office/browser/x/other.html", "/office/browser/x/cool.html/y", "/office/browser/x/y?a=/cool.html",
    "/office/browser/../../api/cool.html", "/office/browser/%2e%2e/cool.html", "/office/browser/..%2fx/cool.html",
    "/office/browser/x\\cool.html", "/office/browser//cool.html", "/api/cool.html", " " + ACTION, ACTION + "#x"]) {
    assert.equal(O.safeAction(bad, ORIGIN), null, String(bad));
  }
});

test("cardModel: labels, token and error cards", () => {
  const ev = { app: "calc", title: " Sheet 1 ", action: ACTION, access_token: "tok", access_token_ttl: 1700000000000 };
  assert.deepEqual(O.cardModel(ev, ORIGIN),
    { appKey: "office.calc", title: "Sheet 1", action: ACTION, token: "tok", ttl: 1700000000000 });
  assert.equal(O.cardModel({ app: "writer", error: "unavailable" }, ORIGIN).error, true);
  assert.equal(O.cardModel({ ...ev, action: "https://evil.example/" }, ORIGIN).error, true);
  assert.equal(O.cardModel({ ...ev, access_token: "" }, ORIGIN).error, true);
  assert.equal(O.appKey("constructor"), "office.office");
  for (const a of ["writer", "calc", "impress", "other"]) assert.ok(O.STRINGS[O.appKey(a)]);
  for (const s of Object.values(O.STRINGS)) assert.ok(s.en && s.zh);
});

test("saveMessages: asks for a confirmed save and does not close yet", () => {
  const m = O.saveMessages().map((s) => JSON.parse(s));
  assert.deepEqual(m.map((x) => x.MessageId), ["Host_PostmessageReady", "Action_Save"]);
  assert.equal(m[1].Values.Notify, true);
});

test("saveResult: the editor's answer", () => {
  const r = (Values) => O.saveResult(JSON.stringify({ MessageId: "Action_Save_Resp", Values }));
  assert.equal(r({ success: true }), "sent");
  assert.equal(r({ success: false, result: "unmodified" }), "unmodified");
  assert.equal(r({ success: false, result: { type: "string", value: "unmodified" } }), "unmodified");
  for (const v of [{ success: false, errorMsg: "savefailed" }, { success: "yes" }, {}, undefined]) assert.equal(r(v), "failed");
  for (const other of [null, 5, "", "Action_Save_Resp", JSON.stringify({ MessageId: "App_LoadingStatus", Values: { success: true } }),
    JSON.stringify({ MessageId: "Doc_ModifiedStatus", note: "Action_Save_Resp" })]) assert.equal(O.saveResult(other), null);
});

test("savedState: saved only when our server stored it", () => {
  const b = { stored: 1, failed: 0, last_ok: true };
  assert.equal(O.savedState("sent", b, b), null);
  assert.equal(O.savedState("sent", b, { stored: 2, failed: 0, last_ok: true }), true);
  assert.equal(O.savedState("sent", b, { stored: 1, failed: 1, last_ok: false }), false);
  assert.equal(O.savedState("failed", b, { stored: 2, failed: 0, last_ok: true }), false);
  assert.equal(O.savedState("unmodified", b, b), true);
  assert.equal(O.savedState("unmodified", b, { stored: 1, failed: 1, last_ok: false }), false);
});
