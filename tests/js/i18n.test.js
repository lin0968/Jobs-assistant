"use strict";
// Unit tests for static/i18n.js (interface language). Run: $NODE --test tests/js/
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const I = require("../../static/i18n.js");

const STATIC = path.join(__dirname, "..", "..", "static");

test("t: interface language first, the other second; one: a single language", () => {
  assert.equal(I.t("btn.settings", "en"), "Settings 設定");
  assert.equal(I.t("btn.settings", "zh"), "設定 Settings");
  assert.equal(I.one("btn.settings", "en"), "Settings");
  assert.equal(I.one("btn.settings", "zh"), "設定");
});

test("unknown key returns the key; unknown language means the current one", () => {
  assert.equal(I.t("no.such.key", "en"), "no.such.key");
  assert.equal(I.one("no.such.key", "zh"), "no.such.key");
  assert.equal(I.getLang(), "en");
  assert.equal(I.one("btn.send"), "Send");
  assert.equal(I.one("btn.send", "fr"), "Send");
});

test("placeholders are filled in both languages", () => {
  assert.equal(I.one("heard", "zh", { lang: "國語" }), "聽到：國語");
  assert.equal(I.t("sys.errorStatus", "en", { status: 429 }), "Error 429 錯誤 429");
  assert.equal(I.one("heard", "en"), "Heard: {lang}", "missing vars stay visible");
});

test("add registers new strings, identical texts are shown once, bad entries are rejected", () => {
  I.add({ "test.play": { en: "Play", zh: "播放" }, "test.name": { en: "YouTube", zh: "YouTube" } });
  assert.equal(I.t("test.play", "zh"), "播放 Play");
  assert.equal(I.t("test.name", "en"), "YouTube");
  assert.ok(I.has("test.play"));
  assert.throws(() => I.add({ "test.bad": { en: "Only English" } }));
  assert.throws(() => I.add({ "test.bad": { en: "", zh: "空" } }));
  assert.ok(!I.has("test.bad"));
});

test("every key has non-empty en and zh texts and a namespace", () => {
  const keys = I.keys();
  assert.ok(keys.length > 50);
  for (const k of keys) {
    const e = I.entry(k);
    assert.ok(typeof e.en === "string" && e.en.trim(), `${k} en`);
    assert.ok(typeof e.zh === "string" && e.zh.trim(), `${k} zh`);
    if (!k.startsWith("test.")) assert.ok(k === "heard" || /^[a-z]+\.[A-Za-z0-9]+$/.test(k), k);
  }
});

test("every data-i18n key used in index.html and login.html exists", () => {
  for (const f of ["index.html", "login.html"]) {
    const html = fs.readFileSync(path.join(STATIC, f), "utf8");
    const used = [...html.matchAll(/data-i18n(?:-aria|-title|-placeholder|-alt)?="([^"]+)"/g)].map((m) => m[1]);
    assert.ok(used.length >= 3, f);
    for (const k of used) assert.ok(I.has(k), `${f}: ${k}`);
  }
});

