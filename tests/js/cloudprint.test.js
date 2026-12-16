"use strict";
// Unit tests for the pure core of static/cloudprint.js (printing at 7-ELEVEN): codes, expiry texts, what an action does
// to the cards, reminders (also after a laptop has slept). Run: node --test tests/js/
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"), path = require("node:path");
const I = require("../../static/i18n.js");
const P = require("../../static/cloudprint.js");

const HOUR = 3600, NOW = 1797400000;   // 2026-12-16 01:06:40 UTC
const JOB = { id: "j1", doc_id: "d1", title: "季報", files: [{ n: 1, name: "季報.pdf", pages: 3, size: 1234 }], pages: 3,
  cost: { bw: 9, color: 30, currency: "TWD" }, color: null, copies: 1, notes: [], warnings: [], created: NOW };
const code = (x) => Object.assign({ id: "c1", code: "1234567890", title: "季報", doc_id: "d1", pages: 3, cost: JOB.cost, added: NOW + 60,
  expires: NOW + 72 * HOUR, source: "typed", check: false, has_qr: false, reminded: [] }, x);
const act = (op, x) => Object.assign({ type: "cloudprint", op }, x);
const guide = (x) => Object.assign({ key: 1, kind: "guide", jobId: "j1", docId: "d1", created: NOW + 0.5, left: 1, codeIds: [] }, x);

test("strings: zh and en for every key, every key that is used exists, nothing claims an upload or a print", () => {
  const src = fs.readFileSync(path.join(__dirname, "../../static/cloudprint.js"), "utf8");
  for (const [k, v] of Object.entries(P.STRINGS)) {
    assert.ok(v.en && v.zh && I.has(k), k);
    assert.deepEqual((v.en.match(/\{\w+\}/g) || []).sort(), (v.zh.match(/\{\w+\}/g) || []).sort(), k);
    assert.doesNotMatch(v.en, /\b(was|has been|is|successfully) (uploaded|printed)\b/i, k);
    assert.doesNotMatch(v.zh, /已(經)?(上傳|列印|印好)|上傳(成功|完成)|列印(成功|完成)/, k);
  }
  for (const m of src.matchAll(/"(cloudprint\.[A-Za-z0-9_.]+)"/g)) assert.ok(I.has(m[1]), m[1]);
  for (const c of ["bad_code", "not_found", "not_printable", "too_large", "bad_image", "bad_request", "consent_needed", "whatever", ""]) {
    for (const s of [0, 400, 403, 404, 413, 415, 422, 429, 500]) assert.ok(I.has(P.errorKey(c, s)), `${c} ${s}`);
  }
  assert.equal(P.errorKey("bad_code", 400), "cloudprint.err.bad_code");
  assert.equal(P.errorKey("", 0), "cloudprint.err.net");
  assert.equal(P.errorKey("", 429), "cloudprint.err.busy");
});

