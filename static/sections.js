// Vision Voice sections: the launcher (#/sections) and one page per section (#/camera, #/drive, ...).
// Loaded in the page as window.VVSections; the pure parts (route parsing, registry) are exported to Node
// through module.exports for tests/js/sections.test.js (UMD like core.js).
//
// Routes: "" | "#/" | "#/home" -> Home (the assistant in #home, left untouched). "#/sections" -> launcher.
// A section's own route (default "#/<id>") -> its page. Anything else -> Home. Back/forward work because the
// state lives in location.hash only.
//
// API (window.VVSections):
//   register(def)  add a section; may be called before or after init(). Returns true, or false for a duplicate
//                  id/route (the first registration wins). Scripts that load before this file can push defs
//                  onto window.VVSectionsQueue instead; it is drained when this file loads.
//   init(opts)     opts = { homeEl, rootEl, sectionsBtn, t: fn(key, lang) | VVI18n-like object, getLang(),
//                  onEnterHome(), onLeaveHome() }. Starts listening to hashchange and renders the current route.
//   go(route)      "home" | "sections" | <id> | "#/..." : navigates by setting location.hash.
//   current()      "home" | "sections" | <id>.
//   list()         registered defs, sorted by order then id (copies of the public fields).
//   refresh()      re-renders the texts in the current language (call it from VVI18n.onChange).
//
// Section definition:
//   { id: "camera", route: "#/camera", order: 10, color: "tone-sky" | { bg, fg, bgDark?, fgDark? },
//     icon: "<svg ...>", title: { en, zh }, desc: { en, zh },
//     mount(el, ctx) optional, unmount() optional }
//   mount() fills `el` (the page body under the back/home row); without it the "Coming soon" placeholder is shown.
//   ctx = { t(key, lang?), one(key, lang?), lang, go(route), def }. mount() is called again after a language
//   change (unmount() first), so a module may render with ctx.lang directly.
//
// How to add an integration later:
//   1. Front end: a file static/sections/<name>.js that registers one section (copy cloud_camera.js) and gives
//      it a mount()/unmount() that renders its own UI into `el` and calls its API with fetch("/api/<name>/...").
//      Add it to index.html as a deferred <script> after sections.js.
//   2. Server: add "<name>.js" to SECTION_STATIC in vv/server.py (only listed files are served), and put the
//      backend in a router module vv/modules/<name>.py (FastAPI APIRouter, session required) included by
//      vv/server.py. Keep secrets in the environment, never in the repo.
"use strict";
(function (root, factory) {
  const api = factory(typeof window !== "undefined" ? window : null);
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.VVSections = api;
})(typeof self !== "undefined" ? self : this, function (win) {
  // ---------------------------------------------------------------- strings
  const STRINGS = {
    "sections.title": { en: "Sections", zh: "功能" },
    "sections.subtitle": { en: "Pick what you want to do", zh: "選擇你想使用的功能" },
    "sections.home": { en: "Home / Assistant", zh: "首頁 / 助理" },
    "sections.homeHint": { en: "Talk with the assistant", zh: "和助理對話" },
    "sections.homeBtn": { en: "Home", zh: "首頁" },
    "sections.back": { en: "Sections", zh: "功能" },
    "sections.soon": { en: "Coming soon", zh: "即將推出" },
    "sections.open": { en: "Open", zh: "開啟" },
  };

  function localT(key, lang) {
    const s = STRINGS[key];
    if (!s) return key;
    if (lang === "es" || lang === "hi") return s[lang] ? `${s[lang]} ${s.en}` : s.en;
    return lang === "zh" ? `${s.zh} ${s.en}` : `${s.en} ${s.zh}`;
  }
  function localOne(key, lang) {
    const s = STRINGS[key];
    if (!s) return key;
    if (lang === "es" || lang === "hi") return s[lang] || s.en;
    return lang === "zh" ? s.zh : s.en;
  }

  // ---------------------------------------------------------------- routes and registry (pure)
  // "#/Camera/?x=1" -> "camera"
  function norm(hash) {
    let h = String(hash == null ? "" : hash).trim();
    if (h.startsWith("#")) h = h.slice(1);
    h = h.split("?")[0];
    return h.replace(/^\/+|\/+$/g, "").toLowerCase();
  }

  function createRegistry() {
    const defs = [];
    let seq = 0;
    return {
      add(def) {
        if (!def || typeof def.id !== "string" || !/^[a-z][a-z0-9_-]*$/.test(def.id)) return false;
        if (def.id === "home" || def.id === "sections") return false;
        const route = "#/" + norm(def.route || def.id);
        if (norm(route) === "" || norm(route) === "home" || norm(route) === "sections") return false;
        if (defs.some((d) => d.id === def.id || d.route === route)) return false;
        const order = Number.isFinite(def.order) ? def.order : 1000;
        defs.push(Object.assign({}, def, { route, order, _seq: seq++ }));
        return true;
      },
      list() {
        return defs.slice().sort((a, b) => a.order - b.order || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
      },
      get(id) { return defs.find((d) => d.id === id) || null; },
      byRoute(r) { return defs.find((d) => norm(d.route) === r) || null; },
    };
  }

  // parseRoute(hash, registry) -> "home" | "sections" | <section id>. Unknown -> "home".
  function parseRoute(hash, registry) {
    const r = norm(hash);
    if (r === "" || r === "home") return "home";
    if (r === "sections") return "sections";
    const d = registry && registry.byRoute(r);
    return d ? d.id : "home";
  }

  // route name or hash -> the hash to put in location
  function hashFor(route, registry) {
    if (route == null || route === "" || route === "home") return "#/";
    if (route === "sections") return "#/sections";
    const s = String(route);
    if (s.startsWith("#")) return s;
    const d = registry.get(s);
    return d ? d.route : "#/";
  }

  // ---------------------------------------------------------------- browser part
  const registry = createRegistry();
  let opts = null;
  let cur = null;          // current route name once rendered
  let mounted = null;      // def whose mount() is active

  const kidsMode = () => !!(win && win.document && win.document.body && win.document.body.classList.contains("kids"));

  function i18n() {
    if (opts && opts.t && typeof opts.t === "object") return opts.t;
    return win && win.VVI18n && typeof win.VVI18n.t === "function" ? win.VVI18n : null;
  }
  function lang() {
    let l = "en";
    try { l = (opts && opts.getLang && opts.getLang()) || (i18n() && typeof i18n().getLang === "function" && i18n().getLang()) || "en"; } catch (_) { /* keep en */ }
    return ["zh", "es", "hi"].includes(l) ? l : "en";
  }
  // Second language shown under the first: en <-> zh; es/hi pair with English.
  function otherLang(l) { return l === "en" ? "zh" : "en"; }
  function t(key, l) {
    l = l || lang();
    let v = key;
    if (opts && typeof opts.t === "function") v = opts.t(key, l);
    else if (i18n()) v = i18n().t(key, l);
    return v && v !== key ? v : localT(key, l);
  }
  function one(key, l) {
    l = l || lang();
    const I = i18n();
    const v = I && typeof I.one === "function" ? I.one(key, l) : key;
    return v && v !== key ? v : localOne(key, l);
  }
  // {en, zh} -> [first, second] in the interface language
  function pair(obj, l) {
    const en = (obj && obj.en) || "", zh = (obj && obj.zh) || "";
    if (l === "es" || l === "hi") { const own = (obj && obj[l]) || ""; return own ? [own, en] : [en || zh, ""]; }
    return l === "zh" ? [zh || en, en] : [en || zh, zh];
  }
  function pairKey(key, l) { return [one(key, l), one(key, otherLang(l))]; }

  function el(tag, cls, text) {
    const e = win.document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function langAttr(e, l) { e.lang = l === "zh" ? "zh-Hant-TW" : (l === "es" || l === "hi" ? l : "en"); return e; }
  // big label + small second line
  function labels(cls, first, second, l) {
    const box = el("span", cls);
    box.append(langAttr(el("span", "vs-l1", first), l), langAttr(el("span", "vs-l2", second), otherLang(l)));
    return box;
  }
  function svgIcon(markup) {
    const s = el("span", "vs-svg");
    s.setAttribute("aria-hidden", "true");
    s.innerHTML = markup || "";  // trusted: our own static section files
    return s;
  }
  function tile(def, big) {
    const box = el("span", "vs-tile" + (big ? " vs-tile-big" : ""));
    const c = def.color;
    if (typeof c === "string") box.classList.add(c);
    else if (c && typeof c === "object") {
      box.classList.add("tone-custom");
      // sections.css maps these to --tile-bg/--tile-fg, picking the dark pair under prefers-color-scheme: dark
      const set = (k, v) => { if (v) box.style.setProperty(k, v); };
      set("--c-bg", c.bg); set("--c-fg", c.fg);
      set("--c-bg-dark", c.bgDark || c.bg); set("--c-fg-dark", c.fgDark || c.fg);
    }
    box.append(svgIcon(def.icon));
    return box;
  }

  const ICONS = {
    home: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.5"/><path d="M8.5 12.5c1 1.6 2.2 2.4 3.5 2.4s2.5-.8 3.5-2.4"/><path d="M9 9.5h.01M15 9.5h.01" stroke-width="2.4"/></svg>',
    back: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg>',
    house: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M4 11l8-6.5 8 6.5"/><path d="M6.5 9.5V19h11V9.5"/></svg>',
    chevron: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 5l7 7-7 7"/></svg>',
  };

  function renderLauncher(rootEl, l) {
    const wrap = el("div", "vs-wrap vs-launcher");
    const head = el("header", "vs-head");
    const h = el("h2", "vs-title");
    h.tabIndex = -1;
    const [t1, t2] = pairKey("sections.title", l);
    h.append(langAttr(el("span", "vs-t1", t1), l), langAttr(el("span", "vs-t2", t2), otherLang(l)));
    head.append(h, langAttr(el("p", "vs-sub", one("sections.subtitle", l)), l));
    wrap.append(head);

    const home = el("a", "vs-home-card");
    home.href = "#/";
    home.setAttribute("aria-label", t("sections.home", l));
    const homeDef = { icon: ICONS.home, color: "tone-orb" };
    const [h1, h2] = pairKey("sections.home", l);
    const htxt = labels("vs-labels", h1, h2, l);
    home.append(tile(homeDef), htxt, svgIcon(ICONS.chevron));
    home.lastChild.classList.add("vs-chev");
    wrap.append(home);

    const grid = el("ul", "vs-grid");
    grid.setAttribute("aria-label", t("sections.title", l));
    for (const def of registry.list()) {
      const li = el("li");
      const a = el("a", "vs-card");
      a.href = def.route;
      a.dataset.section = def.id;
      const [c1, c2] = pair(def.title, l);
      a.setAttribute("aria-label", c2 ? `${c1} ${c2}` : c1);
      a.append(tile(def, true), labels("vs-labels", c1, c2, l));
      li.append(a);
      grid.append(li);
    }
    wrap.append(grid);
    rootEl.append(wrap);
    return h;
  }

  function placeholder(body, def, l) {
    const hero = el("section", "vs-hero");
    hero.append(tile(def, true));
    const [p1, p2] = pair(def.title, l);
    const h = el("h2", "vs-page-title");
    h.tabIndex = -1;
    h.append(langAttr(el("span", "vs-t1", p1), l), langAttr(el("span", "vs-t2", p2), otherLang(l)));
    const badge = el("span", "vs-badge", t("sections.soon", l));
    const [d1, d2] = pair(def.desc, l);
    const desc = el("p", "vs-desc");
    desc.append(langAttr(el("span", "vs-d1", d1), l));
    if (d2) desc.append(langAttr(el("span", "vs-d2", d2), otherLang(l)));
    hero.append(h, badge, desc);
    body.append(hero);
  }

  function renderPage(rootEl, def, l) {
    const wrap = el("div", "vs-wrap vs-page");
    wrap.dataset.section = def.id;
    const nav = el("nav", "vs-nav");
    nav.setAttribute("aria-label", t("sections.title", l));
    const back = el("a", "vs-btn vs-back");
    back.href = "#/sections";
    back.append(svgIcon(ICONS.back), el("span", null, t("sections.back", l)));
    const home = el("a", "vs-btn vs-homebtn");
    home.href = "#/";
    home.append(svgIcon(ICONS.house), el("span", null, t("sections.homeBtn", l)));
    nav.append(back, home);
    const body = el("div", "vs-body");
    wrap.append(nav, body);
    rootEl.append(wrap);
    let focusEl = null;
    if (typeof def.mount === "function") {
      try {
        def.mount(body, { t: (k, x) => t(k, x || l), one: (k, x) => one(k, x || l), lang: l, go, def: publicDef(def) });
        mounted = def;
      } catch (err) {
        if (win.console) win.console.error("section mount failed:", def.id, err);
        body.textContent = "";
        placeholder(body, def, l);
      }
      focusEl = body.querySelector("h2, h1, [tabindex='-1']");
    } else {
      placeholder(body, def, l);
      focusEl = body.querySelector(".vs-page-title");
    }
    return focusEl || back;
  }

  function unmountCurrent() {
    if (mounted && typeof mounted.unmount === "function") {
      try { mounted.unmount(); } catch (err) { if (win.console) win.console.error("section unmount failed:", err); }
    }
    mounted = null;
  }

  function render(moveFocus) {
    if (!opts) return;
    const route = kidsMode() ? "home" : parseRoute(win.location.hash, registry);   // Kids mode has no sections
    const prev = cur;
    const { homeEl, rootEl, sectionsBtn } = opts;
    unmountCurrent();
    if (route === "home") {
      if (rootEl) { rootEl.hidden = true; rootEl.textContent = ""; }
      if (homeEl) homeEl.hidden = false;
      if (sectionsBtn) sectionsBtn.removeAttribute("aria-current");
      win.document.body.classList.remove("vs-active");
      cur = route;
      if (prev !== null && prev !== "home" && opts.onEnterHome) opts.onEnterHome();
      return;
    }
    const l = lang();
    if (homeEl) homeEl.hidden = true;
    if (!rootEl) return;
    rootEl.textContent = "";
    rootEl.hidden = false;
    win.document.body.classList.add("vs-active");
    if (sectionsBtn) {
      if (route === "sections") sectionsBtn.setAttribute("aria-current", "page");
      else sectionsBtn.removeAttribute("aria-current");
    }
    const focusEl = route === "sections" ? renderLauncher(rootEl, l) : renderPage(rootEl, registry.get(route), l);
    cur = route;
    if (prev !== route && moveFocus !== false) {
      try { win.scrollTo(0, 0); } catch (_) { /* jsdom etc. */ }
      if (focusEl && prev !== null) focusEl.focus({ preventScroll: true });
    }
    if ((prev === null || prev === "home") && opts.onLeaveHome) opts.onLeaveHome();
  }

  function publicDef(d) {
    const { id, route, order, color, icon, title, desc } = d;
    return { id, route, order, color, icon, title, desc, custom: typeof d.mount === "function" };
  }

  function register(def) {
    const ok = registry.add(def);
    if (!ok) {
      if (win && win.console) win.console.warn("VVSections.register: ignored (bad or duplicate id/route):", def && def.id);
      return false;
    }
    // a late section: re-render if it changes what is on screen
    if (opts && win && (cur === "sections" || parseRoute(win.location.hash, registry) === def.id)) render(false);
    return true;
  }

  function init(o) {
    if (!win) throw new Error("VVSections.init needs a browser");
    if (opts) return api;
    opts = Object.assign({}, o || {});
    const I = i18n();
    if (I && typeof I.add === "function") I.add(STRINGS);
    if (opts.sectionsBtn) opts.sectionsBtn.addEventListener("click", () => go("sections"));
    win.addEventListener("hashchange", () => render(true));
    render(false);
    return api;
  }

  function go(route) {
    if (!win) return;
    const h = hashFor(route, registry);
    const now = parseRoute(win.location.hash, registry);
    if (parseRoute(h, registry) === now && norm(h) === norm(win.location.hash)) { render(false); return; }
    win.location.hash = h;
  }

  function refresh() { if (opts) render(false); }
  function current() { return cur || (win ? parseRoute(win.location.hash, registry) : "home"); }
  function list() { return registry.list().map(publicDef); }

  const api = {
    register, init, go, current, list, refresh,
    // pure helpers, exported for tests
    parseRoute: (hash, reg) => parseRoute(hash, reg || registry),
    createRegistry, normRoute: norm, STRINGS,
  };

  // strings into VVI18n as early as possible (i18n.js loads before this file)
  if (win && win.VVI18n && typeof win.VVI18n.add === "function") {
    try { win.VVI18n.add(STRINGS); } catch (_) { /* ignore */ }
  }
  // sections registered before this file loaded
  if (win && Array.isArray(win.VVSectionsQueue)) {
    for (const d of win.VVSectionsQueue.splice(0)) register(d);
  }
  return api;
});
