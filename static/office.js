// Vision Voice office: the "office" card in the chat, an embedded Collabora Online editor (Writer / Calc / Impress).
// Loaded in the page as window.VVOffice; the pure helpers are also exported for Node tests (tests/js/office.test.js).
//
//  - The access token is sent with a hidden POST form into the iframe, so it never appears in a URL.
//  - Titles and other server text are only ever set with textContent / attributes.
//  - The iframe is never re-parented (that would reload the editor): full screen is only a class on the card.
//  - Voice editing: run() carries out an "office_actions" event of the server. Only actions from the table ACTIONS below
//    reach the editor, as the argument of one installed script (vv_office.py); save and close are done by this page.
"use strict";
(function (root, factory) {
  const api = factory(root);
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.VVOffice = api;
})(typeof self !== "undefined" ? self : this, function (root) {
  const SAVE_TIMEOUT_MS = 20000;   // no answer from the editor for this long: "Not saved"
  const REPORT_MARGIN_MS = 500;    // a timeout is reported this long before the server stops waiting
  const NOTE_MS = 10000;           // how long an error of a voice command stays in the card
  const SCRIPT = { file: "vv_office.py", fn: "run" };
  const SCRIPT_COMMAND = `vnd.sun.star.script:${SCRIPT.file}$${SCRIPT.fn}`;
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
    "office.voice": { en: "Voice editing: say what to change", zh: "語音編輯：直接說要改什麼" },
    "office.voiceBusy": { en: "Editing…", zh: "編輯中…" },
    "office.voice.timeout": { en: "The editor didn't answer in time.", zh: "編輯器沒有及時回應。" },
    "office.voice.not_found": { en: "Not found in the document.", zh: "在文件中找不到。" },
    "office.voice.empty": { en: "There is nothing to change there.", zh: "那裡沒有可以修改的內容。" },
    "office.voice.unsupported": { en: "That isn't possible in this document.", zh: "這份文件不支援這個操作。" },
    "office.voice.failed": { en: "That change didn't work.", zh: "這次修改沒有成功。" },
    "office.voice.save": { en: "Not saved. Please try again.", zh: "未儲存，請再試一次。" },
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

  // ---- voice editing: the actions this page accepts (op -> apps, fields). A field is [check, required].
  const isText = (lo, hi) => (v) => {
    if (typeof v !== "string" || v.length < lo || v.length > 2 * hi) return false;
    const n = [...v].length;
    return n >= lo && n <= hi && !/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/.test(v);
  };
  const isInt = (lo, hi) => (v) => Number.isInteger(v) && v >= lo && v <= hi;
  const isNum = (lo, hi) => (v) => typeof v === "number" && Number.isFinite(v) && v >= lo && v <= hi;
  const isBool = (v) => typeof v === "boolean";
  const oneOf = (...a) => (v) => a.includes(v);
  const matches = (re) => (v) => typeof v === "string" && re.test(v);
  const orNull = (f) => (v) => v === null || f(v);
  const isColor = matches(/^#[0-9a-fA-F]{6}$/);
  const isCell = matches(/^[A-Z]{1,3}[1-9]\d{0,6}$/);
  const isRange = matches(/^(?:[A-Z]{1,3}[1-9]\d{0,6}(?::[A-Z]{1,3}[1-9]\d{0,6})?|[A-Z]{1,3}:[A-Z]{1,3}|[1-9]\d{0,6}:[1-9]\d{0,6})$/);
  const isCol = matches(/^[A-Z]{1,3}$/);
  const isSize = (v) => {
    if (!v || typeof v !== "object" || Array.isArray(v)) return false;
    const k = Object.keys(v);
    return k.length === 1 && ((k[0] === "abs" && isNum(6, 144)(v.abs)) || (k[0] === "mul" && isNum(0.25, 4)(v.mul)) ||
      (k[0] === "add" && isNum(-40, 40)(v.add)));
  };
  const isCellValue = (v) => isNum(-1e15, 1e15)(v) || (isText(0, 8000)(v) && !v.trimStart().startsWith("="));
  const FONTS = ["Noto Sans CJK TC", "Noto Serif CJK TC", "Liberation Sans", "Liberation Serif", "Liberation Mono", "Carlito", "Caladea"];
  const TARGETS = {
    writer: ["auto", "selection", "last", "word", "sentence", "paragraph", "last_paragraph", "first_paragraph", "title", "all", "text"],
    impress: ["auto", "title", "body", "all"],
  };
  const need = (f) => [f, true], may = (f) => [f, false];
  const ALL = ["writer", "calc", "impress"], W = ["writer"], C = ["calc"], I = ["impress"], WC = ["writer", "calc"];
  const AT_ROW = { at: may(orNull(isInt(1, 1048576))), count: may(isInt(1, 50)) };
  const AT_COL = { at: may(orNull(isCol)), count: may(isInt(1, 20)) };
  const ACTIONS = new Map(Object.entries({          // [apps, fields, has a target / range, at least one of]
    insert_text: [["writer", "impress"], { text: need(isText(1, 8000)), where: may(oneOf("cursor", "end", "new_paragraph")) }],
    new_paragraph: [W, { count: may(isInt(1, 10)) }],
    delete: [W, {}, true],
    select: [W, {}, true],
    replace: [WC, { find: need(isText(1, 1000)), with: need(isText(0, 8000)), all: may(isBool) }],
    format: [ALL, { bold: may(isBool), italic: may(isBool), underline: may(isBool), strike: may(isBool), size: may(isSize),
      color: may(isColor), highlight: may((v) => v === "none" || isColor(v)), font: may(oneOf(...FONTS)) }, true, true],
    para: [ALL, { align: may(oneOf("left", "center", "right", "justify")), list: may(oneOf("bullet", "number", "none")),
      style: may(oneOf("heading1", "heading2", "heading3", "title", "normal")), spacing: may(oneOf(1, 1.15, 1.5, 2)) }, true, true],
    clear_format: [ALL, {}, true],
    insert_table: [W, { rows: need(isInt(1, 50)), cols: need(isInt(1, 20)) }],
    page_break: [W, {}],
    insert_date: [WC, { kind: may(oneOf("date", "time", "datetime")), lang: may(oneOf("zh", "en")) }],
    undo: [ALL, { count: may(isInt(1, 20)) }],
    redo: [ALL, { count: may(isInt(1, 20)) }],
    save: [ALL, {}],
    close: [ALL, {}],
    read: [ALL, {}, true],
    info: [ALL, { what: need(oneOf("size", "color", "font", "words", "cell")) }, true],
    goto: [C, { cell: need(isCell) }],
    set_cell: [C, { cell: may(orNull(isCell)), value: need(isCellValue) }],
    formula: [C, { fn: need(oneOf("sum", "average", "min", "max", "count")), range: may(orNull(isRange)), cell: may(orNull(isCell)) }],
    number_format: [C, { range: may(orNull(isRange)), kind: need(oneOf("number", "percent", "twd", "usd", "date", "text")),
      decimals: may(orNull(isInt(0, 6))) }],
    col_width: [C, { col: may(orNull(isCol)), width: may((v) => v === "auto" || isNum(5, 200)(v)) }],
    sort: [C, { range: may(orNull(isRange)), by: may(orNull(isCol)), desc: may(isBool), header: may(oneOf("auto")) }],
    insert_row: [C, AT_ROW], delete_row: [C, AT_ROW], insert_col: [C, AT_COL], delete_col: [C, AT_COL],
    clear_cells: [C, { range: may(orNull(isRange)) }],
    new_slide: [I, { layout: may(oneOf("blank", "title", "title_content")), title: may(isText(1, 8000)), body: may(isText(1, 8000)) }],
    set_title: [I, { text: need(isText(1, 8000)) }],
    set_body: [I, { text: need(isText(1, 8000)) }],
    goto_slide: [I, { to: need((v) => ["next", "prev", "first", "last"].includes(v) || isInt(1, 1000)(v)) }],
    delete_slide: [I, { at: may(orNull(isInt(1, 1000))) }],
  }));
  const MAX_ACTIONS = 20;

  // null = the whole list may run; "unsupported" = a known action of another app; "bad_action" = anything else.
  function checkActions(actions, app) {
    if (!ALL.includes(app) || !Array.isArray(actions) || !actions.length || actions.length > MAX_ACTIONS) return "bad_action";
    for (const a of actions) {
      const spec = a && typeof a === "object" && !Array.isArray(a) && typeof a.op === "string" ? ACTIONS.get(a.op) : null;
      if (!spec) return "bad_action";
      const [apps, own, placed, some] = spec;
      if (!apps.includes(app)) return "unsupported";
      const fields = new Map(Object.entries(own));
      if (placed && app === "calc") fields.set("range", may(orNull(isRange)));
      else if (placed) {
        fields.set("target", may(oneOf(...TARGETS[app])));
        if (a.target === "text") fields.set("find", need(isText(1, 1000)));
      }
      for (const [k, v] of Object.entries(a)) if (k !== "op" && (!fields.has(k) || !fields.get(k)[0](v))) return "bad_action";
      for (const [k, [, required]] of fields) if (required && !Object.hasOwn(a, k)) return "bad_action";
      if (some && !Object.keys(own).some((k) => Object.hasOwn(a, k))) return "bad_action";
    }
    return null;
  }

  // Consecutive script actions together; save and close alone: [{ actions: [...] }, { page: "save" }, ...]
  function splitActions(actions) {
    const out = [];
    for (const a of actions) {
      if (a.op === "save" || a.op === "close") out.push({ page: a.op });
      else if (out.length && out[out.length - 1].actions) out[out.length - 1].actions.push(a);
      else out.push({ actions: [a] });
    }
    return out;
  }

  function scriptMessage(id, actions) {
    const request = { type: "string", value: JSON.stringify({ v: 1, id, actions }) };
    return JSON.stringify({ MessageId: "CallPythonScript", ScriptFile: SCRIPT.file, Function: SCRIPT.fn, Values: { request } });
  }

  const ERRORS = ["no_document", "timeout", "not_found", "empty", "unsupported", "bad_action", "failed"];
  const errorCode = (e) => (ERRORS.includes(e) ? e : "failed");
  // Only plain values go back to the server, and no long ones.
  function cleanResults(list) {
    if (!Array.isArray(list)) return [];
    return list.slice(0, MAX_ACTIONS).filter((r) => r && typeof r === "object" && typeof r.op === "string").map((r) => {
      const o = {};
      for (const [k, v] of Object.entries(r).slice(0, 12)) {
        if (typeof v === "string") o[k] = v.slice(0, 2000);
        else if (v === null || typeof v === "boolean" || Number.isFinite(v)) o[k] = v;
      }
      return o;
    });
  }

  // The editor's answer to request `id`: { ok, error, results }; "other" = the answer slot was used up by another
  // command (the editor posts any command result there); null = not an answer at all.
  function scriptAnswer(data, id) {
    if (typeof data !== "string" || data.length > 1000000 || !data.includes("CallPythonScript-Result")) return null;
    let m;
    try { m = JSON.parse(data); } catch { return null; }
    if (!m || m.MessageId !== "CallPythonScript-Result") return null;
    const v = m.Values || {}, failed = { ok: false, error: "failed", results: [] };
    if (typeof v.commandName !== "string" || !v.commandName.startsWith(SCRIPT_COMMAND)) return "other";
    let a = null;
    try { a = JSON.parse(v.result.value); } catch { return failed; }     // the script is missing or broke
    if (!a || typeof a !== "object") return failed;
    if (a.id !== id) return "other";
    const ok = a.ok === true;
    return { ok, error: ok ? null : errorCode(a.error), results: cleanResults(a.results) };
  }

  // ---------------------------------------------------------------- the controller (browser only)
  function create(opts = {}) {
    const doc = root.document;
    const t = (key) => (typeof opts.t === "function" ? opts.t(key) : `${STRINGS[key].en} ${STRINGS[key].zh}`);
    let seq = 0;
    let full = null;   // { card, btn } of the card in full screen
    let cards = [];    // open editors: { app, fileId, card, frame, loaded, used, clicked, tail, cancel, hint, save, close }
    const isOpen = (c) => cards.includes(c) && c.card.isConnected;
    const post = (c, text) => { if (c.frame.contentWindow) c.frame.contentWindow.postMessage(text, root.location.origin); };
    const sleep = (ms) => new Promise((res) => setTimeout(res, ms));
    function forget(gone) {
      for (const c of cards.filter(gone)) { cards = cards.filter((x) => x !== c); if (c.cancel) c.cancel(); }
    }
    function touch(c) { c.used = ++seq; }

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
    // Call after the chat was cleared: forget the cards that are gone.
    function cleanup() { forget((c) => !c.card.isConnected); if (!full || !full.card.isConnected) exitFull(); }

    doc.addEventListener("keydown", (e) => {
      if (e.key !== "Escape" || !full) return;
      e.preventDefault(); e.stopPropagation(); exitFull();
    }, true);

    // The editor reports its loading status; answering makes it accept our messages (save, close, voice editing).
    root.addEventListener("message", (e) => {
      if (e.origin !== root.location.origin || typeof e.data !== "string" || !e.data.includes("App_LoadingStatus")) return;
      const c = cards.find((x) => x.frame.contentWindow === e.source);
      if (!c) return;
      post(c, message("Host_PostmessageReady"));
      let status = "";
      try { status = JSON.parse(e.data).Values.Status; } catch { /* other text */ }
      if (status === "Frame_Ready") c.loaded = false;
      if (status !== "Document_Loaded") return;
      c.loaded = true;
      try {   // same origin: the document the user works in is the one that voice commands mean
        for (const type of ["pointerdown", "keydown"]) {
          c.frame.contentWindow.addEventListener(type, () => { touch(c); c.clicked = true; }, { capture: true, passive: true });
        }
      } catch { /* not reachable: the order of opening decides */ }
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
      const hint = el("div", "oc-voice");
      label(hint, "office.voice"); hint.hidden = ev.voice === false;
      const rec = { app: ev.app, fileId: ev.file_id, card, frame, hint, loaded: false, used: 0, clicked: false, tail: Promise.resolve(), cancel: null };
      const finish = (key) => {
        try { post(rec, message("Action_Close")); } catch { /* not loaded */ }
        if (full && full.card === card) exitFull();
        forget((c) => c === rec);
        frame.remove(); fullBtn.remove(); closeBtn.remove(); hint.remove();
        card.classList.add("is-closed"); label(status, key); card.appendChild(status);
      };
      // Save and wait until our server stored the file: null = stored, else "failed" / "timeout".
      rec.save = (ms) => new Promise((resolve) => {
        let timer = 0, over = false, before = null;
        const done = (error) => {
          if (over) return;
          over = true; clearTimeout(timer); root.removeEventListener("message", onAnswer); resolve(error);
        };
        const onAnswer = (e) => {
          if (e.origin !== root.location.origin || e.source !== frame.contentWindow) return;
          const answer = saveResult(e.data);
          if (answer !== null) { root.removeEventListener("message", onAnswer); check(answer).catch(() => done("failed")); }
        };
        const counters = async () => {
          const r = await root.fetch(`/api/office/saves/${encodeURIComponent(ev.file_id)}`, { cache: "no-store" });
          if (!r.ok) throw new Error(`saves ${r.status}`);
          return r.json();
        };
        const check = async (answer) => {
          while (!over) {
            const ok = savedState(answer, before, await counters());
            if (ok !== null) { done(ok ? null : "failed"); return; }
            await sleep(250);
          }
        };
        timer = setTimeout(() => done("timeout"), ms);
        counters().then((c) => {
          before = c; root.addEventListener("message", onAnswer);
          for (const s of saveMessages()) post(rec, s);
        }).catch((err) => { console.error("VVOffice save", err); done("failed"); });
      });
      let notSaved = false;   // the last save failed: the next click closes without saving
      const closing = () => { closeBtn.disabled = true; label(closeBtn, "office.saving"); status.remove(); };
      // The Close button and the voice command: closes only when the file is stored.
      rec.close = async (ms) => {
        closing();
        const error = await rec.save(ms);
        if (!isOpen(rec)) return error;          // the chat was cleared meanwhile
        if (!error) { finish("office.closed"); return null; }
        notSaved = true; closeBtn.disabled = false; label(closeBtn, "office.closeAnyway");
        label(status, "office.notSaved"); frame.before(status);   // the editor stays open with the text in it
        return error;
      };
      const closeBtn = button("oc-close", "office.close", () => {
        if (notSaved) { finish("office.closedUnsaved"); return; }
        closing();
        if (rec.loaded) enqueue(rec, () => rec.close(SAVE_TIMEOUT_MS)); else rec.close(SAVE_TIMEOUT_MS);
      });
      const actions = el("div", "oc-actions");
      actions.append(fullBtn, closeBtn); head.append(actions, hint);
      card.appendChild(frame);
      anchor.after(card);
      card.addEventListener("pointerenter", () => touch(rec));
      cards.push(rec); touch(rec);
      let phone = false;
      try { phone = root.matchMedia(PHONE_QUERY).matches; } catch { /* old browser */ }
      if (phone) enterFull(card, fullBtn);
      submit(m, frame.name);
      return card;
    }

    // ---- voice editing
    function latest() {
      const open = cards.filter(isOpen);
      const active = open.find((c) => c.frame === doc.activeElement);
      if (active) touch(active);
      return open.sort((a, b) => b.used - a.used)[0] || null;
    }
    // The document that spoken commands mean: the most recently used open card, or null.
    function context() {
      const c = latest();
      return c && ALL.includes(c.app) && c.fileId ? { app: c.app, file_id: c.fileId } : null;
    }
    // Is the open card in sight inside `box` (the chat)? Then a new message must not push it away.
    function inView(box) {
      const c = latest();
      if (!c) return false;
      const a = c.card.getBoundingClientRect(), b = box.getBoundingClientRect();
      const seen = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      return seen > Math.min(160, a.height / 2, b.height / 2);
    }
    // Show the card from its head on (hint and errors are there), unless it is all in sight already.
    function reveal(fileId, box) {
      const c = find(fileId);
      if (!c) return;
      const a = c.card.getBoundingClientRect(), b = box.getBoundingClientRect();
      if (a.top < b.top || a.bottom > b.bottom) box.scrollTop += a.top - b.top;
    }
    function find(fileId) { return cards.filter((c) => isOpen(c) && c.fileId === fileId).sort((a, b) => b.used - a.used)[0] || null; }

    function enqueue(c, job) {       // one job per editor at a time; a failed one does not stop the next
      const p = c.tail.then(job);
      c.tail = p.catch(() => {});
      return p;
    }
    function note(c, key, isError = false) {
      clearTimeout(c.noteTimer);
      label(c.hint, key); c.hint.classList.toggle("is-error", isError);
      if (isError) c.noteTimer = setTimeout(() => note(c, "office.voice"), NOTE_MS);
    }
    const bad = (error, results = []) => ({ ok: false, error, results });

    // After some minutes without a click the editor goes to sleep behind a grey layer: wake it.
    function wake(c) {
      return new Promise((resolve) => {
        const end = () => { clearTimeout(timer); root.removeEventListener("message", on); resolve(); };
        const on = (e) => {
          if (e.source !== c.frame.contentWindow || typeof e.data !== "string" || !e.data.includes("Get_User_State_Resp")) return;
          if (/"State"\s*:\s*"idle"/.test(e.data)) { post(c, message("Grab_Focus")); sleep(400).then(end); } else end();
        };
        const timer = setTimeout(end, 1000);
        root.addEventListener("message", on);
        post(c, message("Get_User_State"));
      });
    }

    // On a phone the editor opens for reading only and ignores scripts until its pencil button is pressed: press it, and
    // take the focus away again so that no on-screen keyboard covers the page.
    async function startEditing(c) {
      let d, pencil;
      const shown = () => { pencil = d.getElementById("mobile-edit-button"); return !!pencil && pencil.offsetWidth > 0; };
      try {
        d = c.frame.contentWindow.document;
        if (!shown()) return;
        pencil.click();
        for (let i = 0; i < 20 && shown(); i++) await sleep(100);
        await sleep(200);
        if (d.activeElement && d.activeElement !== d.body) d.activeElement.blur();
      } catch { /* not reachable: the script call reports the timeout */ }
    }

    function callScript(c, id, actions, until) {
      return new Promise((resolve) => {
        let rearm = 5;
        const end = (answer) => { clearTimeout(timer); root.removeEventListener("message", on); c.cancel = null; resolve(answer); };
        const on = (e) => {
          if (e.origin !== root.location.origin || e.source !== c.frame.contentWindow) return;
          const answer = scriptAnswer(e.data, id);
          // Another command took the one answer slot: an empty request opens it again, so that our answer arrives.
          if (answer === "other") { if (rearm-- > 0) post(c, scriptMessage("0".repeat(16), [])); } else if (answer) end(answer);
        };
        const timer = setTimeout(() => end(bad("timeout")), Math.max(0, until - Date.now()));
        c.cancel = () => end(bad("no_document"));
        root.addEventListener("message", on);
        post(c, scriptMessage(id, actions));
      });
    }

    async function execute(c, id, actions, until) {
      const results = [];
      const had = doc.activeElement;
      c.clicked = false;
      for (const [i, part] of splitActions(actions).entries()) {
        while (isOpen(c) && !c.loaded && Date.now() < until) await sleep(100);
        if (!isOpen(c)) return bad("no_document", results);
        const left = until - Date.now();
        if (!c.loaded || left <= 0) return bad("timeout", results);
        if (part.page) {
          const error = await (part.page === "close" ? c.close(left) : c.save(Math.min(left, SAVE_TIMEOUT_MS)));
          results.push({ op: part.page, ok: !error });
          if (error) return { ...bad(error, results), notSaved: true };
          continue;
        }
        await wake(c);
        await startEditing(c);
        const requestId = i === 0 ? id : [...root.crypto.getRandomValues(new Uint8Array(8))].map((x) => x.toString(16).padStart(2, "0")).join("");
        const a = await callScript(c, requestId, part.actions, until);
        results.push(...a.results);
        if (!a.ok) return bad(a.error, results);
      }
      // The editor may have taken the keyboard from the chat field; never the other way round.
      if (isOpen(c) && doc.activeElement === c.frame && !c.clicked && had && had !== c.frame && had !== doc.body && had.isConnected) {
        had.focus({ preventScroll: true });
      }
      return { ok: true, error: null, results };
    }

    async function report(id, r) {
      const body = JSON.stringify({ id, ok: r.ok, error: r.error, results: r.results });
      for (let i = 0; i < 2; i++) {
        try {
          await root.fetch("/api/office/result", { method: "POST", headers: { "Content-Type": "application/json" }, body });
          return;
        } catch { await sleep(300); }
      }
    }

    // Carry out an "office_actions" event and tell the server what happened (always, also on failure).
    async function run(ev) {
      const e = ev || {};
      const ms = Number.isFinite(e.timeout_ms) ? Math.min(Math.max(e.timeout_ms, 1000), 120000) : 12000;
      const until = Date.now() + ms - REPORT_MARGIN_MS;
      const c = find(e.file_id);
      let r;
      try {
        const error = checkActions(e.actions, e.app);
        if (error) r = bad(error);
        else if (!c) r = bad("no_document");
        else if (c.app !== e.app) r = bad("unsupported");
        else {
          touch(c); note(c, "office.voiceBusy");
          r = await enqueue(c, () => execute(c, e.id, e.actions, until));
        }
      } catch (err) { console.error("VVOffice run", err); r = bad("failed"); }
      if (c && isOpen(c)) {
        const key = r.notSaved ? "office.voice.save" : `office.voice.${STRINGS[`office.voice.${r.error}`] ? r.error : "failed"}`;
        if (r.ok) note(c, "office.voice"); else note(c, key, true);
      }
      await report(e.id, r);
      return r;
    }

    function refreshTexts() {
      for (const e of doc.querySelectorAll(".office-card [data-okey]")) e.textContent = t(e.getAttribute("data-okey"));
    }
    return { open, exitFull, cleanup, refreshTexts, context, run, inView, reveal };
  }

  return { STRINGS, safeAction, appKey, cardModel, saveMessages, saveResult, savedState, checkActions, splitActions, scriptMessage, scriptAnswer, create };
});
