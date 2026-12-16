// Kids drawing pad: the full-window drawing surface (window.VVPad). A doodle is drawn stroke by stroke like by a
// hand, then the child colours it with a finger: fill, brush, pen, eraser, undo.
//
//   VVPad.init({ t, one, getLang, kids, canSave, voiceEls: [orbEl, statusLineEl], onOpen, onClose, onSession401 })
//   VVPad.open({picker: true}?)  close()  isOpen()  apply(ev)  context()  caption(text, who)  refreshTexts()
//
// The geometry, the timing, the fill and the undo history live in pad_core.js (window.VVPadCore, no DOM).
// Everything is stored in page units (short side 1000), so a turned tablet only re-fits the same page.
// Layers, bottom to top: paint (brush, fill) < lines (the child's pen) < ink (the doodle). `base` holds the finished
// steps of paint and lines, the visible canvases show base + the stroke under the finger; a finished stroke, an undo
// and a rotation all redraw from the same steps, so they give the same picture.
"use strict";
(function () {
  const D = document, W = window;
  const INK = "#2f3a54", INK_W = 8, MAX_PX = 2048, SAVE_PX = 1200;
  const SIZES = { brush: [30, 54, 92], pen: [7, 13, 22], eraser: [40, 72, 120] };
  const TOOLS = ["fill", "brush", "pen", "eraser"];
  const COLORS = [["red", "#e53935"], ["orange", "#fb8c00"], ["yellow", "#fdd835"], ["green", "#4caf50"],
    ["sky", "#4fc3f7"], ["blue", "#1e70e5"], ["purple", "#8e44cc"], ["pink", "#f48fb1"], ["peach", "#ffcba4"],
    ["brown", "#8d5a3b"], ["grey", "#a3acb9"], ["black", "#3b3f4a"]];
  const HEX = Object.fromEntries(COLORS);
  // a nice first colour for the body of well-known things (everything else: orange)
  const BODY = {
    red: "apple,strawberry,firetruck,car,crab,lobster,stop sign,mushroom,barn,rollerskates,ant,dragon,lipstick,mailbox,hot air balloon",
    yellow: "sun,star,moon,banana,duck,giraffe,lightning,school bus,crown,smiley face,light bulb,lion,bee,pineapple,bus,submarine,trumpet",
    green: "tree,frog,crocodile,cactus,leaf,grass,peas,broccoli,bush,string bean,tractor,asparagus,snake,palm tree,garden,pear,sea turtle,parrot,watermelon,tent",
    sky: "cloud,fish,whale,airplane,ocean,rain,snowflake,pool,river,pond,umbrella,bird,helicopter,bathtub",
    grey: "elephant,mouse,rhinoceros,dolphin,hammer,key,fork,spoon,knife,mountain,castle,saw,anvil",
    blue: "blueberry,police car,shark,pants,t-shirt,sailboat,train,cup,jacket,truck,speedboat,shorts",
    purple: "grapes,butterfly,octopus,blackberry,sweater,scooter",
    pink: "pig,flamingo,flower,cake,birthday cake,ice cream,donut,lollipop,popsicle,hat,bowtie,sock,mermaid,cookie cutter",
    peach: "face,hand,foot,ear,nose,arm,finger,leg,toe,tooth,angel,rabbit,sheep",
    brown: "bear,teddy-bear,monkey,horse,dog,owl,squirrel,camel,kangaroo,table,chair,guitar,potato,bread,hedgehog,cookie,log,beaver",
    black: "penguin,panda,bat,spider,raccoon,piano",
  };
  const FIRST = {};
  for (const [c, list] of Object.entries(BODY)) for (const w of list.split(",")) FIRST[w] = HEX[c];

  const STRINGS = {
    "pad.title": { en: "Drawing pad", zh: "畫圖板" },
    "pad.what": { en: "What shall we draw?", zh: "要畫什麼？" },
    "pad.pick": { en: "Pictures", zh: "選圖畫" },
    "pad.which": { en: "Which one?", zh: "要畫哪一個？" },
    "pad.fill": { en: "Fill", zh: "填色" },
    "pad.brush": { en: "Brush", zh: "水彩筆" },
    "pad.pen": { en: "Pencil", zh: "鉛筆" },
    "pad.eraser": { en: "Eraser", zh: "橡皮擦" },
    "pad.size": { en: "Size", zh: "粗細" },
    "pad.undo": { en: "Undo", zh: "上一步" },
    "pad.redo": { en: "Redo", zh: "下一步" },
    "pad.clear": { en: "New page", zh: "換一張新的紙" },
    "pad.clearShort": { en: "New", zh: "新的紙" },
    "pad.again": { en: "Again", zh: "再看一次" },
    "pad.another": { en: "Another one", zh: "換另一個畫法" },
    "pad.anotherShort": { en: "Another", zh: "換一個" },
    "pad.save": { en: "Save", zh: "存起來" },
    "pad.gallery": { en: "My drawings", zh: "我的畫" },
    "pad.galleryShort": { en: "My art", zh: "我的畫" },
    "pad.close": { en: "Close", zh: "關閉" },
    "pad.back": { en: "Back to the drawing", zh: "回到畫紙" },
    "pad.blank": { en: "Blank page", zh: "空白紙" },
    "pad.surprise": { en: "Surprise!", zh: "驚喜！" },
    "pad.hint": { en: "Say “draw a cat”, or draw with your finger!", zh: "說「畫一隻貓」，或用手指畫畫！" },
    "pad.saved": { en: "Saved!", zh: "存好了！" },
    "pad.saveEmpty": { en: "Draw something first!", zh: "先畫一點東西吧！" },
    "pad.saveOff": { en: "Saving is off. Ask your mum or dad.", zh: "現在不能存喔，請爸爸媽媽幫忙。" },
    "pad.noSaved": { en: "No drawings here yet.", zh: "這裡還沒有畫。" },
    "pad.oops": { en: "Oops, that did not work. Try again!", zh: "哎呀，沒有成功，再試一次！" },
    "pad.mine": { en: "My drawing", zh: "我的畫" },
    "pad.colors": { en: "Colours", zh: "顏色" },
    "pad.tools": { en: "Tools", zh: "工具" },
    "pad.paper": { en: "Paper", zh: "畫紙" },
    "pad.c.red": { en: "Red", zh: "紅色" }, "pad.c.orange": { en: "Orange", zh: "橘色" },
    "pad.c.yellow": { en: "Yellow", zh: "黃色" }, "pad.c.grey": { en: "Grey", zh: "灰色" },
    "pad.c.green": { en: "Green", zh: "綠色" }, "pad.c.sky": { en: "Light blue", zh: "淺藍色" },
    "pad.c.blue": { en: "Blue", zh: "藍色" }, "pad.c.purple": { en: "Purple", zh: "紫色" },
    "pad.c.pink": { en: "Pink", zh: "粉紅色" }, "pad.c.peach": { en: "Peach", zh: "膚色" },
    "pad.c.brown": { en: "Brown", zh: "咖啡色" }, "pad.c.black": { en: "Black", zh: "黑色" },
  };
  if (W.VVI18n && W.VVI18n.add) W.VVI18n.add(STRINGS);

  // ---------------------------------------------------------------- icons (48 x 48; .pc = the current colour)
  const svg = (body, cls) => `<svg viewBox="0 0 48 48" class="${cls || "pi"}" aria-hidden="true" focusable="false">${body}</svg>`;
  const ICON = {
    fill: svg('<path class="f0" d="M7.500 25.500 23 10l15.500 15.500L26 38a4.300 4.300 0 0 1-6 0z"/><path class="pc ns" d="M10.200 26h25.600L24.800 37a2.600 2.600 0 0 1-3.600 0z"/><path class="nf" d="M23 10l-6.500-6.500M7.500 25.500 23 10l15.500 15.500L26 38a4.300 4.300 0 0 1-6 0z"/><path class="pc" d="M41 31c2.500 3.400 3.700 5.700 3.700 7.400a3.700 3.700 0 0 1-7.400 0c0-1.700 1.200-4 3.700-7.400z"/>'),
    brush: svg('<path class="f1" d="M42 5.800c1.700 1.700 1.600 4.200.2 6L27.500 29 19 20.500 36.200 5.700c1.800-1.500 4.200-1.500 5.800.1z"/><path class="f2" d="M19 20.500l8.500 8.500-4 4.200-8.700-8.700z"/><path class="pc" d="M14.800 24.500l8.700 8.700c-.8 5.300-5.500 9.800-17.500 9.300 3.300-2.400 3.200-5.200 3.600-8.600.500-4.300 2-7.500 5.200-9.400z"/>'),
    pen: svg('<path class="f3" d="M32 8.500l7.500 7.500L18 37.500 10.500 30z"/><path class="f4" d="M32 8.500l3.400-3.400a3 3 0 0 1 4.200 0l3.300 3.300a3 3 0 0 1 0 4.200L39.500 16z"/><path class="f5" d="M10.500 30l7.500 7.500L5.500 42.500z"/><path class="pc" d="M7.600 37.200 5.500 42.500l5.300-2.100z"/>'),
    eraser: svg('<path class="f4" d="M18.500 39 7.200 27.700a3.600 3.600 0 0 1 0-5.100L16.500 13.300 33.200 30l-9 9z"/><path class="f6" d="M16.500 13.300l7.800-7.800a3.600 3.600 0 0 1 5.100 0L41 17.100a3.600 3.600 0 0 1 0 5.100L33.200 30z"/><path class="nf" d="M12 43.500h30"/>'),
    undo: svg('<path class="nf w" d="M15 10 6 19l9 9"/><path class="nf w" d="M7.500 19H29a11 11 0 0 1 0 22H18"/>'),
    redo: svg('<path class="nf w" d="M33 10l9 9-9 9"/><path class="nf w" d="M40.500 19H19a11 11 0 0 0 0 22h11"/>'),
    clear: svg('<path class="f0" d="M12 4.500h17L39 14.500V40a3.500 3.500 0 0 1-3.500 3.500h-23.500A3.500 3.500 0 0 1 8.500 40V8A3.500 3.500 0 0 1 12 4.500z"/><path class="f2" d="M29 4.500V11a3.500 3.500 0 0 0 3.500 3.500H39z"/><path class="dk" d="M24 21.500v15M16.500 29h15"/>'),
    picker: svg('<circle class="f4" cx="14" cy="14" r="8.500"/><rect class="f6" x="26.500" y="5.500" width="17" height="17" rx="4"/><path class="f3" d="M14 26l9.500 16.500h-19z"/><path class="f7" d="M35 42.500c-5.500-3.600-8.800-6.600-8.800-10.200a4.500 4.500 0 0 1 8.800-1.500 4.500 4.500 0 0 1 8.800 1.500c0 3.600-3.300 6.600-8.800 10.200z"/>'),
    another: svg('<path class="nf w" d="M40.500 22A17 17 0 0 0 10 14.500M7.500 26A17 17 0 0 0 38 33.500"/><path class="nf w" d="M9 5.500V15h9.500M39 42.500V33h-9.500"/>'),
    again: svg('<circle class="f7" cx="24" cy="24" r="19"/><path class="f0" d="M19 14.500 34.500 24 19 33.500z"/>'),
    save: svg('<path class="f3" d="M24 4.800l5.800 12 13.200 1.800-9.600 9.200 2.400 13.100L24 34.500l-11.800 6.400 2.400-13.100L5 18.600l13.200-1.800z"/>'),
    gallery: svg('<path class="f6" d="M13 6h26.500A3.500 3.500 0 0 1 43 9.500V31"/><rect class="f0" x="5" y="12" width="32" height="29" rx="4"/><circle class="f3" cx="14" cy="21" r="3.600"/><path class="f7" d="M8 37.500l8.500-9 5.500 5.500 5-6 7 9.500z"/>'),
    close: svg('<path class="nf w" d="M12 12l24 24M36 12 12 36"/>'),
    blank: svg('<path class="f0" d="M12 4.500h17L39 14.500V40a3.500 3.500 0 0 1-3.500 3.500h-23.500A3.500 3.500 0 0 1 8.500 40V8A3.500 3.500 0 0 1 12 4.500z"/><path class="f2" d="M29 4.500V11a3.500 3.500 0 0 0 3.500 3.500H39z"/>', "pi pbig"),
    surprise: svg('<rect class="f6" x="6" y="20" width="36" height="22" rx="4"/><rect class="f4" x="4" y="13" width="40" height="10" rx="3"/><path class="f3 ns" d="M20.500 13h7v29h-7z"/><path class="nf" d="M24 13c-4-9-13-8-11-2 1 2 6 2 11 2zM24 13c4-9 13-8 11-2-1 2-6 2-11 2z"/>', "pi pbig"),
  };

  // ---------------------------------------------------------------- state
  let opts = { kids: false, canSave: () => true, voiceEls: [] };
  let C = null;                          // VVPadCore
  let el = null;                         // DOM nodes, built on first use
  let doc = null, isOpenNow = false, seq = 0;
  let tool = "pen", paintTool = "fill", color = HEX.orange, picked = false;    // picked: the child or the voice chose the colour
  const sizeIx = { brush: 1, pen: 1, eraser: 1 };
  const vis = {}, base = {};             // {cv, ctx} of each layer
  let mk = null, warmT = 0, warmed = false;   // masks for the fill tool, null = out of date
  let view = { k: 1, s: 1, w: 0, h: 0, pw: 0, ph: 0 };
  let anim = null, live = null, penAt = -1e9;
  let words = null, sheetKind = "", lastSay = null, savedKey = "", savedBusy = false, toastT = 0;
  let voiceMarks = [];
  const flats = new Map();               // "id|box" -> smoothed strokes of one doodle in page units
  const texts = [];                      // [node, key, what] for refreshTexts()

  const now = () => (W.performance && performance.now ? performance.now() : Date.now());
  const lang = () => { let l = "en"; try { l = (opts.getLang && opts.getLang()) || (W.VVI18n && W.VVI18n.getLang()) || "en"; } catch (_) { /* keep en */ } return l; };
  function T(key) {
    const l = lang();
    let v = key;
    try { v = opts.one ? opts.one(key, l) : (W.VVI18n ? W.VVI18n.one(key, l) : key); } catch (_) { /* local text below */ }
    if (v && v !== key) return v;
    const s = STRINGS[key];
    return s ? (l === "zh" ? s.zh : s.en) : key;
  }
  const label = (o) => (o && ((lang() === "zh" ? o.zh : o.en) || o.en || o.zh)) || "";
  // server errors are "English. 中文": show the half in the interface language
  function half(msg) {
    const m = String(msg || "").match(/^([^㐀-鿿]*)([㐀-鿿「].*)$/s);
    if (!m || !m[1].trim()) return String(msg || "");
    return (lang() === "zh" ? m[2] : m[1]).trim();
  }

  // ---------------------------------------------------------------- DOM
  function h(tag, cls, ...kids) {
    const e = D.createElement(tag);
    if (cls) e.className = cls;
    e.append(...kids.filter((k) => k != null));
    return e;
  }
  function html(e, markup) { e.innerHTML = markup; return e; }  // our own constants only
  function text(node, key, what) { texts.push([node, key, what]); return node; }

  // A button that reacts to the finger itself: a small slip of a child's finger still counts (a plain click is lost
  // then). The click event stays for keyboards, screen readers and scripts.
  let lastTap = { at: -1e9, b: null };
  function tap(b, fn) {
    let id = null;
    const up = () => { id = null; b.classList.remove("down"); };
    b.addEventListener("pointerdown", (e) => {
      if (e.button > 0 || b.disabled) return;
      id = e.pointerId;
      try { b.setPointerCapture(id); } catch (_) { /* gone already */ }
      b.classList.add("down");
    });
    b.addEventListener("pointerup", (e) => {
      if (e.pointerId !== id) return;
      up();
      const r = b.getBoundingClientRect(), m = 14;
      if (e.clientX < r.left - m || e.clientX > r.right + m || e.clientY < r.top - m || e.clientY > r.bottom + m) return;
      lastTap = { at: now(), b };
      fn(e);
    });
    b.addEventListener("pointercancel", up);
    b.addEventListener("click", (e) => { if (now() - lastTap.at > 700 || lastTap.b !== b) fn(e); });
    return b;
  }
  function button(cls, icon, key, fn, shortKey) {
    const b = h("button", "pad-btn " + cls);
    b.type = "button";
    const lab = h("span", "pad-lab");
    html(b, icon).append(lab);
    text(lab, shortKey || key, "text");
    text(b, key, "aria");
    return tap(b, fn);
  }

  function build() {
    C = W.VVPadCore;
    const r = h("section", "pad");
    r.id = "vvPad"; r.hidden = true; r.tabIndex = -1;
    r.setAttribute("role", "dialog"); r.setAttribute("aria-modal", "true");
    text(r, "pad.title", "aria");
    el = { root: r, btn: {}, colors: [] };

    el.orb = h("div", "pad-orb");
    el.status = h("div", "pad-status");
    el.cap = h("p", "pad-cap"); el.cap.hidden = true;
    el.says = h("div", "pad-says", el.status, el.cap);

    const B = el.btn;
    B.picker = button("pad-pick", ICON.picker, "pad.what", () => (sheetKind === "picker" ? closeSheet() : showPicker()), "pad.pick");
    B.another = button("", ICON.another, "pad.another", another, "pad.anotherShort");
    B.again = button("", ICON.again, "pad.again", replay);
    B.save = button("", ICON.save, "pad.save", save);
    B.gallery = button("", ICON.gallery, "pad.gallery", () => (sheetKind === "gallery" ? closeSheet() : showGallery()), "pad.galleryShort");
    el.acts = h("div", "pad-acts", B.picker, B.another, B.again, B.save, B.gallery);
    B.close = button("pad-x", ICON.close, "pad.close", () => close());

    for (const k of TOOLS) B[k] = button("pad-tool t-" + k, ICON[k], "pad." + k, () => setTool(k));
    B.size = button("pad-size", '<span class="pad-dots" aria-hidden="true"><i></i><i></i><i></i></span>', "pad.size", () => setSize((sizeIx[sizeTool()] + 1) % 3));
    B.undo = button("", ICON.undo, "pad.undo", undo);
    B.redo = button("", ICON.redo, "pad.redo", redo);
    B.clear = button("", ICON.clear, "pad.clear", clearPage, "pad.clearShort");
    el.tools = h("div", "pad-tools", B.fill, B.brush, B.pen, B.eraser, B.size, B.undo, B.redo, B.clear);
    el.tools.setAttribute("role", "toolbar"); text(el.tools, "pad.tools", "aria");

    el.palette = h("div", "pad-colors");
    el.palette.setAttribute("role", "group"); text(el.palette, "pad.colors", "aria");
    for (const [name, hex] of COLORS) {
      const b = h("button", "pad-color", h("span", "pad-dot"));
      b.type = "button"; b.dataset.color = hex;
      b.style.setProperty("--c", hex);
      text(b, "pad.c." + name, "aria");
      tap(b, () => { picked = true; setColor(hex); });
      el.colors.push(b); el.palette.append(b);
    }

    for (const n of ["paint", "lines", "ink"]) {
      const cv = h("canvas", "pad-l pad-l-" + n);
      vis[n] = { cv, ctx: cv.getContext("2d") };
      if (n !== "ink") { const b = D.createElement("canvas"); base[n] = { cv: b, ctx: b.getContext("2d") }; }
    }
    el.pencil = html(h("span", "pad-pencil"), ICON.pen);
    el.splash = h("span", "pad-splash");
    el.ring = h("span", "pad-ring"); el.ring.hidden = true;
    el.hint = text(h("p", "pad-hint"), "pad.hint", "text");
    el.paper = h("div", "pad-paper", vis.paint.cv, vis.lines.cv, vis.ink.cv, el.hint, el.pencil, el.splash, el.ring);
    el.paper.setAttribute("role", "img"); text(el.paper, "pad.paper", "aria");
    el.toast = h("div", "pad-toast"); el.toast.setAttribute("role", "status"); el.toast.hidden = true;
    el.stage = h("div", "pad-stage", el.paper);

    el.sheetTitle = h("h2", "pad-sh-title");
    el.sheetX = button("pad-x", ICON.close, "pad.back", () => closeSheet());
    el.chips = h("div", "pad-chips pad-scroll");
    el.sheetBody = h("div", "pad-sh-body pad-scroll");
    el.sheet = h("div", "pad-sheet", h("header", "pad-sh-head", el.sheetTitle, el.sheetX), el.chips, el.sheetBody);
    el.sheet.hidden = true;

    r.append(el.orb, el.says, el.acts, B.close, el.tools, el.stage, el.palette, el.sheet, el.toast);
    D.body.append(r);
    if (opts.kids) r.classList.add("pad-kids");
    wire();
    refreshTexts();
    setTool(tool); setColor(color);
  }

  function refreshTexts() {
    if (!el) return;
    for (const [n, key, what] of texts) {
      const v = T(key);
      if (what === "text") n.textContent = v;
      else { n.setAttribute("aria-label", v); if (n.tagName === "BUTTON") n.title = v; }
    }
    el.root.lang = lang() === "zh" ? "zh-Hant-TW" : lang();
    if (sheetKind === "picker") renderPicker();
    else if (sheetKind === "gallery") el.sheetTitle.textContent = T("pad.gallery");
    else if (sheetKind === "offer") renderOffer(lastSay);
  }

  // ---------------------------------------------------------------- page, doc, layout
  // every page op carries its own page size (a new page after a rotation fits the screen again, undo brings the old one back)
  const pageNow = () => { const o = doc.pageOp(); return (o && o.page) || doc.page; };
  const items = () => (doc ? doc.items() : []);
  const isBlank = () => !doc || doc.ops().every((o) => o.t === "page" && !o.items.length);
  const toJSON = () => { const j = doc.toJSON(); return Object.assign(j, { page: pageNow(), ops: j.ops.map((o) => (o.page ? Object.assign({}, o, { page: undefined }) : o)) }); };
  const freshPage = () => C.pageFor(el.stage.clientWidth || 800, el.stage.clientHeight || 600);

  // Fit the page into the stage. Returns true when the canvases were resized (and redrawn).
  function layout() {
    if (!el || !isOpenNow) return false;
    const SW = el.stage.clientWidth, SH = el.stage.clientHeight;
    if (SW < 60 || SH < 60) return false;
    if (!doc || (isBlank() && !doc.canUndo() && !doc.canRedo())) doc = C.createDoc(C.pageFor(SW, SH));
    const pg = pageNow(), f = C.fit(pg, SW, SH), dpr = Math.max(1, Math.min(3, W.devicePixelRatio || 1));
    const k = Math.min(f.scale * dpr, MAX_PX / Math.max(pg.w, pg.h));
    const w = Math.round(pg.w * k), hh = Math.round(pg.h * k), capped = k < f.scale * dpr - 1e-6;
    const cw = capped ? pg.w * f.scale : w / dpr, ch = capped ? pg.h * f.scale : hh / dpr;
    const snap = (v) => Math.round(v * dpr) / dpr;
    const st = el.paper.style;
    st.width = cw + "px"; st.height = ch + "px"; st.left = snap((SW - cw) / 2) + "px"; st.top = snap((SH - ch) / 2) + "px";
    const same = w === vis.ink.cv.width && hh === vis.ink.cv.height && view.pw === pg.w && view.ph === pg.h;
    view = { k, s: cw / pg.w, w, h: hh, pw: pg.w, ph: pg.h };
    if (same) return false;
    endLive(true);
    for (const c of [vis.paint, vis.lines, vis.ink, base.paint, base.lines]) { c.cv.width = w; c.cv.height = hh; }
    renderAll();
    return true;
  }

  // ---------------------------------------------------------------- painting
  function wipe(c) { c.ctx.setTransform(1, 0, 0, 1, 0, 0); c.ctx.clearRect(0, 0, c.cv.width, c.cv.height); }
  function show(n) { wipe(vis[n]); vis[n].ctx.drawImage(base[n].cv, 0, 0); }

  function trace(ctx, p) {                // p = [x, y, x, y, …]: curves through the midpoints
    const n = p.length;
    ctx.beginPath(); ctx.moveTo(p[0], p[1]);
    for (let i = 2; i < n - 2; i += 2) ctx.quadraticCurveTo(p[i], p[i + 1], (p[i] + p[i + 2]) / 2, (p[i + 1] + p[i + 3]) / 2);
    ctx.lineTo(p[n - 2], p[n - 1]);
  }
  function brushUp(ctx, op) {
    ctx.globalCompositeOperation = op.tool === "eraser" ? "destination-out" : "source-over";
    ctx.strokeStyle = ctx.fillStyle = op.tool === "eraser" ? "#000" : op.color;
    ctx.lineWidth = op.size; ctx.lineCap = ctx.lineJoin = "round";
  }
  function dot(ctx, x, y, r) { ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.fill(); }
  function strokeOn(ctx, op) {
    brushUp(ctx, op);
    if (op.pts.length < 4) dot(ctx, op.pts[0], op.pts[1], op.size / 2);
    else { trace(ctx, op.pts); ctx.stroke(); }
    ctx.globalCompositeOperation = "source-over";
  }
  // one finished step on a pair of layers {paint, lines}; k = pixels per page unit
  function paintOp(L, op, k) {
    if (op.t === "stroke") {
      for (const n of op.tool === "brush" ? ["paint"] : op.tool === "pen" ? ["lines"] : ["paint", "lines"]) {
        L[n].ctx.setTransform(k, 0, 0, k, 0, 0);
        strokeOn(L[n].ctx, op);
      }
    } else if (op.t === "fill") {
      const ctx = L.paint.ctx, s = op.spans, e = 0.5;        // rows [y, x0, x1), half a unit wider: no fringe at a soft edge
      ctx.setTransform(1, 0, 0, 1, 0, 0);                     // whole pixels: no seams between the rows, one flat colour
      ctx.fillStyle = op.color;
      for (let i = 0; i < s.length; i += 3) {
        const y = Math.floor((s[i] - e) * k), x = Math.floor((s[i + 1] - e) * k);
        ctx.fillRect(x, y, Math.ceil((s[i + 2] + e) * k) - x, Math.ceil((s[i] + 1 + e) * k) - y);
      }
    }
  }
  function renderAll() {                  // from the steps of the doc: undo, redo, rotation, reopened drawings
    wipe(base.paint); wipe(base.lines);
    for (const op of doc.ops()) paintOp(base, op, view.k);
    show("paint"); show("lines");
    mk = null; warm();
    if (anim) frame(now()); else drawInk(vis.ink, inkOf(items()), view.k);
  }
  function push(op) {
    doc.push(op);
    paintOp(base, op, view.k);
    show("paint"); show("lines");
    if (op.t === "fill" && mk) { const c = C.colorKey(op.color), q = op.spans; for (let i = 0; i < q.length; i += 3) mk.paint.fill(c, q[i] * mk.w + q[i + 1], q[i] * mk.w + q[i + 2]); }
    else { mk = null; warm(); }
    changed();
  }

  // ---------------------------------------------------------------- the doodle (ink)
  // smoothed once for the whole stroke, then cut by length: the curve does not wobble while it is being drawn
  function flatOf(it) {
    const b = it.box, key = [it.word, it.id, b.x, b.y, b.w, b.h].join("|");
    let f = flats.get(key);
    if (f) return f;
    f = C.place(it.strokes, b).map((pts) => C.flatten(C.smooth(pts)));
    if (flats.size > 40) flats.clear();
    flats.set(key, f);
    return f;
  }
  const inkOf = (list) => list.flatMap(flatOf);
  function inkStroke(ctx, p) {
    if (!p.length) return;
    let far = false;
    ctx.beginPath(); ctx.moveTo(p[0].x, p[0].y);
    for (let i = 1; i < p.length; i++) { ctx.lineTo(p[i].x, p[i].y); if (!far && Math.hypot(p[i].x - p[0].x, p[i].y - p[0].y) > 1) far = true; }
    if (far) ctx.stroke(); else dot(ctx, p[0].x, p[0].y, INK_W * 0.75);
  }
  function drawInk(L, strokes, k) {
    wipe(L);
    const ctx = L.ctx;
    ctx.setTransform(k, 0, 0, k, 0, 0);
    ctx.strokeStyle = ctx.fillStyle = INK; ctx.lineWidth = INK_W; ctx.lineCap = ctx.lineJoin = "round";
    for (const s of strokes) inkStroke(ctx, s);
  }

  function animate(list, still) {          // list = items to draw now, still = items that are already there
    stopAnim();
    const pts = inkOf(list);
    if (!pts.length) { drawInk(vis.ink, inkOf(still), view.k); return; }
    anim = { pts, still: inkOf(still), tl: C.timeline(pts), t0: 0, raf: 0 };
    el.root.classList.add("pad-drawing");
    const step = (ts) => {
      if (!anim) return;
      if (!anim.t0) anim.t0 = ts;
      if (ts - anim.t0 >= anim.tl.total) { finishAnim(); return; }
      frame(ts);
      anim.raf = requestAnimationFrame(step);
    };
    frame(0);
    anim.raf = requestAnimationFrame(step);
  }
  function frame(ts) {
    const ms = anim.t0 ? ts - anim.t0 : 0, on = C.visibleAt(anim.tl, ms), out = anim.still.slice();
    let tip = null;
    for (const { i, frac } of on) {
      const p = frac >= 1 ? anim.pts[i] : C.partial(anim.pts[i], frac);
      if (p.length) { out.push(p); tip = { i, frac, p: p[p.length - 1] }; }
    }
    drawInk(vis.ink, out, view.k);
    // the pencil: at the end of the line, gliding to the next line in the pause
    let p = tip ? tip.p : anim.pts[0][0];
    const next = tip && tip.frac >= 1 ? anim.pts[tip.i + 1] : null;
    if (next) {
      const a = anim.tl.strokes[tip.i].end, b = anim.tl.strokes[tip.i + 1].start, q = Math.max(0, Math.min(1, (ms - a) / Math.max(1, b - a)));
      const u = q * q * (3 - 2 * q);
      p = { x: p.x + (next[0].x - p.x) * u, y: p.y + (next[0].y - p.y) * u - Math.sin(u * Math.PI) * 14 };
    }
    el.pencil.style.transform = `translate(${p.x * view.s}px, ${p.y * view.s}px)`;
  }
  function stopAnim() {
    if (!anim) return;
    cancelAnimationFrame(anim.raf);
    anim = null;
    el.root.classList.remove("pad-drawing");
  }
  function finishAnim() {
    if (!anim) return false;
    stopAnim();
    drawInk(vis.ink, inkOf(items()), view.k);
    warm();
    return true;
  }

  // ---------------------------------------------------------------- fill: masks at 1 px per page unit
  function masks() {
    const w = Math.round(view.pw), hh = Math.round(view.ph);
    if (!mk || mk.w !== w || mk.h !== hh) mk = Object.assign(C.rasterOps(doc.ops(), w, hh), { w, h: hh });
    return mk;
  }
  // ready before the finger comes back, so that a tap answers at once
  function warm() {
    clearTimeout(warmT);
    warmT = setTimeout(() => {
      if (!isOpenNow || !doc || live || anim || tool !== "fill") return;
      const m = masks();
      // one fill for nothing: the browser compiles the code now and not under the child's first tap
      if (!warmed && !isBlank()) { warmed = true; C.fill({ w: m.w, h: m.h, lines: m.lines, paint: m.paint, strokes: m.strokes, x: m.w >> 1, y: m.h >> 1, lineHalf: INK_W / 2 }); }
    }, 120);
  }
  function fillOp(x, y) {
    const m = masks(), px = Math.max(0, Math.min(m.w - 1, Math.floor(x))), py = Math.max(0, Math.min(m.h - 1, Math.floor(y)));
    const r = C.fill({ w: m.w, h: m.h, lines: m.lines, paint: m.paint, strokes: m.strokes, x: px, y: py, lineHalf: INK_W / 2 });
    if (!r || !r.spans.length) return null;
    const c = C.colorKey(color), q = r.spans;
    for (let i = 0; i < q.length; i += 3) for (let j = q[i] * m.w + q[i + 1], e = q[i] * m.w + q[i + 2]; j < e; j++) if (m.paint[j] !== c) return { t: "fill", x: px, y: py, color, spans: q };
    return null;                          // it has this colour already: no empty undo step
  }

  // ---------------------------------------------------------------- finger, pen, mouse on the paper
  function at(e, r) {
    const q = (v) => Math.round(v * 10) / 10;
    return [q((e.clientX - r.left) / view.s), q((e.clientY - r.top) / view.s)];
  }
  function onDown(e) {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    e.preventDefault();
    if (e.pointerType === "pen") penAt = now();
    else if (e.pointerType === "touch" && now() - penAt < 900) return;         // the palm next to a pen
    if (live) {
      if (e.pointerType === "pen" && live.type === "touch") endLive(false);     // the pen wins over a finger or palm
      else if (live.type === "touch" && now() - live.t > 700 && rests(live.pts)) endLive(false);   // a thumb that holds the tablet
      else { if (live.tool === "fill") live.extra = true; return; }             // a second finger does nothing
    }
    finishAnim();
    if (sheetKind) closeSheet();
    const rect = el.paper.getBoundingClientRect(), [x, y] = at(e, rect);
    if (tool === "fill" && (x < -12 || y < -12 || x > view.pw + 12 || y > view.ph + 12)) return;
    try { el.stage.setPointerCapture(e.pointerId); } catch (_) { /* a script's event */ }
    live = { id: e.pointerId, type: e.pointerType, tool, color, size: SIZES[tool] ? SIZES[tool][sizeIx[tool]] : 0, rect, pts: [x, y], op: null, t: now() };
    el.hint.hidden = true;
    if (tool === "fill") {
      splash(x, y);
      live.op = fillOp(x, y);                                                   // shown at once, kept when the finger lifts
      if (live.op) paintOp(vis, live.op, view.k);
      return;
    }
    for (const c of liveLayers(tool)) { c.ctx.setTransform(view.k, 0, 0, view.k, 0, 0); brushUp(c.ctx, live); dot(c.ctx, x, y, live.size / 2); }
    ring(x, y);
  }
  const rests = (p) => { for (let i = 2; i < p.length; i += 2) if (Math.hypot(p[i] - p[0], p[i + 1] - p[1]) > 12) return false; return true; };
  const liveLayers = (t) => (t === "brush" ? [vis.paint] : t === "pen" ? [vis.lines] : [vis.paint, vis.lines]);
  function onMove(e) {
    if (!live || e.pointerId !== live.id) return;
    if (live.type === "pen") penAt = now();
    if (live.tool === "fill") return;
    e.preventDefault();
    const list = e.getCoalescedEvents ? e.getCoalescedEvents() : [];
    const p = live.pts, from = p.length;
    for (const c of list.length ? list : [e]) {
      const [x, y] = at(c, live.rect), n = p.length;
      if (Math.hypot(x - p[n - 2], y - p[n - 1]) >= 2) p.push(x, y);
    }
    if (p.length === from) return;
    for (const c of liveLayers(live.tool)) {     // only the new piece
      const ctx = c.ctx;
      ctx.beginPath();
      if (from === 2) ctx.moveTo(p[0], p[1]); else ctx.moveTo((p[from - 4] + p[from - 2]) / 2, (p[from - 3] + p[from - 1]) / 2);
      for (let i = from; i < p.length; i += 2) ctx.quadraticCurveTo(p[i - 2], p[i - 1], (p[i - 2] + p[i]) / 2, (p[i - 1] + p[i + 1]) / 2);
      ctx.lineTo(p[p.length - 2], p[p.length - 1]);
      ctx.stroke();
    }
    ring(p[p.length - 2], p[p.length - 1]);
  }
  function onUp(e) { if (live && e.pointerId === live.id) endLive(e.type === "pointerup" || live.tool !== "fill"); }
  // keep = false: forget the stroke (a pen took over, the system cancelled a tap)
  function endLive(keep) {
    if (!live) return;
    const s = live;
    live = null;
    el.ring.hidden = true;
    for (const c of [vis.paint, vis.lines]) c.ctx.globalCompositeOperation = "source-over";
    const op = s.tool === "fill" ? (s.extra ? null : s.op) : { t: "stroke", tool: s.tool, color: s.color, size: s.size, pts: s.pts };
    if (keep && op) push(op);
    else { show("paint"); show("lines"); changed(); }
  }
  function splash(x, y) {
    const s = el.splash;
    s.classList.remove("go");
    s.style.left = x * view.s + "px"; s.style.top = y * view.s + "px";
    void s.offsetWidth;                         // restart the animation
    s.classList.add("go");
  }
  function ring(x, y) {
    if (live.tool !== "eraser") return;
    const d = live.size * view.s;
    el.ring.hidden = false;
    el.ring.style.width = el.ring.style.height = d + "px";
    el.ring.style.transform = `translate(${x * view.s - d / 2}px, ${y * view.s - d / 2}px)`;
  }

  function wire() {
    const p = el.stage, stop = (e) => { if (e.cancelable) e.preventDefault(); };   // strokes may start beside the paper
    p.addEventListener("pointerdown", onDown);
    p.addEventListener("pointermove", onMove);
    p.addEventListener("pointerup", onUp);
    p.addEventListener("pointercancel", onUp);
    p.addEventListener("lostpointercapture", onUp);
    // iOS Safari: no scroll, loupe, double-tap zoom or pinch on the pad (lists may scroll)
    p.addEventListener("touchstart", stop, { passive: false });
    el.root.addEventListener("touchmove", (e) => { if (!(e.target.closest && e.target.closest(".pad-scroll")) || e.touches.length > 1) stop(e); }, { passive: false });
    for (const n of ["gesturestart", "gesturechange", "gestureend", "dblclick", "contextmenu", "dragstart", "selectstart"]) el.root.addEventListener(n, stop, { passive: false });
    el.root.addEventListener("touchstart", () => {}, { passive: true });        // makes :active work on iOS
    // the click that follows a tap must not hit what has just appeared under the finger
    el.root.addEventListener("click", (e) => { if (now() - lastTap.at < 450 && !lastTap.b.contains(e.target)) { e.stopPropagation(); stop(e); } }, true);
    el.root.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && sheetKind) { e.stopPropagation(); closeSheet(); }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { stop(e); if (e.shiftKey) redo(); else undo(); }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") { stop(e); redo(); }
    });
    const fit = () => layout();
    if (W.ResizeObserver) new ResizeObserver(fit).observe(el.stage);
    W.addEventListener("resize", fit);
    W.addEventListener("orientationchange", () => setTimeout(fit, 250));
    D.addEventListener("visibilitychange", () => { if (D.hidden) endLive(true); });
  }

  // ---------------------------------------------------------------- tools, colours, steps
  const sizeTool = () => (tool === "fill" ? "brush" : tool);
  function setTool(t) {
    if (!TOOLS.includes(t)) return;
    tool = t;
    if (t !== "eraser") paintTool = t;
    if (t === "fill") warm();
    for (const k of TOOLS) el.btn[k].setAttribute("aria-pressed", String(k === t));
    el.root.dataset.tool = t;
    showSize();
  }
  function setColor(hex) {
    let best = null, bd = 3600;                 // a spoken colour close to a button uses the button's colour
    const rgb = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
    if (!/^#[0-9a-f]{6}$/i.test(hex || "")) return;
    for (const [, c] of COLORS) { const a = rgb(c), b = rgb(hex), d = a.reduce((s, v, i) => s + (v - b[i]) ** 2, 0); if (d < bd) { bd = d; best = c; } }
    color = best || hex.toLowerCase();
    if (tool === "eraser") setTool(paintTool);   // a colour after the eraser: go on with the tool used before
    for (const b of el.colors) b.setAttribute("aria-pressed", String(b.dataset.color === color));
    el.root.style.setProperty("--pc", color);
  }
  function setSize(i) {
    sizeIx[sizeTool()] = Math.max(0, Math.min(2, i));
    if (tool === "fill") setTool("brush");
    showSize();
  }
  function showSize() { [...el.btn.size.querySelectorAll("i")].forEach((d, i) => d.classList.toggle("on", i === sizeIx[sizeTool()])); }

  function changed() {
    const B = el.btn, n = items().length;
    B.undo.disabled = !doc || !doc.canUndo();
    B.redo.disabled = !doc || !doc.canRedo();
    B.again.disabled = B.another.disabled = !n;
    const can = canSave();
    B.save.hidden = !can; B.gallery.hidden = !can && opts.kids;
    el.hint.hidden = !isBlank() || !!live;
    B.clear.disabled = isBlank();
  }
  const canSave = () => { try { return !opts.canSave || !!opts.canSave(); } catch (_) { return false; } };
  function settle() { endLive(true); finishAnim(); }
  function redraw() { if (!layout()) renderAll(); changed(); }
  function undo() { settle(); if (doc && doc.canUndo()) { doc.undo(); redraw(); } }
  function redo() { settle(); if (doc && doc.canRedo()) { doc.redo(); redraw(); } }
  function clearPage() {
    settle();
    if (isBlank()) return;
    doc.push({ t: "page", page: freshPage(), items: [] });
    redraw();
    if (tool === "fill") setTool("pen");
  }

  // a new page with these items (or more items on this page), drawn by the pencil
  function showItems(list, add, col) {
    list = (list || []).filter((i) => i && Array.isArray(i.strokes) && i.strokes.length).slice(0, 3);
    if (!list.length) return;
    settle(); closeSheet();
    const had = add ? items().slice() : [];
    const keep = (i, box) => ({ word: i.word, label: i.label, id: i.id, strokes: i.strokes, box });
    if (add && !isBlank()) {
      const used = had.map((i) => C.bounds(C.place(i.strokes, i.box)) || i.box);
      doc.push({ t: "add", items: list.map((i) => { const b = C.freeBox(pageNow(), used); used.push(b); return keep(i, b); }) });
    } else {
      const page = freshPage(), boxes = C.boxesFor(list.length, page);
      doc.push({ t: "page", page, items: list.map((i, n) => keep(i, boxes[n])) });
    }
    redraw();
    const all = items();
    animate(all.slice(had.length), all.slice(0, had.length));
    if (col) { picked = true; setColor(col); } else if (!add && FIRST[list[0].word]) setColor(FIRST[list[0].word]); else if (!picked) setColor(HEX.orange);
    setTool("fill");
  }
  function replay() { settle(); const all = items(); if (all.length) { closeSheet(); animate(all, []); } else showPicker(); }

  // ---------------------------------------------------------------- server
  async function api(path, init) {
    let r;
    try { r = await fetch(path, Object.assign({ credentials: "same-origin", cache: "no-store" }, init)); } catch (_) { throw new Error(""); }
    if (r.status === 401) { if (opts.onSession401) opts.onSession401(); throw new Error(""); }
    const j = await r.json().catch(() => null);
    if (!r.ok || !j) throw new Error((j && typeof j.error === "string" && j.error) || "");
    return j;
  }
  const oops = (err) => toast(half(err && err.message) || T("pad.oops"), "bad");
  const doodle = (word, not) => api("/api/draw/doodle?word=" + encodeURIComponent(word) + (not ? "&not=" + encodeURIComponent(not) : ""));
  // only the newest request counts (two quick taps)
  async function fetchAndShow(b, jobs) {
    const my = ++seq;
    if (b) b.classList.add("busy");
    try { const got = await Promise.all(jobs()); if (my === seq && isOpenNow) showItems(got); } catch (err) { if (my === seq) oops(err); }
    if (b) b.classList.remove("busy");
  }
  function another() {
    const all = items().slice(-3);
    if (all.length) fetchAndShow(el.btn.another, () => all.map((i) => doodle(i.word, i.id)));
  }

  function picture() {                          // all layers on white, long side SAVE_PX
    const pg = pageNow(), k = SAVE_PX / Math.max(pg.w, pg.h), L = {};
    for (const n of ["paint", "lines", "ink", "out"]) { const cv = D.createElement("canvas"); cv.width = Math.round(pg.w * k); cv.height = Math.round(pg.h * k); L[n] = { cv, ctx: cv.getContext("2d") }; }
    for (const op of doc.ops()) paintOp(L, op, k);
    drawInk(L.ink, inkOf(items()), k);
    const o = L.out.ctx;
    o.fillStyle = "#fff"; o.fillRect(0, 0, L.out.cv.width, L.out.cv.height);
    for (const n of ["paint", "lines", "ink"]) o.drawImage(L[n].cv, 0, 0);
    const url = L.out.cv.toDataURL("image/png");
    for (const c of Object.values(L)) c.cv.width = c.cv.height = 0;            // give the memory back now (iPad)
    return url;
  }
  async function save() {
    if (!canSave()) { toast(T("pad.saveOff")); return; }
    settle();
    if (isBlank()) { toast(T("pad.saveEmpty")); return; }
    if (savedBusy) return;
    const json = toJSON(), key = JSON.stringify(json);
    if (key === savedKey) { toast(T("pad.saved"), "star"); return; }            // nothing new since the last save
    savedBusy = true; el.btn.save.classList.add("busy");
    try {
      const all = items(), title = [...new Set(all.map((i) => label(i.label)).filter(Boolean))].join(lang() === "zh" ? "、" : ", ") || T("pad.mine");
      await api("/api/draw/saved", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, word: all.length ? all[0].word : "", doc: json, png: picture().split(",")[1] }) });
      savedKey = key;
      toast(T("pad.saved"), "star");
    } catch (err) { oops(err); }
    savedBusy = false; el.btn.save.classList.remove("busy");
  }

  // ---------------------------------------------------------------- sheets: picker, offer, my drawings
  function thumb(strokes) {
    let d = "";
    for (const pts of C.place(strokes || [], { x: 16, y: 16, w: 224, h: 224 })) {
      const segs = C.smooth(pts), r = (v) => Math.round(v * 10) / 10;
      segs.forEach((s, i) => { d += (i ? "" : `M${r(s.x0)} ${r(s.y0)}`) + `Q${r(s.cx)} ${r(s.cy)} ${r(s.x1)} ${r(s.y1)}`; });
    }
    const box = D.createElementNS("http://www.w3.org/2000/svg", "svg"), p = D.createElementNS("http://www.w3.org/2000/svg", "path");
    box.setAttribute("viewBox", "0 0 256 256"); box.setAttribute("class", "pad-doodle"); box.setAttribute("aria-hidden", "true");
    p.setAttribute("d", d);
    box.append(p);
    return box;
  }
  function card(pic, name, fn, cls) {           // a plain click: the list scrolls under the finger
    const b = h("button", "pad-card " + (cls || ""), pic, h("span", "pad-word", name));
    b.type = "button";
    b.addEventListener("click", () => fn(b));
    return b;
  }
  const wordCard = (w, cls) => card(thumb(w.strokes), label(w.label) || w.word, (b) => fetchAndShow(b, () => [doodle(w.word)]), cls);
  function openSheet(kind, title) {
    settle();
    sheetKind = kind;
    el.sheet.dataset.kind = kind;
    el.sheetTitle.textContent = title;
    el.chips.textContent = ""; el.chips.hidden = true;
    el.sheetBody.textContent = ""; el.sheetBody.scrollTop = 0;
    el.sheet.hidden = false;
    el.root.classList.add("pad-sheeted");
  }
  function closeSheet() {
    if (!sheetKind) return;
    sheetKind = ""; el.sheet.hidden = true; el.sheetBody.textContent = "";
    el.root.classList.remove("pad-sheeted");
  }

  async function showPicker() {
    openSheet("picker", T("pad.what"));
    el.sheet.classList.add("busy");
    try { if (!words) words = (await api("/api/draw/words")).groups || []; } catch (err) { oops(err); }
    el.sheet.classList.remove("busy");
    if (sheetKind === "picker") renderPicker();
  }
  function renderPicker() {
    el.sheetTitle.textContent = T("pad.what");
    el.chips.textContent = ""; el.sheetBody.textContent = "";
    const pill = (pic, name, fn, cls) => {
      const c = h("button", "pad-chip " + (cls || ""), pic, h("span", null, name));
      c.type = "button";
      c.addEventListener("click", () => fn(c));
      el.chips.append(c);
    };
    const pic = (icon) => html(h("span", "pad-pic"), icon);
    pill(pic(ICON.surprise), T("pad.surprise"), (b) => fetchAndShow(b, () => [doodle("*")]), "special");
    pill(pic(ICON.blank), T("pad.blank"), () => { closeSheet(); clearPage(); setTool("pen"); changed(); }, "special");
    const groups = (words || []).filter((g) => g.words && g.words.length);
    for (const g of groups) {
      const head = h("h3", "pad-group", label(g.label)), grid = h("div", "pad-cards");
      for (const w of g.words) grid.append(wordCard(w));
      el.sheetBody.append(head, grid);
      pill(thumb(g.words[0].strokes), label(g.label), () => { el.sheetBody.scrollTo({ top: head.offsetTop - el.sheetBody.offsetTop - 4, behavior: "smooth" }); });
    }
    el.chips.hidden = false;
  }
  function renderOffer(list) {
    openSheet("offer", T("pad.which"));
    const grid = h("div", "pad-cards big");
    grid.style.setProperty("--n", Math.max(1, (list || []).length));
    for (const w of list || []) grid.append(wordCard(w, "big"));
    el.sheetBody.append(grid);
  }
  async function showGallery() {
    openSheet("gallery", T("pad.gallery"));
    el.sheet.classList.add("busy");
    let list = [];
    try { list = (await api("/api/draw/saved")).items || []; } catch (err) { oops(err); }
    el.sheet.classList.remove("busy");
    if (sheetKind !== "gallery") return;
    el.sheetBody.textContent = "";
    if (!list.length) { el.sheetBody.append(h("p", "pad-none", T("pad.noSaved"))); return; }
    const grid = h("div", "pad-cards saved");
    for (const it of list) {
      const img = h("img", "pad-shot");
      img.alt = ""; img.loading = "lazy"; img.draggable = false;
      img.src = "/api/draw/saved/" + encodeURIComponent(it.id) + "/png";
      grid.append(card(img, it.title || T("pad.mine"), (b) => reopen(b, it.id), "saved"));
    }
    el.sheetBody.append(grid);
  }
  async function reopen(b, id) {
    const my = ++seq;
    b.classList.add("busy");
    try {
      const j = await api("/api/draw/saved/" + encodeURIComponent(id));
      if (my !== seq) return;
      const d = C.fromJSON(j.doc), ops = d.ops();
      settle(); closeSheet();
      // on top of the present drawing: undo leads back to it, nothing is lost
      if (!ops.length || ops[0].t !== "page") doc.push({ t: "page", page: d.page, items: [] });
      for (const o of ops) doc.push(o.t === "page" ? Object.assign({}, o, { page: d.page }) : o);
      savedKey = JSON.stringify(toJSON());
      redraw();
      setTool("fill");
    } catch (err) { if (my === seq) oops(err); }
    b.classList.remove("busy");
  }

  function toast(msg, kind) {
    clearTimeout(toastT);
    el.toast.textContent = msg; el.toast.className = "pad-toast " + (kind || ""); el.toast.hidden = false;
    toastT = setTimeout(() => { el.toast.hidden = true; }, kind === "bad" ? 4200 : 2400);
  }

  // ---------------------------------------------------------------- open, close, voice
  function moveVoice(into) {
    if (into && !voiceMarks.length) {
      (opts.voiceEls || []).filter(Boolean).forEach((v, i) => {
        const m = D.createComment("vvPad");
        v.replaceWith(m);
        (i === 0 ? el.orb : el.status).append(v);
        voiceMarks.push([m, v]);
      });
    } else if (!into) {
      for (const [m, v] of voiceMarks) if (m.parentNode) m.replaceWith(v);
      voiceMarks = [];
    }
  }
  function open(o) {
    o = o || {};
    if (!W.VVPadCore) return false;
    if (!el) build();
    if (!isOpenNow) {
      isOpenNow = true;
      el.root.hidden = false;
      D.documentElement.classList.add("vv-pad-open");
      moveVoice(true);
      if (!doc) doc = C.createDoc(freshPage());
      view.w = vis.ink.cv.width = 0;
      if (!layout()) renderAll();
      changed();
      try { el.root.focus({ preventScroll: true }); } catch (_) { /* not focusable yet */ }
      if (opts.onOpen) opts.onOpen();
    }
    if (o.picker || (o.picker !== false && opts.kids && isBlank() && !sheetKind)) showPicker();
    return true;
  }
  function close(force) {
    if (!isOpenNow || (opts.kids && force !== true)) return false;
    settle(); closeSheet();
    isOpenNow = false;
    moveVoice(false);
    el.root.hidden = true;
    D.documentElement.classList.remove("vv-pad-open");
    if (opts.onClose) opts.onClose();
    return true;
  }
  function init(o) {
    opts = Object.assign({ kids: false, canSave: () => true, voiceEls: [] }, o || {});
    if (W.VVI18n && W.VVI18n.add) W.VVI18n.add(STRINGS);
    if (el) {
      el.root.classList.toggle("pad-kids", !!opts.kids);
      if (isOpenNow) { moveVoice(false); moveVoice(true); changed(); }
      refreshTexts();
    }
    return VVPad;
  }
  function caption(txt, who) {
    if (!el) return;
    el.cap.textContent = String(txt || "").trim().slice(0, 300);
    el.cap.hidden = !el.cap.textContent;
    const wide = [...el.cap.textContent].reduce((n, c) => n + (c > "\u2e80" ? 1.9 : 1), 0);
    el.says.classList.toggle("long", wide > 62);
    el.cap.dataset.who = who || "";
  }
  function context() {
    if (!isOpenNow || !doc) return null;
    const all = items(), last = all[all.length - 1] || {};
    return { open: true, word: last.word || "", id: last.id || "", words: all.map((i) => i.word).slice(0, 8), dirty: doc.dirty(), tool, color };
  }
  // one "draw" event of a turn (contract C3)
  function apply(ev) {
    if (!ev || ev.type !== "draw") return false;
    const op = ev.op;
    if (op === "none") return true;
    if (op === "close") return close();
    if (!open({ picker: false })) return false;
    if (op === "show") showItems(ev.items, false, ev.color);
    else if (op === "add") showItems(ev.items, true, ev.color);
    else if (op === "offer") { lastSay = ev.options || []; renderOffer(lastSay); }
    else if (op === "again") replay();
    else if (op === "undo") undo();
    else if (op === "redo") redo();
    else if (op === "clear") { closeSheet(); clearPage(); }
    else if (op === "color") { picked = true; closeSheet(); setColor(ev.color); }
    else if (op === "tool") { closeSheet(); setTool(ev.tool); }
    else if (op === "size") setSize(sizeIx[sizeTool()] + (ev.delta > 0 ? 1 : -1));
    else if (op === "save") save();
    else if (op === "picker") showPicker();
    else if (op === "gallery") showGallery();
    else if (op !== "open") return false;
    else if (opts.kids && isBlank()) showPicker();
    return true;
  }

  const VVPad = { init, open, close, isOpen: () => isOpenNow, apply, context, caption, refreshTexts, STRINGS };
  W.VVPad = VVPad;
})();
