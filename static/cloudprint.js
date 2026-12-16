// Vision Voice, printing at 7-ELEVEN (ibon), guided: the assistant prepares a PDF; the PERSON uploads it on 7-ELEVEN's
// official page, reads the pickup code (取件編號) there and enters or says it. This file draws the cards in the chat
// (consent, choose, preparing, guide, code, list, steps, delete) and reminds before a code expires.
// Loaded in the page as window.VVCloudPrint; the pure core is exported to Node for tests/js/cloudprint.test.js.
//
//  - Truth rule: never "uploaded" or "printed"; a code is only ever one the server sent; the only QR image is one the
//    user added (nothing is drawn here).
//  - This page never talks to 7-ELEVEN: their page is a plain link that the person opens.
//  - Titles, codes and other server text are only set with textContent.
"use strict";
(function (root, factory) {
  const api = factory(typeof window !== "undefined" ? window : null);
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.VVCloudPrint = api;
})(typeof self !== "undefined" ? self : this, function (win) {
  const HOUR = 3600;
  const TICK_MS = 60000;          // longest wait between two reminder checks: timers stand still while a laptop sleeps
  const ANSWER_MS = 80000;        // the server waits about 90 s for the answer to its question
  const QR_MAX = 4 * 1024 * 1024;
  const PAGES = { upload: "https://print.ibon.com.tw/ibonprinter", lookup: "https://print.ibon.com.tw/pickupSearch" };

  const STRINGS = {
    "cloudprint.brand": { en: "Print at 7-ELEVEN", zh: "到 7-ELEVEN 列印" },
    "cloudprint.untitled": { en: "Document", zh: "文件" },
    "cloudprint.preparing": { en: "Preparing “{title}”…", zh: "正在準備「{title}」…" },
    "cloudprint.page1": { en: "1 page", zh: "1 頁" },
    "cloudprint.pages": { en: "{n} pages", zh: "{n} 頁" },
    "cloudprint.copies": { en: "{n} copies", zh: "{n} 份" },
    "cloudprint.costBoth": { en: "A4 about NT${bw} black and white, NT${color} colour", zh: "A4 黑白約 NT${bw}、彩色約 NT${color}" },
    "cloudprint.costBw": { en: "A4 black and white about NT${bw}", zh: "A4 黑白約 NT${bw}" },
    "cloudprint.costColor": { en: "A4 colour about NT${color}", zh: "A4 彩色約 NT${color}" },
    "cloudprint.confidential": { en: "This looks like a private document. 7-ELEVEN keeps the file for 72 hours, and anyone who has the code can print it.", zh: "這份文件看起來有個人或機密資料。檔案會在 7-ELEVEN 保留 72 小時，知道取件編號的人都能印出來。" },
    // guide
    "cloudprint.step1": { en: "Get the file", zh: "先拿到檔案" },
    "cloudprint.download": { en: "Download PDF", zh: "下載 PDF" },
    "cloudprint.share": { en: "Share…", zh: "分享…" },
    "cloudprint.shareWait": { en: "One moment…", zh: "請稍候…" },
    "cloudprint.shareAgain": { en: "The file is ready: press Share once more.", zh: "檔案好了，請再按一次「分享」。" },
    "cloudprint.shareFail": { en: "Sharing didn't work here. Please use Download.", zh: "這裡無法分享，請改用「下載」。" },
    "cloudprint.shareHint": { en: "With Share you can also send it to the OPEN POINT app or to ibon's LINE account, instead of step 2.", zh: "也可以用「分享」傳到 OPEN POINT App 或 ibon 的 LINE 官方帳號，代替第 2 步。" },
    "cloudprint.split": { en: "The document is too large for one upload, so it has {n} parts. Upload them one by one: each part gets its own pickup code.", zh: "文件太大，無法一次上傳，所以分成 {n} 份。請一份一份上傳，每一份都有自己的取件編號。" },
    "cloudprint.compressed": { en: "The PDF was made smaller to fit 7-ELEVEN's limit.", zh: "PDF 已縮小，符合 7-ELEVEN 的大小限制。" },
    "cloudprint.step2": { en: "Upload it on 7-ELEVEN's page", zh: "到 7-ELEVEN 的網頁上傳" },
    "cloudprint.open": { en: "Open 7-ELEVEN's page", zh: "打開 7-ELEVEN 網頁" },
    "cloudprint.newTab": { en: "(new tab)", zh: "（新分頁）" },
    "cloudprint.do1": { en: "Press 「新增檔案」 (add file) and choose the PDF.", zh: "按「新增檔案」，選剛才的 PDF。" },
    "cloudprint.do2": { en: "Read the consent form 「檔案上傳及下載申請同意書」 and tick its box.", zh: "看完「檔案上傳及下載申請同意書」，把它打勾。" },
    "cloudprint.do3": { en: "Press 「確認上傳」 (confirm upload).", zh: "按「確認上傳」。" },
    "cloudprint.switchNote": { en: "The switch 「開放ibon下載權限」 is on by default: anyone who has the code can download the file at an ibon machine until it expires. Switch it off if you don't want that.", zh: "「開放ibon下載權限」預設是開啟的：到期前，知道取件編號的人都能在 ibon 機台下載這個檔案。不想開放就先關掉。" },
    "cloudprint.step3": { en: "Enter the pickup code", zh: "輸入取件編號" },
    "cloudprint.codeWhere": { en: "After the upload, 7-ELEVEN's page shows the pickup code (取件編號). It is not sent to you, so enter it here, or say “the pickup code is …”.", zh: "上傳後，7-ELEVEN 的網頁會顯示「取件編號」，不會另外通知你。請輸入在這裡，或直接說「取件碼是…」。" },
    "cloudprint.codeLabel": { en: "Pickup code", zh: "取件編號" },
    "cloudprint.codePart": { en: "Pickup code {n} of {total}", zh: "第 {n} 個取件編號（共 {total} 個）" },
    "cloudprint.codeHint": { en: "usually 10 digits", zh: "通常是 10 位數字" },
    "cloudprint.save": { en: "Save", zh: "儲存" },
    // code
    "cloudprint.codeTitle": { en: "Your 7-ELEVEN pickup code", zh: "你的 7-ELEVEN 取件編號" },
    "cloudprint.check": { en: "Please compare it with 7-ELEVEN's page: a pickup code usually has 10 digits.", zh: "請和 7-ELEVEN 網頁上的號碼核對：取件編號通常是 10 位數字。" },
    "cloudprint.checkSpoken": { en: "This is what I heard. Please compare it with 7-ELEVEN's page.", zh: "這是我聽到的號碼，請和 7-ELEVEN 網頁上的核對一下。" },
    "cloudprint.copy": { en: "Copy", zh: "複製" },
    "cloudprint.copied": { en: "Copied", zh: "已複製" },
    "cloudprint.copyFail": { en: "Copying didn't work here. Please type the code.", zh: "這裡無法複製，請直接輸入號碼。" },
    "cloudprint.change": { en: "Change", zh: "修改" },
    "cloudprint.cancel": { en: "Cancel", zh: "取消" },
    "cloudprint.valid": { en: "Valid until about {when} ({left} left)", zh: "大約到 {when} 有效（還有 {left}）" },
    "cloudprint.validMax": { en: "Valid for 72 hours after the upload: until {when} at the latest", zh: "上傳後 72 小時內有效，最晚到 {when}" },
    "cloudprint.part": { en: "Part {n} of {total}", zh: "第 {n} 份（共 {total} 份）" },
    "cloudprint.expired": { en: "This code has probably expired: 7-ELEVEN keeps files for 72 hours.", zh: "這個取件編號應該已經過期：7-ELEVEN 只保留檔案 72 小時。" },
    "cloudprint.leftD": { en: "{d} d {h} h", zh: "{d} 天 {h} 小時" },
    "cloudprint.leftH": { en: "{h} h {m} min", zh: "{h} 小時 {m} 分" },
    "cloudprint.leftM": { en: "{m} min", zh: "{m} 分鐘" },
    "cloudprint.wait5": { en: "7-ELEVEN needs about 5 minutes after the upload before you can print.", zh: "上傳後大約要等 5 分鐘才能列印。" },
    "cloudprint.qrAdd": { en: "Add the QR code from 7-ELEVEN's page", zh: "加入 7-ELEVEN 網頁上的 QR code" },
    "cloudprint.qrHow": { en: "Choose a screenshot of the QR code, or copy the picture and paste it here (Ctrl+V).", zh: "選擇 QR code 的截圖，或複製圖片後在這裡貼上（Ctrl+V）。" },
    "cloudprint.qrHowPhone": { en: "Take a screenshot of the QR code, then choose it here.", zh: "先把 QR code 截圖，再從這裡選擇。" },
    "cloudprint.qrChoose": { en: "Choose a picture", zh: "選擇圖片" },
    "cloudprint.qrSaving": { en: "Adding the picture…", zh: "正在加入圖片…" },
    "cloudprint.qrAlt": { en: "The QR code picture you added", zh: "你加入的 QR code 圖片" },
    "cloudprint.qrLarge": { en: "Show the QR code large", zh: "放大 QR code" },
    "cloudprint.qrReplace": { en: "Use another picture", zh: "換一張圖片" },
    "cloudprint.close": { en: "Close", zh: "關閉" },
    "cloudprint.machine": { en: "How to print at the ibon machine", zh: "在 ibon 機台怎麼印" },
    "cloudprint.m1": { en: "On the home screen, top left, press 「代碼輸入/掃描」 (enter or scan a code). Or: 「列印掃描」, then 「ibon文件下載列印」.", zh: "在首頁左上角按「代碼輸入/掃描」。也可以按「列印掃描」，再按「ibon文件下載列印」。" },
    "cloudprint.m2": { en: "Enter the pickup code or scan the QR code.", zh: "輸入取件編號，或掃描 QR code。" },
    "cloudprint.m3": { en: "Choose paper, colour, sides and copies.", zh: "選擇紙張、黑白或彩色、單面或雙面、份數。" },
    "cloudprint.m4": { en: "Print, then pay at the counter.", zh: "列印，再到櫃台付款。" },
    "cloudprint.lookup": { en: "Look up the file on 7-ELEVEN's page", zh: "在 7-ELEVEN 網頁查詢檔案" },
    "cloudprint.delete": { en: "Delete", zh: "刪除" },
    "cloudprint.deleteAsk": { en: "Delete the pickup code {code}?", zh: "要刪除取件編號 {code} 嗎？" },
    "cloudprint.deleteNote": { en: "It is only removed here. 7-ELEVEN deletes the file itself after 72 hours.", zh: "只會從這裡移除。7-ELEVEN 會在 72 小時後自行刪除檔案。" },
    "cloudprint.keep": { en: "Keep", zh: "保留" },
    "cloudprint.deleted": { en: "The pickup code was deleted here.", zh: "取件編號已從這裡刪除。" },
    "cloudprint.listTitle": { en: "Your 7-ELEVEN pickup codes", zh: "你的 7-ELEVEN 取件編號" },
    "cloudprint.listEmpty": { en: "You have no pickup codes at the moment.", zh: "目前沒有取件編號。" },
    // consent, choose
    "cloudprint.consentTitle": { en: "Before the first time", zh: "第一次使用前，請先看一下" },
    "cloudprint.consent1": { en: "I prepare the PDF. You upload it yourself on 7-ELEVEN's page.", zh: "我準備 PDF，由你自己在 7-ELEVEN 的網頁上傳。" },
    "cloudprint.consent2": { en: "7-ELEVEN then keeps the file for 72 hours. Anyone who has the pickup code can print it.", zh: "檔案會在 7-ELEVEN 保留 72 小時，知道取件編號的人都能印出來。" },
    "cloudprint.consent3": { en: "The prepared PDF and the pickup code stay on this assistant's server until they expire.", zh: "準備好的 PDF 和取件編號會存在助理的伺服器上，到期後刪除。" },
    "cloudprint.agree": { en: "Agree", zh: "同意" },
    "cloudprint.sayAgain": { en: "Thank you! Please say once more what you would like to print.", zh: "謝謝！請再說一次要列印哪份文件。" },
    "cloudprint.consentNo": { en: "All right, nothing was prepared.", zh: "好的，沒有準備任何檔案。" },
    "cloudprint.yes": { en: "yes", zh: "好" },
    "cloudprint.choose": { en: "Which document do you want to print?", zh: "要列印哪一份文件？" },
    // reminders
    "cloudprint.remind": { en: "Your 7-ELEVEN pickup code {code} for “{title}” expires in about {left}.", zh: "提醒你：「{title}」的 7-ELEVEN 取件編號 {code} 大約再 {left}就過期。" },
    "cloudprint.remindTitle": { en: "A 7-ELEVEN pickup code expires soon", zh: "7-ELEVEN 取件編號快過期了" },
    "cloudprint.show": { en: "Show the code", zh: "顯示取件編號" },
    // errors in plain words
    "cloudprint.retry": { en: "Try again", zh: "再試一次" },
    "cloudprint.err.empty": { en: "Please enter the pickup code first.", zh: "請先輸入取件編號。" },
    "cloudprint.err.same": { en: "You have entered this code already. Each part has its own code.", zh: "這個號碼已經輸入過了，每一份都有自己的取件編號。" },
    "cloudprint.err.bad_code": { en: "That can't be a pickup code: it has 6 to 10 digits or letters, usually 10 digits. Please check it on 7-ELEVEN's page.", zh: "這不像取件編號：應該是 6 到 10 個數字或英文字母，通常是 10 位數字。請再看一次 7-ELEVEN 的網頁。" },
    "cloudprint.err.not_found": { en: "I can't find that any more. It may have been deleted.", zh: "找不到了，可能已經被刪除。" },
    "cloudprint.err.not_printable": { en: "This document can't be turned into a PDF for printing.", zh: "這份文件無法轉成可以列印的 PDF。" },
    "cloudprint.err.too_large": { en: "This document is too large for 7-ELEVEN's service.", zh: "這份文件太大，7-ELEVEN 的服務無法接受。" },
    "cloudprint.err.image": { en: "That picture can't be used. Please choose a PNG or JPG of at most 4 MB.", zh: "這張圖片無法使用，請選擇 4 MB 以內的 PNG 或 JPG。" },
    "cloudprint.err.busy": { en: "That was a bit fast. Please wait a moment and try again.", zh: "操作太快了，請稍等一下再試。" },
    "cloudprint.err.net": { en: "No connection. Please try again.", zh: "連線有問題，請再試一次。" },
    "cloudprint.err.other": { en: "That didn't work. Please try again.", zh: "沒有成功，請再試一次。" },
  };
  const I18N = (win && win.VVI18n) || (typeof require === "function" ? (() => { try { return require("./i18n.js"); } catch (e) { return null; } })() : null);
  if (I18N) I18N.add(STRINGS);
  const T = (key, vars, lang) => (I18N ? I18N.one(key, lang, vars) : key);

  // ---------------------------------------------------------------- pure core
  // "123 456-7890" -> "1234567890"; null when it can't be a code. The server decides; this is for comparing only.
  function cleanCode(text) {
    const s = String(text === undefined || text === null ? "" : text).normalize("NFKC").replace(/[\s\-‐-―−_.]/g, "").toUpperCase();
    return /^[0-9A-Z]{6,10}$/.test(s) ? s : null;
  }
  // Groups that are easy to read and type at the machine: 1234567890 -> ["123", "456", "7890"].
  function codeGroups(code) {
    const s = String(code || "");
    const cut = { 6: [3, 3], 7: [3, 4], 8: [4, 4], 9: [3, 3, 3], 10: [3, 3, 4] }[s.length];
    if (!cut) return s ? [s] : [];
    let i = 0;
    return cut.map((n) => s.slice(i, (i += n)));
  }
  const groupCode = (code) => codeGroups(code).join(" ");

  // Time left (rounded down: never later than the truth). Times are epoch seconds.
  function timeLeft(expires, now) {
    const s = Math.max(0, Math.floor((Number(expires) || 0) - now));
    const state = s < 60 ? "expired" : s <= 2 * HOUR ? "last" : s <= 12 * HOUR ? "soon" : "ok";
    return { state, d: Math.floor(s / 86400), h: Math.floor((s % 86400) / HOUR), m: Math.floor((s % HOUR) / 60) };
  }
  function leftText(expires, now, lang) {
    const t = timeLeft(expires, now);
    if (t.d) return T("cloudprint.leftD", t, lang);
    return t.h ? T("cloudprint.leftH", t, lang) : T("cloudprint.leftM", t, lang);
  }
  function whenText(expires, lang, timeZone) {
    const L = lang || (I18N ? I18N.getLang() : "en");
    return new Intl.DateTimeFormat(L === "zh" ? "zh-TW" : L, { weekday: "short", month: "numeric", day: "numeric",
      hour: "numeric", minute: "2-digit", timeZone }).format(new Date(expires * 1000));
  }
  // known = false: we don't know when the file was uploaded, so the time is only the latest possible one.
  function validText(expires, now, lang, timeZone, known) {
    if (timeLeft(expires, now).state === "expired") return T("cloudprint.expired", null, lang);
    if (known === false) return T("cloudprint.validMax", { when: whenText(expires, lang, timeZone) }, lang);
    return T("cloudprint.valid", { when: whenText(expires, lang, timeZone), left: leftText(expires, now, lang) }, lang);
  }
  function costText(cost, color, lang) {
    if (!cost || !(Number(cost.bw) >= 0) || !(Number(cost.color) >= 0)) return "";
    return T(color === true ? "cloudprint.costColor" : color === false ? "cloudprint.costBw" : "cloudprint.costBoth", cost, lang);
  }
  function metaText(x, lang) {
    const n = Number(x.pages) || 0, copies = Number(x.copies) || 1;
    return [x.parts > 1 && x.part ? T("cloudprint.part", { n: x.part, total: x.parts }, lang) : "", n === 1 ? T("cloudprint.page1", null, lang) : n ? T("cloudprint.pages", { n }, lang) : "",
      copies > 1 ? T("cloudprint.copies", { n: copies }, lang) : "", costText(x.cost, x.color, lang)].filter(Boolean).join(" · ");
  }
  function sizeText(n) {
    n = Number(n) || 0;
    return n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
  }
  // Only 7-ELEVEN's own https pages are ever linked, whatever arrives in the data.
  function officialUrl(url, fallback) {
    try {
      const u = new URL(url);
      if (u.protocol === "https:" && !u.username && !u.port && /(^|\.)ibon\.com\.tw$/.test(u.hostname)) return u.href;
    } catch (e) { /* not a URL */ }
    return fallback;
  }
  const localUrl = (url, fallback) => (typeof url === "string" && /^\/api\/cloudprint\/[\w\-./]+$/.test(url) && !url.includes("..") ? url : fallback);
  const ERRORS = { bad_code: "bad_code", not_found: "not_found", not_printable: "not_printable", too_large: "too_large",
    bad_image: "image", bad_type: "image" };
  function errorKey(code, status) {
    if (ERRORS[code]) return `cloudprint.err.${ERRORS[code]}`;
    if (!status) return "cloudprint.err.net";
    return `cloudprint.err.${{ 404: "not_found", 413: "too_large", 429: "busy" }[status] || "other"}`;
  }

  // What an action does to the cards in the chat. open: [{key, kind, jobId, docId, created, left, codeId, codeIds}], oldest
  // first; left = codes a guide still waits for (one per part), codeIds = those it has. Returns null (not ours) or
  // {kind: card to show or null, from: key of the card that turns into it or null, drop: [keys of finished cards],
  //  counts: guide that stays open for its next code, focus: guide to bring into view, gone: deleted code id}.
  const QUESTIONS = ["consent", "choose", "delete", "ask", "preparing"];
  function plan(a, open) {
    if (!a || a.type !== "cloudprint") return null;
    const newest = (f) => open.filter(f).pop() || null;
    const asked = open.filter((c) => QUESTIONS.includes(c.kind));
    const out = (kind, from, drop) => ({ kind, from: from ? from.key : null,
      drop: asked.concat(drop || []).filter((c) => c !== from).map((c) => c.key) });
    switch (a.op) {
      case "consent": case "preparing": case "choose": return out(a.op);
      case "guide":
        if (!a.job) return null;
        return out("guide", newest((c) => c.kind === "preparing"),
          open.filter((c) => c.kind === "guide" && c.docId === a.job.doc_id));
      case "code": {
        const p = a.code;
        if (!p) return null;
        const shown = newest((c) => c.kind === "code" && c.codeId === p.id);
        if (shown) return out("code", shown);
        // the guide this code belongs to: same job, or (no job id in the data) same document and entered after it was made
        const guide = newest((c) => c.kind === "guide" && !(c.codeIds || []).includes(p.id) && (p.job_id ? c.jobId === p.job_id
          : !!p.doc_id && c.docId === p.doc_id && p.added >= Math.floor(c.created || 0)));
        return guide && guide.left > 1 ? Object.assign(out("code"), { counts: guide.key }) : out("code", guide);
      }
      case "list": case "steps": return out(a.op, null, open.filter((c) => c.kind === a.op));
      case "delete_confirm": return a.code ? out("delete") : null;
      case "deleted": return Object.assign(out(null), { gone: a.id });
      case "ask_code": {
        const guide = newest((c) => c.kind === "guide");
        return guide ? Object.assign(out(null), { focus: guide.key }) : out("ask");
      }
      case "none": return out(null);
      default: return null;
    }
  }

  // The reminder that is due now for a code ("12h", "2h") or null. Only the nearest one counts.
  function dueMark(code, now) {
    const left = Number(code.expires) - now;
    const mark = !(left > 0) ? null : left <= 2 * HOUR ? "2h" : left <= 12 * HOUR ? "12h" : null;
    return mark && !(code.reminded || []).includes(mark) ? mark : null;
  }
  // Milliseconds until the next check, or null when no code can still need one.
  function nextCheckMs(codes, now) {
    let ms = null;
    for (const c of codes) {
      for (const [mark, before] of [["12h", 12 * HOUR], ["2h", 2 * HOUR]]) {
        const at = c.expires - before;
        if (c.expires <= now || (c.reminded || []).includes(mark) || (mark === "12h" && c.expires - now <= 2 * HOUR)) continue;
        const wait = Math.max(1000, Math.ceil((at - now) * 1000));
        ms = ms === null ? wait : Math.min(ms, wait);
      }
    }
    return ms === null ? null : Math.min(ms, TICK_MS);
  }
  // deps: now() epoch s, schedule(fn, ms), unschedule(h), first(id, mark) -> Promise<bool> (the server: true for one tab
  // only), show(code, mark). check() may be called at any time (tab visible again, back online).
  function createReminders(deps) {
    let codes = [], timer = null;
    const asking = new Set();
    function arm() {
      if (timer !== null) deps.unschedule(timer);
      const ms = nextCheckMs(codes, deps.now());
      timer = ms === null ? null : deps.schedule(() => { timer = null; check(); }, asking.size ? TICK_MS : ms);
    }
    async function check() {
      const now = deps.now();
      const due = codes.map((c) => [c, dueMark(c, now)]).filter(([c, m]) => m && !asking.has(`${c.id} ${m}`));
      for (const [c, m] of due) asking.add(`${c.id} ${m}`);
      arm();
      await Promise.all(due.map(async ([c, mark]) => {
        try {
          const first = await deps.first(c.id, mark);
          c.reminded = (c.reminded || []).concat(mark);
          if (first) deps.show(c, mark);
        } catch (e) { /* offline: a later check asks again */ }
        asking.delete(`${c.id} ${mark}`);
      }));
    }
    return {
      set: (list) => { codes = (list || []).map((c) => Object.assign({}, c)); return check(); },
      put: (code) => { codes = codes.filter((c) => c.id !== code.id).concat(Object.assign({}, code)); return check(); },
      remove: (id) => { codes = codes.filter((c) => c.id !== id); arm(); },
      check, armed: () => timer !== null,
    };
  }

  // ---------------------------------------------------------------- page glue (browser only)
  // A card: {key, el, kind, at, ...data}. draw() fills el from that state, so a card can change its kind in place.
  const page = { ready: false, go: null, say: null, cards: [], seq: 0, reminders: null, unfollow: null };
  const nowS = () => Date.now() / 1000;

  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "text") e.textContent = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? "" : v);
    }
    for (const c of kids.flat()) if (c !== null && c !== undefined && c !== false) e.append(c);
    return e;
  }
  const $ = (id) => document.getElementById(id);
  const isPhone = () => /iPhone|iPad|iPod|Android/i.test(win.navigator.userAgent) ||
    !!(win.matchMedia && win.matchMedia("(pointer: coarse)").matches);

  async function api(method, path, body, keepalive) {
    const opts = { method, credentials: "same-origin", keepalive: !!keepalive };
    if (body instanceof FormData) opts.body = body;
    else if (body) { opts.headers = { "Content-Type": "application/json" }; opts.body = JSON.stringify(body); }
    let r;
    try { r = await win.fetch(`/api/cloudprint/${path}`, opts); } catch (e) { throw Object.assign(new Error("net"), { key: errorKey("", 0) }); }
    if (r.status === 401) { win.location.href = "/login?expired=1"; throw Object.assign(new Error("session ended"), { key: errorKey("", 0) }); }
    let j = {};
    try { j = await r.json(); } catch (e) { /* no JSON */ }
    if (!r.ok) throw Object.assign(new Error(String(r.status)), { status: r.status, code: j.code || "", key: errorKey(j.code, r.status) });
    return j;
  }
  const enc = encodeURIComponent;

  // ---- cards in the chat
  const live = () => (page.cards = page.cards.filter((c) => c.el.isConnected));
  const byKey = (key) => live().find((c) => c.key === key) || null;
  function openCards() {
    return live().map((c) => ({ key: c.key, kind: c.kind, jobId: c.job && c.job.id, docId: c.job && c.job.doc_id,
      created: c.job && c.job.created, left: c.job ? c.job.files.length - c.codes.length : 0, codeId: c.code && c.code.id, codeIds: c.codes }));
  }
  function create() {
    const c = { key: ++page.seq, el: el("div", { class: "vvcp", role: "group", "aria-live": "off" }), kind: "", codes: [] };
    page.cards.push(c);
    return c;
  }
  // Put the card after the assistant's message (anchor) or, without one, into the chat as a message of its own.
  function place(c, anchor) {
    const old = c.el.closest("li[data-vvcp]");
    if (anchor) anchor.after(c.el);
    else if (!c.el.isConnected) {
      const log = $("log");
      if (!log) return;
      log.append(el("li", { class: "msg bot", "data-vvcp": true }, c.el));
    }
    if (old && !old.contains(c.el)) old.remove();
    const d = $("chatDetails");
    if (d) d.open = true;
  }
  function show(c, kind, data, anchor) {
    Object.assign(c, { kind, at: Date.now(), err: null, note: null, draft: "", ask: null }, data || {});
    draw(c);
    if (anchor !== undefined) { place(c, anchor); reveal(c); }
    return c;
  }
  function drop(c) {
    if (!c) return;
    const li = c.el.closest("li[data-vvcp]");
    (li || c.el).remove();
    live();
  }
  // Keep the top of the message with the card in sight while its text is still coming in, until the user scrolls.
  function reveal(c) {
    const li = c.el.closest(".msg"), log = $("log");
    if (!li || !log) return;
    if (page.unfollow) page.unfollow();
    const go = () => { log.scrollTop += li.getBoundingClientRect().top - log.getBoundingClientRect().top - 4; };
    go();
    if (li.getBoundingClientRect().bottom > win.innerHeight || log.getBoundingClientRect().top < 0) log.scrollIntoView({ block: "start" });
    if (typeof win.ResizeObserver !== "function") return;
    const ro = new win.ResizeObserver(go), events = ["wheel", "touchstart", "pointerdown", "keydown"];
    const stop = () => { ro.disconnect(); clearTimeout(timer); events.forEach((t) => win.removeEventListener(t, stop, true)); page.unfollow = null; };
    const timer = setTimeout(stop, 15000);
    ro.observe(li);
    events.forEach((t) => win.addEventListener(t, stop, { capture: true, passive: true }));
    page.unfollow = stop;
  }
  // Redraw; the focused control keeps the focus (found again by data-f).
  function draw(c) {
    const a = document.activeElement, f = a && c.el.contains(a) ? a.getAttribute("data-f") : null;
    c.el.className = `vvcp vvcp-${c.kind}`;
    c.el.setAttribute("aria-label", T("cloudprint.brand"));
    c.el.replaceChildren(...VIEWS[c.kind](c).flat().filter(Boolean));
    if (c.now) c.el.dataset.now = c.now; else delete c.el.dataset.now;
    if (f) focusOn(c, f);
  }
  function focusOn(c, f) { const e = c.el.querySelector(`[data-f="${f}"]`); if (e) e.focus({ preventScroll: true }); }
  const atHome = (c) => c.el.isConnected && c.el.getClientRects().length > 0;
  function focusCode(c) {
    const input = c && c.el.querySelector(".vvcp-input");
    if (!input || !atHome(c)) return;
    input.scrollIntoView({ block: "center" });
    input.focus({ preventScroll: true });
  }

  // ---- parts of cards
  const btn = (key, onclick, cls, f, vars) => el("button", { type: "button", class: cls, "data-f": f, text: T(key, vars), onclick });
  const extLink = (url, key, cls, onclick) => el("a", { href: url, class: cls, target: "_blank", rel: "noopener noreferrer", onclick },
    T(key), " ", el("span", { "aria-hidden": "true", text: "↗" }), el("span", { class: "sr-only", text: T("cloudprint.newTab") }));
  const head = (kicker, title) => el("div", { class: "vvcp-head" }, el("span", { class: "vvcp-logo", "aria-hidden": "true", text: "🏪" }),
    el("div", { class: "vvcp-heads" }, el("div", { class: title ? "vvcp-kicker" : "vvcp-title", text: T(kicker) }),
      title ? el("div", { class: "vvcp-title", text: title }) : null));
  const para = (key, cls, vars) => el("p", { class: cls || "vvcp-text", text: T(key, vars) });
  const status = (c) => el("p", { class: "vvcp-status", role: "status", hidden: !c.note, text: c.note ? T(c.note) : "" });
  const problem = (c) => el("p", { class: "vvcp-err", role: "alert", hidden: !c.err, text: c.err ? T(c.err) : "" });
  function setNote(c, key) { c.note = key; c.err = null; tell(c); }
  function setErr(c, key) { c.err = key; c.note = null; tell(c); }
  function tell(c) {   // the two message lines only, without a redraw
    for (const [cls, key] of [[".vvcp-status", c.note], [".vvcp-err", c.err]]) {
      const p = c.el.querySelector(cls);
      if (p) { p.textContent = key ? T(key) : ""; p.hidden = !key; }
    }
  }
  // The code in groups with gaps instead of spaces (selecting it copies the plain code); read out character by character.
  function codeText(code, cls) {
    return el("span", { class: `vvcp-code ${cls || ""}`, "data-code": code },
      el("span", { class: "vvcp-grps", "aria-hidden": "true" }, codeGroups(code).map((g) => el("span", { class: "vvcp-grp", text: g }))),
      el("span", { class: "sr-only vvcp-say", text: [...String(code)].join(" ") }));
  }
  const expiry = (p, cls) => el("span", { class: cls, "data-exp": String(p.expires), "data-known": String(p.expires_known !== false),
    "data-state": timeLeft(p.expires, nowS()).state, text: validText(p.expires, nowS(), undefined, undefined, p.expires_known) });
  function codeForm(c, label, onSave, extra) {
    const id = `vvcpCode${c.key}`;
    const input = el("input", { type: "text", id, class: "vvcp-input", "data-f": "code", maxlength: "24", autocomplete: "off",
      autocapitalize: "characters", autocorrect: "off", spellcheck: "false", enterkeyhint: "done", placeholder: T("cloudprint.codeHint") });
    input.value = c.draft || "";
    input.addEventListener("input", () => { c.draft = input.value; if (c.err) setErr(c, null); });
    const save = el("button", { type: "submit", class: "vvcp-save", text: T("cloudprint.save") });
    const form = el("form", { class: "vvcp-form", novalidate: true, autocomplete: "off" }, el("label", { for: id, text: label }),
      el("div", { class: "vvcp-line" }, input, save), extra);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (c.busy) return;
      if (!input.value.trim()) { setErr(c, "cloudprint.err.empty"); input.focus(); return; }
      c.busy = save.disabled = true;
      try { await onSave(input.value); } catch (x) { setErr(c, x.key || "cloudprint.err.other"); if (c.el.isConnected) focusOn(c, "code"); }
      c.busy = save.disabled = false;
    });
    return form;
  }
  const machineSteps = () => [el("ol", { class: "vvcp-list" }, ["m1", "m2", "m3", "m4"].map((k) => el("li", { text: T(`cloudprint.${k}`) }))),
    para("cloudprint.wait5", "vvcp-note")];

  // ---- guide: get the file, upload it on 7-ELEVEN's page, enter the code
  const fileUrl = (job, f) => localUrl(f.url, `/api/cloudprint/jobs/${enc(job.id)}/files/${enc(f.n)}`);
  function handedOver(c, next) {   // the hand-over time: 7-ELEVEN's 72 hours can't have started earlier
    api("POST", `jobs/${enc(c.job.id)}/opened`, {}, true).catch(() => {});
    c.now = c.el.dataset.now = String(Math.max(next, Number(c.now) || 1));
  }
  function canShareFiles() {
    const n = win.navigator;
    if (!isPhone() || typeof n.share !== "function" || typeof n.canShare !== "function") return false;
    try { return n.canShare({ files: [new File(["x"], "a.pdf", { type: "application/pdf" })] }); } catch (e) { return false; }
  }
  // The file is fetched as soon as the card is shown: the share sheet only opens directly in a tap, not after a wait.
  function getFile(c, f) {
    c.got = c.got || {};
    const g = c.got[f.n] || (c.got[f.n] = { file: null });
    if (!g.wait) {
      g.wait = win.fetch(fileUrl(c.job, f), { credentials: "same-origin" }).then(async (r) => {
        if (!r.ok) throw Object.assign(new Error(String(r.status)), { key: errorKey("", r.status) });
        return (g.file = new File([await r.blob()], f.name, { type: "application/pdf" }));
      });
      g.wait.catch(() => { g.wait = null; });
    }
    return g.wait;
  }
  async function share(c, f, b) {
    handedOver(c, 2);
    let file = c.got && c.got[f.n] && c.got[f.n].file;
    try {
      if (!file) {
        b.disabled = true; b.textContent = T("cloudprint.shareWait");
        try { file = await getFile(c, f); } finally { b.disabled = false; b.textContent = T("cloudprint.share"); }
        const ua = win.navigator.userActivation;
        if (ua && !ua.isActive) { setNote(c, "cloudprint.shareAgain"); return; }
      }
      setNote(c, null);
      await win.navigator.share({ files: [file], title: f.name });
      c.went = true;
    } catch (e) {
      if (e.name === "AbortError") return;   // the user closed the share sheet
      if (e.name === "NotAllowedError") setNote(c, "cloudprint.shareAgain");
      else setErr(c, e.key || "cloudprint.shareFail");
    }
  }
  function guideView(c) {
    const job = c.job, total = job.files.length, sharing = canShareFiles();
    if (sharing) job.files.forEach((f) => getFile(c, f).catch(() => {}));
    const files = job.files.map((f) => el("div", { class: "vvcp-file" },
      total > 1 || f.name ? el("div", { class: "vvcp-fname" }, el("span", { text: f.name || "PDF" }),
        el("span", { class: "vvcp-small", text: [metaText({ pages: f.pages }), sizeText(f.size)].filter(Boolean).join(" · ") })) : null,
      el("div", { class: "vvcp-row" },
        sharing ? el("button", { type: "button", class: "vvcp-btn vvcp-go1", "data-f": `share${f.n}`, text: T("cloudprint.share"),
          "aria-label": total > 1 ? `${T("cloudprint.share")} ${f.name}` : null, onclick: (e) => share(c, f, e.currentTarget) }) : null,
        el("a", { class: "vvcp-btn vvcp-dl vvcp-go1", href: fileUrl(job, f), download: f.name || "document.pdf", "data-f": `dl${f.n}`,
          "aria-label": total > 1 ? `${T("cloudprint.download")} ${f.name}` : null, text: T("cloudprint.download"),
          onclick: () => handedOver(c, 2) }))));
    const step = (n, key, ...kids) => el("li", { class: "vvcp-step", "data-n": String(n) }, el("span", { class: "vvcp-num", "aria-hidden": "true", text: String(n) }),
      el("div", { class: "vvcp-body" }, el("h3", { text: T(key) }), kids));
    const notes = job.notes || [];
    c.now = c.now || "1";
    return [head("cloudprint.brand", job.title || T("cloudprint.untitled")),
      el("p", { class: "vvcp-meta", text: metaText(job) }),
      (job.warnings || []).includes("confidential") ? el("p", { class: "vvcp-warn", role: "note", text: T("cloudprint.confidential") }) : null,
      el("ol", { class: "vvcp-steps" },
        step(1, "cloudprint.step1",
          total > 1 ? para("cloudprint.split", "vvcp-text", { n: total }) : null, files,
          notes.includes("compressed") ? para("cloudprint.compressed", "vvcp-note") : null,
          sharing ? para("cloudprint.shareHint", "vvcp-note") : null),
        step(2, "cloudprint.step2",
          el("div", { class: "vvcp-row" }, extLink(officialUrl(job.upload_url, PAGES.upload), "cloudprint.open", "vvcp-btn vvcp-open vvcp-go2",
            () => { handedOver(c, 3); c.went = true; })),
          el("ol", { class: "vvcp-list" }, ["do1", "do2", "do3"].map((k) => el("li", { text: T(`cloudprint.${k}`) }))),
          para("cloudprint.switchNote", "vvcp-note")),
        step(3, "cloudprint.step3", para("cloudprint.codeWhere"),
          codeForm(c, total > 1 ? T("cloudprint.codePart", { n: c.codes.length + 1, total }) : T("cloudprint.codeLabel"),
            async (text) => { const j = await api("POST", "codes", { code: text, job_id: job.id }); entered(j.code, c); }),
          problem(c), status(c)))];
  }
  // A code typed into a guide or an "enter the code" card. In place; a guide with more parts stays for the next code.
  function entered(code, c) {
    if (!code || !code.id) throw Object.assign(new Error("no code"), { key: "cloudprint.err.other" });
    if (c.codes.includes(code.id)) throw Object.assign(new Error("same code"), { key: "cloudprint.err.same" });
    page.reminders.put(code);
    if (c.job && c.job.files.length - c.codes.length > 1) {
      const n = create();
      show(n, "code", { code });
      c.el.before(n.el);
      c.codes.push(code.id); c.draft = ""; c.note = c.err = null;
      draw(c); focusCode(c);
    } else { c.now = null; show(c, "code", { code, job: null, codes: [], got: null }); reveal(c); focusOn(c, "copy"); }
  }

  // ---- code
  async function copyCode(c) {
    const text = c.code.code;
    let ok = false;
    try { await win.navigator.clipboard.writeText(text); ok = true; } catch (e) {
      const t = el("textarea", { class: "vvcp-clip", "aria-hidden": "true", readonly: true });   // no clipboard API (plain http)
      t.value = text; c.el.append(t); t.select();
      try { ok = document.execCommand("copy"); } catch (e2) { /* shown below */ }
      t.remove(); focusOn(c, "copy");
    }
    if (ok) setNote(c, "cloudprint.copied"); else setErr(c, "cloudprint.copyFail");
    clearTimeout(c.noteTimer);
    c.noteTimer = setTimeout(() => { if (c.note === "cloudprint.copied") setNote(c, null); }, 4000);
  }
  const qrUrl = (c) => `${localUrl(c.code.qr_url, `/api/cloudprint/codes/${enc(c.code.id)}/qr`)}?v=${c.qrV || (c.qrV = Date.now())}`;
  async function addQr(c, file) {
    if (!file || c.qrBusy) return;
    if (!/^image\/(png|jpeg|webp)$/.test(file.type) || file.size > QR_MAX) { setErr(c, "cloudprint.err.image"); return; }
    c.qrBusy = true; setNote(c, "cloudprint.qrSaving");
    const fd = new FormData();
    fd.append("file", file, file.name || "qr.png");
    try {
      const j = await api("POST", `codes/${enc(c.code.id)}/qr`, fd);
      c.qrOpen = false;
      updated(Object.assign({}, c.code, j.code || {}, { has_qr: true }), true);
    } catch (e) { setErr(c, e.status === 413 || e.status === 400 || e.status === 415 ? "cloudprint.err.image" : e.key); }
    c.qrBusy = false;
  }
  function qrLarge(c) {
    const back = document.activeElement;
    const close = () => { ov.remove(); if (back && back.isConnected) back.focus(); };
    const shut = btn("cloudprint.close", close, "vvcp-qr-close");
    const ov = el("div", { class: "vvcp-qr-large", role: "dialog", "aria-modal": "true", "aria-label": T("cloudprint.qrAlt"), onclick: close },
      el("img", { src: qrUrl(c), alt: T("cloudprint.qrAlt") }), codeText(c.code.code), shut);
    ov.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.stopPropagation(); close(); }
      if (e.key === "Tab") e.preventDefault();   // one button: the focus stays in the dialog
    });
    document.body.append(ov);
    shut.focus();
  }
  function qrPart(c) {
    const file = el("input", { type: "file", accept: "image/png,image/jpeg,image/webp", hidden: true, class: "vvcp-qr-file" });
    file.addEventListener("change", () => { const f = file.files[0]; file.value = ""; addQr(c, f); });
    const choose = () => file.click();
    if (c.code.has_qr) {
      return [el("div", { class: "vvcp-qr" }, el("button", { type: "button", class: "vvcp-qr-btn", "data-f": "qr", "aria-label": T("cloudprint.qrLarge"),
        title: T("cloudprint.qrLarge"), onclick: () => qrLarge(c) }, el("img", { src: qrUrl(c), alt: T("cloudprint.qrAlt") })),
      btn("cloudprint.qrReplace", choose, "vvcp-link", "qrnew"), file)];
    }
    if (!c.qrOpen) return [btn("cloudprint.qrAdd", () => { c.qrOpen = true; draw(c); focusOn(c, "qrfile"); }, "vvcp-wide", "qradd")];
    return [el("div", { class: "vvcp-drop" }, para(isPhone() ? "cloudprint.qrHowPhone" : "cloudprint.qrHow"),
      el("div", { class: "vvcp-row" }, btn("cloudprint.qrChoose", choose, "primary", "qrfile"),
        btn("cloudprint.cancel", () => { c.qrOpen = false; setErr(c, null); draw(c); focusOn(c, "qradd"); }, "", "qrcancel")), file)];
  }
  function deletePart(c, onKeep) {
    return el("div", { class: "vvcp-ask" }, el("p", { class: "vvcp-text vvcp-strong", text: T("cloudprint.deleteAsk", { code: groupCode(c.code.code) }) }),
      para("cloudprint.deleteNote", "vvcp-note"),
      el("div", { class: "vvcp-row" }, btn("cloudprint.keep", onKeep, "", "keep"),
        btn("cloudprint.delete", async (e) => {
          const b = e.currentTarget;
          b.disabled = true;
          try { await api("DELETE", `codes/${enc(c.code.id)}`); } catch (x) {
            if (x.status !== 404) { b.disabled = false; setErr(c, x.key); return; }   // 404: it is gone already
          }
          gone(c.code.id, c);
        }, "vvcp-danger", "delyes")));
  }
  function codeView(c) {
    const p = c.code;
    if (c.ask === "change") {
      return [head("cloudprint.codeTitle", p.title),
        codeForm(c, T("cloudprint.codeLabel"), async (text) => {
          const j = await api("PATCH", `codes/${enc(p.id)}`, { code: text });
          c.ask = null; updated(j.code, true); focusOn(c, "change");
        }, btn("cloudprint.cancel", () => { c.ask = null; c.err = null; draw(c); focusOn(c, "change"); }, "vvcp-link", "cancel")), problem(c), status(c)];
    }
    return [head("cloudprint.codeTitle", p.title),
      el("p", { class: "vvcp-big" }, codeText(p.code)),
      p.check || p.source === "spoken" ? el("p", { class: "vvcp-warn vvcp-check", role: "note", text: T(p.check ? "cloudprint.check" : "cloudprint.checkSpoken") }) : null,
      el("div", { class: "vvcp-row" }, btn("cloudprint.copy", () => copyCode(c), "primary", "copy"),
        btn("cloudprint.change", () => { c.ask = "change"; c.draft = p.code; c.note = c.err = null; draw(c); focusOn(c, "code"); }, "", "change")),
      status(c), problem(c),
      el("p", { class: "vvcp-valid" }, expiry(p)),
      el("p", { class: "vvcp-meta", text: metaText(p) }),
      qrPart(c),
      el("details", { class: "vvcp-how", open: !!c.how, ontoggle: (e) => { c.how = e.currentTarget.open; } },
        el("summary", { "data-f": "how", text: T("cloudprint.machine") }), machineSteps()),
      c.ask === "delete" ? deletePart(c, () => { c.ask = null; c.err = null; draw(c); focusOn(c, "del"); })
        : el("div", { class: "vvcp-foot" }, extLink(PAGES.lookup, "cloudprint.lookup", "vvcp-link"),
          btn("cloudprint.delete", () => { c.ask = "delete"; draw(c); focusOn(c, "keep"); }, "vvcp-link vvcp-danger", "del"))];
  }

  // ---- the other cards
  async function prepare(c, doc, opts) {
    show(c, "preparing", { title: doc.title || doc.name, doc, opts });
    const o = opts || {};
    try {
      const { job } = await api("POST", "jobs", { doc_id: doc.id, color: typeof o.color === "boolean" ? o.color : null,
        copies: Number(o.copies) || 1, pages: o.pages || "" });
      if (!c.el.isConnected) return;
      for (const g of live()) if (g !== c && g.kind === "guide" && g.job.doc_id === job.doc_id) drop(g);
      show(c, "guide", { job, codes: [], now: "1" }); reveal(c); focusOn(c, "dl1");
    } catch (e) {
      if (e.code === "consent_needed") show(c, "consent", { doc, opts });
      else show(c, "problem", { err: e.key || "cloudprint.err.other", doc, opts });
    }
  }
  async function agree(c) {
    if (c.busy) return;
    c.busy = true;
    try {
      const fresh = Date.now() - c.at < ANSWER_MS;
      await api("POST", "consent", { agree: true });
      if (c.doc) await prepare(c, c.doc, c.opts);
      else if (page.say && fresh) { drop(c); page.say(T("cloudprint.yes")); }   // the server waits for this answer
      else show(c, "note", { text: "cloudprint.sayAgain" });
    } catch (e) { setErr(c, e.key || "cloudprint.err.other"); }
    c.busy = false;
  }
  const VIEWS = {
    preparing: (c) => [el("p", { class: "vvcp-wait", role: "status" }, el("span", { class: "vvcp-spin", "aria-hidden": "true" }),
      el("span", { text: T("cloudprint.preparing", { title: c.title || T("cloudprint.untitled") }) }))],
    guide: guideView,
    code: codeView,
    consent: (c) => [head("cloudprint.consentTitle"), el("ul", { class: "vvcp-list" },
      ["consent1", "consent2", "consent3"].map((k) => el("li", { text: T(`cloudprint.${k}`) }))), problem(c),
    el("div", { class: "vvcp-row vvcp-end" }, btn("cloudprint.cancel", () => show(c, "note", { text: "cloudprint.consentNo" }), "", "no"),
      btn("cloudprint.agree", () => agree(c), "primary", "agree"))],
    choose: (c) => [head("cloudprint.choose"), el("ol", { class: "vvcp-choose" }, c.docs.map((d, i) => el("li", {},
      el("button", { type: "button", class: "vvcp-item", "data-f": `n${i + 1}`, onclick: () => prepare(c, d, c.opts) },
        el("span", { class: "vvcp-num", text: String(i + 1) }), el("span", { class: "vvcp-itext" },
          el("span", { class: "vvcp-iname", text: d.title || d.name || T("cloudprint.untitled") }),
          el("span", { class: "vvcp-small", text: metaText({ pages: d.pages }) }))))))],
    list: (c) => [head("cloudprint.listTitle"), c.list.length ? el("ul", { class: "vvcp-choose" }, c.list.map((p) => el("li", {},
      el("button", { type: "button", class: "vvcp-item vvcp-citem", "data-id": p.id, onclick: () => showCode(p, c) },
        el("span", { class: "vvcp-itext" }, codeText(p.code), el("span", { class: "vvcp-iname", text: p.title || T("cloudprint.untitled") }),
          expiry(p, "vvcp-small")), el("span", { class: "vvcp-chev", "aria-hidden": "true", text: "›" }))))) : para("cloudprint.listEmpty")],
    "delete": (c) => [head("cloudprint.codeTitle", c.code.title), deletePart(c, () => drop(c)), problem(c)],
    steps: () => [head("cloudprint.machine"), machineSteps(), el("div", { class: "vvcp-foot" }, extLink(PAGES.lookup, "cloudprint.lookup", "vvcp-link"))],
    ask: (c) => [head("cloudprint.step3"), codeForm(c, T("cloudprint.codeLabel"), async (text) => {
      const j = await api("POST", "codes", { code: text, job_id: null }); entered(j.code, c); }), problem(c), status(c)],
    remind: (c) => [el("p", { class: "vvcp-text", text: remindText(c.code) }), el("div", { class: "vvcp-row" },
      btn("cloudprint.show", () => { show(c, "code", { code: c.code }); reveal(c); focusOn(c, "copy"); }, "", "show"))],
    note: (c) => [para(c.text, "vvcp-note")],
    problem: (c) => [problem(c), el("div", { class: "vvcp-row" }, btn("cloudprint.retry", () => prepare(c, c.doc, c.opts), "", "retry"))],
  };
  // From the list: the code's card below the list (the one that is already there is moved).
  function showCode(p, from) {
    const c = live().find((x) => x.kind === "code" && x.code.id === p.id) || create();
    show(c, "code", { code: p });
    const li = c.el.closest("li[data-vvcp]");
    from.el.after(c.el);
    if (li && !li.contains(c.el)) li.remove();
    c.el.scrollIntoView({ block: "nearest" }); focusOn(c, "copy");
  }

  // ---- the same code in several cards (and in the reminders)
  function updated(p, force) {
    if (!p || !p.id) return;
    if (page.reminders) page.reminders.put(p);
    for (const c of live()) {
      if (c.kind === "list") { c.list = c.list.map((x) => (x.id === p.id ? p : x)); draw(c); }
      else if (c.code && c.code.id === p.id) {
        const same = JSON.stringify(c.code) === JSON.stringify(p);
        c.code = p;
        if (force) { c.qrV = 0; c.note = c.err = null; }
        if (force || (!same && !c.ask && !c.qrOpen)) draw(c);
      }
    }
  }
  function gone(id, by) {
    if (page.reminders) page.reminders.remove(id);
    for (const c of live()) {
      if (c.kind === "list") { c.list = c.list.filter((x) => x.id !== id); draw(c); }
      else if (c.code && c.code.id === id) {
        if (c === by || c.kind === "code") show(c, "note", { text: "cloudprint.deleted", code: null }); else drop(c);
      }
    }
  }

  // ---- reminders
  function remindText(p) {
    return T("cloudprint.remind", { code: groupCode(p.code), title: p.title || T("cloudprint.untitled"), left: leftText(p.expires, nowS()) });
  }
  function toast(text) {
    let t = $("vvcpToast");
    if (!t) { t = el("div", { id: "vvcpToast", class: "vvcp-toast", role: "alert" }); document.body.append(t); }
    const close = () => { t.hidden = true; };
    t.replaceChildren(el("span", { text }), el("button", { type: "button", class: "vvcp-toast-x", "aria-label": T("cloudprint.close"), text: "✕", onclick: close }));
    t.hidden = false;
    clearTimeout(t._h);
    t._h = setTimeout(close, 30000);
  }
  function remind(p) {
    const text = remindText(p), c = create();
    show(c, "remind", { code: p });
    place(c, null);
    const log = $("log");
    if (log) log.scrollTop = log.scrollHeight;
    toast(text);
    try {
      if (win.Notification && win.Notification.permission === "granted") new win.Notification(T("cloudprint.remindTitle"), { body: text });
    } catch (e) { /* the page shows it anyway */ }
  }
  // The server's list: for the reminders, and for open cards (a code changed or deleted in another tab or by voice).
  async function sync() {
    let codes;
    try { codes = (await api("GET", "codes")).codes || []; } catch (e) { page.reminders.check(); return; }
    for (const c of live()) {
      if (c.kind === "code" && !codes.some((p) => p.id === c.code.id) && timeLeft(c.code.expires, nowS()).state !== "expired" && !c.busy) gone(c.code.id);
    }
    page.reminders.set(codes);
    codes.forEach((p) => updated(p));
  }
  function tick() {
    for (const c of live()) {
      for (const e of c.el.querySelectorAll("[data-exp]")) {
        const x = Number(e.dataset.exp);
        e.textContent = validText(x, nowS(), undefined, undefined, e.dataset.known !== "false"); e.dataset.state = timeLeft(x, nowS()).state;
      }
    }
  }
  // Back from 7-ELEVEN's page: the code field is what the user needs now.
  function back() {
    if (document.visibilityState === "hidden") return;
    const c = live().filter((x) => x.kind === "guide" && x.went).pop();
    if (c && atHome(c)) { c.went = false; focusCode(c); }
  }
  function onPaste(e) {
    const c = live().filter((x) => x.kind === "code" && x.qrOpen).pop();
    const f = c && [...((e.clipboardData && e.clipboardData.files) || [])].find((x) => x.type.startsWith("image/"));
    if (f) { e.preventDefault(); addQr(c, f); }
  }

  // ---- API of the page
  // opts: go(route): open a page ("home"); say(text): send a text as if the user had typed it.
  function init(opts) {
    Object.assign(page, { go: (opts && opts.go) || page.go, say: (opts && opts.say) || page.say });
    if (page.ready) return;
    page.ready = true;
    page.reminders = createReminders({
      now: nowS, schedule: (fn, ms) => setTimeout(fn, ms), unschedule: (h) => clearTimeout(h), show: remind,
      first: (id, mark) => api("POST", `codes/${enc(id)}/reminded`, { mark }).then((j) => j.first === true,
        (e) => { if (e.status === 404) return false; throw e; }),
    });
    if (I18N) I18N.onChange(() => live().forEach(draw));
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") { back(); tick(); sync(); } });
    win.addEventListener("focus", back);
    win.addEventListener("online", sync);
    document.addEventListener("paste", onPaste);
    setInterval(tick, 30000);
    sync();
  }
  // A "cloudprint" action of the server. anchor: the element the card comes after (the assistant's message text).
  function apply(a, anchor) {
    const p = plan(a, page.ready ? openCards() : []);
    if (!p) return false;
    if (!page.ready) init();
    p.drop.forEach((k) => drop(byKey(k)));
    if (p.gone) gone(p.gone);
    if (p.focus) focusCode(byKey(p.focus));
    if (p.counts) { const g = byKey(p.counts); g.codes.push(a.code.id); draw(g); }
    if (!p.kind) return true;
    const opts = { copies: a.copies, pages: a.pages, color: a.color };
    const data = {
      consent: { doc: a.doc || null, opts }, preparing: { title: a.title }, guide: { job: a.job, codes: [], now: "1" },
      choose: { docs: a.candidates || [], opts }, code: { code: a.code, job: null, codes: [], now: null, got: null },
      list: { list: a.codes || [] }, "delete": { code: a.code }, steps: {}, ask: {},
    }[p.kind];
    show(byKey(p.from) || create(), p.kind, data, anchor || null);
    if (p.kind === "code") page.reminders.put(a.code);
    return true;
  }
  // The "7-ELEVEN" button of the library: the same flow without a spoken command.
  async function start(doc, opts) {
    init();
    if (page.go) page.go("home");
    const c = create();
    show(c, "preparing", { title: doc.title || doc.name }, null);
    await prepare(c, doc, opts);
  }
  // The turn is over: a "preparing" card that got no result must not spin on.
  function settle() { live().filter((c) => c.kind === "preparing" && !c.doc).forEach(drop); }

  return {
    STRINGS, PAGES, cleanCode, codeGroups, groupCode, timeLeft, leftText, whenText, validText, costText, metaText, sizeText,
    officialUrl, localUrl, errorKey, plan, dueMark, nextCheckMs, createReminders,
    init, apply, start, settle,
  };
});
