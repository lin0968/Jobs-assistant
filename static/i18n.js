// Vision Voice interface language (UI v3). Every user-visible string is stored as an {en, zh} pair under a
// namespaced key ("state.idle", "btn.settings", ...). Labels are bilingual: the chosen interface language first,
// the other one second (t), or one language only for short chips and spoken text (one).
// Loaded in the page as window.VVI18n; in Node (tests/js/) via require. No browser APIs are needed in Node:
// apply/setLang only touch the DOM when a document exists.
//
// Other modules register their own strings: VVI18n.add({"music.play": {en: "Play", zh: "播放"}}).
// Placeholders: "{name}" in a string is replaced from the optional vars object: t(key, lang, {name: "x"}).
"use strict";
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.VVI18n = api;
})(typeof self !== "undefined" ? self : this, function () {
  const LANGS = ["en", "zh"];
  const HTML_LANG = { en: "en", zh: "zh-Hant-TW" };
  const strings = Object.create(null);
  let current = "en";
  const listeners = [];

  const norm = (lang) => (lang === "zh" ? "zh" : lang === "en" ? "en" : current);
  const fill = (s, vars) => (vars ? s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m)) : s);

  // dict: {key: {en, zh}}. Both texts must be non-empty strings; later calls override earlier ones.
  function add(dict) {
    for (const [k, v] of Object.entries(dict || {})) {
      if (!v || typeof v.en !== "string" || typeof v.zh !== "string" || !v.en || !v.zh) {
        throw new Error(`i18n: "${k}" needs non-empty en and zh strings`);
      }
      strings[k] = { en: v.en, zh: v.zh };
    }
  }

  function has(key) { return key in strings; }

  // One language only. Unknown key -> the key itself (visible, so a missing string is noticed).
  function one(key, lang, vars) {
    const s = strings[key];
    return s ? fill(s[norm(lang)], vars) : key;
  }

  // Bilingual label: "English 中文" for en, "中文 English" for zh (once if both texts are the same).
  function t(key, lang, vars) {
    const s = strings[key];
    if (!s) return key;
    const en = fill(s.en, vars), zh = fill(s.zh, vars);
    if (en === zh) return en;
    return norm(lang) === "zh" ? `${zh} ${en}` : `${en} ${zh}`;
  }

  const ATTRS = [
    ["data-i18n-aria", "aria-label"], ["data-i18n-title", "title"],
    ["data-i18n-placeholder", "placeholder"], ["data-i18n-alt", "alt"],
  ];

  // Fill every [data-i18n] (textContent) and [data-i18n-aria|title|placeholder|alt] (attributes) under root.
  // An element with the data-i18n-one attribute gets one language only. Sets <html lang>.
  function apply(root, lang) {
    const doc = typeof document !== "undefined" ? document : null;
    root = root || doc;
    if (!root || typeof root.querySelectorAll !== "function") return;
    const L = norm(lang);
    const pick = (el, key) => (el.hasAttribute("data-i18n-one") ? one(key, L) : t(key, L));
    const sel = "[data-i18n]," + ATTRS.map(([a]) => `[${a}]`).join(",");
    const els = [...root.querySelectorAll(sel)];
    if (typeof root.matches === "function" && root.matches(sel)) els.unshift(root);
    for (const el of els) {
      const k = el.getAttribute("data-i18n");
      if (k) el.textContent = pick(el, k);
      for (const [a, target] of ATTRS) {
        const ak = el.getAttribute(a);
        if (ak) el.setAttribute(target, pick(el, ak));
      }
    }
    if (doc && doc.documentElement) doc.documentElement.lang = HTML_LANG[L];
  }

  // Change the interface language: apply it to the document, then call the onChange listeners.
  function setLang(lang) {
    current = LANGS.includes(lang) ? lang : "en";
    apply(null, current);
    for (const fn of listeners.slice()) {
      try { fn(current); } catch (e) { if (typeof console !== "undefined") console.error(e); }
    }
    return current;
  }

  function getLang() { return current; }

  // fn(lang) after every setLang. Returns a function that removes the listener.
  function onChange(fn) {
    listeners.push(fn);
    return () => { const i = listeners.indexOf(fn); if (i >= 0) listeners.splice(i, 1); };
  }

  function keys() { return Object.keys(strings); }
  function entry(key) { return strings[key] ? { ...strings[key] } : undefined; }

  // ---------------------------------------------------------------- base strings (page, login, app, core)
  add({
    // connection status (header)
    "conn.starting": { en: "Starting…", zh: "啟動中…" },
    "conn.ready": { en: "Ready", zh: "就緒" },
    "conn.error": { en: "Error", zh: "錯誤" },
    "conn.offline": { en: "Offline", zh: "離線" },
    // microphone badge
    "mic.on": { en: "Mic on", zh: "麥克風開啟" },
    "mic.paused": { en: "Mic paused", zh: "麥克風暫停" },
    "mic.listening": { en: "Microphone: listening", zh: "麥克風：正在聽" },
    "mic.pausedDot": { en: "Microphone: paused (only the wake word)", zh: "麥克風：暫停（只聽喚醒詞）" },
    "mic.blocked": { en: "Microphone: blocked", zh: "麥克風：被封鎖" },
    "mic.off": { en: "Microphone: off", zh: "麥克風：關閉" },
    // orb states (status line)
    "state.idle": { en: "Starting…", zh: "啟動中…" },
    "state.command": { en: "I'm listening – what should I do?", zh: "請說，要我做什麼？" },
    "state.blocked": { en: "Microphone blocked – tap to retry", zh: "麥克風被封鎖，點一下重試" },
    "state.musicWake": { en: "Playing music – say “{wake}”", zh: "播放音樂中，說「{wake}」" },
    "state.speakingWake": { en: "Speaking… (say “{wake}” to interrupt)", zh: "回答中…（說「{wake}」可打斷）" },
    "gate.tap": { en: "Tap to start", zh: "點一下開始" },
    "gate.why": { en: "Your browser needs one tap before the assistant may listen and speak.", zh: "瀏覽器需要點一下，助理才能開始聽與說。" },
    "state.listening": { en: "Listening…", zh: "正在聽…" },
    "state.hearing": { en: "Hearing you…", zh: "聽到你說話…" },
    "state.thinking": { en: "Thinking…", zh: "思考中…" },
    "state.speaking": { en: "Speaking…", zh: "回答中…" },
    "state.muted": { en: "Muted", zh: "已靜音" },
    "state.paused": { en: "Paused – tap to resume", zh: "已暫停，點一下繼續" },
    "state.error": { en: "Error", zh: "發生錯誤" },
    "state.music": { en: "Playing music", zh: "播放音樂中" },
    "state.hold": { en: "Hold the orb to talk", zh: "按住圓球說話" },
    "state.release": { en: "Release to send", zh: "放開送出" },
    "heard": { en: "Heard: {lang}", zh: "聽到：{lang}" },
    // buttons and accessible names
    "btn.sections": { en: "Sections", zh: "功能" },
    "btn.settings": { en: "Settings", zh: "設定" },
    "btn.logout": { en: "Log out", zh: "登出" },
    "btn.mic": { en: "Mic", zh: "麥克風" },
    "btn.muted": { en: "Muted", zh: "已靜音" },
    "btn.mute": { en: "Mute", zh: "靜音" },
    "btn.unmute": { en: "Unmute", zh: "取消靜音" },
    "btn.camera": { en: "Camera", zh: "相機" },
    "btn.cameraOn": { en: "Camera on", zh: "開啟相機" },
    "btn.cameraOff": { en: "Camera off", zh: "關閉相機" },
    "btn.removePhoto": { en: "Remove photo", zh: "移除照片" },
    "btn.photo": { en: "Photo", zh: "照片" },
    "btn.newChat": { en: "New chat", zh: "新對話" },
    "btn.newChatTitle": { en: "Forget this conversation", zh: "忘記這段對話" },
    "btn.send": { en: "Send", zh: "送出" },
    "btn.close": { en: "Close", zh: "關閉" },
    "btn.replay": { en: "Replay", zh: "重播" },
    "aria.assistant": { en: "Assistant", zh: "助理" },
    "aria.controls": { en: "Controls", zh: "控制" },
    "cam.badge": { en: "Camera", zh: "相機" },
    "cam.numbered": { en: "Camera {n}", zh: "相機 {n}" },
    "photo.alt": { en: "Uploaded photo", zh: "上傳的照片" },
    // conversation
    "chat.title": { en: "Conversation", zh: "對話" },
    "chat.placeholder": { en: "Type a message…", zh: "輸入訊息…" },
    "chat.message": { en: "Message", zh: "訊息" },
    "chat.nothingHeard": { en: "(nothing recognised)", zh: "（沒有聽到內容）" },
    "chat.thumbAlt": { en: "Image sent with this message", zh: "隨訊息送出的圖片" },
    "meta.voiceIn": { en: "voice in {s} s", zh: "{s} 秒後出聲" },
    "meta.replyIn": { en: "reply in {s} s", zh: "{s} 秒後回覆" },
    // system messages in the conversation
    "sys.vadUnavailable": { en: "Voice detection unavailable; use hold-to-talk.", zh: "語音偵測無法啟動，請改用「按住說話」。" },
    "sys.cameraUnavailable": { en: "Camera not available", zh: "相機無法使用" },
    "sys.micUnavailable": { en: "Microphone not available", zh: "麥克風無法使用" },
    "sys.micReady": { en: "Microphone ready: hold while you speak.", zh: "麥克風已就緒，請按住說話。" },
    "sys.micBlocked": {
      en: "The microphone is blocked. Allow it for this site (the icon in the address bar), then tap the orb.",
      zh: "麥克風被封鎖。請在網址列的圖示允許這個網站使用麥克風，再點一下圓球。",
    },
    "sys.micBlockedWindows": {
      en: "Windows is blocking the microphone. Open Settings › Privacy & security › Microphone, turn on “Microphone access” and “Let desktop apps access your microphone”, then tap the orb.",
      zh: "Windows 封鎖了麥克風。請到「設定 › 隱私權與安全性 › 麥克風」開啟「麥克風存取」與「讓桌面應用程式存取您的麥克風」，再點一下圓球。",
    },
    "sys.micNoDevice": { en: "No microphone found. Connect one, then tap the orb.", zh: "找不到麥克風。請接上麥克風後點一下圓球。" },
    "sys.micRetrying": { en: "Microphone not ready, retrying…", zh: "麥克風尚未就緒，重試中…" },
    "sys.wakeUnavailable": { en: "Wake word unavailable: tap the orb to talk while music plays.", zh: "喚醒詞無法使用：播放音樂時請點圓球說話。" },
    "sys.tooShort": { en: "Too short: hold while you speak.", zh: "太短了，請按住說話。" },
    "sys.badImage": { en: "Could not read that image.", zh: "無法讀取這張圖片。" },
    "sys.connection": { en: "Connection problem. Please try again.", zh: "連線問題，請再試一次。" },
    "sys.newChat": { en: "New conversation.", zh: "新對話。" },
    "sys.needHttps": { en: "This page needs HTTPS for the camera and microphone.", zh: "相機與麥克風需要 HTTPS。" },
    "sys.errorStatus": { en: "Error {status}", zh: "錯誤 {status}" },
    // settings dialog
    "set.title": { en: "Settings", zh: "設定" },
    "set.uiLang": { en: "Interface language", zh: "介面語言" },
    "set.language": { en: "Speech language", zh: "說話語言" },
    "set.auto": { en: "Auto", zh: "自動" },
    "set.taigiNote": { en: "台語: replies in Mandarin (text and voice).", zh: "台語：以國語文字與語音回答。" },
    "set.input": { en: "Input", zh: "輸入方式" },
    "set.handsfree": { en: "Hands-free", zh: "免持" },
    "set.hold": { en: "Hold to talk", zh: "按住說話" },
    "set.silence": { en: "Silence before sending", zh: "停頓多久後送出" },
    "set.autoPause": { en: "Auto-pause", zh: "無聲自動暫停" },
    "set.min1": { en: "1 min", zh: "1 分鐘" },
    "set.min2": { en: "2 min", zh: "2 分鐘" },
    "set.min5": { en: "5 min", zh: "5 分鐘" },
    "set.never": { en: "Never", zh: "不暫停" },
    "set.wake": { en: "Wake word", zh: "喚醒詞" },
    "set.wakeOn": { en: "Wake word while music plays or the assistant speaks", zh: "播放音樂或回答時用喚醒詞" },
    "set.wakeWords": { en: "Wake words (comma-separated)", zh: "喚醒詞（以逗號分隔）" },
    "set.wakeNote": {
      en: "While busy, the microphone audio goes to the server only to spot the wake word; it is discarded at once, never stored.",
      zh: "忙碌時麥克風聲音只送到伺服器偵測喚醒詞，立即丟棄，不會儲存。",
    },
    "set.holdNote": { en: "Hold to talk is an accessibility option; hands-free is the default.", zh: "「按住說話」是無障礙選項，預設為免持。" },
    "set.display": { en: "Display & sound", zh: "顯示與聲音" },
    "set.speak": { en: "Speak replies", zh: "朗讀回答" },
    "set.autoNext": { en: "Autoplay next song", zh: "自動播放下一首" },
    "set.transcript": { en: "Show transcript", zh: "顯示對話" },
    "set.camera": { en: "Camera", zh: "相機" },
    "set.cameraOn": { en: "Camera on", zh: "開啟相機" },
    "set.whichCamera": { en: "Which camera", zh: "鏡頭" },
    "set.camDefault": { en: "Default", zh: "預設" },
    "set.camFront": { en: "Front", zh: "前鏡頭" },
    "set.camBack": { en: "Back", zh: "後鏡頭" },
    "set.reset": { en: "Reset", zh: "重設" },
    "set.done": { en: "Done", zh: "完成" },
    "set.privacy": {
      en: "Settings are saved in this browser only; no audio, images or conversations are stored. Your display name and reports you send are kept on this server only.",
      zh: "設定只存在這個瀏覽器，不存任何語音、影像或對話。顯示名稱與你送出的回報只存在這台伺服器。",
    },
    // page footer
    "footer.privacy": {
      en: "No audio, images or conversations are recorded or stored. Tell people in view when the camera is on.",
      zh: "不錄音、不存檔：語音、影像與對話只用於當次回答。",
    },
    "footer.keys": { en: "M mute · Esc stop", zh: "M 靜音 · Esc 停止" },
    "btn.photoTitle": { en: "Upload a photo", zh: "上傳照片" },
    // login page
    "login.pageTitle": { en: "Log in · Vision Voice", zh: "登入 · Vision Voice" },
    "login.username": { en: "Username", zh: "帳號" },
    "login.password": { en: "Password", zh: "密碼" },
    "login.submit": { en: "Log in", zh: "登入" },
    "login.expired": { en: "Session ended, please log in again.", zh: "連線已逾時，請重新登入。" },
    "login.loggedOut": { en: "You have logged out.", zh: "已登出。" },
    "login.connection": { en: "Connection problem, please try again.", zh: "無法連線，請稍後再試。" },
  });

  return { LANGS, HTML_LANG, add, has, t, one, apply, setLang, getLang, onChange, keys, entry };
});