test("every I.t / I.one key used in app.js and login.js exists", () => {
  for (const f of ["app.js", "login.js"]) {
    const js = fs.readFileSync(path.join(STATIC, f), "utf8");
    const used = [...js.matchAll(/I\.(?:t|one)\("([^"]+)"/g)].map((m) => m[1]);
    assert.ok(used.length > 2, f);
    for (const k of used) assert.ok(I.has(k), `${f}: ${k}`);
  }
});

test("setLang / apply are no-ops without a document; onChange fires and can be removed", () => {
  const seen = [];
  const off = I.onChange((l) => seen.push(l));
  assert.equal(I.setLang("zh"), "zh");
  assert.equal(I.getLang(), "zh");
  assert.equal(I.one("btn.send"), "送出");
  assert.equal(I.setLang("xx"), "en", "invalid -> English");
  off();
  I.setLang("zh");
  assert.deepEqual(seen, ["zh", "en"]);
  assert.doesNotThrow(() => I.apply(null, "en"));
  I.setLang("en");
});

// Minimal DOM stand-in: elements with attributes and textContent, querySelectorAll on attribute selectors.
function fakeElement(attrs) {
  const a = { ...attrs };
  return {
    textContent: "",
    getAttribute: (n) => (n in a ? a[n] : null),
    setAttribute: (n, v) => { a[n] = String(v); },
    hasAttribute: (n) => n in a,
    attrs: a,
  };
}
function fakeRoot(elements) {
  return {
    querySelectorAll(sel) {
      const names = sel.split(",").map((s) => s.trim().replace(/^\[|\]$/g, ""));
      return elements.filter((el) => names.some((n) => el.hasAttribute(n)));
    },
  };
}

test("apply fills text and attributes under a root, one-language elements get one language", () => {
  const label = fakeElement({ "data-i18n": "btn.send" });
  const btn = fakeElement({ "data-i18n-aria": "btn.settings", "data-i18n-title": "btn.settings" });
  const input = fakeElement({ "data-i18n-placeholder": "chat.placeholder" });
  const keys = fakeElement({ "data-i18n": "footer.keys", "data-i18n-one": "" });
  const plain = fakeElement({ id: "x" });
  const root = fakeRoot([label, btn, input, keys, plain]);
  I.apply(root, "zh");
  assert.equal(label.textContent, "送出 Send");
  assert.equal(btn.attrs["aria-label"], "設定 Settings");
  assert.equal(btn.attrs.title, "設定 Settings");
  assert.equal(input.attrs.placeholder, "輸入訊息… Type a message…");
  assert.equal(keys.textContent, "M 靜音 · Esc 停止");
  assert.equal(plain.textContent, "");
  I.apply(root, "en");
  assert.equal(label.textContent, "Send 送出");
});

test("setLang with a document applies it and sets <html lang>", () => {
  const label = fakeElement({ "data-i18n": "btn.logout" });
  const doc = fakeRoot([label]);
  doc.documentElement = { lang: "" };
  global.document = doc;
  try {
    I.setLang("zh");
    assert.equal(doc.documentElement.lang, "zh-Hant-TW");
    assert.equal(label.textContent, "登出 Log out");
    I.setLang("en");
    assert.equal(doc.documentElement.lang, "en");
    assert.equal(label.textContent, "Log out 登出");
  } finally {
    delete global.document;
    I.setLang("en");
  }
});

test("languages: en, zh, es, hi with html lang and native names", () => {
  assert.deepEqual(I.LANGS, ["en", "zh", "es", "hi"]);
  assert.equal(I.HTML_LANG.es, "es");
  assert.equal(I.HTML_LANG.hi, "hi");
  assert.equal(I.HTML_LANG.zh, "zh-Hant-TW");
  assert.deepEqual(I.LANG_LABELS, { en: "English", zh: "繁體中文", es: "Español", hi: "हिन्दी" });
});

test("es / hi: one gives the chosen language, t gives it followed by English; en / zh unchanged", () => {
  assert.equal(I.one("btn.settings", "es"), "Ajustes");
  assert.equal(I.one("btn.settings", "hi"), "सेटिंग्स");
  assert.equal(I.t("btn.settings", "es"), "Ajustes Settings");
  assert.equal(I.t("btn.settings", "hi"), "सेटिंग्स Settings");
  assert.equal(I.t("btn.settings", "en"), "Settings 設定");
  assert.equal(I.t("btn.settings", "zh"), "設定 Settings");
  assert.equal(I.t("conn.error", "es"), "Error", "same text shown once");
  assert.equal(I.one("heard", "es", { lang: "Español" }), "Oído: Español");
  assert.equal(I.t("sys.errorStatus", "hi", { status: 500 }), "त्रुटि 500 Error 500");
});

test("add: es / hi optional, missing ones fall back to English", () => {
  I.add({ "test.two": { en: "Stop", zh: "停止" }, "test.four": { en: "Next", zh: "下一首", es: "Siguiente", hi: "अगला" } });
  assert.equal(I.one("test.two", "es"), "Stop");
  assert.equal(I.t("test.two", "hi"), "Stop");
  assert.equal(I.t("test.two", "en"), "Stop 停止");
  assert.equal(I.one("test.four", "es"), "Siguiente");
  assert.equal(I.t("test.four", "hi"), "अगला Next");
});

test("setLang accepts es and hi", () => {
  assert.equal(I.setLang("hi"), "hi");
  assert.equal(I.one("btn.send"), "भेजें");
  assert.equal(I.setLang("es"), "es");
  assert.equal(I.setLang("fr"), "en");
  assert.equal(I.getLang(), "en");
});

test("every base key in i18n.js has es and hi translations (hi in Devanagari)", () => {
  const src = fs.readFileSync(path.join(STATIC, "i18n.js"), "utf8");
  const base = src.slice(src.indexOf("base strings"));
  const keys = [...base.matchAll(/^\s*"([a-zA-Z.0-9]+)": \{/gm)].map((m) => m[1]);
  assert.ok(keys.length > 100, String(keys.length));
  const fresh = require("node:vm");
  const ctx = { self: {} };
  fresh.runInNewContext(src, ctx);
  const J = ctx.self.VVI18n;
  let deva = 0;
  for (const k of keys) {
    const e = J.entry(k);
    assert.ok(e.es && e.es.trim(), `${k} es`);
    assert.ok(e.hi && e.hi.trim(), `${k} hi`);
    if (/[\u0900-\u097F]/.test(e.hi)) deva++;
    assert.deepEqual(e.es.match(/\{\w+\}/g), e.en.match(/\{\w+\}/g), `${k} es placeholders`);
    assert.deepEqual(e.hi.match(/\{\w+\}/g), e.en.match(/\{\w+\}/g), `${k} hi placeholders`);
  }
  assert.ok(deva >= keys.length - 2, `${deva}/${keys.length} hi strings in Devanagari`);
  const esSame = keys.filter((k) => J.entry(k).es === J.entry(k).en);
  assert.ok(esSame.length <= 10, esSame.join(","));
});
