// Vision Voice settings panel: Conversations (opt-in text history) and Memory (explicit "remember ..." notes) tabs.
// mountConversations(el, lang) / mountMemory(el, lang) build the tab content in el; lang is "en", "zh" or a
// function returning one of them. Server data is only ever put in the page with textContent.
// Loaded in the page as window.VVHistoryTabs; in Node (tests/js/history_tabs.test.js) the pure helpers are tested.
"use strict";
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.VVHistoryTabs = api;
})(typeof self !== "undefined" ? self : this, function () {
  const MEM_MAX = 200, LABEL_MAX = 60;

  const STRINGS = {
    "conv.privacy": { en: "History is OFF by default. When on, only the text is kept (images are stored only as \"[image]\", audio never) for 7, 30 or 90 days. Only you can see it: the server operator has no viewer. The files are not encrypted on the server disk.",
      zh: "對話紀錄預設為關閉。開啟後只保存文字（圖片只記為「[image]」，從不保存語音），保留 7、30 或 90 天。只有你看得到：伺服器管理者沒有檢視工具。檔案在伺服器磁碟上未加密。" },
    "conv.enable": { en: "Keep my conversation history", zh: "保存我的對話紀錄" },
    "conv.retention": { en: "Keep for", zh: "保留" },
    "conv.days": { en: "{n} days", zh: "{n} 天" },
    "conv.search": { en: "Search conversations", zh: "搜尋對話" },
    "conv.empty": { en: "No saved conversations.", zh: "沒有儲存的對話。" },
    "conv.open": { en: "Open", zh: "開啟" },
    "conv.close": { en: "Close", zh: "關閉" },
    "conv.continue": { en: "Continue", zh: "繼續" },
    "conv.continued": { en: "Continued: {n} turns loaded", zh: "已繼續：載入 {n} 則" },
    "conv.delete": { en: "Delete", zh: "刪除" },
    "conv.deleteAll": { en: "Delete all", zh: "全部刪除" },
    "conv.export": { en: "Export", zh: "匯出" },
    "conv.confirmDel": { en: "Delete this conversation?", zh: "要刪除這段對話嗎？" },
    "conv.confirmAll": { en: "Delete all saved conversations?", zh: "要刪除所有儲存的對話嗎？" },
    "conv.turns": { en: "{n} turns", zh: "{n} 則" },
    "conv.user": { en: "You", zh: "你" },
    "conv.assistant": { en: "Assistant", zh: "助理" },
    "mem.note": { en: "Explicit only: say \"remember …\" or add an item here. At most 50 items of 200 characters. Nothing is extracted automatically. Only you can see them.",
      zh: "只記你明確要求的：說「記住…」或在這裡新增。最多 50 項，每項 200 個字元。不會自動擷取。只有你看得到。" },
    "mem.enable": { en: "Let the assistant remember things I ask it to", zh: "讓助理記住我要求它記的事" },
    "mem.add": { en: "Add", zh: "新增" },
    "mem.placeholder": { en: "Something to remember", zh: "要記住的事" },
    "mem.edit": { en: "Edit", zh: "編輯" },
    "mem.save": { en: "Save", zh: "儲存" },
    "mem.cancel": { en: "Cancel", zh: "取消" },
    "mem.delete": { en: "Delete", zh: "刪除" },
    "mem.deleteAll": { en: "Delete all", zh: "全部刪除" },
    "mem.confirmAll": { en: "Delete everything the assistant remembers?", zh: "要刪除助理記得的所有事嗎？" },
    "mem.empty": { en: "Nothing remembered.", zh: "目前沒有記住任何事。" },
    "mem.invalid": { en: "Enter 1 to 200 characters", zh: "請輸入 1 到 200 個字元" },
    "mem.count": { en: "{n} of {max}", zh: "{n} / {max}" },
    "err.network": { en: "Could not reach the server", zh: "無法連到伺服器" },
    "err.generic": { en: "Something went wrong", zh: "發生錯誤" },
  };

  // ---------------------------------------------------------------- pure helpers
  function t(key, lang, vars) {
    const s = STRINGS[key];
    if (!s) return key;
    let out = (lang === "zh" ? s.zh : s.en) || s.en;
    if (vars) out = out.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
    return out;
  }

  // Short local date/time ("Dec 12, 09:41" / "12月12日 09:41"); "" for an invalid input.
  function formatWhen(isoUtc, lang) {
    if (!isoUtc || typeof isoUtc !== "string") return "";
    const d = new Date(isoUtc);
    if (isNaN(d.getTime())) return "";
    try {
      return d.toLocaleString(lang === "zh" ? "zh-TW" : "en-US",
        { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
    } catch {
      return d.toISOString().slice(0, 16).replace("T", " ");
    }
  }

  function truncate(s, max) {
    const chars = Array.from(s);
    return chars.length > max ? chars.slice(0, max - 1).join("") + "…" : s;
  }

  // "<date> · <first line, max 60 chars> · <n turns>"
  function convLabel(conv, lang) {
    conv = conv || {};
    const first = String(conv.first || "").split(/\r?\n/)[0].trim();
    const parts = [formatWhen(conv.started_utc || conv.last_utc, lang), truncate(first, LABEL_MAX),
      t("conv.turns", lang, { n: Number(conv.turns) || 0 })];
    return parts.filter(Boolean).join(" · ");
  }

  // Trimmed text, or null when empty / not a string / longer than max characters.
  function validMemoryText(text, max) {
    max = max || MEM_MAX;
    if (typeof text !== "string") return null;
    const s = text.trim();
    if (!s || Array.from(s).length > max) return null;
    return s;
  }

  // ---------------------------------------------------------------- DOM helpers
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k in el && typeof v !== "string") el[k] = v;
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const c of kids) if (c != null) el.append(c);
    return el;
  }
  const langOf = (lang) => () => (typeof lang === "function" ? lang() : lang) === "zh" ? "zh" : "en";

  async function api(method, url, body) {
    const opt = { method, credentials: "same-origin", headers: {} };
    if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
    let r;
    try { r = await fetch(url, opt); } catch { throw new Error("\u0000network"); }
    let data = null;
    try { data = await r.json(); } catch { /* empty body */ }
    if (!r.ok || (data && data.error)) throw new Error((data && data.error) || `HTTP ${r.status}`);
    return data || {};
  }
  function showErr(status, L, e) {
    status.dataset.state = "err";
    const m = e && e.message;
    status.textContent = m === "\u0000network" ? t("err.network", L()) : (m || t("err.generic", L()));
  }
  function showOk(status, text) { status.dataset.state = "ok"; status.textContent = text; }

  // ---------------------------------------------------------------- Conversations tab
  function mountConversations(el, lang) {
    const L = langOf(lang);
    el.textContent = "";
    const status = h("p", { class: "vvp-status vvh-status", role: "status" });
    const enable = h("input", { type: "checkbox", id: "vvhConvOn" });
    const ret = h("select", { id: "vvhConvDays" });
    for (const n of [7, 30, 90]) ret.append(h("option", { value: String(n), text: t("conv.days", L(), { n }) }));
    const search = h("input", { type: "search", id: "vvhConvQ", placeholder: t("conv.search", L()),
      "aria-label": t("conv.search", L()) });
    const list = h("ul", { class: "vvh-list" });
    const viewer = h("div", { class: "vvh-viewer", hidden: true });
    const delAll = h("button", { type: "button", class: "danger", text: t("conv.deleteAll", L()) });
    const exp = h("a", { href: "/api/history/export", class: "vvh-export", download: "", text: t("conv.export", L()) });

    el.append(h("div", { class: "vvh" },
      h("p", { class: "note", text: t("conv.privacy", L()) }),
      h("label", { class: "row" }, enable, h("span", { text: " " + t("conv.enable", L()) })),
      h("label", { class: "row" }, h("span", { text: t("conv.retention", L()) + " " }), ret),
      search, status, viewer, list,
      h("div", { class: "vvh-actions" }, exp, delAll)));

    async function saveSettings() {
      try {
        await api("POST", "/api/history/settings", { enabled: enable.checked, retention_days: Number(ret.value) });
        status.textContent = ""; load();
      } catch (e) { showErr(status, L, e); }
    }
    enable.addEventListener("change", saveSettings);
    ret.addEventListener("change", saveSettings);
    let timer = 0;
    search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(load, 300); });

    async function open(conv) {
      try {
        const d = await api("GET", `/api/history/${encodeURIComponent(conv.id)}`);
        viewer.textContent = "";
        const close = h("button", { type: "button", text: t("conv.close", L()) });
        close.addEventListener("click", () => { viewer.hidden = true; viewer.textContent = ""; });
        const ol = h("ol", { class: "vvh-msgs" });
        for (const m of d.messages || []) {
          const who = m.role === "user" ? t("conv.user", L()) : t("conv.assistant", L());
          ol.append(h("li", { class: `vvh-msg vvh-${m.role === "user" ? "user" : "assistant"}` },
            h("small", { class: "note", text: `${who} · ${formatWhen(m.ts_utc, L())}` }),
            h("div", { class: "vvh-text", text: String(m.text || "") })));
        }
        viewer.append(h("div", { class: "vvh-viewer-head" }, h("strong", { text: convLabel(conv, L()) }), close), ol);
        viewer.hidden = false;
      } catch (e) { showErr(status, L, e); }
    }
    async function cont(conv) {
      try {
        const d = await api("POST", `/api/history/${encodeURIComponent(conv.id)}/continue`);
        showOk(status, t("conv.continued", L(), { n: Number(d.turns) || 0 }));
        window.dispatchEvent(new CustomEvent("vv-history-continue", { detail: { id: conv.id, turns: d.turns } }));
      } catch (e) { showErr(status, L, e); }
    }
    async function del(conv) {
      if (!confirm(t("conv.confirmDel", L()))) return;
      try { await api("DELETE", `/api/history/${encodeURIComponent(conv.id)}`); load(); }
      catch (e) { showErr(status, L, e); }
    }
    delAll.addEventListener("click", async () => {
      if (!confirm(t("conv.confirmAll", L()))) return;
      try { await api("DELETE", "/api/history"); viewer.hidden = true; load(); }
      catch (e) { showErr(status, L, e); }
    });

    async function load() {
      let d;
      try { d = await api("GET", `/api/history?limit=50&q=${encodeURIComponent(search.value.trim())}`); }
      catch (e) { showErr(status, L, e); return; }
      const s = d.settings || {};
      enable.checked = !!s.enabled;
      if ([7, 30, 90].includes(Number(s.retention_days))) ret.value = String(s.retention_days);
      list.textContent = "";
      const convs = d.conversations || [];
      if (!convs.length) list.append(h("li", { class: "note", text: t("conv.empty", L()) }));
      for (const c of convs) {
        const b = (key, fn) => { const x = h("button", { type: "button", text: t(key, L()) }); x.addEventListener("click", () => fn(c)); return x; };
        list.append(h("li", { class: "vvh-item" }, h("span", { class: "vvh-label", text: convLabel(c, L()) }),
          h("span", { class: "vvh-btns" }, b("conv.open", open), b("conv.continue", cont), b("conv.delete", del))));
      }
    }
    load();
    return { reload: load };
  }

  // ---------------------------------------------------------------- Memory tab
  function mountMemory(el, lang) {
    const L = langOf(lang);
    el.textContent = "";
    const status = h("p", { class: "vvp-status vvh-status", role: "status" });
    const enable = h("input", { type: "checkbox", id: "vvhMemOn" });
    const input = h("input", { type: "text", maxLength: MEM_MAX, placeholder: t("mem.placeholder", L()),
      "aria-label": t("mem.placeholder", L()) });
    const addBtn = h("button", { type: "submit", class: "primary", text: t("mem.add", L()) });
    const form = h("form", { class: "vvh-add", novalidate: true }, input, addBtn);
    const count = h("small", { class: "note" });
    const list = h("ul", { class: "vvh-list" });
    const delAll = h("button", { type: "button", class: "danger", text: t("mem.deleteAll", L()) });
    let maxChars = MEM_MAX;

    el.append(h("div", { class: "vvh" },
      h("p", { class: "note", text: t("mem.note", L()) }),
      h("label", { class: "row" }, enable, h("span", { text: " " + t("mem.enable", L()) })),
      form, status, count, list, h("div", { class: "vvh-actions" }, delAll)));

    enable.addEventListener("change", async () => {
      try { await api("POST", "/api/memory/settings", { enabled: enable.checked }); status.textContent = ""; }
      catch (e) { showErr(status, L, e); enable.checked = !enable.checked; }
    });
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const text = validMemoryText(input.value, maxChars);
      if (!text) { showErr(status, L, new Error(t("mem.invalid", L()))); return; }
      try { await api("POST", "/api/memory", { text }); input.value = ""; status.textContent = ""; load(); }
      catch (e) { showErr(status, L, e); }
    });
    delAll.addEventListener("click", async () => {
      if (!confirm(t("mem.confirmAll", L()))) return;
      try { await api("DELETE", "/api/memory"); load(); } catch (e) { showErr(status, L, e); }
    });

    function editRow(li, item) {
      li.textContent = "";
      const inp = h("input", { type: "text", maxLength: maxChars, value: item.text || "" });
      const save = h("button", { type: "button", class: "primary", text: t("mem.save", L()) });
      const cancel = h("button", { type: "button", text: t("mem.cancel", L()) });
      save.addEventListener("click", async () => {
        const text = validMemoryText(inp.value, maxChars);
        if (!text) { showErr(status, L, new Error(t("mem.invalid", L()))); return; }
        try { await api("PATCH", `/api/memory/${encodeURIComponent(item.id)}`, { text }); status.textContent = ""; load(); }
        catch (e) { showErr(status, L, e); }
      });
      cancel.addEventListener("click", load);
      li.append(inp, h("span", { class: "vvh-btns" }, save, cancel));
      inp.focus();
    }

    async function load() {
      let d;
      try { d = await api("GET", "/api/memory"); } catch (e) { showErr(status, L, e); return; }
      enable.checked = !!d.enabled;
      maxChars = Number(d.max_chars) || MEM_MAX;
      input.maxLength = maxChars;
      const items = d.items || [];
      count.textContent = t("mem.count", L(), { n: items.length, max: Number(d.max_items) || 50 });
      list.textContent = "";
      if (!items.length) list.append(h("li", { class: "note", text: t("mem.empty", L()) }));
      for (const it of items) {
        const li = h("li", { class: "vvh-item" });
        const edit = h("button", { type: "button", text: t("mem.edit", L()) });
        const del = h("button", { type: "button", text: t("mem.delete", L()) });
        edit.addEventListener("click", () => editRow(li, it));
        del.addEventListener("click", async () => {
          try { await api("DELETE", `/api/memory/${encodeURIComponent(it.id)}`); load(); }
          catch (e) { showErr(status, L, e); }
        });
        li.append(h("span", { class: "vvh-label", text: String(it.text || ""),
          title: formatWhen(it.created_utc, L()) }), h("span", { class: "vvh-btns" }, edit, del));
        list.append(li);
      }
    }
    load();
    return { reload: load };
  }

  return { mountConversations, mountMemory, formatWhen, convLabel, validMemoryText, t, STRINGS, MEM_MAX };
});
