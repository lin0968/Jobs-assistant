// Vision Voice office: the "office" card in the chat, an embedded Collabora Online editor (Writer / Calc / Impress).
// Loaded in the page as window.VVOffice; the pure helpers are also exported for Node tests (tests/js/office.test.js).
//
//  - The access token is sent with a hidden POST form into the iframe, so it never appears in a URL.
//  - Titles and other server text are only ever set with textContent / attributes.
//  - The iframe is never re-parented (that would reload the editor): full screen is only a class on the card.
"use strict";
(function (root, factory) {
  const api = factory(root);
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.VVOffice = api;
})(typeof self !== "undefined" ? self : this, function (root) {
  const CLOSE_AFTER_MS = 1500;   // time for the editor to save before the iframe is removed
  const PHONE_QUERY = "(max-width: 480px)";
  const LOCK = "vv-office-lock";

  const STRINGS = {
    "office.writer": { en: "Document", zh: "文件" },
    "office.calc": { en: "Spreadsheet", zh: "試算表" },
    "office.impress": { en: "Presentation", zh: "簡報" },
    "office.office": { en: "Office", zh: "辦公室" },
    "office.full": { en: "Full screen", zh: "全螢幕" },
    "office.exitFull": { en: "Exit full screen", zh: "離開全螢幕" },
    "office.close": { en: "Close", zh: "關閉" },
    "office.closing": { en: "Saving…", zh: "儲存中…" },
    "office.closed": { en: "Closed, saved.", zh: "已關閉並儲存。" },
    "office.unavailable": { en: "The office editor isn't available right now.", zh: "目前無法使用文件編輯器。" },
  };
  if (root && root.VVI18n && typeof root.VVI18n.add === "function") root.VVI18n.add(STRINGS);

  // ---------------------------------------------------------------- pure helpers
  // The editor URL as a same-origin path + query, or null. Only /office/browser/<...>/cool.html is accepted.
  function safeAction(action, origin) {
    if (typeof action !== "string" || !/^\/office\/browser\/[^\s\\#]+$/.test(action)) return null;
    let u;
    try { u = new URL(action, origin); } catch { return null; }
    const path = action.split("?")[0];
    // u.pathname differs from the raw path when it holds "..", "%2e%2e" and the like
    if (u.origin !== origin || u.pathname !== path || !path.endsWith("/cool.html") || /%2f|%5c|\/\//i.test(path)) return null;
    return u.pathname + u.search;
  }

  function appKey(app) {
    return ["writer", "calc", "impress"].includes(app) ? `office.${app}` : "office.office";
  }

  // What the card shows: { appKey, title, action, token, ttl }, or { appKey, title, error: true }.
  function cardModel(ev, origin) {
    const e = ev || {};
    const m = { appKey: appKey(e.app), title: typeof e.title === "string" ? e.title.trim() : "" };
    const action = e.error ? null : safeAction(e.action, origin);
    if (!action || typeof e.access_token !== "string" || !e.access_token) return { ...m, error: true };
    const ttl = Number(e.access_token_ttl);
    return { ...m, action, token: e.access_token, ttl: Number.isFinite(ttl) && ttl > 0 ? ttl : 0 };
  }

  function message(id, values) {
    return JSON.stringify(values ? { MessageId: id, Values: values } : { MessageId: id });
  }
  // Sent in this order when the card is closed. The editor ignores messages before Host_PostmessageReady.
  function closeMessages() {
    return [
      message("Host_PostmessageReady"),
      message("Action_Save", { DontTerminateEdit: false, DontSaveIfUnmodified: true, Notify: false }),
      message("Action_Close"),
    ];
  }

  // ---------------------------------------------------------------- the controller (browser only)
  function create(opts = {}) {
    const doc = root.document;
    const t = (key) => (typeof opts.t === "function" ? opts.t(key) : `${STRINGS[key].en} ${STRINGS[key].zh}`);
    let seq = 0;
    let full = null;   // { card, btn } of the card in full screen

    function el(tag, cls, text) {
      const e = doc.createElement(tag);
      if (cls) e.className = cls;
      if (text != null) e.textContent = text;
      return e;
    }
    function label(e, key) { e.setAttribute("data-okey", key); e.textContent = t(key); return e; }
    function button(cls, key, onClick) {
      const b = label(el("button", `oc-btn ${cls}`), key);
      b.type = "button"; b.addEventListener("click", onClick);
      return b;
    }

    function exitFull() {
      if (full) { full.card.classList.remove("is-full"); label(full.btn, "office.full"); }
      full = null;
      doc.body.classList.remove(LOCK);
    }
    function enterFull(card, btn) {
      exitFull();
      full = { card, btn };
      card.classList.add("is-full"); label(btn, "office.exitFull");
      doc.body.classList.add(LOCK);
    }
    // Call after the chat was cleared: forget a full-screen card that is gone.
    function cleanup() { if (!full || !full.card.isConnected) exitFull(); }

    doc.addEventListener("keydown", (e) => {
      if (e.key !== "Escape" || !full) return;
      e.preventDefault(); e.stopPropagation(); exitFull();
    }, true);

    // The editor reports its loading status; answering makes it accept our messages (save, close).
    root.addEventListener("message", (e) => {
      if (e.origin !== root.location.origin || typeof e.data !== "string" || !e.data.includes("App_LoadingStatus")) return;
      for (const f of doc.querySelectorAll("iframe.vv-office-frame")) {
        if (f.contentWindow === e.source) e.source.postMessage(message("Host_PostmessageReady"), root.location.origin);
      }
    });

    // First use in this browser: no product tour and no side panel (it would fill the narrow card). The editor keeps
    // these settings in this site's localStorage; whatever the user changes later stays.
    function editorDefaults() {
      try {
        for (const kind of ["text", "spreadsheet", "presentation"]) {
          for (const [k, v] of [["onboardingTourSeen", "true"], ["ShowSidebar", "false"]]) {
            if (root.localStorage.getItem(`${kind}.${k}`) === null) root.localStorage.setItem(`${kind}.${k}`, v);
          }
        }
      } catch { /* storage blocked: the editor shows its own defaults */ }
    }

    function submit(m, name) {
      editorDefaults();
      const form = el("form");
      form.method = "POST"; form.action = m.action; form.target = name; form.hidden = true;
      for (const [k, v] of [["access_token", m.token], ["access_token_ttl", String(m.ttl)]]) {
        const i = el("input"); i.type = "hidden"; i.name = k; i.value = v; form.appendChild(i);
      }
      doc.body.appendChild(form);
      try { form.submit(); } finally { form.remove(); }
    }

    // Builds the card and inserts it after `anchor` (which must be in the page: the form needs a live iframe).
    function open(ev, anchor) {
      const m = cardModel(ev, root.location.origin);
      const card = el("div", "office-card");
      const head = el("div", "oc-head"), name = el("div", "oc-name");
      name.append(label(el("span", "oc-app"), m.appKey), el("span", "oc-title", m.title));
      head.appendChild(name); card.appendChild(head);
      if (m.error) {
        card.classList.add("is-error");
        card.appendChild(label(el("p", "oc-msg"), "office.unavailable"));
        anchor.after(card);
        return card;
      }
      const frame = el("iframe", "vv-office-frame");
      frame.name = `vv-office-${Date.now().toString(36)}-${++seq}`;
      frame.title = m.title || t(m.appKey);
      frame.setAttribute("allow", "clipboard-read; clipboard-write");
      const fullBtn = button("oc-full", "office.full", () => {
        if (full && full.card === card) exitFull(); else enterFull(card, fullBtn);
      });
      const closeBtn = button("oc-close", "office.close", () => {
        closeBtn.disabled = true; label(closeBtn, "office.closing");
        if (full && full.card === card) exitFull();
        fullBtn.remove();
        try { for (const s of closeMessages()) frame.contentWindow.postMessage(s, root.location.origin); }
        catch (err) { console.error("VVOffice close", err); }
        setTimeout(() => {
          frame.remove(); closeBtn.remove();
          card.classList.add("is-closed");
          card.appendChild(label(el("p", "oc-msg"), "office.closed"));
        }, CLOSE_AFTER_MS);
      });
      const actions = el("div", "oc-actions");
      actions.append(fullBtn, closeBtn); head.appendChild(actions);
      card.appendChild(frame);
      anchor.after(card);
      let phone = false;
      try { phone = root.matchMedia(PHONE_QUERY).matches; } catch { /* old browser */ }
      if (phone) enterFull(card, fullBtn);
      submit(m, frame.name);
      return card;
    }

    function refreshTexts() {
      for (const e of doc.querySelectorAll(".office-card [data-okey]")) e.textContent = t(e.getAttribute("data-okey"));
    }
    return { open, exitFull, cleanup, refreshTexts };
  }

  return { STRINGS, safeAction, appKey, cardModel, closeMessages, create };
});
