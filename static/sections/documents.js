// Section module: Documents: the personal document library (C3 of /workspace/plans/23_INTERFACES.md).
// List, search, sort (recent, name), upload (drag-and-drop and 📎, with progress and clear errors), preview
// (pdf.js overlay from docs.js), rename, delete, delete all, download, print (always through the confirmation
// card in docs.js), summary and questions (C5). Talks to /api/docs (C1). Registers one section with VVSections.
// "7-ELEVEN" starts the guided print card in the chat (cloudprint.js); "Edit" opens an office document in the chat
// (window.VVEditDoc of office.js, only when the server has the editor). On phones the other actions are behind "⋯".
"use strict";
(function () {
  let S = null;   // state of the mounted page
  const EDITABLE = ["docx", "xlsx", "pptx"];
  if (window.VVI18n) window.VVI18n.add({
    "library.seven": { en: "7-ELEVEN", zh: "7-ELEVEN" },
    "library.sevenTitle": { en: "Print at 7-ELEVEN", zh: "到 7-ELEVEN 列印" },
    "library.edit": { en: "Edit", zh: "編輯" },
    "library.more": { en: "More actions", zh: "更多操作" },
  });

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
  const D = () => window.VVDocs;
  const one = (k, vars) => window.VVI18n.one(k, S ? S.ctx.lang : undefined, vars);

  async function api(path, opts) {
    const r = await fetch(path, opts);
    if (r.status === 401) { location.href = "/login"; throw new Error("session ended"); }
    return r;
  }

  function fmtDate(epoch, lang) {
    if (!epoch) return "";
    try {
      return new Date(epoch * 1000).toLocaleDateString(lang === "zh" ? "zh-TW" : lang || "en",
        { year: "numeric", month: "short", day: "numeric" });
    } catch (e) { return ""; }
  }

  function mount(root, ctx) {
    D().init({ go: ctx.go });
    const q0 = D().takeQuery();
    S = { root, ctx, q: q0 || "", sort: "recent", docs: [], timer: null, office: false };

    const search = el("input", { type: "search", id: "vvdSearch", class: "vvd-search", placeholder: one("docs.search"),
      "aria-label": one("docs.search"), value: S.q });
    search.addEventListener("input", () => { clearTimeout(S.timer); S.timer = setTimeout(() => { S.q = search.value.trim(); load(); }, 200); });
    const sort = el("div", { class: "vvd-sort", role: "group" },
      ...["recent", "name"].map((s) => el("button", { type: "button", "data-sort": s, "aria-pressed": String(s === S.sort),
        text: one(s === "recent" ? "docs.sortRecent" : "docs.sortName"),
        onclick: (e) => { S.sort = s; sort.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === e.currentTarget))); load(); } })));
    const file = el("input", { type: "file", id: "vvdFile", accept: D().UPLOAD_ACCEPT, multiple: true, hidden: true });
    file.addEventListener("change", async () => { const f = [...file.files]; file.value = ""; await doUpload(f); });
    const upBtn = el("button", { type: "button", class: "primary vvd-upload", id: "vvdUploadBtn", onclick: () => file.click() },
      "📎 ", one("docs.upload"));
    const progress = el("div", { class: "vvd-progress", id: "vvdProgress", role: "status", "aria-live": "polite", hidden: true });
    const list = el("ul", { class: "vvd-list", id: "vvdList" });
    const usage = el("p", { class: "vvd-usage", id: "vvdUsage" });
    const delAll = el("button", { type: "button", class: "ghost vvd-delall", id: "vvdDeleteAll", text: one("docs.deleteAll"),
      onclick: async () => {
        if (!confirm(one("docs.deleteAllConfirm"))) return;
        await api("/api/docs", { method: "DELETE", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ confirm: true }) });
        load();
      } });
    const drop = el("div", { class: "vvd-drop", id: "vvdDrop" }, el("p", { text: one("docs.dropHint") }), upBtn, file);
    root.append(el("div", { class: "vvd-lib" },
      drop, progress,
      el("div", { class: "vvd-tools" }, search, sort),
      list,
      el("div", { class: "vvd-foot" }, usage, delAll),
      el("p", { class: "vvd-privacy note", text: one("docs.privacy") })));
    S.els = { list, usage, progress, delAll, drop };

    // drag-and-drop anywhere on the section page
    let depth = 0;
    S.onDragEnter = (e) => { if (hasFiles(e)) { depth++; drop.classList.add("over"); e.preventDefault(); } };
    S.onDragOver = (e) => { if (hasFiles(e)) e.preventDefault(); };
    S.onDragLeave = () => { depth = Math.max(0, depth - 1); if (!depth) drop.classList.remove("over"); };
    S.onDrop = (e) => { if (!hasFiles(e)) return; e.preventDefault(); e.stopPropagation(); depth = 0; drop.classList.remove("over"); doUpload([...e.dataTransfer.files]); };
    root.addEventListener("dragenter", S.onDragEnter); root.addEventListener("dragover", S.onDragOver);
    root.addEventListener("dragleave", S.onDragLeave); root.addEventListener("drop", S.onDrop);
    load();
    const mine = S;
    api("/api/health").then((r) => r.json()).then((h) => { if (S === mine && h.office === true) { S.office = true; if (S.docs.length) render(); } }).catch(() => {});
  }
  const canEdit = (d) => S.office && typeof window.VVEditDoc === "function" && EDITABLE.includes(d.type);
  function hasFiles(e) { return !!(e.dataTransfer && [...(e.dataTransfer.types || [])].includes("Files")); }
  // VVDocs tells us about uploads made elsewhere (📎 in the chat) and "show my documents" with a query.
  function reload(q) {
    if (!S) return;
    if (typeof q === "string") D().takeQuery();
    if (typeof q === "string") { S.q = q; const s = S.root.querySelector("#vvdSearch"); if (s) s.value = q; }
    load();
  }

  async function doUpload(files) {
    if (!S || !files.length) return;
    const p = S.els.progress;
    for (const f of files) {
      p.hidden = false; p.classList.remove("err");
      p.textContent = one("docs.uploading", { name: f.name, pct: 0 });
      try {
        const r = await D().upload(f, (pct) => { p.textContent = one("docs.uploading", { name: f.name, pct }); });
        p.textContent = one("docs.uploaded", { title: (r.doc && r.doc.title) || f.name });
      } catch (e) {
        p.classList.add("err");
        p.textContent = `${f.name}: ${one(e.key || "docs.errNet", { status: e.status })}`;
      }
    }
    load();
  }

  async function load() {
    if (!S) return;
    const mine = S;
    const params = new URLSearchParams({ q: S.q, sort: S.sort });
    try {
      const r = await api(`/api/docs?${params}`);
      if (!r.ok) throw new Error(String(r.status));
      const j = await r.json();
      if (S !== mine) return;
      S.docs = j.docs || [];
      S.els.usage.textContent = j.limit ? one("docs.usage", { used: D().fmtSize(j.used), limit: D().fmtSize(j.limit) }) : "";
      render();
    } catch (e) {
      if (S !== mine) return;
      S.els.list.replaceChildren(el("li", { class: "vvd-empty err", text: one("docs.loadError") }));
    }
  }

  function render() {
    const list = S.els.list;
    list.replaceChildren();
    S.els.delAll.hidden = !S.docs.length || !!S.q;
    if (!S.docs.length) { list.append(el("li", { class: "vvd-empty", text: one(S.q ? "docs.noMatch" : "docs.empty") })); return; }
    for (const d of S.docs) list.append(row(d));
  }

  function row(d) {
    const out = el("div", { class: "vvd-out", hidden: true, "aria-live": "polite" });
    const act = (key, icon, fn, cls, label, title) => el("button", { type: "button", class: `vvd-act ${cls || ""}`, "data-act": key,
      title: title || label || one(`docs.${key}`), "aria-label": title || null, onclick: fn }, el("span", { "aria-hidden": "true", text: icon }),
    el("span", { class: "vvd-act-l", text: label || one(`docs.${key}`) }));
    const askBox = el("form", { class: "vvd-ask", hidden: true },
      el("input", { type: "text", maxlength: "500", placeholder: one("docs.askPlaceholder"), "aria-label": one("docs.ask") }),
      el("button", { type: "submit", class: "primary", text: one("docs.ask") }));
    askBox.addEventListener("submit", async (e) => {
      e.preventDefault();
      const q = askBox.querySelector("input").value.trim();
      if (q) await qa(out, `/api/docs/${d.id}/ask`, { question: q }, "answer");
    });
    const meta = [D().docLine(d), fmtDate(d.last_used || d.uploaded, S.ctx.lang)].filter(Boolean).join(" · ");
    return el("li", { class: "vvd-item", "data-id": d.id },
      el("button", { type: "button", class: "vvd-main", onclick: () => D().openPreview(d), title: one("docs.preview") },
        el("span", { class: "vvd-icon", "aria-hidden": "true", text: D().typeIcon(d.type) }),
        el("span", { class: "vvd-text" }, el("span", { class: "vvd-title", text: d.title || d.name }),
          el("span", { class: "vvd-meta", text: meta }))),
      el("div", { class: "vvd-acts" },
        act("print", "🖨", () => D().startPrint(d), "vvd-print"),
        window.VVCloudPrint ? act("seven", "🏪", () => window.VVCloudPrint.start(d), "", one("library.seven"), one("library.sevenTitle")) : null,
        canEdit(d) ? act("edit", "🖊️", () => { S.ctx.go("home"); window.VVEditDoc(d); }, "", one("library.edit")) : null,
        el("button", { type: "button", class: "vvd-act vvd-more", "aria-expanded": "false", "aria-label": one("library.more"), title: one("library.more"),
          text: "⋯", onclick: (e) => e.currentTarget.setAttribute("aria-expanded", String(e.currentTarget.parentElement.classList.toggle("open"))) }),
        act("summary", "📝", () => qa(out, `/api/docs/${d.id}/summary`, {}, "summary"), "vvd-2nd"),
        act("ask", "💬", () => { askBox.hidden = !askBox.hidden; if (!askBox.hidden) askBox.querySelector("input").focus(); }, "vvd-2nd"),
        act("rename", "✏️", async () => {
          const t = prompt(one("docs.renamePrompt"), d.title || "");
          if (!t || !t.trim() || t.trim() === d.title) return;
          await api(`/api/docs/${d.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title: t.trim() }) });
          load();
        }, "vvd-2nd"),
        act("download", "⬇", () => { const a = el("a", { href: `/api/docs/${d.id}/original`, download: d.name || "" }); document.body.append(a); a.click(); a.remove(); }, "vvd-2nd"),
        act("delete", "🗑", async () => {
          if (!confirm(one("docs.deleteConfirm", { title: d.title || d.name }))) return;
          await api(`/api/docs/${d.id}`, { method: "DELETE" });
          load();
        }, "vvd-danger vvd-2nd")),
      askBox, out);
  }

  async function qa(out, url, body, field) {
    out.hidden = false; out.classList.remove("err"); out.textContent = one("docs.thinking");
    try {
      const r = await api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(Object.assign({ lang: S.ctx.lang }, body)) });
      if (!r.ok) throw Object.assign(new Error(""), { status: r.status });
      const j = await r.json();
      out.textContent = j[field] || "";
    } catch (e) {
      out.classList.add("err");
      out.textContent = one(e.status ? "docs.errOther" : "docs.errNet", { status: e.status });
    }
  }

  function unmount() {
    if (!S) return;
    const r = S.root;
    r.removeEventListener("dragenter", S.onDragEnter); r.removeEventListener("dragover", S.onDragOver);
    r.removeEventListener("dragleave", S.onDragLeave); r.removeEventListener("drop", S.onDrop);
    clearTimeout(S.timer);
    S = null;
  }

  const def = {
    id: "documents",
    route: "#/documents",
    order: 30,
    color: "tone-peach",
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3H7.2A2.2 2.2 0 0 0 5 5.2v13.6A2.2 2.2 0 0 0 7.2 21h9.6a2.2 2.2 0 0 0 2.2-2.2V8z"/><path d="M14 3v5h5"/><path d="M8.5 12.5h7M8.5 16h5"/></svg>',
    title: { en: "Documents", zh: "文件" },
    desc: {
      en: "Your document library: upload, preview, print, summarise and ask questions.",
      zh: "你的文件庫：上傳、預覽、列印、摘要與提問。",
    },
    mount: (el, ctx) => { if (window.VVDocs && window.VVI18n) mount(el, ctx); },
    unmount,
  };
  if (window.VVDocs) window.VVDocs.onChange(reload);
  else window.addEventListener && window.addEventListener("DOMContentLoaded", () => window.VVDocs && window.VVDocs.onChange(reload));
  // sections.js normally loads first; if not, it drains this queue when it loads.
  if (window.VVSections) window.VVSections.register(def);
  else (window.VVSectionsQueue = window.VVSectionsQueue || []).push(def);
})();
