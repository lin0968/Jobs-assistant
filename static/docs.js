// Vision Voice documents: the C2 "docs" actions from the turn stream, the print confirmation card, printing
// (desktop app bridge window.vvPrint, browser print dialog, or the phone's Share -> Print), uploads with progress
// and the pdf.js preview overlay. Loaded in the page as window.VVDocs; the pure core (createCore, printPath,
// errorKey) is exported to Node for tests/js/docs*.test.js (UMD like commands.js).
//
// Nothing is ever printed without the user pressing Print on the card or saying "yes" (the server then sends
// print_go with a one-time job). The library page itself lives in static/sections/documents.js.
"use strict";
(function (root, factory) {
  const api = factory(typeof window !== "undefined" ? window : null);
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.VVDocs = api;
})(typeof self !== "undefined" ? self : this, function (win) {
  const UPLOAD_ACCEPT = ".pdf,.docx,.xlsx,.pptx,.txt,.jpg,.jpeg,.png";
  const PDFJS = "/static/vendor/pdfjs/pdf.min.mjs";
  const PDFJS_WORKER = "/static/vendor/pdfjs/pdf.worker.min.mjs";
  // Strings (en, zh; es and hi fall back to English). Registered with VVI18n when it is loaded.
  const STRINGS = {
    "docs.upload": { en: "Upload a document", zh: "上傳文件" },
    "docs.dropHint": { en: "Drop files here or tap 📎 (PDF, Word, Excel, PowerPoint, TXT, JPG, PNG; max 25 MB)", zh: "把檔案拖到這裡或點 📎（PDF、Word、Excel、PowerPoint、TXT、JPG、PNG；最大 25 MB）" },
    "docs.dropHere": { en: "Drop to upload", zh: "放開即可上傳" },
    "docs.search": { en: "Search documents", zh: "搜尋文件" },
    "docs.sortRecent": { en: "Recent", zh: "最近" },
    "docs.sortName": { en: "Name", zh: "名稱" },
    "docs.empty": { en: "No documents yet.", zh: "還沒有文件。" },
    "docs.noMatch": { en: "No document matches.", zh: "找不到符合的文件。" },
    "docs.loading": { en: "Loading…", zh: "載入中…" },
    "docs.loadError": { en: "Could not load the documents.", zh: "無法載入文件。" },
    "docs.pages": { en: "{n} pages", zh: "{n} 頁" },
    "docs.page1": { en: "1 page", zh: "1 頁" },
    "docs.usage": { en: "{used} of {limit} used", zh: "已使用 {used} / {limit}" },
    "docs.uploading": { en: "Uploading {name}… {pct}%", zh: "上傳中 {name}… {pct}%" },
    "docs.uploaded": { en: "Uploaded “{title}”.", zh: "已上傳「{title}」。" },
    "docs.err413": { en: "The file is too large (max 25 MB).", zh: "檔案太大（最大 25 MB）。" },
    "docs.err415": { en: "This file type is not supported.", zh: "不支援這種檔案類型。" },
    "docs.err507": { en: "Your document storage is full. Delete some documents first.", zh: "文件空間已滿，請先刪除一些文件。" },
    "docs.err422": { en: "The file could not be converted to PDF.", zh: "無法把檔案轉成 PDF。" },
    "docs.errOther": { en: "Something went wrong (error {status}).", zh: "發生錯誤（錯誤 {status}）。" },
    "docs.errNet": { en: "Connection problem, please try again.", zh: "無法連線，請稍後再試。" },
    "docs.preview": { en: "Preview", zh: "預覽" },
    "docs.print": { en: "Print", zh: "列印" },
    "docs.summary": { en: "Summary", zh: "摘要" },
    "docs.ask": { en: "Ask", zh: "提問" },
    "docs.askPlaceholder": { en: "Ask about this document…", zh: "問問這份文件…" },
    "docs.thinking": { en: "Thinking…", zh: "思考中…" },
    "docs.rename": { en: "Rename", zh: "重新命名" },
    "docs.renamePrompt": { en: "New name:", zh: "新名稱：" },
    "docs.download": { en: "Download", zh: "下載" },
    "docs.delete": { en: "Delete", zh: "刪除" },
    "docs.deleteConfirm": { en: "Delete “{title}”?", zh: "要刪除「{title}」嗎？" },
    "docs.deleteAll": { en: "Delete all", zh: "全部刪除" },
    "docs.deleteHint": { en: "Delete all {n} documents? Say “yes” to delete or “no” to keep them.", zh: "要刪除全部 {n} 份文件嗎？說「好」刪除，說「不要」保留。" },
    "docs.deleteCanceled": { en: "Nothing was deleted.", zh: "沒有刪除任何文件。" },
    "docs.deleteAllConfirm": { en: "Delete all your documents? This cannot be undone.", zh: "要刪除你所有的文件嗎？刪除後無法復原。" },
    "docs.close": { en: "Close", zh: "關閉" },
    "docs.prev": { en: "Previous page", zh: "上一頁" },
    "docs.next": { en: "Next page", zh: "下一頁" },
    "docs.pageOf": { en: "Page {n} of {total}", zh: "第 {n} / {total} 頁" },
    "docs.zoomIn": { en: "Zoom in", zh: "放大" },
    "docs.zoomOut": { en: "Zoom out", zh: "縮小" },
    "docs.fitWidth": { en: "Fit width", zh: "符合寬度" },
    "docs.previewError": { en: "The preview could not be shown.", zh: "無法顯示預覽。" },
    "docs.choose": { en: "Which one?", zh: "第幾個？" },
    "docs.cardTitle": { en: "Print this document?", zh: "要列印這份文件嗎？" },
    "docs.printer": { en: "Printer", zh: "印表機" },
    "docs.browserDialog": { en: "Browser print dialog", zh: "瀏覽器列印對話框" },
    "docs.phonePrint": { en: "Phone printing (Share → Print)", zh: "手機列印（分享 → 列印）" },
    "docs.copies": { en: "Copies", zh: "份數" },
    "docs.pagesRange": { en: "Pages", zh: "頁數" },
    "docs.allPages": { en: "all", zh: "全部" },
    "docs.duplex": { en: "Sides", zh: "單雙面" },
    "docs.simplex": { en: "One-sided", zh: "單面" },
    "docs.long": { en: "Double-sided (long edge)", zh: "雙面（長邊）" },
    "docs.short": { en: "Double-sided (short edge)", zh: "雙面（短邊）" },
    "docs.color": { en: "Colour", zh: "彩色" },
    "docs.cancel": { en: "Cancel", zh: "取消" },
    "docs.printing": { en: "Printing…", zh: "列印中…" },
    "docs.sent": { en: "Sent to the printer.", zh: "已送到印表機。" },
    "docs.canceled": { en: "Printing canceled.", zh: "已取消列印。" },
    "docs.browserOpened": { en: "The print dialog is open.", zh: "已開啟列印對話框。" },
    "docs.phoneHint": { en: "The PDF opened in a new tab: use Share → Print.", zh: "PDF 已在新分頁開啟：請按「分享 → 列印」。" },
    "docs.popupBlocked": { en: "Allow pop-ups to open the PDF, or use Download.", zh: "請允許彈出視窗以開啟 PDF，或使用下載。" },
    "docs.perrNoPrinter": { en: "No printer is installed or selected.", zh: "沒有安裝或選擇印表機。" },
    "docs.perrOffline": { en: "The printer is offline.", zh: "印表機離線。" },
    "docs.perrDownload": { en: "The document could not be downloaded for printing.", zh: "無法下載要列印的文件。" },
    "docs.perrNotPdf": { en: "The print file is not a PDF.", zh: "列印檔不是 PDF。" },
    "docs.perrTooLarge": { en: "The document is too large to print.", zh: "文件太大，無法列印。" },
    "docs.perrBadOrigin": { en: "The print link was refused (wrong server).", zh: "列印連結被拒絕（伺服器不符）。" },
    "docs.perrFailed": { en: "Printing failed.", zh: "列印失敗。" },
    "docs.perrExpired": { en: "The print link expired; please try again.", zh: "列印連結已過期，請再試一次。" },
    "docs.printerNow": { en: "Printing goes to {printer}.", zh: "目前列印到 {printer}。" },
    "docs.noDesktopPrinter": { en: "There is no desktop printer here: printing uses the browser print dialog.", zh: "這裡沒有桌面版印表機：列印會使用瀏覽器的列印對話框。" },
    "docs.noPrinterSet": { en: "No printer is selected yet (Settings → Device → Printer).", zh: "還沒有選擇印表機（設定 → 裝置 → 印表機）。" },
    "docs.privacy": { en: "Documents stay on the server until you delete them; they are stored unencrypted on the server disk.", zh: "文件會保存在伺服器上直到你刪除；在伺服器硬碟上未加密。" },
  };
  const I18N = (win && win.VVI18n) || (typeof require === "function" ? (() => { try { return require("./i18n.js"); } catch (e) { return null; } })() : null);
  if (I18N) I18N.add(STRINGS);

  const PRINT_ERRORS = ["no_printer", "offline", "download", "not_pdf", "too_large", "bad_origin", "failed", "expired"];

  // "desktop" (vvPrint bridge), "phone" (open the PDF, Share -> Print) or "browser" (hidden iframe + print()).
  function printPath(env) {
    env = env || {};
    if (env.vvPrint && typeof env.vvPrint.print === "function") return "desktop";
    const ua = env.ua || "";
    if (env.coarse || /iPhone|iPad|iPod|Android/i.test(ua)) return "phone";
    return "browser";
  }
  // Upload HTTP status -> i18n key.
  function errorKey(status) {
    if ([413, 415, 422, 507].includes(status)) return `docs.err${status}`;
    if (!status) return "docs.errNet";
    return "docs.errOther";
  }
  function printErrorKey(code) {
    const c = PRINT_ERRORS.includes(code) ? code : "failed";
    return "docs.perr" + c.split("_").map((w) => w[0].toUpperCase() + w.slice(1)).join("");
  }
  function fmtSize(n) {
    n = Number(n) || 0;
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
    if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(n < 10 * 1024 * 1024 ? 1 : 0)} MB`;
    return `${(n / 1024 / 1024 / 1024).toFixed(1)} GB`;
  }
  function defaultOpts(o) {
    o = o || {};
    const copies = Math.max(1, Math.min(99, parseInt(o.copies, 10) || 1));
    const duplex = ["simplex", "long", "short"].includes(o.duplex) ? o.duplex : "simplex";
    return { copies, pages: typeof o.pages === "string" ? o.pages.trim() : "", duplex, color: o.color !== false };
  }

  // vvPrint settings with the printer filled in: getSettings().printer is "" until the user picks one, then the
  // listPrinters() entry with isDefault is used. null without a bridge.
  async function effectiveSettings(b) {
    if (!b || typeof b.getSettings !== "function") return null;
    let s;
    try { s = Object.assign({}, await b.getSettings()); } catch (e) { s = {}; }
    if (!s.printer && typeof b.listPrinters === "function") {
      try {
        const list = (await b.listPrinters()) || [];
        const d = list.find((p) => p && p.isDefault);
        if (d) s.printer = d.name;
      } catch (e) { /* no list */ }
    }
    return s;
  }

  // The logic without the DOM. deps: { fetch, vvPrint(): bridge|null, env(): {ua, coarse}, origin,
  //   ui: { card(doc, opts, printerLabel) -> void, closeCard(), choose(list), library(q), preview(doc),
  //         notify(key, vars, isError), browserPrint(url), phonePrint(url) -> bool } }
  function createCore(deps) {
    const ui = deps.ui;
    const bridge = () => (deps.vvPrint ? deps.vvPrint() : null);
    const path = () => printPath(Object.assign({ vvPrint: bridge() }, deps.env ? deps.env() : {}));
    let pending = null;   // { doc, opts } while the card is shown

    async function printerSettings() { return effectiveSettings(bridge()); }
    async function printerLabel() {
      const p = path();
      if (p === "desktop") {
        const s = await printerSettings();
        return s && s.printer ? s.printer : null;
      }
      return p === "phone" ? { key: "docs.phonePrint" } : { key: "docs.browserDialog" };
    }
    async function showCard(doc, opts) {
      const s = await printerSettings();
      const o = Object.assign({}, opts || {});
      if (s && !opts?.duplex && s.duplex) o.duplex = s.duplex;
      if (s && opts?.color === undefined && typeof s.color === "boolean") o.color = s.color;
      pending = { doc, opts: defaultOpts(o) };
      ui.card(doc, pending.opts, await printerLabel());
      return pending;
    }
    // Clear the server's pending voice confirmation (print or delete-all), so a later "yes" can't act.
    function clearPending() {
      try {
        const r = deps.fetch("/api/docs/pending", { method: "DELETE", credentials: "same-origin" });
        if (r && typeof r.catch === "function") r.catch(() => {});
      } catch (e) { /* ignore */ }
    }
    // silent: the server already canceled (print_cancel); otherwise the user tapped Cancel or closed the card.
    function cancel(silent) {
      pending = null; ui.closeCard();
      if (!silent) { clearPending(); ui.notify("docs.canceled"); }
    }
    // Print a job issued by the server ({id, doc_id, title, url, copies, pages, duplex, color}).
    async function printJob(job, doc) {
      pending = null; ui.closeCard();
      const p = path();
      if (p === "desktop") {
        const s = await printerSettings();
        const req = Object.assign({}, job, { url: deps.origin + job.url });
        if (s && s.printer) req.printer = s.printer;
        let res;
        try { res = await bridge().print(req); } catch (e) { res = { ok: false, error: "failed" }; }
        if (res && res.ok) ui.notify("docs.sent");
        else ui.notify(printErrorKey(res && res.error), null, true);
        return { path: p, result: res };
      }
      const id = (doc && doc.id) || job.doc_id;
      const url = `/api/docs/${encodeURIComponent(id)}/pdf`;
      if (p === "phone") {
        const ok = ui.phonePrint(url);
        ui.notify(ok === false ? "docs.popupBlocked" : "docs.phoneHint", null, ok === false);
      } else {
        ui.browserPrint(url);
        ui.notify("docs.browserOpened");
      }
      return { path: p };
    }
    // Tap on Print (the card's button): ask the server for a one-time job, then print it.
    async function confirmPrint(opts) {
      if (!pending) return null;
      const { doc } = pending;
      const o = defaultOpts(Object.assign({}, pending.opts, opts || {}));
      let r;
      try {
        r = await deps.fetch(`/api/docs/${encodeURIComponent(doc.id)}/print-job`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(o),
        });
      } catch (e) { ui.notify("docs.errNet", null, true); return null; }
      if (!r.ok) { ui.notify(r.status === 404 || r.status === 410 ? "docs.perrExpired" : errorKey(r.status), { status: r.status }, true); return null; }
      const { job } = await r.json();
      return printJob(job, doc);
    }
    async function printerStatus() {
      const p = path();
      if (p !== "desktop") { ui.notify("docs.noDesktopPrinter"); return null; }
      const s = await printerSettings();
      if (s && s.printer) ui.notify("docs.printerNow", { printer: s.printer });
      else ui.notify("docs.noPrinterSet");
      return s;
    }
    // A C2 action {type: "docs", op, ...}. Returns true when handled.
    async function apply(a) {
      if (!a || a.type !== "docs") return false;
      switch (a.op) {
        case "list": ui.library(a.q || ""); return true;
        case "open": if (a.doc) ui.preview(a.doc); return true;
        case "choose": ui.choose(Array.isArray(a.candidates) ? a.candidates : []); return true;
        case "print_confirm": if (a.doc) await showCard(a.doc, a.opts); return true;
        case "print_go": if (a.job) await printJob(a.job, a.doc); return true;
        case "print_cancel": cancel(true); return true;
        case "printer_status": await printerStatus(); return true;
        case "delete_confirm": pending = null; ui.deleteHint(Number(a.count) || 0); return true;
        case "none": return true;
        default: return false;
      }
    }
    return { apply, showCard, cancel, clearPending, confirmPrint, printJob, printerStatus, printerLabel, path,
             pending: () => pending };
  }

  // ---------------------------------------------------------------- page glue (browser only)
  const page = { core: null, t: null, one: null, lang: () => "en", go: null, card: null, toastEl: null, onChange: [] };

  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "text") e.textContent = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? "" : v);
    }
    for (const c of kids) if (c !== null && c !== undefined) e.append(c);
    return e;
  }
  const T = (k, vars) => (win.VVI18n ? win.VVI18n.one(k, undefined, vars) : k);
  const TT = (k, vars) => (win.VVI18n ? win.VVI18n.t(k, undefined, vars) : k);

  function toast(key, vars, isError) {
    if (!page.toastEl) {
      page.toastEl = el("div", { id: "vvDocsToast", class: "vvd-toast", role: "status", "aria-live": "polite" });
      document.body.append(page.toastEl);
    }
    const t = page.toastEl;
    t.textContent = T(key, vars);
    t.classList.toggle("err", !!isError);
    t.hidden = false;
    clearTimeout(t._h);
    t._h = setTimeout(() => { t.hidden = true; }, isError ? 9000 : 5000);
  }

  function closeCard() { if (page.card) { page.card.remove(); page.card = null; } }
  function overlay(id, label, onClose) {
    const ov = el("div", { id, class: "vvd-overlay", role: "dialog", "aria-modal": "true", "aria-label": label });
    ov.addEventListener("click", (e) => { if (e.target === ov) onClose(); });
    ov.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } });
    document.body.append(ov);
    return ov;
  }
  function docLine(doc) {
    const n = Number(doc.pages) || 0;
    const parts = [];
    if (n) parts.push(n === 1 ? T("docs.page1") : T("docs.pages", { n }));
    if (doc.size) parts.push(fmtSize(doc.size));
    return parts.join(" · ");
  }

  function renderCard(doc, opts, printer) {
    closeCard();
    const ov = overlay("vvDocsCard", T("docs.cardTitle"), () => page.core.cancel());
    const plabel = printer && typeof printer === "object" ? T(printer.key) : (printer || T("docs.noPrinterSet"));
    const copies = el("input", { type: "number", min: "1", max: "99", value: String(opts.copies), id: "vvdCopies", inputmode: "numeric" });
    const pages = el("input", { type: "text", value: opts.pages, id: "vvdPages", placeholder: T("docs.allPages"), inputmode: "numeric" });
    const duplex = el("select", { id: "vvdDuplex" },
      ...["simplex", "long", "short"].map((d) => el("option", { value: d, text: T(`docs.${d}`), selected: d === opts.duplex })));
    const color = el("input", { type: "checkbox", id: "vvdColor", checked: opts.color });
    const printBtn = el("button", { type: "button", class: "primary", id: "vvdPrint", text: T("docs.print") });
    const cancelBtn = el("button", { type: "button", id: "vvdCancel", text: T("docs.cancel"), onclick: () => page.core.cancel() });
    printBtn.addEventListener("click", async () => {
      printBtn.disabled = true; printBtn.textContent = T("docs.printing");
      const r = await page.core.confirmPrint({ copies: copies.value, pages: pages.value, duplex: duplex.value, color: color.checked });
      if (!r && page.card) { printBtn.disabled = false; printBtn.textContent = T("docs.print"); }
    });
    const row = (label, ctrl, forId) => el("div", { class: "vvd-field" }, el("label", { for: forId, text: label }), ctrl);
    const box = el("div", { class: "vvd-card" },
      el("h2", { text: T("docs.cardTitle") }),
      el("div", { class: "vvd-card-doc" }, el("span", { class: "vvd-icon", text: typeIcon(doc.type) }),
        el("div", {}, el("div", { class: "vvd-title", text: doc.title || doc.name || "" }),
          el("div", { class: "vvd-meta", text: docLine(doc) }))),
      el("div", { class: "vvd-field" }, el("span", { class: "vvd-lbl", text: T("docs.printer") }),
        el("span", { class: "vvd-printer", id: "vvdPrinter", text: plabel })),
      row(T("docs.copies"), copies, "vvdCopies"),
      row(T("docs.pagesRange"), pages, "vvdPages"),
      row(T("docs.duplex"), duplex, "vvdDuplex"),
      el("div", { class: "vvd-field" }, el("label", { for: "vvdColor", text: T("docs.color") }), color),
      el("div", { class: "vvd-actions" }, cancelBtn, printBtn));
    ov.append(box);
    page.card = ov;
    printBtn.focus();
  }

  // Voice "delete all my documents": the server waits for a spoken yes/no; the card only offers Cancel.
  function renderDeleteHint(count) {
    closeCard();
    const cancel = () => { closeCard(); page.core.clearPending(); toast("docs.deleteCanceled"); };
    const ov = overlay("vvDocsDelete", T("docs.deleteAll"), cancel);
    ov.append(el("div", { class: "vvd-card" }, el("h2", { text: T("docs.deleteAll") }),
      el("p", { class: "vvd-hint", text: T("docs.deleteHint", { n: count }) }),
      el("div", { class: "vvd-actions" }, el("button", { type: "button", id: "vvdDeleteCancel", class: "primary", text: T("docs.cancel"), onclick: cancel }))));
    page.card = ov;
  }

  function renderChoose(list) {
    closeCard();
    const ov = overlay("vvDocsChoose", T("docs.choose"), closeCard);
    const ol = el("ol", { class: "vvd-choose" });
    list.forEach((d, i) => {
      ol.append(el("li", {}, el("button", { type: "button", class: "vvd-choice", "data-n": String(i + 1),
        onclick: () => { closeCard(); openPreview(d); } },
      el("span", { class: "vvd-num", text: String(i + 1) }), el("span", { class: "vvd-icon", text: typeIcon(d.type) }),
      el("span", { class: "vvd-title", text: d.title || d.name }), el("span", { class: "vvd-meta", text: docLine(d) }))));
    });
    ov.append(el("div", { class: "vvd-card" }, el("h2", { text: T("docs.choose") }), ol,
      el("div", { class: "vvd-actions" }, el("button", { type: "button", text: T("docs.close"), onclick: closeCard }))));
    page.card = ov;
  }

  function typeIcon(type) {
    return { pdf: "📕", docx: "📘", xlsx: "📗", pptx: "📙", txt: "📄", jpg: "🖼️", png: "🖼️" }[type] || "📄";
  }

  function browserPrint(url) {
    const old = document.getElementById("vvDocsPrintFrame");
    if (old) old.remove();
    const f = el("iframe", { id: "vvDocsPrintFrame", title: "print", "aria-hidden": "true", class: "vvd-print-frame" });
    f.addEventListener("load", () => {
      if (typeof win.__vvDocsPrintHook === "function") { win.__vvDocsPrintHook(f); return; }   // tests
      try { f.contentWindow.focus(); f.contentWindow.print(); }
      catch (e) { win.open(url, "_blank", "noopener"); }
    });
    f.src = url;
    document.body.append(f);
  }
  function phonePrint(url) {
    const w = win.open(url, "_blank");
    return !!w;
  }

  // ---------------------------------------------------------------- preview (pdf.js)
  let pdfjsP = null;
  function loadPdfjs() {
    if (!pdfjsP) {
      pdfjsP = import(PDFJS).then((m) => { m.GlobalWorkerOptions.workerSrc = PDFJS_WORKER; return m; })
        .catch((e) => { pdfjsP = null; throw e; });
    }
    return pdfjsP;
  }
  async function openPreview(doc) {
    const prev = document.getElementById("vvDocsPreview");
    if (prev) prev.remove();
    let pdf = null, n = 1, zoom = 0;   // zoom 0 = fit width
    let closed = false;
    const close = () => { closed = true; ov.remove(); if (pdf) pdf.destroy?.(); };
    const ov = overlay("vvDocsPreview", T("docs.preview"), close);
    ov.classList.add("vvd-preview-ov");
    const label = el("span", { class: "vvd-pageof", id: "vvdPageOf" });
    const canvas = el("canvas", { id: "vvdCanvas" });
    const stage = el("div", { class: "vvd-stage" }, canvas);
    const status = el("p", { class: "vvd-status", text: T("docs.loading") });
    stage.append(status);
    const btn = (key, txt, fn, id) => el("button", { type: "button", class: "icon-btn vvd-tool", id, "aria-label": T(key), title: T(key), text: txt, onclick: fn });
    const bar = el("div", { class: "vvd-toolbar" },
      el("span", { class: "vvd-title", text: doc.title || doc.name || "" }),
      btn("docs.prev", "‹", () => go(n - 1), "vvdPrev"), label, btn("docs.next", "›", () => go(n + 1), "vvdNext"),
      btn("docs.zoomOut", "−", () => setZoom(-1)), btn("docs.fitWidth", "↔", () => { zoom = 0; render(); }),
      btn("docs.zoomIn", "+", () => setZoom(1)),
      btn("docs.print", "🖨", () => { close(); startPrint(doc); }, "vvdPreviewPrint"),
      btn("docs.close", "✕", close, "vvdClose"));
    ov.append(el("div", { class: "vvd-preview" }, bar, stage));
    ov.tabIndex = -1; ov.focus();
    let renderTask = null;
    async function render() {
      if (!pdf || closed) return;
      const p = await pdf.getPage(n);
      const base = p.getViewport({ scale: 1 });
      const fit = Math.max(0.2, (stage.clientWidth - 16) / base.width);
      const scale = zoom === 0 ? fit : fit * Math.pow(1.25, zoom);
      const dpr = win.devicePixelRatio || 1;
      const vp = p.getViewport({ scale: scale * dpr });
      canvas.width = Math.floor(vp.width); canvas.height = Math.floor(vp.height);
      canvas.style.width = `${Math.floor(vp.width / dpr)}px`; canvas.style.height = `${Math.floor(vp.height / dpr)}px`;
      if (renderTask) { try { renderTask.cancel(); } catch (e) { /* done */ } }
      renderTask = p.render({ canvasContext: canvas.getContext("2d"), viewport: vp });
      try { await renderTask.promise; } catch (e) { return; }
      label.textContent = T("docs.pageOf", { n, total: pdf.numPages });
      canvas.dataset.rendered = String(n);
    }
    function go(i) { if (pdf && i >= 1 && i <= pdf.numPages) { n = i; render(); } }
    function setZoom(d) { zoom = Math.max(-3, Math.min(6, zoom + d)); render(); }
    ov.addEventListener("keydown", (e) => {
      if (e.key === "ArrowRight" || e.key === "PageDown") go(n + 1);
      if (e.key === "ArrowLeft" || e.key === "PageUp") go(n - 1);
    });
    try {
      const m = await loadPdfjs();
      pdf = await m.getDocument({ url: `/api/docs/${encodeURIComponent(doc.id)}/pdf`, isEvalSupported: false }).promise;
      if (closed) return;
      status.remove();
      await render();
    } catch (e) {
      status.textContent = T("docs.previewError");
      status.classList.add("err");
    }
  }

  // ---------------------------------------------------------------- uploads
  // upload(file, onProgress(pct)) -> Promise<{doc}>; rejects with {status, key}.
  function upload(file, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/docs");
      xhr.upload.onprogress = (e) => { if (e.lengthComputable && onProgress) onProgress(Math.round((e.loaded / e.total) * 100)); };
      xhr.onload = () => {
        if (xhr.status === 401) { win.location.href = "/login"; return; }
        if (xhr.status >= 200 && xhr.status < 300) {
          try { resolve(JSON.parse(xhr.responseText)); } catch (e) { reject({ status: 0, key: "docs.errNet" }); }
        } else reject({ status: xhr.status, key: errorKey(xhr.status) });
      };
      xhr.onerror = () => reject({ status: 0, key: "docs.errNet" });
      const fd = new FormData();
      fd.append("file", file, file.name);
      xhr.send(fd);
    });
  }
  // Upload several files with a toast for progress and the result. Returns the uploaded metas.
  async function uploadFiles(files) {
    const out = [];
    for (const f of files || []) {
      toast("docs.uploading", { name: f.name, pct: 0 });
      try {
        const r = await upload(f, (pct) => toast("docs.uploading", { name: f.name, pct }));
        out.push(r.doc);
        toast("docs.uploaded", { title: r.doc?.title || f.name });
      } catch (e) {
        toast(e.key || "docs.errNet", { status: e.status }, true);
      }
    }
    if (out.length) page.onChange.forEach((fn) => { try { fn(); } catch (e) { /* ignore */ } });
    return out;
  }

  // Tap on Print in the library or preview: the confirmation card first, always.
  function startPrint(doc, opts) { return page.core.showCard(doc, opts || {}); }

  function init(opts) {
    opts = opts || {};
    if (opts.go) page.go = opts.go;
    if (page.core) return page.core;
    page.core = createCore({
      fetch: (...a) => win.fetch(...a),
      vvPrint: () => win.vvPrint || null,
      env: () => ({ ua: win.navigator.userAgent, coarse: !!(win.matchMedia && win.matchMedia("(pointer: coarse)").matches) }),
      origin: win.location.origin,
      ui: {
        card: renderCard, closeCard, choose: renderChoose, deleteHint: renderDeleteHint, preview: (d) => openPreview(d),
        library: (q) => { page.libraryQuery = q; if (page.go) page.go("documents"); else win.location.hash = "#/documents";
          page.onChange.forEach((fn) => { try { fn(q); } catch (e) { /* ignore */ } }); },
        notify: (k, v, e) => toast(k, v, e), browserPrint, phonePrint,
      },
    });
    return page.core;
  }
  function apply(action) { return init().apply(action); }
  // Default printer name for the turn form (desktop app only), or "".
  async function printerName() {
    const s = await effectiveSettings(win && win.vvPrint);
    return (s && s.printer) || "";
  }

  return {
    STRINGS, UPLOAD_ACCEPT, printPath, effectiveSettings, errorKey, printErrorKey, fmtSize, defaultOpts, createCore, typeIcon,
    init, apply, startPrint, openPreview, upload, uploadFiles, printerName, toast, docLine,
    onChange: (fn) => page.onChange.push(fn),
    takeQuery: () => { const q = page.libraryQuery; page.libraryQuery = null; return q; },
    _TT: TT,
  };
});
