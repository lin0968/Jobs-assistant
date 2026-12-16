// Vision Voice Kids mode, page side (window.VVKids). Two halves:
//  - Kids mode itself (<body class="kids" data-child='{…}'>, rendered by the server): hides and removes the grown-up
//    interface, keeps the page on Home, shows a small lock button and the PIN pad, keeps the session alive.
//  - The parents' tab "Kids 兒童" of the settings panel (normal mode): PIN, children, start, saved drawings, voiceprint.
// The server is the real lock (it refuses everything else in Kids mode); this file only makes the page match.
// The PIN is never stored, logged or put in a URL. Pure helpers are tested in Node (tests/js/kids.test.js).
"use strict";
(function (root, factory) {
  const api = factory(root.VVI18n || (typeof require === "function" ? require("./i18n.js") : null), root);
  if (typeof module === "object" && module.exports) module.exports = api;
  else { root.VVKids = api; api.boot(); }
})(typeof self !== "undefined" ? self : this, function (I, win) {
  const PIN_MIN = 4, PIN_MAX = 8, MAX_KIDS = 6, NAME_MAX = 20;
  const PING_EVERY_MS = 4 * 60000, PING_ACTIVE_MS = 10 * 60000, PIN_IDLE_MS = 30000;
  const CLIPS = 3, CLIP_MS = 4000, TOAST_MS = 8000;
  const AVATARS = ["🐻", "🐱", "🐶", "🐰", "🦊", "🐼", "🐸", "🦁", "🐵", "🐧", "🦄", "🐳"];   // the server sends its own list

  const STRINGS = {
    // Kids mode: lock button and PIN pad
    "kids.lock": { en: "For grown-ups: leave Kids mode", zh: "給大人：離開兒童模式" },
    "kids.pin.title": { en: "For grown-ups", zh: "給大人" },
    "kids.pin.sub": { en: "Enter the parent PIN to leave Kids mode.", zh: "輸入家長密碼，離開兒童模式。" },
    "kids.pin.subPw": { en: "Enter your account password to leave Kids mode.", zh: "輸入你的帳號密碼，離開兒童模式。" },
    "kids.pin.ok": { en: "OK", zh: "確定" },
    "kids.pin.back": { en: "Delete the last digit", zh: "刪除一個數字" },
    "kids.pin.close": { en: "Back to drawing", zh: "回去畫畫" },
    "kids.pin.typed": { en: "{n} digits typed", zh: "已輸入 {n} 位數字" },
    "kids.pin.forgot": { en: "Forgot PIN?", zh: "忘記家長密碼？" },
    "kids.pin.usePin": { en: "Use the PIN", zh: "改用家長密碼" },
    "kids.pin.pw": { en: "Account password", zh: "帳號密碼" },
    "kids.pin.leave": { en: "Leave Kids mode", zh: "離開兒童模式" },
    "kids.pin.wrong": { en: "That PIN is not right. Try again.", zh: "家長密碼不對，請再試一次。" },
    "kids.pin.wrongPw": { en: "That password is not right. Try again.", zh: "帳號密碼不對，請再試一次。" },
    "kids.pin.typePw": { en: "Please type the password yourself.", zh: "請自己輸入密碼。" },
    "kids.pin.wait": { en: "Too many tries. Please wait {t}.", zh: "試太多次了，請等 {t}。" },
    "kids.pin.bye": { en: "Leaving Kids mode…", zh: "正在離開兒童模式…" },
    "kids.err.network": { en: "Could not reach the server. Try again.", zh: "連不到伺服器，請再試一次。" },
    "kids.err.generic": { en: "That did not work. Try again.", zh: "沒有成功，請再試一次。" },
    // parents' tab
    "kids.intro": { en: "Kids mode turns this app into a drawing pad for your child. Three steps:", zh: "兒童模式會把這個 App 變成孩子的畫圖板，只要三個步驟：" },
    "kids.s1": { en: "Parent PIN", zh: "家長密碼" },
    "kids.s1.why": { en: "You need it to leave Kids mode. Choose digits your child can't guess, not 1234 or a birthday.", zh: "離開兒童模式時需要它。請選孩子猜不到的數字，不要用 1234 或生日。" },
    "kids.s1.set": { en: "The PIN is set.", zh: "家長密碼已設定。" },
    "kids.s1.change": { en: "Change PIN", zh: "變更家長密碼" },
    "kids.s1.pw": { en: "Your account password", zh: "你的帳號密碼（登入用）" },
    "kids.s1.pin": { en: "New PIN (4 to 8 digits)", zh: "新的家長密碼（4 到 8 個數字）" },
    "kids.s1.pin2": { en: "The same PIN again", zh: "再輸入一次家長密碼" },
    "kids.s1.save": { en: "Save PIN", zh: "儲存家長密碼" },
    "kids.s1.saved": { en: "The new PIN is saved.", zh: "新的家長密碼已儲存。" },
    "kids.err.pw": { en: "Enter your account password.", zh: "請輸入你的帳號密碼。" },
    "kids.err.digits": { en: "The PIN can only have digits.", zh: "家長密碼只能用數字。" },
    "kids.err.pinLen": { en: "The PIN needs 4 to 8 digits.", zh: "家長密碼需要 4 到 8 個數字。" },
    "kids.err.pinEasy": { en: "That PIN is too easy to guess (like 0000 or 1234).", zh: "這個密碼太好猜了（像 0000 或 1234）。" },
    "kids.err.pinSame": { en: "The two PINs are not the same.", zh: "兩次輸入的家長密碼不一樣。" },
    "kids.s2": { en: "Children", zh: "孩子" },
    "kids.s2.first": { en: "Add your first child.", zh: "請先新增一個孩子。" },
    "kids.add": { en: "Add a child", zh: "新增孩子" },
    "kids.max": { en: "You can add up to {n} children.", zh: "最多可以新增 {n} 個孩子。" },
    "kids.name": { en: "Name", zh: "名字" },
    "kids.avatar": { en: "Picture", zh: "圖案" },
    "kids.lang": { en: "Language", zh: "語言" },
    "kids.lang.auto": { en: "Auto", zh: "自動" },
    "kids.lang.zh": { en: "Chinese", zh: "中文" },
    "kids.lang.en": { en: "English", zh: "英文" },
    "kids.langNote": { en: "For buttons and answers. Auto answers in the language your child speaks.", zh: "按鈕和回答用的語言。「自動」會用孩子說的語言回答。" },
    "kids.music": { en: "Music allowed", zh: "可以聽音樂" },
    "kids.musicNote": { en: "Your child can ask for songs from YouTube. The player itself can't be tapped.", zh: "孩子可以點播 YouTube 上的歌，但不能點按播放器。" },
    "kids.save": { en: "May save drawings", zh: "可以存畫" },
    "kids.saveNote": { en: "Only when your child asks for it. The drawings stay on this server.", zh: "孩子說要存才會存，畫只放在這台伺服器。" },
    "kids.edit": { en: "Edit", zh: "編輯" },
    "kids.editOf": { en: "Edit {name}", zh: "編輯 {name}" },
    "kids.delete": { en: "Delete", zh: "刪除" },
    "kids.deleteOf": { en: "Delete {name}", zh: "刪除 {name}" },
    "kids.deleteAsk": { en: "Delete {name} and {name}'s saved drawings? This can't be undone.", zh: "要刪除 {name} 和 {name} 存下來的畫嗎？刪除後無法復原。" },
    "kids.ok": { en: "Save", zh: "儲存" },
    "kids.cancel": { en: "Cancel", zh: "取消" },
    "kids.err.name": { en: "Enter a name.", zh: "請輸入名字。" },
    "kids.err.nameDup": { en: "This name is already used.", zh: "這個名字已經有了。" },
    "kids.s3": { en: "Start Kids mode", zh: "開始兒童模式" },
    "kids.startFor": { en: "Start for {name}", zh: "幫 {name} 開始" },
    "kids.needPin": { en: "First set the PIN in step 1.", zh: "請先完成步驟 1：設定家長密碼。" },
    "kids.needChild": { en: "First add a child in step 2.", zh: "請先完成步驟 2：新增孩子。" },
    "kids.offNote": { en: "In Kids mode there is only drawing, simple answers and (if you allow it) music. Documents, printing, office files, web search, history, memory, camera and settings are off, and the server refuses them too.",
      zh: "兒童模式裡只有畫圖、簡單的回答，以及（你允許時）音樂。文件、列印、辦公檔案、網路搜尋、對話紀錄、記憶、相機和設定都會關閉，伺服器也會拒絕。" },
    "kids.browserNote": { en: "This app can't lock the tablet itself: your child could still leave the browser. On an iPad, lock it with Guided Access (Settings → Accessibility → Guided Access, then press the top or Home button three times). On Android, use app pinning (Settings → Security → App pinning).",
      zh: "這個 App 無法鎖住平板本身，孩子還是可能離開瀏覽器。iPad 請用「引導使用模式」（設定 → 輔助使用 → 引導使用模式，再按三下頂端按鈕或主畫面按鈕）；Android 請用「螢幕固定」（設定 → 安全性 → 螢幕固定）。" },
    "kids.draw": { en: "Saved drawings", zh: "存下來的畫" },
    "kids.draw.none": { en: "{name} has no saved drawings yet.", zh: "{name} 還沒有存下來的畫。" },
    "kids.draw.open": { en: "Open the drawing: {title}", zh: "打開這張畫：{title}" },
    "kids.draw.untitled": { en: "Drawing", zh: "畫" },
    "kids.draw.deleteAsk": { en: "Delete this drawing? This can't be undone.", zh: "要刪除這張畫嗎？刪除後無法復原。" },
    "kids.close": { en: "Close", zh: "關閉" },
    "kids.voice": { en: "Know the voice (optional)", zh: "認得聲音（選用）" },
    "kids.voice.on": { en: "On: {name}'s voice can start Kids mode.", zh: "已開啟：{name} 的聲音可以開始兒童模式。" },
    "kids.voice.what": { en: "When {name} speaks, Kids mode can start by itself. Only a number pattern is stored, never the recording. It can only switch Kids mode on, never off.",
      zh: "{name} 說話時，兒童模式可以自己開始。只會儲存一組數字特徵，不會儲存錄音。它只能開啟兒童模式，不能關閉。" },
    "kids.voice.consent": { en: "I am the parent or guardian and agree.", zh: "我是家長或監護人，我同意。" },
    "kids.voice.start": { en: "Record three short clips", zh: "錄三段短短的聲音" },
    "kids.voice.next": { en: "Record clip {n} of 3", zh: "錄第 {n} 段（共 3 段）" },
    "kids.voice.say": { en: "Let {name} say it aloud:", zh: "請 {name} 大聲說：" },
    "kids.voice.rec": { en: "Recording… {s}", zh: "錄音中… {s}" },
    "kids.voice.send": { en: "Saving the number pattern…", zh: "正在儲存數字特徵…" },
    "kids.voice.saved": { en: "Saved. The recordings were not kept.", zh: "已儲存，錄音沒有留下來。" },
    "kids.voice.delete": { en: "Delete voiceprint", zh: "刪除聲紋" },
    "kids.voice.mic": { en: "The microphone could not be used.", zh: "無法使用麥克風。" },
    "kids.voice.quiet": { en: "That was too quiet. Please record it again.", zh: "聲音太小了，請再錄一次。" },
    "kids.voice.s1": { en: "Hello! I am {name} and I like to draw.", zh: "哈囉！我是{name}，我喜歡畫畫。" },
    "kids.voice.s2": { en: "I can see a big red balloon in the sky.", zh: "天空上有一顆大大的紅氣球。" },
    "kids.voice.s3": { en: "One, two, three, four, five, let's go!", zh: "一二三四五，我們出發吧！" },
  };
  if (I) I.add(STRINGS);

  // ---------------------------------------------------------------- pure helpers
  // Full-width digits (Chinese input methods) become plain ones; nothing else is changed.
  const normDigits = (s) => String(s == null ? "" : s).trim()
    .replace(/[０-９]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xfee0));
  const validPin = (p) => typeof p === "string" && p.length >= PIN_MIN && p.length <= PIN_MAX && /^[0-9]+$/.test(p);
  // 0000, 1234, 4321, 7890: the same rule as on the server (vv/kids/store.py).
  function easyPin(p) {
    const steps = new Set([...p].slice(1).map((c, i) => (Number(c) - Number(p[i]) + 10) % 10));
    return steps.size === 1 && [0, 1, 9].includes([...steps][0]);
  }

  // The PIN form of the parents' tab: "" or the i18n key of the first problem.
  function checkPinForm(password, pin, pin2) {
    const a = normDigits(pin), b = normDigits(pin2);
    if (!password) return "kids.err.pw";
    if (!/^[0-9]*$/.test(a)) return "kids.err.digits";
    if (!validPin(a)) return "kids.err.pinLen";
    if (easyPin(a)) return "kids.err.pinEasy";
    return a === b ? "" : "kids.err.pinSame";
  }

  // One key of the PIN pad -> the digits typed so far.
  function pinKey(cur, key) {
    if (/^[0-9]$/.test(key)) return cur.length < PIN_MAX ? cur + key : cur;
    if (key === "back") return cur.slice(0, -1);
    return key === "clear" ? "" : cur;
  }

  const cut = (v, n) => (typeof v === "string" ? Array.from(v).slice(0, n).join("") : "");
  const cleanName = (s) => cut(String(s == null ? "" : s).replace(/[\s　]+/g, " ").trim(), NAME_MAX).trim();
  // Name check for the child form; names must differ ("start kids mode for Emma").
  function checkName(name, others) {
    const n = cleanName(name);
    if (!n) return "kids.err.name";
    return (others || []).some((o) => cleanName(o).toLowerCase() === n.toLowerCase()) ? "kids.err.nameDup" : "";
  }

  // The body of POST /api/kids/profiles: only the given fields, only known ones (the server changes only these).
  function profileBody(p) {
    const b = {};
    if (p.id) b.id = String(p.id);
    if (p.name !== undefined) b.name = cleanName(p.name);
    if (p.avatar) b.avatar = p.avatar;
    if (p.lang !== undefined) b.lang = p.lang === "zh" || p.lang === "en" ? p.lang : "auto";
    for (const k of ["music", "save"]) if (p[k] !== undefined) b[k] = p[k] === true;
    return b;
  }

  // data-child of <body class="kids">. Damaged data still means "locked", with nothing allowed.
  function parseChild(raw) {
    let c = raw;
    if (typeof raw === "string") { try { c = JSON.parse(raw); } catch { c = null; } }
    if (!c || typeof c !== "object" || Array.isArray(c)) c = {};
    return { id: cut(c.id, 64), name: cut(c.name, 40), avatar: cut(c.avatar, 8),
      lang: c.lang === "zh" || c.lang === "en" ? c.lang : "auto", music: c.music === true, save: c.save === true };
  }

  const pingDue = (now, lastInput, lastPing) => now - lastPing >= PING_EVERY_MS && now - lastInput <= PING_ACTIVE_MS;

  // Seconds to wait after a 429 ({"retry_s"}), at least 1 and at most an hour.
  function retrySeconds(data) {
    const n = Math.ceil(Number(data && data.retry_s));
    return Number.isFinite(n) && n > 0 ? Math.min(n, 3600) : 30;
  }
  const countdown = (s) => { const n = Math.max(0, Math.ceil(s)); return `${Math.floor(n / 60)}:${String(n % 60).padStart(2, "0")}`; };

  // What the answer to POST /api/kids/leave means for the PIN pad.
  function leaveResult(status) {
    if (status >= 200 && status < 300) return "ok";
    return { 401: "login", 403: "wrong", 429: "wait" }[status] || "error";
  }

  const isHomeHash = (hash) => /^#?\/?(home\/?)?$/i.test(String(hash || ""));
  // Browser and app shortcuts that lead out of the pad: print, save page, open file, page source, mute.
  function blockedKey(e, typing) {
    const k = String(e.key || "").toLowerCase();
    if (e.ctrlKey || e.metaKey) return ["p", "s", "o", "u"].includes(k);
    return k === "m" && !typing && !e.altKey;
  }
  // In Kids mode a link may only move inside this page.
  const linkAllowed = (href) => typeof href === "string" && href.startsWith("#");

  // [Int16Array] -> Float32Array in -1…1, and its loudness (RMS)
  function joinPcm(frames) {
    const out = new Float32Array(frames.reduce((n, f) => n + f.length, 0));
    let o = 0;
    for (const f of frames) for (let i = 0; i < f.length; i++) out[o++] = f[i] / 32768;
    return out;
  }
  function loudness(pcm) {
    let s = 0;
    for (const v of pcm) s += v * v;
    return pcm.length ? Math.sqrt(s / pcm.length) : 0;
  }

  // ---------------------------------------------------------------- small page helpers
  const S = { child: null, opts: {}, inited: false, lock: null, dock: null, lastInput: 0, lastPing: 0, wait: { pin: 0, pw: 0 }, leaving: false, toast: 0 };
  const doc = () => win.document;
  const t = (k, vars, lang) => (I ? I.t(k, lang, vars) : k);
  const one = (k, vars, lang) => (I ? I.one(k, lang, vars) : k);

  // Text values become attributes, everything else (booleans, numbers) properties.
  function h(tag, attrs, ...kids) {
    const el = doc().createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "text") el.textContent = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k in el && typeof v !== "string") el[k] = v;
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const c of kids.flat()) if (c !== null && c !== undefined && c !== false) el.append(c);
    return el;
  }
  const ICONS = {
    lock: ["M7.5 11V8a4.5 4.5 0 0 1 9 0v3", "M6.5 11h11A1.5 1.5 0 0 1 19 12.5v6a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 5 18.5v-6A1.5 1.5 0 0 1 6.5 11z", "M12 14.4v2.2"],
    back: ["M9 6h10.5v12H9l-5.5-6z", "M12 9.6l4.6 4.8", "M16.6 9.6L12 14.4"],
    close: ["M6 6l12 12", "M18 6L6 18"],
    check: ["M5 12.5l4.5 4.5L19 7.5"],
    plus: ["M12 5v14", "M5 12h14"],
    play: ["M8 5.5l10.5 6.5L8 18.5z"],
    trash: ["M5 7h14", "M9.5 7V4.8h5V7", "M7 7l.9 12.2h8.2L17 7", "M10.4 10.4v5.4", "M13.6 10.4v5.4"],
    pen: ["M4.5 19.5l1-4.2L16.2 4.6l3.2 3.2L8.7 18.5z", "M13.8 7l3.2 3.2"],
    mic: ["M12 4a2.6 2.6 0 0 1 2.6 2.6v4.8a2.6 2.6 0 0 1-5.2 0V6.6A2.6 2.6 0 0 1 12 4z", "M6.8 11.4a5.2 5.2 0 0 0 10.4 0", "M12 16.8V20"],
  };
  function icon(name) {
    const NS = "http://www.w3.org/2000/svg", svg = doc().createElementNS(NS, "svg");
    for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", class: "vvk-i", "aria-hidden": "true", focusable: "false" })) svg.setAttribute(k, v);
    for (const d of ICONS[name]) { const p = doc().createElementNS(NS, "path"); p.setAttribute("d", d); svg.append(p); }
    return svg;
  }

  function toLogin() { S.leaving = true; win.location.replace("/login?expired=1"); }
  function reload() { S.leaving = true; win.location.replace("/"); }
  // -> {ok, status, data}; throws only when the server cannot be reached.
  async function api(method, path, body) {
    const opt = { method, credentials: "same-origin", cache: "no-store", headers: {} };
    if (body instanceof win.FormData) opt.body = body;
    else if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
    const r = await win.fetch(path, opt);
    let data = {};
    try { data = (await r.json()) || {}; } catch { /* no JSON body */ }
    return { ok: r.ok, status: r.status, data };
  }
  const errorText = (r, lang) => (r.status === 429 ? one("kids.pin.wait", { t: countdown(retrySeconds(r.data)) }, lang)
    : (typeof r.data.error === "string" && r.data.error) || one("kids.err.generic", null, lang));

  // Other tabs of this browser share the session: they reload when Kids mode starts or ends (one channel object per
  // page, so a page does not hear itself).
  let channel = null;
  function listenTabs() {
    if (channel || typeof win.BroadcastChannel !== "function") return;
    try { channel = new win.BroadcastChannel("vv-kids"); channel.onmessage = () => { if (!S.leaving) reload(); }; } catch { channel = null; }
  }
  function changed() {   // the mode has changed on the server: every tab shows the page that fits
    S.leaving = true;
    try { if (channel) channel.postMessage("changed"); } catch { /* closed */ }
    reload();
  }

  // ---------------------------------------------------------------- start (runs when this file loads, before app.js)
  function boot() {
    const d = win.document;
    if (!d) return;
    if (!d.body) { d.addEventListener("DOMContentLoaded", boot, { once: true }); return; }
    if (d.body.classList.contains("kids")) S.child = parseChild(d.body.getAttribute("data-child") || "");
    listenTabs();
    win.addEventListener("pageshow", (e) => { if (e.persisted) verify(true); });
    d.addEventListener("visibilitychange", () => { if (!d.hidden) verify(false); });
    if (S.child) lockDown();
  }
  // A page brought back by the Back button, or a tab that a tablet had frozen (it misses the channel's message), may be
  // from before Kids mode started or ended: ask the server which page fits.
  async function verify(back) {
    if (S.leaving) return;
    let r;
    try { r = await api("GET", "/api/kids"); } catch { return; }   // offline: the server still refuses everything else
    if (S.leaving) return;
    if (r.status === 401) { if (back || S.child) toLogin(); }      // else app.js deals with the end of the session
    else if (r.ok && !!r.data.active !== !!S.child) reload();
    else if (r.ok && S.child) Object.assign(S.child, parseChild(r.data.active));
  }

  // Start Kids mode for a child (voice command through app.js, or the button in the parents' tab; `el` shows a problem).
  async function enter(profile, el) {
    if (S.child || S.leaving) return false;
    const show = (text) => { if (el) tell(el, text); else toast(text); };
    let r;
    try { r = await api("POST", "/api/kids/enter", { profile }); } catch { show(one("kids.err.network")); return false; }
    if (r.status === 401) { toLogin(); return false; }
    if (r.ok || (r.status === 403 && r.data.kids)) { changed(); return true; }   // 403: already on, started in another tab
    show(errorText(r));
    return false;
  }
  function toast(text) {
    win.clearTimeout(S.toast);
    let el = doc().getElementById("vvKidsToast");
    if (!el) { el = h("p", { id: "vvKidsToast", class: "vvk-toast", role: "alert" }); doc().body.append(el); }
    el.textContent = text;
    S.toast = win.setTimeout(() => el.remove(), TOAST_MS);
  }

  // ---------------------------------------------------------------- Kids mode: the locked page
  // Removed once app.js has bound them. The header and #log stay in the page (hidden by kids.css): app.js writes there.
  const REMOVE = ["#sectionsBtn", "#camToggle", "#photoBtn", "#upload", "#settingsBtn", "#logout", "#viewer", "#textForm", "#reset",
    "#sectionsRoot", "#settings", "footer.privacy"];
  const INERT = ["header.top", "#chatPanel", "#sectionsRoot", "#viewer", "footer.privacy"];

  function lockDown() {
    const d = doc(), on = (ev, fn) => win.addEventListener(ev, fn, true);
    const typing = () => /^(INPUT|TEXTAREA|SELECT)$/.test((d.activeElement && d.activeElement.tagName) || "");
    const stop = (e) => { e.preventDefault(); e.stopImmediatePropagation(); };
    const home = () => { if (!isHomeHash(win.location.hash)) win.history.replaceState(null, "", `${win.location.pathname}${win.location.search}#/`); };
    home();
    on("hashchange", (e) => { if (!isHomeHash(win.location.hash)) { e.stopImmediatePropagation(); home(); } });
    on("keydown", (e) => { if (blockedKey(e, typing())) stop(e); });
    for (const ev of ["dragstart", "dragenter", "dragover", "drop"]) on(ev, stop);
    on("contextmenu", (e) => { if (!typing()) e.preventDefault(); });
    on("click", (e) => {
      const a = e.target && e.target.closest && e.target.closest("a[href]");
      if (a && !linkAllowed(a.getAttribute("href"))) stop(e);
    });
    win.open = () => null;
    noCamera();
    for (const sel of INERT) for (const el of d.querySelectorAll(sel)) { el.inert = true; el.setAttribute("aria-hidden", "true"); }
    S.lastInput = S.lastPing = Date.now();
    for (const ev of ["pointerdown", "keydown"]) on(ev, () => { S.lastInput = Date.now(); });
    win.setInterval(ping, 30000);
    S.lock = h("button", { type: "button", id: "vvKidsLock", class: "vvk-lock", onclick: () => askPin() }, icon("lock"));
    d.body.append(S.lock);
    refreshTexts();
    watchMusic();
    // app.js calls init(); should it ever fail to, the page is still stripped.
    win.addEventListener("load", () => win.setTimeout(() => init({}), 0));
  }

  // The camera is off in Kids mode, also when the parent's own settings have it on.
  function noCamera() {
    const md = win.navigator.mediaDevices;
    if (!md || !md.getUserMedia) return;
    const real = md.getUserMedia.bind(md);
    try {
      md.getUserMedia = (c) => (c && c.video ? Promise.reject(new win.DOMException("off in Kids mode", "NotAllowedError")) : real(c));
    } catch { /* read-only: app.js does not start the camera in Kids mode */ }
  }

  function init(opts) {
    if (opts && Object.keys(opts).length) S.opts = opts;
    if (!S.child || S.inited) return S.child;
    S.inited = true;
    if (I && S.child.lang !== "auto") {   // the child's language, without touching the parent's saved setting
      const L = S.child.lang;
      I.setLang(L);
      I.onChange((l) => { if (l !== L) I.setLang(L); });
    }
    if (I) I.onChange(refreshTexts);
    refreshTexts();
    win.setTimeout(() => { for (const sel of REMOVE) for (const el of doc().querySelectorAll(sel)) el.remove(); }, 0);
    return S.child;
  }

  async function ping() {
    const now = Date.now();
    if (S.leaving || !pingDue(now, S.lastInput, S.lastPing)) return;
    S.lastPing = now;
    let r;
    try { r = await api("GET", "/api/kids"); } catch { return; }
    if (r.status === 401) { toLogin(); return; }
    if (!r.ok) return;
    if (!r.data.active) { reload(); return; }                // Kids mode was ended elsewhere
    Object.assign(S.child, parseChild(r.data.active));       // the parent may have changed a permission
  }

  function refreshTexts() {
    if (S.lock) { S.lock.setAttribute("aria-label", t("kids.lock")); S.lock.title = t("kids.lock"); }
    if (pad.dlg) pad.texts();
  }

  // Songs: app.js puts the card into the conversation, which is hidden in Kids mode. Move it, before it plays, into a
  // small player in a corner (the card keeps its own pause / next / stop buttons; kids.css removes the links).
  function watchMusic() {
    const log = doc().getElementById("log");
    if (!log || !win.MutationObserver) return;
    const stopSong = () => { const b = S.dock && S.dock.querySelector(".mc-stop"); if (b) b.click(); };
    new win.MutationObserver(() => {
      for (const card of log.querySelectorAll(".music-card")) {
        if (card.dataset.status !== "ok") { card.remove(); continue; }   // "no results": only a link to YouTube; the spoken line says it
        stopSong();
        if (!S.dock) { S.dock = h("div", { id: "vvKidsMusic", class: "vvk-music" }); doc().body.append(S.dock); }
        S.dock.replaceChildren(card, h("button", { type: "button", class: "vvk-x", "aria-label": t("kids.close"), onclick: () => {
          stopSong();
          S.dock.remove(); S.dock = null;
        } }, icon("close")));
      }
    }).observe(log, { childList: true, subtree: true });
  }

  // ---------------------------------------------------------------- the PIN pad
  const pad = { dlg: null, digits: "", mode: "pin", busy: false, idle: 0, tick: 0 };

  function askPin() {
    if (!S.child || S.leaving) return;
    if (!pad.dlg) buildPad();
    if (pad.dlg.open) return;
    setMode("pin"); say("");
    pad.dlg.showModal();
    pad.dlg.focus();
    lockKeys(); stillHere(); countTick();
  }
  function closePad() {
    win.clearTimeout(pad.idle); win.clearTimeout(pad.tick);
    pad.digits = ""; pad.pw.value = "";
    if (pad.dlg.open) pad.dlg.close();
  }
  function stillHere() { win.clearTimeout(pad.idle); pad.idle = win.setTimeout(() => { if (pad.busy) stillHere(); else closePad(); }, PIN_IDLE_MS); }

  function buildPad() {
    pad.title = h("h2", { id: "vvkPinT" });
    pad.sub = h("p", { class: "vvk-pin-sub" });
    pad.dots = h("div", { class: "vvk-dots", role: "img" }, Array.from({ length: PIN_MAX }, () => h("i")));
    pad.msg = h("p", { class: "vvk-pin-msg", role: "alert" });
    pad.keys = {};
    const key = (k, cls, label) => (pad.keys[k] = h("button", { type: "button", class: `vvk-key ${cls}`, "data-key": k, onclick: () => press(k) }, label));
    pad.grid = h("div", { class: "vvk-keys" }, ["1", "2", "3", "4", "5", "6", "7", "8", "9"].map((n) => key(n, "", n)),
      key("back", "vvk-key-back", icon("back")), key("0", "", "0"), key("ok", "vvk-key-ok", ""));
    pad.pw = h("input", { type: "password", id: "vvkPw", autocomplete: "one-time-code", maxLength: 200 });   // no saved password, no "strong password" on iPad
    pad.pwL = h("label", { for: "vvkPw" });
    pad.pwOk = h("button", { type: "submit", class: "primary vvk-tap" });
    pad.form = h("form", { class: "vvk-pw", noValidate: true, onsubmit: (e) => { e.preventDefault(); press("ok"); } }, pad.pwL, pad.pw, pad.pwOk);
    pad.swap = h("button", { type: "button", class: "vvk-link", onclick: () => { setMode(pad.mode === "pin" ? "pw" : "pin"); say(""); lockKeys(); countTick(); if (pad.mode === "pw") pad.pw.focus(); } });
    pad.x = h("button", { type: "button", class: "vvk-x", onclick: closePad }, icon("close"));
    pad.card = h("div", { class: "vvk-pin-card" }, pad.x, pad.title, pad.sub, pad.dots, pad.msg, pad.grid, pad.form, pad.swap);
    pad.dlg = h("dialog", { id: "vvKidsPin", class: "vvk-pin", tabIndex: -1, "aria-labelledby": "vvkPinT" }, pad.card);
    pad.dlg.addEventListener("close", closePad);
    for (const ev of ["pointerdown", "input"]) pad.dlg.addEventListener(ev, stillHere);
    pad.dlg.addEventListener("click", (e) => { if (e.target === pad.dlg) closePad(); });   // a tap beside the card
    pad.dlg.addEventListener("keydown", (e) => {
      stillHere();
      e.stopPropagation();
      if (pad.mode !== "pin" || e.ctrlKey || e.metaKey || e.altKey) return;
      const k = normDigits(e.key), b = e.target.closest && e.target.closest("button");
      if (/^[0-9]$/.test(k)) press(k);
      else if (e.key === "Backspace" || e.key === "Delete") press("back");
      else if (e.key === "Enter" && (!b || /^[0-9]$/.test(b.dataset.key || ""))) press("ok");
      else return;
      e.preventDefault();
    });
    pad.card.addEventListener("animationend", () => pad.card.classList.remove("vvk-shake"));
    doc().body.append(pad.dlg);
    pad.texts = () => {
      pad.title.textContent = t("kids.pin.title");
      pad.sub.textContent = one(pad.mode === "pin" ? "kids.pin.sub" : "kids.pin.subPw");
      pad.keys.ok.textContent = one("kids.pin.ok"); pad.keys.back.setAttribute("aria-label", t("kids.pin.back"));
      pad.pwL.textContent = t("kids.pin.pw"); pad.pwOk.textContent = t("kids.pin.leave");
      pad.swap.textContent = t(pad.mode === "pin" ? "kids.pin.forgot" : "kids.pin.usePin");
      pad.x.setAttribute("aria-label", t("kids.pin.close"));
      showDots();
    };
  }

  function setMode(m) {
    pad.mode = m; pad.digits = ""; pad.pw.value = "";
    pad.dlg.dataset.mode = m;
    pad.texts();
  }
  function showDots() {
    [...pad.dots.children].forEach((d, i) => { d.classList.toggle("on", i < pad.digits.length); d.hidden = i >= Math.max(PIN_MIN, pad.digits.length); });
    pad.dots.setAttribute("aria-label", one("kids.pin.typed", { n: pad.digits.length }));
    pad.keys.ok.disabled = pad.busy || waiting() || pad.digits.length < PIN_MIN;
  }
  function say(text, state) { pad.msg.textContent = text; pad.msg.dataset.state = state || ""; }
  const waiting = () => S.wait[pad.mode] > Date.now();   // the server counts PIN and password tries apart: a PIN wait leaves the password usable
  function lockKeys() {
    const off = pad.busy || waiting();
    for (const b of Object.values(pad.keys)) b.disabled = off;
    pad.pw.disabled = pad.pwOk.disabled = off;
    showDots();
  }
  function shake() { pad.card.classList.remove("vvk-shake"); void pad.card.offsetWidth; pad.card.classList.add("vvk-shake"); }

  function press(k) {
    if (pad.busy || waiting()) return;
    if (k !== "ok") { pad.digits = pinKey(pad.digits, k); say(""); showDots(); return; }
    if (pad.mode === "pin") { if (pad.digits.length >= PIN_MIN) leave({ pin: pad.digits }); return; }
    let filled = false;   // a password that the browser filled in does not prove that a grown-up is here
    for (const sel of [":autofill", ":-webkit-autofill"]) { try { filled = filled || pad.pw.matches(sel); } catch { /* unknown selector */ } }
    if (filled) { pad.pw.value = ""; say(one("kids.pin.typePw"), "err"); pad.pw.focus(); return; }
    if (pad.pw.value) leave({ password: pad.pw.value });
  }

  async function leave(body) {
    pad.busy = true; lockKeys();
    let res, data = {};
    try { const r = await api("POST", "/api/kids/leave", body); res = leaveResult(r.status); data = r.data; } catch { res = "network"; }
    pad.digits = ""; pad.pw.value = "";
    if (res === "ok") {   // the keys stay off until the page is gone
      say(t("kids.pin.bye"), "ok"); showDots();
      S.leaving = true;
      try { if (S.opts.onLeave) S.opts.onLeave(); } catch (e) { win.console.error(e); }
      changed();
      return;
    }
    if (res === "login") { toLogin(); return; }
    pad.busy = false;
    if (res === "wait") S.wait[pad.mode] = Date.now() + retrySeconds(data) * 1000;
    lockKeys();
    if (res === "wrong" || res === "wait") shake();
    if (res === "wait") { countTick(); pad.dlg.focus(); return; }
    say(one(res === "wrong" ? (body.pin ? "kids.pin.wrong" : "kids.pin.wrongPw") : res === "network" ? "kids.err.network" : "kids.err.generic"), "err");
    if (pad.mode === "pw") pad.pw.focus(); else pad.dlg.focus();
  }
  // "Please wait 0:29", updated until the time is over; then the keys work again.
  function countTick() {
    win.clearTimeout(pad.tick);
    if (!pad.dlg.open || !S.wait[pad.mode]) return;
    const left = (S.wait[pad.mode] - Date.now()) / 1000;
    if (left <= 0) { S.wait[pad.mode] = 0; say(""); lockKeys(); if (pad.mode === "pw") pad.pw.focus(); stillHere(); return; }
    const text = one("kids.pin.wait", { t: countdown(left) });
    if (pad.msg.textContent !== text) say(text, "wait");
    pad.tick = win.setTimeout(countTick, 250);
  }

  // ---------------------------------------------------------------- the parents' tab (normal mode)
  const P = { el: null, L: "en", root: null, st: null, pinForm: false, edit: null, del: "", drawOf: "", rec: null };
  const T = (k, vars) => one(k, vars, P.L);

  // Called by panel.js each time the tab is shown and after a language change. A form that is being filled in stays.
  function mountPanel(el, lang) {
    if (!el || S.child) return;
    const L = (typeof lang === "function" ? lang() : lang) || (I ? I.getLang() : "en");
    if (P.el !== el || P.L !== L || !P.root || !el.contains(P.root)) {
      stopRec();
      Object.assign(P, { el, L, pinForm: false, edit: null, del: "" });
      const step = (n, key, id) => {
        const body = h("div", { class: "vvk-body" }), num = h("span", { class: "vvk-num", "aria-hidden": "true" }, n ? String(n) : icon("pen"));
        P[id] = body; P[`${id}Num`] = num;
        return h("section", { class: "vvp-group vvk-step", id: `vvk-${id}`, "aria-labelledby": `vvk-${id}H` },
          h("h3", { id: `vvk-${id}H` }, num, h("span", { text: T(key) })), body);
      };
      P.status = h("p", { class: "vvp-status", role: "status" });
      P.root = h("div", { class: "vvk", hidden: !P.st }, h("p", { class: "vvk-intro", text: T("kids.intro") }),
        step(1, "kids.s1", "pin"), step(2, "kids.s2", "kids"), step(3, "kids.s3", "start"), step(0, "kids.draw", "draw"));
      el.replaceChildren(P.status, P.root);
      if (P.st) renderAll();
    }
    refresh();
  }

  const note = (text) => h("p", { class: "note", text });
  function tell(el, text, ok) { el.textContent = text || ""; el.dataset.state = text ? (ok ? "ok" : "err") : ""; }
  const okLine = (key) => h("p", { class: "vvp-status", role: "status", "data-state": "ok", text: T(key) });
  // A request of this tab: the parsed answer, or null after showing the problem in `el`.
  async function ask(el, method, path, body) {
    let r;
    try { r = await api(method, path, body); } catch { tell(el, T("kids.err.network")); return null; }
    if (r.status === 401) { toLogin(); return null; }
    if (r.status === 403 && r.data.kids) { reload(); return null; }   // Kids mode was started in another tab
    if (r.ok) return r.data;
    tell(el, errorText(r, P.L));
    return null;
  }

  // force: also rebuild the list of children (a form there has just been saved)
  async function refresh(force) {
    const root = P.root, d = await ask(P.status, "GET", "/api/kids");
    if (!d || root !== P.root) return;
    if (d.active) { reload(); return; }
    tell(P.status, "");
    const st = { pin_set: !!d.pin_set, voice: !!d.voice_available, profiles: Array.isArray(d.profiles) ? d.profiles : [],
      avatars: Array.isArray(d.avatars) && d.avatars.length ? d.avatars : AVATARS, max: Number(d.max_profiles) || MAX_KIDS };
    const same = P.st && JSON.stringify(P.st) === JSON.stringify(st);
    P.st = st; P.root.hidden = false;
    if (!same || force || !P.pin.childElementCount) renderAll(force);
    else loadDrawings();
  }
  function renderAll(force) { renderPin(); renderKids(force); renderStart(); renderDrawings(); }
  const setDone = (num, n, done) => { num.classList.toggle("done", done); num.replaceChildren(done ? icon("check") : String(n)); };

  // ---- step 1: PIN
  function renderPin() {
    setDone(P.pinNum, 1, P.st.pin_set);
    if (P.st.pin_set && !P.pinForm) {
      P.pin.replaceChildren(h("div", { class: "vvk-line" }, h("span", { class: "vvk-ok", text: T("kids.s1.set") }),
        h("button", { type: "button", id: "vvkPinChange", class: "vvk-tap", text: T("kids.s1.change"), onclick: () => { P.pinForm = true; renderPin(); P.pin.querySelector("input").focus(); } })));
      return;
    }
    if (P.pin.querySelector("form")) return;   // being filled in
    const field = (id, key, attrs) => {
      const inp = h("input", { id, maxLength: 200, ...attrs });
      return [inp, h("label", { class: "vvp-field", for: id }, h("span", { text: T(key) }), inp)];
    };
    const [pw, pwF] = field("vvkAccPw", "kids.s1.pw", { type: "password", autocomplete: "current-password" });
    // Text fields shown as dots: with a password field the browser would offer to save the PIN as the account password.
    const dots = { type: "text", inputmode: "numeric", autocomplete: "off", spellcheck: "false", class: "vvk-secret" };
    const [pin, pinF] = field("vvkPin1", "kids.s1.pin", dots), [pin2, pin2F] = field("vvkPin2", "kids.s1.pin2", dots);
    const msg = h("p", { class: "vvp-status", role: "status" });
    const ok = h("button", { type: "submit", class: "primary vvk-tap", text: T("kids.s1.save") });
    const form = h("form", { id: "vvkPinForm", class: "vvk-form", noValidate: true, autocomplete: "off" },
      note(T("kids.s1.why")), pwF, h("div", { class: "vvk-two" }, pinF, pin2F),
      h("div", { class: "vvk-line" }, ok, P.st.pin_set && h("button", { type: "button", class: "vvk-tap", text: T("kids.cancel"), onclick: () => { P.pinForm = false; renderPin(); } })), msg);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const bad = checkPinForm(pw.value, pin.value, pin2.value);
      if (bad) { tell(msg, T(bad)); (bad === "kids.err.pw" ? pw : bad === "kids.err.pinSame" ? pin2 : pin).focus(); return; }
      ok.disabled = true;
      const r = await ask(msg, "POST", "/api/kids/pin", { password: pw.value, pin: normDigits(pin.value) });
      ok.disabled = false;
      if (!r) return;
      pw.value = pin.value = pin2.value = "";
      P.st.pin_set = true; P.pinForm = false;
      renderPin(); renderStart();
      P.pin.append(okLine("kids.s1.saved"));
    });
    P.pin.replaceChildren(form);
  }

  // ---- step 2: children
  const avatar = (p) => h("span", { class: "vvk-ava", "aria-hidden": "true", text: p.avatar || AVATARS[0] });
  function renderKids(force) {
    const list = P.st.profiles;
    setDone(P.kidsNum, 2, list.length > 0);
    if (!force && (P.rec || (P.edit && P.kids.querySelector("form")))) return;   // a child is being edited or recorded
    if (!list.length && !P.edit) P.edit = {};
    const out = list.length ? list.map((p) => (P.edit && P.edit.id === p.id ? editor(p) : kidCard(p))) : [note(T("kids.s2.first"))];
    if (P.edit && !P.edit.id) out.push(editor({}));
    else if (list.length < P.st.max) out.push(h("button", { type: "button", id: "vvkAdd", class: "vvk-add", onclick: () => openEditor({}) }, icon("plus"), T("kids.add")));
    else out.push(note(T("kids.max", { n: P.st.max })));
    P.kids.replaceChildren(...out);
  }
  function openEditor(p) {
    stopRec();
    P.edit = p; P.del = ""; renderKids(true);
    const n = p && P.kids.querySelector("form input"); if (n) n.focus();
  }

  function toggle(p, name, msg) {
    const inp = h("input", { type: "checkbox", role: "switch", checked: !!p[name], "data-perm": name });
    inp.addEventListener("change", async () => {
      const want = inp.checked;
      inp.disabled = true;
      const r = await ask(msg, "POST", "/api/kids/profiles", profileBody({ id: p.id, [name]: want }));
      inp.disabled = false;
      if (r) { p[name] = want; tell(msg, ""); } else inp.checked = !want;
    });
    return h("label", { class: "vvk-switch" }, h("span", { class: "vvk-swt" }, h("b", { text: T(`kids.${name}`) }), h("small", { text: T(`kids.${name}Note`) })),
      inp, h("span", { class: "vvk-track", "aria-hidden": "true" }));
  }

  // A child's drawings go with the child: afterwards nobody could see or delete them.
  async function deleteDrawings(child, msg) {
    const url = (id) => `/api/draw/saved${id ? `/${encodeURIComponent(id)}` : ""}?child=${encodeURIComponent(child)}`;
    let r;
    try { r = await api("GET", url()); } catch { tell(msg, T("kids.err.network")); return false; }
    if (!r.ok && r.status !== 404) { tell(msg, errorText(r, P.L)); return false; }
    for (const it of (r.ok && r.data.items) || []) if (!(await ask(msg, "DELETE", url(it.id)))) return false;
    return true;
  }

  function kidCard(p) {
    const msg = h("p", { class: "vvp-status", role: "status" });
    const head = h("div", { class: "vvk-head" }, avatar(p), h("span", { class: "vvk-who" }, h("b", { text: p.name }),
      h("small", { text: `${T("kids.lang")}: ${T(`kids.lang.${p.lang === "zh" || p.lang === "en" ? p.lang : "auto"}`)}` })));
    const card = h("div", { class: "vvk-kid", "data-kid": p.id }, head);
    if (P.del === p.id) {
      card.append(h("div", { class: "vvk-confirm" }, h("p", { text: T("kids.deleteAsk", { name: p.name }) }),
        h("div", { class: "vvk-line" },
          h("button", { type: "button", class: "vvk-danger vvk-tap", "data-act": "delete-yes", text: T("kids.delete"), onclick: async (e) => {
            const b = e.currentTarget; b.disabled = true;
            const r = (await deleteDrawings(p.id, msg)) && (await ask(msg, "POST", "/api/kids/profiles/delete", { id: p.id }));
            b.disabled = false;
            if (r) { P.del = ""; refresh(true); }
          } }),
          h("button", { type: "button", class: "vvk-tap", "data-act": "delete-no", text: T("kids.cancel"), onclick: () => { P.del = ""; renderKids(true); } })), msg));
      return card;
    }
    const round = (act, name, key, fn) => h("button", { type: "button", class: "vvk-round", "data-act": act, "aria-label": T(key, { name: p.name }), title: T(`kids.${act}`), onclick: fn }, icon(name));
    head.append(round("edit", "pen", "kids.editOf", () => openEditor(p)), round("delete", "trash", "kids.deleteOf", () => {
      stopRec();
      P.del = p.id; P.edit = null; renderKids(true);
      const b = P.kids.querySelector('[data-act="delete-no"]'); if (b) b.focus();
    }));
    card.append(toggle(p, "music", msg), toggle(p, "save", msg), ...(P.st.voice ? [voiceBox(p)] : []), msg);
    return card;
  }

  function editor(p) {
    const id = p.id || "new", msg = h("p", { class: "vvp-status", role: "status" });
    const name = h("input", { type: "text", id: `vvkName-${id}`, maxLength: NAME_MAX, value: p.name || "", autocomplete: "off" });
    const radios = (group, items, cur, cls) => h("div", { class: cls, role: "radiogroup", "aria-label": T(`kids.${group}`) }, items.map(([v, label]) =>
      h("label", {}, h("input", { type: "radio", name: `vvk-${group}`, value: v, checked: v === cur, "aria-label": label }), h("span", { text: label }))));
    const taken = new Set(P.st.profiles.map((x) => x.avatar));
    const ava = p.avatar || P.st.avatars.find((a) => !taken.has(a)) || P.st.avatars[0];
    const ok = h("button", { type: "submit", class: "primary vvk-tap", text: T("kids.ok") });
    const form = h("form", { class: "vvk-kid vvk-form", noValidate: true, "data-kid": id },
      h("label", { class: "vvp-field", for: name.id }, h("span", { text: T("kids.name") }), name),
      h("div", { class: "vvp-field" }, h("span", { text: T("kids.avatar") }), radios("avatar", P.st.avatars.map((a) => [a, a]), ava, "vvk-avas")),
      h("div", { class: "vvp-field" }, h("span", { text: T("kids.lang") }), radios("lang", ["auto", "zh", "en"].map((l) => [l, T(`kids.lang.${l}`)]), p.lang || "auto", "seg vvk-seg"), h("small", { class: "note", text: T("kids.langNote") })),
      h("div", { class: "vvk-line" }, ok, P.st.profiles.length > 0 && h("button", { type: "button", class: "vvk-tap", text: T("kids.cancel"), onclick: () => openEditor(null) })), msg);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const bad = checkName(name.value, P.st.profiles.filter((x) => x.id !== p.id).map((x) => x.name));
      if (bad) { tell(msg, T(bad)); name.focus(); return; }
      const val = (g) => (form.querySelector(`input[name="vvk-${g}"]:checked`) || {}).value;
      ok.disabled = true;
      const r = await ask(msg, "POST", "/api/kids/profiles", profileBody({ id: p.id, name: name.value, avatar: val("avatar"), lang: val("lang") }));
      ok.disabled = false;
      if (r) { P.edit = null; refresh(true); }
    });
    return form;
  }

  // ---- step 3: start
  function renderStart() {
    const list = P.st.profiles, ready = P.st.pin_set && list.length > 0, msg = h("p", { class: "vvp-status", role: "status" });
    P.startNum.classList.toggle("ready", ready);
    P.start.replaceChildren(...(ready ? [] : [h("p", { class: "vvk-need", text: T(P.st.pin_set ? "kids.needChild" : "kids.needPin") })]),
      ...list.map((p) => h("button", { type: "button", class: "primary vvk-start", "data-start": p.id, disabled: !ready, onclick: async (e) => {
        const b = e.currentTarget; b.disabled = true;
        if (!(await enter(p.id, msg))) b.disabled = false;
      } }, avatar(p), h("span", { text: T("kids.startFor", { name: p.name }) }), icon("play"))),
      msg, note(T("kids.offNote")), note(T("kids.browserNote")));
  }

  // ---- saved drawings of a child
  function renderDrawings() {
    const list = P.st.profiles;
    P.root.querySelector("#vvk-draw").hidden = !list.length;
    if (!list.length) return;
    if (!list.some((p) => p.id === P.drawOf)) P.drawOf = list[0].id;
    P.grid = h("div", { class: "vvk-grid" });
    P.drawMsg = h("p", { class: "vvp-status", role: "status" });
    P.draw.replaceChildren(...(list.length > 1 ? [h("div", { class: "seg vvk-seg", role: "radiogroup", "aria-label": T("kids.draw") }, list.map((p) =>
      h("label", {}, h("input", { type: "radio", name: "vvk-drawOf", value: p.id, checked: p.id === P.drawOf, onchange: () => { P.drawOf = p.id; loadDrawings(); } }),
        h("span", { text: `${p.avatar || ""} ${p.name}`.trim() }))))] : []), P.grid, P.drawMsg);
    loadDrawings();
  }
  const drawUrl = (id, what) => `/api/draw/saved/${encodeURIComponent(id)}${what || ""}?child=${encodeURIComponent(P.drawOf)}`;
  function whenText(v) {
    const d = new Date(typeof v === "number" ? (v < 1e12 ? v * 1000 : v) : v);
    return isNaN(d.getTime()) ? "" : d.toLocaleDateString({ zh: "zh-TW", es: "es", hi: "hi" }[P.L] || "en-GB", { year: "numeric", month: "short", day: "numeric" });
  }
  async function loadDrawings() {
    const child = P.drawOf, grid = P.grid, p = P.st.profiles.find((x) => x.id === child);
    if (!grid || !p) return;
    const d = await ask(P.drawMsg, "GET", `/api/draw/saved?child=${encodeURIComponent(child)}`);
    if (!d || child !== P.drawOf || grid !== P.grid) return;
    tell(P.drawMsg, "");
    const items = Array.isArray(d.items) ? d.items : [];
    grid.replaceChildren(...(items.length ? items.map((it) => {
      const title = it.title || T("kids.draw.untitled");
      return h("button", { type: "button", class: "vvk-thumb", "data-drawing": it.id, "aria-label": T("kids.draw.open", { title }), onclick: () => viewDrawing(it, title) },
        h("img", { src: drawUrl(it.id, "/png"), alt: "", loading: "lazy", decoding: "async" }), h("b", { text: title }), h("small", { text: whenText(it.created) }));
    }) : [note(T("kids.draw.none", { name: p.name }))]));
  }
  function viewDrawing(it, title) {
    const msg = h("p", { class: "vvp-status", role: "status" }), bar = h("div", { class: "vvk-line" });
    const dlg = h("dialog", { class: "vvk-view", "aria-label": title },
      h("div", { class: "vvk-view-card" }, h("div", { class: "vvk-view-head" }, h("b", { text: title }), h("small", { class: "note", text: whenText(it.created) }),
        h("button", { type: "button", class: "vvk-round", "aria-label": T("kids.close"), onclick: () => dlg.close() }, icon("close"))),
      h("img", { src: drawUrl(it.id, "/png"), alt: title }), bar, msg));
    const normal = () => bar.replaceChildren(h("button", { type: "button", class: "vvk-tap", "data-act": "delete", onclick: sure }, icon("trash"), T("kids.delete")));
    const sure = () => bar.replaceChildren(h("span", { text: T("kids.draw.deleteAsk") }),
      h("button", { type: "button", class: "vvk-danger vvk-tap", "data-act": "delete-yes", text: T("kids.delete"), onclick: async () => { if (await ask(msg, "DELETE", drawUrl(it.id))) { dlg.close(); loadDrawings(); } } }),
      h("button", { type: "button", class: "vvk-tap", "data-act": "delete-no", text: T("kids.cancel"), onclick: normal }));
    normal();
    dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
    dlg.addEventListener("close", (e) => { e.stopPropagation(); dlg.remove(); });
    doc().body.append(dlg);
    dlg.showModal();
  }

  // ---- voiceprint (only when the server offers it): three short clips, 16 kHz WAV, sent once and never kept here
  function voiceBox(p) {
    const msg = h("p", { class: "vvp-status", role: "status" });
    const body = h("div", { class: "vvk-voice-body" }, note(T("kids.voice.what", { name: p.name })));
    if (p.voice) {
      body.append(h("p", { class: "vvk-ok", text: T("kids.voice.on", { name: p.name }) }),
        h("div", { class: "vvk-line" }, h("button", { type: "button", class: "vvk-tap", "data-act": "voice-delete", onclick: async () => {
          if (await ask(msg, "POST", "/api/kids/profiles/voice/delete", { id: p.id })) refresh(true);
        } }, icon("trash"), T("kids.voice.delete"))), msg);
    } else {
      const agree = h("input", { type: "checkbox", id: `vvkAgree-${p.id}` }), stage = h("div", { class: "vvk-stage" });
      const start = () => h("button", { type: "button", class: "vvk-tap", "data-act": "voice-record", disabled: !agree.checked, onclick: () => record(p, stage, msg, start) }, icon("mic"), T("kids.voice.start"));
      agree.addEventListener("change", () => { stopRec(); tell(msg, ""); stage.replaceChildren(start()); });
      stage.append(start());
      body.append(h("label", { class: "vvk-agree" }, agree, h("span", { text: T("kids.voice.consent") })), stage, msg);
    }
    return h("details", { class: "vvk-voice" }, h("summary", {}, icon("mic"), h("span", { text: T("kids.voice") }), p.voice && h("span", { class: "vvk-ok", "aria-hidden": "true" })), body);
  }

  function stopRec() {
    const r = P.rec; P.rec = null;
    if (!r) return;
    r.dead = true;
    if (r.stream) r.stream.getTracks().forEach((x) => x.stop());
    if (r.ctx) r.ctx.close().catch(() => {});
    if (r.away && win.VVSections.current() === "sections") win.VVSections.go("home");
  }
  async function record(p, stage, msg, start) {
    stopRec();
    const rec = P.rec = { clips: [], dead: false };
    // Away from Home the assistant does not listen, so it does not answer what the child says here.
    if (win.VVSections && win.VVSections.current() === "home") { rec.away = true; win.VVSections.go("sections"); }
    const fail = (key) => { stopRec(); stage.replaceChildren(start()); tell(msg, key ? T(key) : ""); };
    const dlg = stage.closest("dialog");   // settings closed: the microphone goes off
    if (dlg) dlg.addEventListener("close", (e) => { if (e.target === dlg && P.rec === rec) fail(""); }, { once: true });
    tell(msg, "");
    try {
      rec.ctx = new (win.AudioContext || win.webkitAudioContext)();   // before any await: iOS wants the tap
      const base = { audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } };
      rec.stream = await win.navigator.mediaDevices.getUserMedia(win.VVDevices ? win.VVDevices.micConstraints(base) : base);
      if (rec.dead) { rec.stream.getTracks().forEach((x) => x.stop()); return; }
      await rec.ctx.resume();
      await rec.ctx.audioWorklet.addModule("/static/wake-worklet.js");   // 16 kHz int16 frames
    } catch { if (!rec.dead) fail("kids.voice.mic"); return; }
    const next = () => {
      const n = rec.clips.length + 1;
      const b = h("button", { type: "button", class: "primary vvk-tap", "data-act": "voice-clip", onclick: () => clip(b) }, icon("mic"), T("kids.voice.next", { n }));
      stage.replaceChildren(note(T("kids.voice.say", { name: p.name })), h("p", { class: "vvk-sayit", text: T(`kids.voice.s${n}`, { name: p.name }) }),
        h("progress", { max: CLIP_MS, value: 0 }), h("div", { class: "vvk-line" }, b));
    };
    const clip = async (b) => {
      b.disabled = true; tell(msg, "");
      const bar = stage.querySelector("progress"), t0 = Date.now();
      const frames = await new Promise((done) => {
        const got = [], node = new win.AudioWorkletNode(rec.ctx, "vv-wake-tap"), src = rec.ctx.createMediaStreamSource(rec.stream);
        node.port.onmessage = (e) => got.push(new Int16Array(e.data));
        src.connect(node);
        const tick = win.setInterval(() => {
          const ms = Date.now() - t0;
          bar.value = Math.min(ms, CLIP_MS);
          b.replaceChildren(icon("mic"), T("kids.voice.rec", { s: Math.max(0, Math.ceil((CLIP_MS - ms) / 1000)) }));
          if (ms < CLIP_MS && !rec.dead) return;
          win.clearInterval(tick);
          try { src.disconnect(); node.port.onmessage = null; node.disconnect(); } catch { /* closed */ }
          done(got);
        }, 100);
      });
      if (rec.dead) return;
      const pcm = joinPcm(frames);
      if (pcm.length < 16000 || loudness(pcm) < 0.003) { next(); tell(msg, T("kids.voice.quiet")); return; }
      rec.clips.push(new win.Blob([win.VVCore.encodeWav(pcm, 16000)], { type: "audio/wav" }));
      if (rec.clips.length < CLIPS) { next(); return; }
      const fd = new win.FormData();
      fd.append("id", p.id);
      rec.clips.forEach((c, i) => fd.append(`clip${i + 1}`, c, `clip${i + 1}.wav`));
      stopRec();
      stage.replaceChildren(note(T("kids.voice.send")));
      if (!(await ask(msg, "POST", "/api/kids/profiles/voice", fd))) { stage.replaceChildren(start()); return; }
      await refresh(true);
      const box = P.kids.querySelector(`[data-kid="${win.CSS.escape(p.id)}"] .vvk-voice`);
      if (box) { box.open = true; box.querySelector(".vvk-voice-body").append(okLine("kids.voice.saved")); }
    };
    next();
  }

  return { boot, init, active: () => S.child, askPin, enter, mountPanel, STRINGS, AVATARS, PIN_MIN, PIN_MAX, MAX_KIDS, NAME_MAX, PING_EVERY_MS,
    PING_ACTIVE_MS, normDigits, validPin, easyPin, checkPinForm, pinKey, cleanName, checkName, profileBody, parseChild, pingDue, retrySeconds,
    countdown, leaveResult, isHomeHash, blockedKey, linkAllowed, joinPcm, loudness };
});
