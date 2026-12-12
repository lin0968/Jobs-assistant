// Login form: POST /api/login (JSON); on success the server sets an HttpOnly session cookie.
// Interface language: the uiLang field of the page settings ("vv.settings.v1" in localStorage), read here
// directly (no core.js on this page); anything but "zh" means English first.
"use strict";
const I = window.VVI18n;
const form = document.getElementById("loginForm");
const btn = document.getElementById("loginBtn");
const err = document.getElementById("error");
const notice = document.getElementById("notice");

function storedUiLang() {
  try {
    const s = JSON.parse(window.localStorage.getItem("vv.settings.v1") || "null");
    return s && typeof s === "object" && ["zh", "es", "hi"].includes(s.uiLang) ? s.uiLang : "en";
  } catch {
    return "en";   // storage blocked or corrupt
  }
}
I.setLang(storedUiLang());
document.title = I.one("login.pageTitle");

const params = new URLSearchParams(location.search);
if (params.has("expired")) { notice.textContent = I.t("login.expired"); notice.hidden = false; }
if (params.has("logout")) { notice.textContent = I.t("login.loggedOut"); notice.hidden = false; }

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  err.hidden = true; btn.disabled = true;
  try {
    const r = await fetch("/api/login", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: form.username.value.trim(), password: form.password.value }),
    });
    if (r.ok) { location.replace("/"); return; }
    let msg = I.t("sys.errorStatus", undefined, { status: r.status });
    try { msg = (await r.json()).error || msg; } catch { /* not JSON */ }
    err.textContent = msg; err.hidden = false;
    form.password.value = ""; form.password.focus();
  } catch {
    err.textContent = I.t("login.connection"); err.hidden = false;
  } finally {
    btn.disabled = false;
  }
});
