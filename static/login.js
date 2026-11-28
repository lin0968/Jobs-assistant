// Login form: POST /api/login (JSON); on success the server sets an HttpOnly session cookie.
"use strict";
const form = document.getElementById("loginForm");
const btn = document.getElementById("loginBtn");
const err = document.getElementById("error");
const notice = document.getElementById("notice");

const params = new URLSearchParams(location.search);
if (params.has("expired")) { notice.textContent = "連線已逾時，請重新登入。Session ended, please log in again."; notice.hidden = false; }
if (params.has("logout")) { notice.textContent = "已登出。You have logged out."; notice.hidden = false; }

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  err.hidden = true; btn.disabled = true;
  try {
    const r = await fetch("/api/login", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: form.username.value.trim(), password: form.password.value }),
    });
    if (r.ok) { location.replace("/"); return; }
    let msg = `Error ${r.status}`;
    try { msg = (await r.json()).error || msg; } catch { /* not JSON */ }
    err.textContent = msg; err.hidden = false;
    form.password.value = ""; form.password.focus();
  } catch {
    err.textContent = "無法連線，請稍後再試。Connection problem, please try again."; err.hidden = false;
  } finally {
    btn.disabled = false;
  }
});
