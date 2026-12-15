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
  const SAVE_TIMEOUT_MS = 20000;   // no answer from the editor for this long: "Not saved"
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
    "office.saving": { en: "Saving…", zh: "儲存中…" },
    "office.closed": { en: "Saved", zh: "已儲存" },
    "office.notSaved": { en: "Not saved. Try again in the editor, or close without saving.", zh: "未儲存。請在編輯器中再試一次，或不儲存直接關閉。" },
    "office.closeAnyway": { en: "Close without saving", zh: "不儲存並關閉" },
    "office.closedUnsaved": { en: "Closed. Not saved: the latest changes may be lost.", zh: "已關閉，未儲存：最近的修改可能遺失。" },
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
  // Sent when the card is closed; the editor ignores messages before Host_PostmessageReady. Action_Close follows only
  // after the answer.
  function saveMessages() {
    return [
      message("Host_PostmessageReady"),
      message("Action_Save", { DontTerminateEdit: false, DontSaveIfUnmodified: true, Notify: true }),
    ];
  }

  // The editor's answer to a save: "sent" (saved in the editor, the upload to our server follows), "unmodified" (nothing
  // left to store), "failed", or null = another message. It never reports a failed upload, so see savedState().
  function saveResult(data) {
    if (typeof data !== "string" || data.length > 100000 || !data.includes("Action_Save_Resp")) return null;
    let m;
    try { m = JSON.parse(data); } catch { return null; }
    if (!m || m.MessageId !== "Action_Save_Resp") return null;
    const v = m.Values || {};
    if (v.result === "unmodified" || (v.result && v.result.value === "unmodified")) return "unmodified";
    return v.success === true ? "sent" : "failed";
  }

  // Server counters (/api/office/saves/<id>) before the save and now -> true = stored, false = failed, null = wait.
  function savedState(answer, before, now) {
    if (answer === "failed") return false;
    if (answer === "unmodified") return now.last_ok === true;
    if (now.stored > before.stored) return true;
    return now.failed > before.failed ? false : null;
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
      const status = el("p", "oc-msg"); status.setAttribute("role", "status");
      const finish = (key) => {
        try { frame.contentWindow.postMessage(message("Action_Close"), root.location.origin); } catch { /* not loaded */ }
        if (full && full.card === card) exitFull();
        frame.remove(); fullBtn.remove(); closeBtn.remove();
        card.classList.add("is-closed"); label(status, key); card.appendChild(status);
      };
      let notSaved = false;   // the last save failed: the next click closes without saving
      const closeBtn = button("oc-close", "office.close", () => {
        if (notSaved) { finish("office.closedUnsaved"); return; }
        closeBtn.disabled = true; label(closeBtn, "office.saving"); status.remove();
        let timer = 0, over = false;
        const done = (ok) => {
          if (over) return;
          over = true; clearTimeout(timer); root.removeEventListener("message", onAnswer);
          if (!card.isConnected) return;          // the chat was cleared meanwhile
          if (ok) { finish("office.closed"); return; }
          notSaved = true; closeBtn.disabled = false; label(closeBtn, "office.closeAnyway");
          label(status, "office.notSaved"); frame.before(status);   // the editor stays open with the text in it
        };
        const onAnswer = (e) => {
          if (e.origin !== root.location.origin || e.source !== frame.contentWindow) return;
          const answer = saveResult(e.data);
          if (answer !== null) { root.removeEventListener("message", onAnswer); check(answer).catch(() => done(false)); }
        };
        const counters = async () => {
          const r = await root.fetch(`/api/office/saves/${encodeURIComponent(ev.file_id)}`, { cache: "no-store" });
          if (!r.ok) throw new Error(`saves ${r.status}`);
          return r.json();
        };
        let before = null;
        const check = async (answer) => {
          while (!over) {
            const ok = savedState(answer, before, await counters());
            if (ok !== null) { done(ok); return; }
            await new Promise((res) => setTimeout(res, 250));
          }
        };
        timer = setTimeout(() => done(false), SAVE_TIMEOUT_MS);
        counters().then((c) => {
          before = c; root.addEventListener("message", onAnswer);
          for (const s of saveMessages()) frame.contentWindow.postMessage(s, root.location.origin);
        }).catch((err) => { console.error("VVOffice close", err); done(false); });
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

  return { STRINGS, safeAction, appKey, cardModel, saveMessages, saveResult, savedState, create };
});
