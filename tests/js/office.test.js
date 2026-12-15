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

test("closeMessages: saves before closing", () => {
  const m = O.closeMessages().map((s) => JSON.parse(s));
  assert.deepEqual(m.map((x) => x.MessageId), ["Host_PostmessageReady", "Action_Save", "Action_Close"]);
  assert.deepEqual(m[1].Values, { DontTerminateEdit: false, DontSaveIfUnmodified: true, Notify: false });
});
