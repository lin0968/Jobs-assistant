// Vision Voice settings panel v4: turns the existing <dialog id="settings"> into a tabbed panel at load time.
// Tabs: Settings (the existing #settingsForm, wired by app.js, regrouped into sub-sections), Device (microphone,
// speaker, volume, camera; devices.js), User (display name, password, log out), Kids (Kids mode for a child; kids.js),
// Conversations and Memory (coming soon), Report (feedback / problem to the owner). Pure helpers are unit-tested in Node (tests/js/panel.test.js).
// Loaded in the page as window.VVPanel; works whether app.js runs before or after it (the DOM is changed on
// DOMContentLoaded, or at once if the document is already parsed). app.js stays the owner of the settings and
// of the mute state: this file only moves its elements, dispatches "input" on #settingsForm and clicks #muteBtn
// / #logout.
"use strict";
(function (root, factory) {
  const api = factory(root.VVI18n || (typeof require === "function" ? require("./i18n.js") : null),
    root.VVDevices || (typeof require === "function" ? require("./devices.js") : null));
  if (typeof module === "object" && module.exports) module.exports = api;
  else {
    root.VVPanel = api;
    if (typeof document !== "undefined") {
      if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => api.init());
      else api.init();
    }
  }
})(typeof self !== "undefined" ? self : this, function (I, D) {
  const TABS = ["settings", "device", "user", "kids", "conversations", "memory", "report"];
  const TAB_KEY = "vv.panel.tab";
  const PW_MIN = 10, PW_MAX_BYTES = 72, REPORT_MAX = 4000, TURNS_MAX = 5, TURN_TEXT_MAX = 2000, NAME_MAX = 40;

  const STRINGS = {
    "vvp.tab.settings": { en: "Settings", zh: "設定" },
    "vvp.tab.device": { en: "Device", zh: "裝置" },
    "vvp.tab.user": { en: "User", zh: "使用者" },
    "vvp.tab.kids": { en: "Kids", zh: "兒童" },
    "vvp.tab.conversations": { en: "Conversations", zh: "對話紀錄" },
    "vvp.tab.memory": { en: "Memory", zh: "記憶" },
    "vvp.tab.report": { en: "Report", zh: "回報" },
    "vvp.tabs": { en: "Panel sections", zh: "面板分頁" },
    "vvp.g.language": { en: "Language", zh: "語言" },
    "vvp.g.listening": { en: "Listening", zh: "聆聽" },
    "vvp.g.replies": { en: "Replies & voice", zh: "回答與語音" },
    "vvp.g.music": { en: "Music", zh: "音樂" },
    "vvp.g.camera": { en: "Camera", zh: "相機" },
    "vvp.privacy": { en: "Display name and reports are stored on this server only (data/), not in the browser and not sent anywhere. Settings and device choices stay in this browser.",
      zh: "顯示名稱與回報只存在這台伺服器（data/），不存在瀏覽器，也不會傳送到其他地方。設定與裝置選擇只留在這個瀏覽器。" },
    // device tab
    "vvp.dev.mic": { en: "Microphone", zh: "麥克風" },
    "vvp.dev.micNote": { en: "A new microphone is used the next time the microphone starts.", zh: "新選的麥克風會在下次開啟麥克風時使用。" },
    "vvp.dev.level": { en: "Input level", zh: "收音音量" },
    "vvp.dev.default": { en: "Default", zh: "預設" },
    "vvp.dev.micN": { en: "Microphone", zh: "麥克風" },
    "vvp.dev.spkN": { en: "Speaker", zh: "喇叭" },
    "vvp.dev.camN": { en: "Camera", zh: "鏡頭" },
    "vvp.lvl.wait": { en: "Starting the level meter…", zh: "正在啟動音量表…" },
    "vvp.lvl.ok": { en: "Listening level OK", zh: "收音正常" },
    "vvp.lvl.low": { en: "Level is low: speak closer", zh: "音量偏低：請靠近一點說話" },
    "vvp.lvl.none": { en: "No signal", zh: "沒有訊號" },
    "vvp.lvl.denied": { en: "Permission denied: allow the microphone in the browser", zh: "權限被拒：請在瀏覽器允許使用麥克風" },
    "vvp.lvl.nodevice": { en: "Microphone not found", zh: "找不到麥克風" },
    "vvp.lvl.failed": { en: "The microphone could not be opened", zh: "無法開啟麥克風" },
    "vvp.dev.mute": { en: "Mute microphone", zh: "麥克風靜音" },
    "vvp.dev.muted": { en: "Microphone muted: tap to turn on", zh: "麥克風已靜音：點一下開啟" },
    "vvp.dev.speaker": { en: "Speaker", zh: "喇叭" },
    "vvp.dev.noSink": { en: "This browser cannot choose the speaker: the system output is used.", zh: "這個瀏覽器無法選擇喇叭：使用系統預設輸出。" },
    "vvp.dev.volume": { en: "Volume", zh: "音量" },
    "vvp.dev.test": { en: "Test sound", zh: "測試聲音" },
    "vvp.dev.camera": { en: "Camera", zh: "鏡頭" },
    "vvp.dev.preview": { en: "Camera preview", zh: "鏡頭預覽" },
    "vvp.dev.camNote": { en: "The preview runs only while this tab is open.", zh: "只有開著這個分頁時才會預覽。" },
    "vvp.dev.camFail": { en: "The camera could not be opened", zh: "無法開啟鏡頭" },
    "vvp.prn.title": { en: "Printer", zh: "印表機" },
    "vvp.prn.printer": { en: "Printer", zh: "印表機" },
    "vvp.prn.none": { en: "No printers found", zh: "找不到印表機" },
    "vvp.prn.duplex": { en: "Sides", zh: "單雙面" },
    "vvp.prn.simplex": { en: "One-sided", zh: "單面" },
    "vvp.prn.long": { en: "Double-sided (long edge)", zh: "雙面（長邊）" },
    "vvp.prn.short": { en: "Double-sided (short edge)", zh: "雙面（短邊）" },
    "vvp.prn.color": { en: "Colour", zh: "彩色" },
    "vvp.prn.test": { en: "Print test page", zh: "列印測試頁" },
    "vvp.prn.testOk": { en: "Test page sent", zh: "已送出測試頁" },
    // user tab
    "vvp.user.title": { en: "Profile", zh: "個人資料" },
    "vvp.user.username": { en: "User name", zh: "帳號" },
    "vvp.user.name": { en: "Display name", zh: "顯示名稱" },
    "vvp.user.nameNote": { en: "Shown in the header. Leave empty to show the user name.", zh: "顯示在頁首。留白則顯示帳號。" },
    "vvp.user.save": { en: "Save", zh: "儲存" },
    "vvp.user.saved": { en: "Saved", zh: "已儲存" },
    "vvp.pw.title": { en: "Change password", zh: "變更密碼" },
    "vvp.pw.old": { en: "Current password", zh: "目前密碼" },
    "vvp.pw.new": { en: "New password", zh: "新密碼" },
    "vvp.pw.new2": { en: "New password again", zh: "再輸入一次新密碼" },
    "vvp.pw.rules": { en: "At least 10 characters.", zh: "至少 10 個字元。" },
    "vvp.pw.change": { en: "Change password", zh: "變更密碼" },
    "vvp.pw.done": { en: "Password changed. Other sessions were signed out.", zh: "密碼已變更，其他登入已登出。" },
    "vvp.pw.oldEmpty": { en: "Enter the current password", zh: "請輸入目前密碼" },
    "vvp.pw.short": { en: "The new password needs at least 10 characters", zh: "新密碼至少需要 10 個字元" },
    "vvp.pw.long": { en: "The new password is too long (72 bytes at most)", zh: "新密碼太長（最多 72 位元組）" },
    "vvp.pw.mismatch": { en: "The two new passwords are not the same", zh: "兩次輸入的新密碼不一樣" },
    "vvp.pw.same": { en: "The new password must differ from the current one", zh: "新密碼不能和目前密碼相同" },
    "vvp.user.logout": { en: "Log out", zh: "登出" },
    "vvp.err.network": { en: "Could not reach the server", zh: "無法連到伺服器" },
    // placeholders
    "vvp.soon": { en: "Coming soon", zh: "即將推出" },
    "vvp.kids.note": { en: "Kids mode will appear here.", zh: "之後會在這裡顯示兒童模式。" },
    "vvp.conv.note": { en: "Saved conversations will appear here. Nothing is stored now: a conversation is gone when you leave the page.",
      zh: "之後會在這裡顯示儲存的對話。目前不儲存任何內容：離開頁面後對話就消失。" },
    "vvp.mem.note": { en: "Things the assistant remembers about you will appear here. Nothing is stored now.",
      zh: "之後會在這裡顯示助理記得的事。目前不儲存任何內容。" },
    // report tab
    "vvp.rep.title": { en: "Send a report to the owner", zh: "回報給管理者" },
    "vvp.rep.kind": { en: "Kind", zh: "類型" },
    "vvp.rep.feedback": { en: "Feedback", zh: "意見" },
    "vvp.rep.problem": { en: "Problem", zh: "問題" },
    "vvp.rep.text": { en: "Message", zh: "內容" },
    "vvp.rep.placeholder": { en: "What happened, or what would you like?", zh: "發生了什麼事，或希望有什麼改進？" },
    "vvp.rep.turns": { en: "Include the last 5 turns from this page", zh: "附上這個頁面最後 5 則對話" },
    "vvp.rep.preview": { en: "What will be sent", zh: "將送出的內容" },
    "vvp.rep.send": { en: "Send report", zh: "送出回報" },
    "vvp.rep.sent": { en: "Thank you: the report was sent.", zh: "謝謝，回報已送出。" },
    "vvp.rep.empty": { en: "Write a message first", zh: "請先輸入內容" },
    "vvp.rep.privacy": { en: "Stored on this server only and read by the owner; nothing is sent anywhere else.",
      zh: "只存在這台伺服器，由管理者閱讀；不會傳送到其他地方。" },
    "vvp.rep.noTurns": { en: "(no turns yet)", zh: "（目前沒有對話）" },
    "vvp.rep.you": { en: "You", zh: "你" },
    "vvp.rep.bot": { en: "Assistant", zh: "助理" },
  };
  if (I) I.add(STRINGS);

  // ---------------------------------------------------------------- pure helpers
  const utf8Len = (s) => (typeof TextEncoder !== "undefined" ? new TextEncoder().encode(s).length : Buffer.byteLength(s, "utf8"));

  // Client-side password checks (the server checks again). Returns "" or an i18n key.
  function checkPassword(old, pw, pw2) {
    if (!old) return "vvp.pw.oldEmpty";
    if ([...(pw || "")].length < PW_MIN) return "vvp.pw.short";
    if (utf8Len(pw) > PW_MAX_BYTES) return "vvp.pw.long";
    if (pw !== pw2) return "vvp.pw.mismatch";
    if (pw === old) return "vvp.pw.same";
    return "";
  }

  // The last <= max turns from the conversation list (#log): li.msg.user / li.msg.bot with span.body.
  // System lines, errors and empty bubbles are skipped. -> [{role: "user"|"assistant", text}]
  function extractTurns(logEl, max = TURNS_MAX) {
    if (!logEl || typeof logEl.querySelectorAll !== "function") return [];
    const out = [];
    for (const li of logEl.querySelectorAll("li.msg")) {
      const cl = li.classList;
      if (cl.contains("err")) continue;
      const role = cl.contains("user") ? "user" : cl.contains("bot") ? "assistant" : "";
      if (!role) continue;
      const body = li.querySelector(".body");
      const text = (body ? body.textContent : "").trim();
      if (!text || text === "…") continue;
      out.push({ role, text: text.slice(0, TURN_TEXT_MAX) });
    }
    return out.slice(-max);
  }

  // Tab bar keyboard navigation: new index for a key, or -1 if the key is not a navigation key.
  function nextTabIndex(index, key, count) {
    if (count <= 0) return -1;
    if (key === "ArrowRight" || key === "ArrowDown") return (index + 1) % count;
    if (key === "ArrowLeft" || key === "ArrowUp") return (index - 1 + count) % count;
    if (key === "Home") return 0;
    if (key === "End") return count - 1;
    return -1;
  }

  const validTab = (t) => (TABS.includes(t) ? t : "settings");

  // The JSON body for POST /api/report.
  function reportBody(kind, text, turns) {
    return { kind: kind === "problem" ? "problem" : "feedback", text: String(text || "").slice(0, REPORT_MAX),
      turns: Array.isArray(turns) ? turns.slice(-TURNS_MAX) : [] };
  }

  // Plain-text preview of a report (what the owner will read).
  function reportPreview(body, lang) {
    const one = (k) => (I ? I.one(k, lang) : k);
    const lines = [`[${one(body.kind === "problem" ? "vvp.rep.problem" : "vvp.rep.feedback")}]`, body.text || "…"];
    if (body.turns && body.turns.length) {
      lines.push("");
      for (const t of body.turns) lines.push(`${one(t.role === "user" ? "vvp.rep.you" : "vvp.rep.bot")}: ${t.text}`);
    }
    return lines.join("\n");
  }

  // The name for the header: display name, else the user name.
  const whoText = (me) => (me && (me.display_name || me.user)) || "";

  // ---------------------------------------------------------------- page
  const S = { built: false, dlg: null, form: null, tabs: {}, panes: {}, tab: "settings", meter: null, camStream: null,
    me: null, who: null, langRenders: [] };
  const $ = (id) => document.getElementById(id);
  const lang = () => (I ? I.getLang() : "en");

  // Small element builder. attrs: properties or attributes ("data-*", "aria-*", "role", "for" -> attributes).
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k === "i18n") el.setAttribute("data-i18n", v);
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k.includes("-") || k === "role" || k === "for") el.setAttribute(k, v === true ? "" : v);
      else el[k] = v;
    }
    for (const c of kids.flat()) if (c !== null && c !== undefined && c !== false) el.append(c);
    return el;
  }
  const msg = (el, key, ok) => {
    el.dataset.state = ok ? "ok" : key ? "err" : "";
    if (key && I && I.has(key)) { el.setAttribute("data-i18n", key); el.textContent = I.t(key); }
    else { el.removeAttribute("data-i18n"); el.textContent = key || ""; }
  };

  function toLogin() { location.replace("/login?expired=1"); }
  async function api(path, body) {
    const opt = body === undefined ? { cache: "no-store" }
      : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    const r = await fetch(path, opt);
    if (r.status === 401) { toLogin(); throw new Error("session ended"); }
    let data = {};
    try { data = await r.json(); } catch { /* not JSON */ }
    return { ok: r.ok, status: r.status, data };
  }

  // ---------------------------------------------------------------- build
  function init() {
    if (S.built) return;
    const dlg = $("settings"), form = $("settingsForm");
    if (!dlg || !form) return;
    S.built = true; S.dlg = dlg; S.form = form;
    dlg.classList.add("vvp");

    // Header (title + close) outside the form so it serves every tab.
    let head = form.querySelector(":scope > header");
    if (!head) head = h("header", {}, h("h2", { id: "settingsTitle", i18n: "set.title" }));
    head.classList.add("vvp-head");
    const close = head.querySelector("button");
    if (close) { close.type = "button"; close.addEventListener("click", () => dlg.close()); }

    const bar = h("div", { class: "vvp-tabs", role: "tablist", "aria-label": "", "data-i18n-aria": "vvp.tabs" });
    const body = h("div", { class: "vvp-body" });
    for (const t of TABS) {
      const btn = h("button", { type: "button", class: "vvp-tab", role: "tab", id: `vvTab-${t}`, "aria-controls": `vvPane-${t}`,
        "aria-selected": "false", tabIndex: -1, "data-tab": t },
      h("span", { class: "vvp-t1" }), h("span", { class: "vvp-t2" }));
      btn.addEventListener("click", () => select(t, true));
      bar.append(btn);
      const pane = h("section", { class: "vvp-pane", role: "tabpanel", id: `vvPane-${t}`, "aria-labelledby": `vvTab-${t}`,
        tabIndex: 0, hidden: true, "data-tab": t });
      body.append(pane);
      S.tabs[t] = btn; S.panes[t] = pane;
    }
    bar.addEventListener("keydown", (e) => {
      const i = TABS.indexOf(S.tab);
      const n = nextTabIndex(i, e.key, TABS.length);
      if (n < 0) return;
      e.preventDefault();
      select(TABS[n], true);
      S.tabs[TABS[n]].focus();
    });
    const privacy = h("p", { class: "note vvp-privacy", i18n: "vvp.privacy" });
    body.append(privacy);   // scrolls with the tab content (a fixed footer takes too much room on a phone)
    dlg.prepend(head, bar, body);

    S.panes.settings.append(form);
    regroupSettings(form);
    buildDevice(S.panes.device);
    buildUser(S.panes.user);
    const HT = typeof window !== "undefined" ? window.VVHistoryTabs : null;
    if (HT && HT.mountConversations && HT.mountMemory) {
      const mountHistory = () => { HT.mountConversations(S.panes.conversations, lang()); HT.mountMemory(S.panes.memory, lang()); };
      mountHistory();
      // data-history: reload the list each time the tab is shown (turns and "remember …" change it meanwhile)
      S.historyMounts = {
        conversations: () => HT.mountConversations(S.panes.conversations, lang()),
        memory: () => HT.mountMemory(S.panes.memory, lang()),
      };
      S.langRenders.push(mountHistory);   // rebuild in the new interface language
    } else {
      buildSoon(S.panes.conversations, "vvp.conv.note");
      buildSoon(S.panes.memory, "vvp.mem.note");
    }
    buildReport(S.panes.report);
    const KM = typeof window !== "undefined" ? window.VVKids : null;
    if (KM && KM.mountPanel) {   // kids: loaded when the tab is shown, rebuilt in the new interface language
      const mountKids = () => KM.mountPanel(S.panes.kids, lang());
      S.historyMounts = { ...S.historyMounts, kids: mountKids };
      S.langRenders.push(() => { if (S.panes.kids.childElementCount) mountKids(); });
    } else buildSoon(S.panes.kids, "vvp.kids.note");

    renderTabLabels();
    if (I) { I.apply(dlg, lang()); I.onChange(() => { renderTabLabels(); for (const f of S.langRenders) f(); }); }
    let saved = "settings";
    try { saved = validTab(localStorage.getItem(TAB_KEY)); } catch { /* blocked */ }
    select(saved, false);

    // Opening: #settingsBtn (app.js calls fillForm + showModal). Capture phase so the camera option exists before
    // app.js fills the form; the open tab's live parts start once the dialog is open.
    document.addEventListener("click", (e) => {
      if (e.target && e.target.closest && e.target.closest("#settingsBtn")) {
        ensureCameraOption();
        setTimeout(() => { if (dlg.open) onShown(); }, 0);
      }
    }, true);
    dlg.addEventListener("close", stopLive);
    new MutationObserver(() => { if (dlg.open) onShown(); else stopLive(); })
      .observe(dlg, { attributes: true, attributeFilter: ["open"] });

    if (typeof window.VVClock === "object" && window.VVClock.mount) {
      try { window.VVClock.mount(document.querySelector("header.top")); } catch (e) { console.error(e); }
    }
    watchWho();
    loadMe();
  }

  function renderTabLabels() {
    const L = lang(), other = L === "en" ? "zh" : "en";   // es/hi pair with English
    for (const t of TABS) {
      const k = `vvp.tab.${t}`, b = S.tabs[t];
      b.querySelector(".vvp-t1").textContent = I ? I.one(k, L) : k;
      const t2 = b.querySelector(".vvp-t2");
      t2.textContent = I ? I.one(k, other) : "";
      t2.lang = I ? I.HTML_LANG[other] : "";
    }
  }

  function select(tab, remember) {
    tab = validTab(tab);
    if (S.tab === "device" && tab !== "device") stopLive();
    S.tab = tab;
    for (const t of TABS) {
      const on = t === tab;
      S.tabs[t].setAttribute("aria-selected", String(on));
      S.tabs[t].tabIndex = on ? 0 : -1;
      S.panes[t].hidden = !on;
    }
    if (remember) { try { localStorage.setItem(TAB_KEY, tab); } catch { /* blocked */ } }
    S.tabs[tab].scrollIntoView?.({ block: "nearest", inline: "nearest" });
    if (S.dlg && S.dlg.open) onShown();
  }

  function onShown() {
    if (S.tab === "device") startDevice();
    if (S.tab === "user") fillUser();
    if (S.tab === "report") updatePreview();
    if (S.historyMounts && S.historyMounts[S.tab]) S.historyMounts[S.tab]();
  }

  function stopLive() {
    if (S.meter) { S.meter.stop(); S.meter = null; }
    stopPreview();
  }

  // ---------------------------------------------------------------- settings tab: regroup the app's fieldsets
  function group(id, key, ...kids) {
    return h("section", { class: "vvp-group", id, "aria-labelledby": `${id}H` },
      h("h3", { id: `${id}H`, i18n: key }), ...kids);
  }

  function regroupSettings(form) {
    const fs = (name) => { const el = form.elements[name]; return el && (el.closest ? el : el[0]).closest("fieldset"); };
    const fieldOf = (name) => { const el = form.elements[name]; return el && el.closest("label"); };
    const uiLang = fs("uiLang"), speech = fs("language"), input = fs("inputMode"), display = fs("speak"), camera = fs("camera");
    const footer = form.querySelector(":scope > footer");
    const groups = [];
    if (uiLang || speech) groups.push(group("vvGroupLanguage", "vvp.g.language", uiLang, speech));
    if (input) {
      input.classList.add("vvp-bare");
      groups.push(group("vvGroupListening", "vvp.g.listening", input, h("div", { id: "vvSlotWake", class: "vvp-slot" })));
    }
    if (display) {
      const autoNext = fieldOf("autoNext");
      display.classList.add("vvp-bare");
      groups.push(group("vvGroupReplies", "vvp.g.replies", display, h("div", { id: "vvSlotVoice", class: "vvp-slot" })));
      if (autoNext) {
        groups.push(group("vvGroupMusic", "vvp.g.music",
          h("fieldset", { class: "vvp-bare" }, h("legend", { i18n: "vvp.g.music" }), autoNext)));
      }
    }
    if (camera) { camera.classList.add("vvp-bare"); groups.push(group("vvGroupCamera", "vvp.g.camera", camera)); }
    for (const g of groups) form.insertBefore(g, footer || null);
    // Fieldsets added later by other modules (wake words, voices, speed, reply length) can ask for a group:
    // data-vv-group="listening" -> #vvSlotWake, "voice" -> #vvSlotVoice.
    const slots = { listening: "vvSlotWake", voice: "vvSlotVoice" };
    for (const el of form.querySelectorAll("[data-vv-group]")) {
      const slot = $(slots[el.dataset.vvGroup]);
      if (slot && !slot.contains(el)) slot.append(el);
    }
    syncGroups(form);
    // Fieldsets added later (other modules) may fill an empty group: re-check on any change of the form's children.
    if (typeof MutationObserver === "function") {
      new MutationObserver(() => syncGroups(form)).observe(form, { childList: true, subtree: true });
    }
  }

  // A group whose only content is empty slots is hidden, so users never see a blank section.
  function groupIsEmpty(g) {
    return [...g.children].every((c) => c.tagName === "H3" || (c.classList.contains("vvp-slot") && !c.children.length));
  }
  function syncGroups(form) {
    for (const g of form.querySelectorAll(":scope > .vvp-group")) {
      const empty = groupIsEmpty(g);
      if (g.hidden !== empty) g.hidden = empty;
    }
  }

  // Slot for later settings groups (wake words, voices, speed, reply length). after: id of a group to follow.
  function addSettingsGroup(el, after) {
    if (!S.built) init();
    if (!S.form || !el) return null;
    const ref = after && $(after);
    if (ref && ref.parentNode === S.form) ref.after(el);
    else S.form.insertBefore(el, S.form.querySelector(":scope > footer"));
    if (I) I.apply(el, lang());
    syncGroups(S.form);
    return el;
  }

  // ---------------------------------------------------------------- device tab
  const dev = {};
  function buildDevice(pane) {
    dev.mic = h("select", { id: "vvMic", name: "vvMic" });
    dev.bar = h("div", { class: "vvp-meter-bar" });
    dev.meter = h("div", { class: "vvp-meter", role: "meter", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": "0",
      "aria-labelledby": "vvLevelL" }, dev.bar);
    dev.status = h("p", { class: "vvp-status", id: "vvLevelStatus", "aria-live": "polite" });
    dev.mute = h("button", { type: "button", id: "vvMute", class: "vvp-mute", "aria-pressed": "false" });
    dev.spk = h("select", { id: "vvSpeaker", name: "vvSpeaker" });
    dev.noSink = h("p", { class: "note", i18n: "vvp.dev.noSink", hidden: true });
    dev.vol = h("input", { type: "range", id: "vvVolume", min: "0", max: "100", step: "5" });
    dev.volOut = h("output", { id: "vvVolumeOut", for: "vvVolume" });
    dev.test = h("button", { type: "button", id: "vvTestSound", i18n: "vvp.dev.test" });
    dev.cam = h("select", { id: "vvCamera", name: "vvCamera" });
    dev.video = h("video", { id: "vvCamPreview", class: "vvp-preview", playsInline: true, muted: true, autoplay: true,
      hidden: true, "aria-label": "", "data-i18n-aria": "vvp.dev.preview" });
    dev.camStatus = h("p", { class: "vvp-status", "aria-live": "polite" });

    pane.append(
      h("div", { class: "vvp-group" },
        h("h3", { i18n: "vvp.dev.mic" }),
        h("label", { class: "row" }, h("span", { class: "sr-only", i18n: "vvp.dev.mic" }), dev.mic),
        h("div", { class: "vvp-level" }, h("span", { id: "vvLevelL", class: "vvp-lbl", i18n: "vvp.dev.level" }), dev.meter),
        dev.status,
        h("div", { class: "row" }, dev.mute),
        h("p", { class: "note", i18n: "vvp.dev.micNote" })),
      h("div", { class: "vvp-group" },
        h("h3", { i18n: "vvp.dev.speaker" }),
        h("label", { class: "row" }, h("span", { class: "sr-only", i18n: "vvp.dev.speaker" }), dev.spk),
        dev.noSink,
        h("label", { class: "row" }, h("span", { i18n: "vvp.dev.volume" }), dev.vol, dev.volOut),
        h("div", { class: "row" }, dev.test)),
      h("div", { class: "vvp-group" },
        h("h3", { i18n: "vvp.dev.camera" }),
        h("label", { class: "row" }, h("span", { class: "sr-only", i18n: "vvp.dev.camera" }), dev.cam),
        dev.video, dev.camStatus,
        h("p", { class: "note", i18n: "vvp.dev.camNote" })));
    if (window.vvPrint) buildPrinter(pane, window.vvPrint);

    if (!D) return;
    const p = D.current();
    dev.vol.value = String(Math.round(p.volume * 100));
    dev.volOut.textContent = `${dev.vol.value}%`;
    dev.vol.addEventListener("input", () => {
      D.setPrefs({ volume: Number(dev.vol.value) / 100 });
      dev.volOut.textContent = `${dev.vol.value}%`;
    });
    dev.mic.addEventListener("change", () => {
      D.setPrefs({ micId: dev.mic.value });
      if (S.meter) { S.meter.stop(); S.meter = null; }
      startMeter();
    });
    dev.spk.addEventListener("change", () => D.setPrefs({ speakerId: dev.spk.value }));
    dev.test.addEventListener("click", () => { D.testSound().catch((e) => console.warn("test sound", e)); });
    dev.cam.addEventListener("change", () => {
      D.setPrefs({ cameraId: dev.cam.value });
      mirrorCamera(dev.cam.value);
      startPreview();
    });
    dev.mute.addEventListener("click", () => { const b = $("muteBtn"); if (b) b.click(); });
    const mb = $("muteBtn");
    if (mb) new MutationObserver(renderMute).observe(mb, { attributes: true, attributeFilter: ["aria-pressed"] });
    S.langRenders.push(renderMute, () => fillDevices(false));
    renderMute();
  }

  // Printer subsection (desktop app only: window.vvPrint, contract C4).
  function buildPrinter(pane, P) {
    const sel = h("select", { id: "vvPrinterSel", name: "vvPrinterSel" });
    const duplex = h("select", { id: "vvPrinterDuplex", name: "vvPrinterDuplex" },
      ["simplex", "long", "short"].map((v) => h("option", { value: v, i18n: `vvp.prn.${v}`, text: I ? I.t(`vvp.prn.${v}`) : v })));
    const color = h("input", { type: "checkbox", id: "vvPrinterColor" });
    const test = h("button", { type: "button", id: "vvPrinterTest", i18n: "vvp.prn.test" });
    const status = h("p", { class: "vvp-status", id: "vvPrinterStatus", "aria-live": "polite" });
    pane.append(h("div", { class: "vvp-group", id: "vvPrinterSection" },
      h("h3", { i18n: "vvp.prn.title" }),
      h("label", { class: "row" }, h("span", { class: "sr-only", i18n: "vvp.prn.printer" }), sel),
      h("label", { class: "row" }, h("span", { i18n: "vvp.prn.duplex" }), duplex),
      h("label", { class: "row" }, color, h("span", { i18n: "vvp.prn.color" })),
      h("div", { class: "row" }, test), status));

    const err = (e) => msg(status, String((e && (e.error || e.message)) || e || "failed"));
    const save = async () => {
      try { await P.setSettings({ printer: sel.value, duplex: duplex.value, color: color.checked }); msg(status, ""); }
      catch (e) { err(e); }
    };
    (async () => {
      try {
        const [list, cur] = await Promise.all([P.listPrinters(), P.getSettings()]);
        const printers = Array.isArray(list) ? list : [];
        const st = cur || {};
        sel.replaceChildren(...printers.map((p) => h("option", { value: p.name,
          text: (p.displayName || p.name) + (p.status && !["idle", "ready", "unknown"].includes(p.status) ? ` (${p.status})` : "") })));
        const def = printers.find((p) => p.isDefault);
        sel.value = st.printer && printers.some((p) => p.name === st.printer) ? st.printer : (def ? def.name : sel.value);
        if (["simplex", "long", "short"].includes(st.duplex)) duplex.value = st.duplex;
        color.checked = !!st.color;
        if (!printers.length) { sel.disabled = true; test.disabled = true; msg(status, "vvp.prn.none"); }
      } catch (e) { err(e); }
    })();
    sel.addEventListener("change", save);
    duplex.addEventListener("change", save);
    color.addEventListener("change", save);
    test.addEventListener("click", async () => {
      test.disabled = true;
      try {
        const r = await P.testPage();
        if (r && r.ok) msg(status, "vvp.prn.testOk", true); else err(r && r.error);
      } catch (e) { err(e); }
      test.disabled = false;
    });
  }

  function renderMute() {
    const mb = $("muteBtn");
    const muted = !!mb && mb.getAttribute("aria-pressed") === "true";
    dev.mute.setAttribute("aria-pressed", String(muted));
    dev.mute.textContent = I ? I.t(muted ? "vvp.dev.muted" : "vvp.dev.mute") : "";
  }

  async function fillSelect(sel, devices, kind, nameKey, selected, withDefault) {
    const keep = selected || "";
    sel.replaceChildren();
    if (withDefault) sel.append(new Option(I ? I.t("vvp.dev.default") : "Default", ""));
    const names = { [kind]: I ? I.one(nameKey) : kind };
    devices.forEach((d, i) => {
      if (!d.deviceId || d.deviceId === "default" || d.deviceId === "communications") return;
      sel.append(new Option(D.labelFor(d, i, names), d.deviceId));
    });
    sel.value = keep;
    if (sel.value !== keep) sel.value = "";
  }

  async function fillDevices() {
    if (!D) return;
    const p = D.current();
    const [ins, outs, cams] = await Promise.all([D.listInputs(), D.listOutputs(), D.listCameras()]);
    await fillSelect(dev.mic, ins, "audioinput", "vvp.dev.micN", p.micId, true);
    const sink = D.sinkSupported();
    await fillSelect(dev.spk, sink ? outs : [], "audiooutput", "vvp.dev.spkN", p.speakerId, true);
    dev.spk.disabled = !sink; dev.noSink.hidden = sink;
    await fillSelect(dev.cam, cams, "videoinput", "vvp.dev.camN", p.cameraId || currentAppCamera(), true);
  }

  function currentAppCamera() {
    const sel = $("cameraSelect");
    const v = sel ? sel.value : "";
    return v === "user" || v === "environment" ? "" : v;
  }

  function startDevice() {
    fillDevices();
    startMeter();
    startPreview();
  }

  function startMeter() {
    if (!D || S.meter) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { msg(dev.status, "vvp.lvl.failed"); return; }
    msg(dev.status, "vvp.lvl.wait", true);
    let last = "", refreshed = false;
    S.meter = D.startMeter(({ percent, status, error }) => {
      dev.bar.style.transform = `scaleX(${percent / 100})`;
      dev.meter.setAttribute("aria-valuenow", String(percent));
      const key = error ? `vvp.lvl.${error}` : `vvp.lvl.${status}`;
      if (key !== last) { last = key; msg(dev.status, key, !error && status === "ok"); }
      dev.meter.dataset.level = error ? "none" : status;
      if (!error && !refreshed) { refreshed = true; fillDevices(); }   // labels appear once permission is granted
    });
  }

  function stopPreview() {
    if (S.camStream) S.camStream.getTracks().forEach((t) => t.stop());
    S.camStream = null;
    if (dev.video) { dev.video.srcObject = null; dev.video.hidden = true; }
  }

  async function startPreview() {
    stopPreview();
    const id = dev.cam.value;
    if (!S.dlg.open || S.tab !== "device" || !navigator.mediaDevices) return;
    try {
      const video = id ? { deviceId: { exact: id }, width: { ideal: 320 } } : { width: { ideal: 320 } };
      const s = await navigator.mediaDevices.getUserMedia({ video, audio: false });
      if (!S.dlg.open || S.tab !== "device") { s.getTracks().forEach((t) => t.stop()); return; }
      S.camStream = s;
      dev.video.srcObject = s; dev.video.hidden = false;
      msg(dev.camStatus, "");
      if (!dev.cam.options.length || dev.cam.options[dev.cam.options.length - 1].text.match(/ \d+$/)) fillDevices();
    } catch (e) {
      msg(dev.camStatus, e && e.name === "NotAllowedError" ? "vvp.lvl.denied" : "vvp.dev.camFail");
    }
  }

  // Put the chosen camera into the app's own camera setting (#cameraSelect) and tell app.js ("input" on the form).
  function mirrorCamera(id) {
    const sel = $("cameraSelect");
    if (!sel || !S.form) return;
    if (id && ![...sel.options].some((o) => o.value === id)) {
      const label = dev.cam.selectedOptions[0] ? dev.cam.selectedOptions[0].text : id;
      const o = new Option(label, id); o.dataset.dev = "1";
      sel.add(o);
    }
    sel.value = id;
    S.form.dispatchEvent(new Event("input", { bubbles: true }));
  }

  // Before app.js fills the form: make sure the saved device camera has an <option>, or its value would be lost.
  function ensureCameraOption() {
    const sel = $("cameraSelect");
    if (!sel) return;
    let id = "";
    try { id = JSON.parse(localStorage.getItem("vv.settings.v1") || "{}").cameraId || ""; } catch { /* ignore */ }
    if (!id || id === "user" || id === "environment" || [...sel.options].some((o) => o.value === id)) return;
    const o = new Option(I ? I.one("vvp.dev.camN") : "Camera", id); o.dataset.dev = "1";
    sel.add(o);
  }

  // ---------------------------------------------------------------- user tab
  const usr = {};
  function field(id, key, input, note) {
    return h("label", { class: "vvp-field", for: id }, h("span", { i18n: key }), input, note || null);
  }
  function buildUser(pane) {
    usr.username = h("span", { id: "vvUsername", class: "vvp-username" });
    usr.name = h("input", { type: "text", id: "vvDisplayName", name: "display_name", maxLength: NAME_MAX, autocomplete: "nickname" });
    usr.nameMsg = h("p", { class: "vvp-status", role: "status" });
    const nameForm = h("form", { id: "vvProfileForm", class: "vvp-form", novalidate: true },
      h("p", { class: "vvp-kv" }, h("span", { i18n: "vvp.user.username" }), usr.username),
      field("vvDisplayName", "vvp.user.name", usr.name, h("small", { class: "note", i18n: "vvp.user.nameNote" })),
      h("div", { class: "row" }, h("button", { type: "submit", class: "primary", i18n: "vvp.user.save" })), usr.nameMsg);
    nameForm.addEventListener("submit", saveName);

    const pw = (id, name, ac) => h("input", { type: "password", id, name, autocomplete: ac, maxLength: 200 });
    usr.old = pw("vvPwOld", "old", "current-password");
    usr.pw = pw("vvPwNew", "new", "new-password");
    usr.pw2 = pw("vvPwNew2", "new2", "new-password");
    usr.pwMsg = h("p", { class: "vvp-status", role: "status" });
    const pwForm = h("form", { id: "vvPasswordForm", class: "vvp-form", novalidate: true },
      // a hidden user name field helps password managers
      h("input", { type: "text", name: "username", autocomplete: "username", hidden: true, tabIndex: -1, "aria-hidden": "true" }),
      field("vvPwOld", "vvp.pw.old", usr.old),
      field("vvPwNew", "vvp.pw.new", usr.pw, h("small", { class: "note", i18n: "vvp.pw.rules" })),
      field("vvPwNew2", "vvp.pw.new2", usr.pw2),
      h("div", { class: "row" }, h("button", { type: "submit", i18n: "vvp.pw.change" })), usr.pwMsg);
    pwForm.addEventListener("submit", changePassword);
    usr.pwForm = pwForm;

    pane.append(
      h("div", { class: "vvp-group" }, h("h3", { i18n: "vvp.user.title" }), nameForm),
      h("div", { class: "vvp-group" }, h("h3", { i18n: "vvp.pw.title" }), pwForm),
      h("div", { class: "vvp-group vvp-logout" },
        h("button", { type: "button", id: "vvLogout", class: "ghost", i18n: "vvp.user.logout",
          onclick: () => { const b = $("logout"); if (b) b.click(); else location.replace("/login"); } })));
  }

  function fillUser() {
    if (!S.me) return;
    usr.username.textContent = S.me.user || "";
    const u = usr.pwForm.querySelector('input[name="username"]'); if (u) u.value = S.me.user || "";
    if (document.activeElement !== usr.name) usr.name.value = S.me.display_name || "";
  }

  async function loadMe() {
    try {
      const r = await api("/api/me");
      if (r.ok) { S.me = { user: r.data.user || "", display_name: r.data.display_name || "" }; setWho(); fillUser(); }
    } catch { /* offline or session ended */ }
  }

  async function saveName(e) {
    e.preventDefault();
    const name = usr.name.value.trim();
    try {
      const r = await api("/api/me/profile", { display_name: name });
      if (!r.ok) { msg(usr.nameMsg, r.data.error || `HTTP ${r.status}`); return; }
      S.me = { ...(S.me || {}), display_name: r.data.display_name ?? name };
      usr.name.value = S.me.display_name;
      setWho();
      msg(usr.nameMsg, "vvp.user.saved", true);
    } catch (err) { if (err.message !== "session ended") msg(usr.nameMsg, "vvp.err.network"); }
  }

  async function changePassword(e) {
    e.preventDefault();
    const bad = checkPassword(usr.old.value, usr.pw.value, usr.pw2.value);
    if (bad) { msg(usr.pwMsg, bad); return; }
    try {
      const r = await api("/api/me/password", { old: usr.old.value, new: usr.pw.value, new2: usr.pw2.value });
      if (!r.ok) { msg(usr.pwMsg, r.data.error || `HTTP ${r.status}`); return; }
      usr.old.value = usr.pw.value = usr.pw2.value = "";
      msg(usr.pwMsg, "vvp.pw.done", true);
    } catch (err) { if (err.message !== "session ended") msg(usr.pwMsg, "vvp.err.network"); }
  }

  // #who: app.js writes the user name from /api/health; the display name wins when there is one.
  function setWho() {
    const w = $("who");
    const want = S.me && S.me.display_name ? S.me.display_name : "";
    S.who = want;
    if (w && want && w.textContent !== want) w.textContent = want;
    if (w && S.me) w.title = S.me.user || "";
  }
  function watchWho() {
    const w = $("who");
    if (!w) return;
    new MutationObserver(() => { if (S.who && w.textContent !== S.who) w.textContent = S.who; })
      .observe(w, { childList: true, characterData: true, subtree: true });
  }

  // ---------------------------------------------------------------- placeholders
  function buildSoon(pane, noteKey) {
    pane.append(h("div", { class: "vvp-soon" },
      h("p", { class: "vvp-soon-title", i18n: "vvp.soon" }), h("p", { class: "note", i18n: noteKey })));
  }

  // ---------------------------------------------------------------- report tab
  const rep = {};
  function buildReport(pane) {
    const kind = (v, key, checked) => h("label", {},
      h("input", { type: "radio", name: "kind", value: v, checked }), h("span", { i18n: key }));
    rep.text = h("textarea", { id: "vvReportText", name: "text", maxLength: REPORT_MAX, rows: 5, placeholder: "",
      "data-i18n-placeholder": "vvp.rep.placeholder" });
    rep.count = h("small", { class: "note vvp-count" });
    rep.turns = h("input", { type: "checkbox", id: "vvReportTurns", name: "turns" });
    rep.preview = h("pre", { id: "vvReportPreview", class: "vvp-preview-text" });
    rep.msg = h("p", { class: "vvp-status", role: "status" });
    rep.send = h("button", { type: "submit", class: "primary", i18n: "vvp.rep.send" });
    rep.form = h("form", { id: "vvReportForm", class: "vvp-form", novalidate: true },
      h("fieldset", { class: "vvp-bare" }, h("legend", { i18n: "vvp.rep.kind" }),
        h("div", { class: "seg", role: "radiogroup" }, kind("feedback", "vvp.rep.feedback", true), kind("problem", "vvp.rep.problem"))),
      field("vvReportText", "vvp.rep.text", rep.text, rep.count),
      h("label", { class: "row" }, rep.turns, h("span", { i18n: "vvp.rep.turns" })),
      h("details", { class: "vvp-details" }, h("summary", { i18n: "vvp.rep.preview" }), rep.preview),
      h("div", { class: "row" }, rep.send), rep.msg,
      h("p", { class: "note", i18n: "vvp.rep.privacy" }));
    rep.form.addEventListener("input", updatePreview);
    rep.form.addEventListener("submit", sendReport);
    pane.append(h("div", { class: "vvp-group" }, h("h3", { i18n: "vvp.rep.title" }), rep.form));
    S.langRenders.push(updatePreview);
    updatePreview();
  }

  function currentReport() {
    const turns = rep.turns.checked ? extractTurns($("log")) : [];
    return reportBody(rep.form.elements.kind.value, rep.text.value.trim(), turns);
  }

  function updatePreview() {
    if (!rep.form) return;
    const body = currentReport();
    let text = reportPreview(body, lang());
    if (rep.turns.checked && !body.turns.length) text += `\n\n${I ? I.one("vvp.rep.noTurns", lang()) : ""}`;
    rep.preview.textContent = text;
    rep.count.textContent = `${rep.text.value.length} / ${REPORT_MAX}`;
  }

  async function sendReport(e) {
    e.preventDefault();
    const body = currentReport();
    if (!body.text) { msg(rep.msg, "vvp.rep.empty"); return; }
    rep.send.disabled = true;
    try {
      const r = await api("/api/report", body);
      if (!r.ok) { msg(rep.msg, r.data.error || `HTTP ${r.status}`); return; }
      rep.text.value = ""; rep.turns.checked = false; updatePreview();
      msg(rep.msg, "vvp.rep.sent", true);
    } catch (err) { if (err.message !== "session ended") msg(rep.msg, "vvp.err.network"); }
    finally { rep.send.disabled = false; }
  }

  // ---------------------------------------------------------------- public
  // Open the panel on a tab (default: the last used one). Opening goes through #settingsBtn so app.js fills the form.
  function open(tab) {
    if (!S.built) init();
    if (!S.dlg) return;
    if (tab) select(tab, true);
    if (!S.dlg.open) {
      const b = $("settingsBtn");
      if (b) b.click(); else S.dlg.showModal();
    }
    onShown();
  }

  return { TABS, STRINGS, checkPassword, extractTurns, nextTabIndex, validTab, reportBody, reportPreview, whoText, utf8Len,
    init, open, select: (t) => select(t, true), addSettingsGroup, get tab() { return S.tab; } };
});