test("the script never draws a QR code and never requests another site", () => {
  const src = fs.readFileSync(path.join(__dirname, "../../static/cloudprint.js"), "utf8");
  assert.doesNotMatch(src, /canvas|innerHTML|createElementNS|insertAdjacentHTML/);
  assert.equal((src.match(/https?:\/\//g) || []).length, 2);              // the two link addresses in PAGES
  for (const m of src.matchAll(/fetch\(([^,]+),/g)) assert.match(m[1], /^(`\/api\/cloudprint\/|fileUrl\()/);
});

test("codes: cleaning and groups", () => {
  assert.equal(P.cleanCode("123 456-7890"), "1234567890");
  assert.equal(P.cleanCode(" ab12–cd "), "AB12CD");
  assert.equal(P.cleanCode("１２３４５６７８９０"), "1234567890");
  for (const bad of ["", null, undefined, "12345", "12345678901", "1234#6789", "取件碼123456"]) assert.equal(P.cleanCode(bad), null, String(bad));
  assert.equal(P.groupCode("1234567890"), "123 456 7890");
  assert.equal(P.groupCode("AB12CD"), "AB1 2CD");
  assert.deepEqual([7, 8, 9].map((n) => P.codeGroups("123456789".slice(0, n)).map((g) => g.length)), [[3, 4], [4, 4], [3, 3, 3]]);
  for (const s of ["1", "123456", "1234567", "12345678", "123456789", "1234567890", "12345678901"]) assert.equal(P.codeGroups(s).join(""), s);
  assert.deepEqual(P.codeGroups(""), []);
});

test("expiry: rounded down, states, texts in zh and en", () => {
  const t = (s) => P.timeLeft(NOW + s, NOW);
  assert.deepEqual(t(72 * HOUR), { state: "ok", d: 3, h: 0, m: 0 });
  assert.equal(t(12 * HOUR + 1).state, "ok");
  assert.equal(t(12 * HOUR).state, "soon");
  assert.equal(t(2 * HOUR).state, "last");
  assert.equal(t(59).state, "expired");
  assert.equal(t(-5).state, "expired");
  assert.equal(P.leftText(NOW + 72 * HOUR - 1, NOW, "en"), "2 d 23 h");
  assert.equal(P.leftText(NOW + 2 * HOUR - 1, NOW, "zh"), "1 小時 59 分");
  assert.equal(P.leftText(NOW + 125, NOW, "zh"), "2 分鐘");
  const en = P.validText(NOW + 72 * HOUR, NOW, "en", "Asia/Taipei"), zh = P.validText(NOW + 72 * HOUR, NOW, "zh", "Asia/Taipei");
  assert.match(en, /^Valid until about Sat, 12\/19, 9:06\sAM \(3 d 0 h left\)$/);
  assert.match(zh, /12\/19.*9:06.*有效（還有 3 天 0 小時）$/);
  assert.match(P.validText(NOW, NOW, "en"), /probably expired/);
  // without the time of the upload only the latest possible time is known
  assert.match(P.validText(NOW + 72 * HOUR, NOW, "en", "Asia/Taipei", false), /72 hours after the upload: until .* at the latest/);
});

test("pages, copies and cost", () => {
  assert.equal(P.metaText(JOB, "en"), "3 pages · A4 about NT$9 black and white, NT$30 colour");
  assert.equal(P.metaText(Object.assign({}, JOB, { color: false, copies: 2 }), "zh"), "3 頁 · 2 份 · A4 黑白約 NT$9");
  assert.equal(P.metaText({ pages: 1, part: 2, parts: 3 }, "en"), "Part 2 of 3 · 1 page");
  assert.equal(P.metaText({ pages: 0, cost: null }, "en"), "");
  assert.equal(P.costText({ bw: 3, color: 10 }, true, "en"), "A4 colour about NT$10");
  assert.equal(P.sizeText(1234567), "1.2 MB");
  assert.equal(P.sizeText(10), "1 KB");
});

test("links: only 7-ELEVEN's https pages, only our own files", () => {
  assert.equal(P.officialUrl("https://print.ibon.com.tw/x?y=1", "F"), "https://print.ibon.com.tw/x?y=1");
  for (const u of ["http://print.ibon.com.tw/", "https://ibon.com.tw.evil.example/", "https://evilibon.com.tw/", "javascript:alert(1)",
    "https://a:b@print.ibon.com.tw/", "https://print.ibon.com.tw:8443/", "", null]) assert.equal(P.officialUrl(u, "F"), "F", String(u));
  assert.equal(P.localUrl("/api/cloudprint/jobs/j1/files/1", "F"), "/api/cloudprint/jobs/j1/files/1");
  for (const u of ["//evil/api/cloudprint/x", "/api/docs/1/pdf", "/api/cloudprint/../docs", "https://x/api/cloudprint/", undefined]) assert.equal(P.localUrl(u, "F"), "F");
});

test("actions: what each one does to the cards", () => {
  const none = { from: null, drop: [] };
  for (const op of ["consent", "preparing", "choose", "steps", "list"]) assert.deepEqual(P.plan(act(op), []), { kind: op, ...none });
  assert.deepEqual(P.plan(act("guide", { job: JOB }), []), { kind: "guide", ...none });
  assert.deepEqual(P.plan(act("code", { code: code() }), []), { kind: "code", ...none });
  assert.deepEqual(P.plan(act("delete_confirm", { code: code() }), []), { kind: "delete", ...none });
  assert.deepEqual(P.plan(act("ask_code"), []), { kind: "ask", ...none });
  assert.deepEqual(P.plan(act("deleted", { id: "c1" }), []), { kind: null, ...none, gone: "c1" });
  assert.deepEqual(P.plan(act("none"), []), { kind: null, ...none });
  for (const bad of [null, {}, act("dance"), { type: "docs", op: "list" }, act("guide"), act("code"), act("delete_confirm")]) assert.equal(P.plan(bad, []), null);
});

test("actions: preparing becomes the guide, answered questions go away, a new guide replaces the old one", () => {
  const open = [guide({ key: 1 }), { key: 2, kind: "choose" }, { key: 3, kind: "preparing" }, guide({ key: 4, docId: "d2", jobId: "j9" })];
  assert.deepEqual(P.plan(act("guide", { job: JOB }), open), { kind: "guide", from: 3, drop: [2, 1] });
  assert.deepEqual(P.plan(act("preparing"), [{ key: 1, kind: "consent" }, { key: 2, kind: "code", codeId: "c1" }]), { kind: "preparing", from: null, drop: [1] });
  assert.deepEqual(P.plan(act("none"), [{ key: 5, kind: "delete", codeId: "c1" }]), { kind: null, from: null, drop: [5] });
  assert.deepEqual(P.plan(act("list"), [{ key: 6, kind: "list" }]), { kind: "list", from: null, drop: [6] });
});

test("actions: a spoken code turns the open guide of its job into the code card", () => {
  assert.deepEqual(P.plan(act("code", { code: code() }), [guide()]), { kind: "code", from: 1, drop: [] });
  assert.equal(P.plan(act("code", { code: code({ job_id: "j1", doc_id: "other" }) }), [guide()]).from, 1);
  assert.equal(P.plan(act("code", { code: code({ job_id: "j2" }) }), [guide()]).from, null);      // another job of the same document
  assert.equal(P.plan(act("code", { code: code({ doc_id: "d2" }) }), [guide()]).from, null);      // another document
  assert.equal(P.plan(act("code", { code: code({ doc_id: null }) }), [guide({ docId: undefined })]).from, null);
  assert.equal(P.plan(act("code", { code: code({ added: NOW - HOUR }) }), [guide()]).from, null); // "show my code": an older one
  // several parts: the guide stays until the last code, and a code it has already does not end it
  assert.deepEqual(P.plan(act("code", { code: code() }), [guide({ left: 2 })]), { kind: "code", from: null, drop: [], counts: 1 });
  assert.equal(P.plan(act("code", { code: code() }), [guide({ left: 1, codeIds: ["c1"] })]).from, null);
  // the card of this code is in the chat already: it moves, no second one
  assert.deepEqual(P.plan(act("code", { code: code() }), [{ key: 7, kind: "code", codeId: "c1" }, guide({ left: 2 })]), { kind: "code", from: 7, drop: [] });
  assert.deepEqual(P.plan(act("ask_code"), [guide({ key: 8 })]), { kind: null, from: null, drop: [], focus: 8 });
});

// A clock whose timers stand still while the laptop sleeps.
function clock(start) {
  let wall = start, awake = 0, seq = 0;
  const timers = new Map();
  const c = {
    now: () => wall, count: () => timers.size,
    schedule: (fn, ms) => { timers.set(++seq, { at: awake + ms / 1000, fn }); return seq; },
    unschedule: (h) => timers.delete(h),
    sleep: (s) => { wall += s; },
    run: async (s) => {
      const end = awake + s;
      for (;;) {
        const [id, t] = [...timers].sort((a, b) => a[1].at - b[1].at)[0] || [];
        if (!t || t.at > end) break;
        timers.delete(id); wall += t.at - awake; awake = t.at; t.fn();
        await new Promise((r) => setImmediate(r));
      }
      wall += end - awake; awake = end;
    },
  };
  return c;
}
function reminders(c, first) {
  const shown = [], asked = [];
  const r = P.createReminders({ now: c.now, schedule: c.schedule, unschedule: c.unschedule,
    show: (p, mark) => shown.push([p.id, mark, Math.round((p.expires - c.now()) / 60)]),
    first: async (id, mark) => { asked.push(`${id} ${mark}`); return first ? first(id, mark) : true; } });
  return { r, shown, asked };
}

test("reminders: 12 h and 2 h before the end, once each", async () => {
  const c = clock(NOW), { r, shown } = reminders(c);
  await r.set([code(), code({ id: "c2", expires: NOW + 100 * HOUR })]);
  await c.run(59 * HOUR);
  assert.deepEqual(shown, []);
  await c.run(2 * HOUR);
  assert.deepEqual(shown, [["c1", "12h", 720]]);
  await c.run(10 * HOUR);
  assert.deepEqual(shown, [["c1", "12h", 720], ["c1", "2h", 120]]);
  await c.run(60 * HOUR);
  assert.deepEqual(shown.map((s) => s.slice(0, 2)).slice(2), [["c2", "12h"], ["c2", "2h"]]);
  assert.equal(r.armed(), false);                       // nothing left to wait for
});

test("reminders: a sleeping laptop loses none", async () => {
  const c = clock(NOW), { r, shown } = reminders(c);
  await r.set([code()]);
  await c.run(10 * HOUR);
  c.sleep(51 * HOUR);                                   // 11 h left when it wakes up
  await c.run(61);                                      // no event needed: the next check is at most a minute away
  assert.deepEqual(shown.map((s) => s[1]), ["12h"]);
  c.sleep(9.5 * HOUR);
  await r.check();                                      // the tab is visible again
  assert.deepEqual(shown.map((s) => s[1]), ["12h", "2h"]);
  assert.ok(shown[1][2] < 120 && shown[1][2] > 80);
  // asleep through both: only the nearer one; after the end: none
  const c2 = clock(NOW), b = reminders(c2);
  await b.r.set([code(), code({ id: "c2", expires: NOW + 60 * HOUR })]);
  c2.sleep(71 * HOUR);
  await c2.run(120);
  assert.deepEqual(b.shown.map((s) => s.slice(0, 2)), [["c1", "2h"]]);
});

test("reminders: one tab only, offline asks again, deleted and changed codes", async () => {
  const c = clock(NOW), other = reminders(c, async () => false);
  await other.r.set([code({ expires: NOW + 11 * HOUR })]);
  await other.r.check();
  assert.deepEqual([other.shown, other.asked], [[], ["c1 12h"]]);

  let down = true;
  const c2 = clock(NOW), off = reminders(c2, async () => { if (down) throw new Error("offline"); return true; });
  await off.r.set([code({ expires: NOW + 11 * HOUR })]);
  assert.deepEqual(off.shown, []);
  down = false;
  await c2.run(61);
  assert.deepEqual(off.shown.map((s) => s[1]), ["12h"]);

  const c3 = clock(NOW), d = reminders(c3);
  await d.r.set([code(), code({ id: "c2" })]);
  d.r.remove("c1");
  await d.r.put(code({ id: "c2", code: "5555555555" }));
  await c3.run(61 * HOUR);
  assert.deepEqual(d.asked, ["c2 12h"]);
  // two checks at the same time ask once
  const c4 = clock(NOW), e = reminders(c4);
  e.r.set([code({ expires: NOW + HOUR })]);
  await Promise.all([e.r.check(), e.r.check()]);
  assert.deepEqual(e.asked, ["c1 2h"]);
  assert.deepEqual(P.dueMark(code({ expires: NOW + HOUR, reminded: ["2h"] }), NOW), null);
  assert.equal(P.nextCheckMs([], NOW), null);
});
