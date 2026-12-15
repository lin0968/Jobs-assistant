// Vision Voice interface language (UI v3). Every user-visible string is stored as {en, zh, es, hi} under a
// namespaced key ("state.idle", "btn.settings", ...). Labels are bilingual: the chosen interface language first,
// then the other of en/zh, or English for es/hi (t); or one language only for short chips and spoken text (one).
// Loaded in the page as window.VVI18n; in Node (tests/js/) via require. No browser APIs are needed in Node:
// apply/setLang only touch the DOM when a document exists.
//
// Other modules register their own strings: VVI18n.add({"music.play": {en: "Play", zh: "播放"}}) (es/hi optional).
// Placeholders: "{name}" in a string is replaced from the optional vars object: t(key, lang, {name: "x"}).
"use strict";
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.VVI18n = api;
})(typeof self !== "undefined" ? self : this, function () {
  const LANGS = ["en", "zh", "es", "hi"];
  const HTML_LANG = { en: "en", zh: "zh-Hant-TW", es: "es", hi: "hi" };
  // Native names of the interface languages (never translated).
  const LANG_LABELS = { en: "English", zh: "繁體中文", es: "Español", hi: "हिन्दी" };
  const strings = Object.create(null);
  let current = "en";
  const listeners = [];

  const norm = (lang) => (LANGS.includes(lang) ? lang : current);
  const fill = (s, vars) => (vars ? s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m)) : s);

  // dict: {key: {en, zh, es?, hi?}}. en and zh must be non-empty strings; es and hi are optional (missing or
  // empty -> the English text). Later calls override earlier ones.
  function add(dict) {
    for (const [k, v] of Object.entries(dict || {})) {
      if (!v || typeof v.en !== "string" || typeof v.zh !== "string" || !v.en || !v.zh) {
        throw new Error(`i18n: "${k}" needs non-empty en and zh strings`);
      }
      const opt = (x) => (typeof x === "string" && x ? x : v.en);
      strings[k] = { en: v.en, zh: v.zh, es: opt(v.es), hi: opt(v.hi) };
    }
  }

  function has(key) { return key in strings; }

  // One language only. Unknown key -> the key itself (visible, so a missing string is noticed).
  function one(key, lang, vars) {
    const s = strings[key];
    return s ? fill(s[norm(lang)], vars) : key;
  }

  // Bilingual label: "English 中文" for en, "中文 English" for zh; for es / hi the chosen language followed by
  // English. Shown once if both texts are the same.
  function t(key, lang, vars) {
    const s = strings[key];
    if (!s) return key;
    const L = norm(lang);
    const en = fill(s.en, vars);
    const second = L === "en" ? fill(s.zh, vars) : en;
    const first = L === "en" ? en : fill(s[L], vars);
    return first === second ? first : `${first} ${second}`;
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
    "conn.starting": { en: "Starting…", zh: "啟動中…", es: "Iniciando…", hi: "शुरू हो रहा है…" },
    "conn.ready": { en: "Ready", zh: "就緒", es: "Listo", hi: "तैयार" },
    "conn.error": { en: "Error", zh: "錯誤", es: "Error", hi: "त्रुटि" },
    "conn.offline": { en: "Offline", zh: "離線", es: "Sin conexión", hi: "ऑफ़लाइन" },
    // microphone badge
    "mic.on": { en: "Mic on", zh: "麥克風開啟", es: "Micrófono activado", hi: "माइक चालू" },
    "mic.paused": { en: "Mic paused", zh: "麥克風暫停", es: "Micrófono en pausa", hi: "माइक रुका हुआ" },
    "mic.listening": { en: "Microphone: listening", zh: "麥克風：正在聽", es: "Micrófono: escuchando", hi: "माइक्रोफ़ोन: सुन रहा है" },
    "mic.pausedDot": { en: "Microphone: paused (only the wake word)", zh: "麥克風：暫停（只聽喚醒詞）", es: "Micrófono: en pausa (solo la palabra de activación)", hi: "माइक्रोफ़ोन: रुका हुआ (केवल वेक वर्ड)" },
    "mic.blocked": { en: "Microphone: blocked", zh: "麥克風：被封鎖", es: "Micrófono: bloqueado", hi: "माइक्रोफ़ोन: अवरुद्ध" },
    "mic.off": { en: "Microphone: off", zh: "麥克風：關閉", es: "Micrófono: apagado", hi: "माइक्रोफ़ोन: बंद" },
    // orb states (status line)
    "state.idle": { en: "Starting…", zh: "啟動中…", es: "Iniciando…", hi: "शुरू हो रहा है…" },
    "state.command": { en: "I'm listening – what should I do?", zh: "請說，要我做什麼？", es: "Te escucho – ¿qué hago?", hi: "मैं सुन रहा हूँ – क्या करूँ?" },
    "state.blocked": { en: "Microphone blocked – tap to retry", zh: "麥克風被封鎖，點一下重試", es: "Micrófono bloqueado – toca para reintentar", hi: "माइक्रोफ़ोन अवरुद्ध – फिर से कोशिश करने के लिए टैप करें" },
    "state.musicWake": { en: "Playing music – say “{wake}”", zh: "播放音樂中，說「{wake}」", es: "Reproduciendo música – di “{wake}”", hi: "संगीत चल रहा है – “{wake}” बोलें" },
    "state.speakingWake": { en: "Speaking… (say “{wake}” to interrupt)", zh: "回答中…（說「{wake}」可打斷）", es: "Hablando… (di “{wake}” para interrumpir)", hi: "बोल रहा है… (रोकने के लिए “{wake}” बोलें)" },
    "gate.tap": { en: "Tap to start", zh: "點一下開始", es: "Toca para empezar", hi: "शुरू करने के लिए टैप करें" },
    "gate.why": { en: "Your browser needs one tap before the assistant may listen and speak.", zh: "瀏覽器需要點一下，助理才能開始聽與說。", es: "Tu navegador necesita un toque antes de que el asistente pueda escuchar y hablar.", hi: "सहायक के सुनने और बोलने से पहले आपके ब्राउज़र को एक टैप चाहिए।" },
    "state.listening": { en: "Listening…", zh: "正在聽…", es: "Escuchando…", hi: "सुन रहा है…" },
    "state.hearing": { en: "Hearing you…", zh: "聽到你說話…", es: "Te oigo…", hi: "आपको सुन रहा है…" },
    "state.thinking": { en: "Thinking…", zh: "思考中…", es: "Pensando…", hi: "सोच रहा है…" },
    "state.speaking": { en: "Speaking…", zh: "回答中…", es: "Hablando…", hi: "बोल रहा है…" },
    "state.muted": { en: "Muted", zh: "已靜音", es: "Silenciado", hi: "म्यूट" },
    "state.paused": { en: "Paused – tap to resume", zh: "已暫停，點一下繼續", es: "En pausa – toca para continuar", hi: "रुका हुआ – जारी रखने के लिए टैप करें" },
    "state.error": { en: "Error", zh: "發生錯誤", es: "Error", hi: "त्रुटि" },
    "state.music": { en: "Playing music", zh: "播放音樂中", es: "Reproduciendo música", hi: "संगीत चल रहा है" },
    "state.hold": { en: "Hold the orb to talk", zh: "按住圓球說話", es: "Mantén pulsado el círculo para hablar", hi: "बोलने के लिए गोले को दबाए रखें" },
    "state.release": { en: "Release to send", zh: "放開送出", es: "Suelta para enviar", hi: "भेजने के लिए छोड़ें" },
    "heard": { en: "Heard: {lang}", zh: "聽到：{lang}", es: "Oído: {lang}", hi: "सुना: {lang}" },
    // buttons and accessible names
    "btn.sections": { en: "Sections", zh: "功能", es: "Secciones", hi: "अनुभाग" },
    "btn.settings": { en: "Settings", zh: "設定", es: "Ajustes", hi: "सेटिंग्स" },
    "btn.logout": { en: "Log out", zh: "登出", es: "Cerrar sesión", hi: "लॉग आउट" },
    "btn.mic": { en: "Mic", zh: "麥克風", es: "Micrófono", hi: "माइक" },
    "btn.muted": { en: "Muted", zh: "已靜音", es: "Silenciado", hi: "म्यूट" },
    "btn.mute": { en: "Mute", zh: "靜音", es: "Silenciar", hi: "म्यूट करें" },
    "btn.unmute": { en: "Unmute", zh: "取消靜音", es: "Activar sonido", hi: "अनम्यूट करें" },
    "btn.camera": { en: "Camera", zh: "相機", es: "Cámara", hi: "कैमरा" },
    "btn.cameraOn": { en: "Camera on", zh: "開啟相機", es: "Cámara activada", hi: "कैमरा चालू" },
    "btn.cameraOff": { en: "Camera off", zh: "關閉相機", es: "Cámara apagada", hi: "कैमरा बंद" },
    "btn.removePhoto": { en: "Remove photo", zh: "移除照片", es: "Quitar foto", hi: "फ़ोटो हटाएँ" },
    "btn.photo": { en: "Photo", zh: "照片", es: "Foto", hi: "फ़ोटो" },
    "btn.newChat": { en: "New chat", zh: "新對話", es: "Nueva conversación", hi: "नई बातचीत" },
    "btn.newChatTitle": { en: "Forget this conversation", zh: "忘記這段對話", es: "Olvidar esta conversación", hi: "यह बातचीत भूल जाएँ" },
    "btn.send": { en: "Send", zh: "送出", es: "Enviar", hi: "भेजें" },
    "btn.close": { en: "Close", zh: "關閉", es: "Cerrar", hi: "बंद करें" },
    "btn.replay": { en: "Replay", zh: "重播", es: "Repetir", hi: "फिर से चलाएँ" },
    "aria.assistant": { en: "Assistant", zh: "助理", es: "Asistente", hi: "सहायक" },
    "aria.controls": { en: "Controls", zh: "控制", es: "Controles", hi: "नियंत्रण" },
    "cam.badge": { en: "Camera", zh: "相機", es: "Cámara", hi: "कैमरा" },
    "cam.numbered": { en: "Camera {n}", zh: "相機 {n}", es: "Cámara {n}", hi: "कैमरा {n}" },
    "photo.alt": { en: "Uploaded photo", zh: "上傳的照片", es: "Foto subida", hi: "अपलोड की गई फ़ोटो" },
    // conversation
    "chat.title": { en: "Conversation", zh: "對話", es: "Conversación", hi: "बातचीत" },
    "chat.placeholder": { en: "Type a message…", zh: "輸入訊息…", es: "Escribe un mensaje…", hi: "संदेश लिखें…" },
    "chat.message": { en: "Message", zh: "訊息", es: "Mensaje", hi: "संदेश" },
    "chat.nothingHeard": { en: "(nothing recognised)", zh: "（沒有聽到內容）", es: "(no se reconoció nada)", hi: "(कुछ पहचाना नहीं गया)" },
    "chat.thumbAlt": { en: "Image sent with this message", zh: "隨訊息送出的圖片", es: "Imagen enviada con este mensaje", hi: "इस संदेश के साथ भेजी गई छवि" },
    "meta.voiceIn": { en: "voice in {s} s", zh: "{s} 秒後出聲", es: "voz en {s} s", hi: "{s} सेकंड में आवाज़" },
    "meta.replyIn": { en: "reply in {s} s", zh: "{s} 秒後回覆", es: "respuesta en {s} s", hi: "{s} सेकंड में जवाब" },
    // system messages in the conversation
    "sys.vadUnavailable": { en: "Voice detection unavailable; use hold-to-talk.", zh: "語音偵測無法啟動，請改用「按住說話」。", es: "Detección de voz no disponible; usa «mantener para hablar».", hi: "आवाज़ पहचान उपलब्ध नहीं है; दबाकर बोलें का उपयोग करें।" },
    "sys.cameraUnavailable": { en: "Camera not available", zh: "相機無法使用", es: "Cámara no disponible", hi: "कैमरा उपलब्ध नहीं है" },
    "sys.micUnavailable": { en: "Microphone not available", zh: "麥克風無法使用", es: "Micrófono no disponible", hi: "माइक्रोफ़ोन उपलब्ध नहीं है" },
    "sys.micReady": { en: "Microphone ready: hold while you speak.", zh: "麥克風已就緒，請按住說話。", es: "Micrófono listo: mantén pulsado mientras hablas.", hi: "माइक्रोफ़ोन तैयार: बोलते समय दबाए रखें।" },
    "sys.micBlocked": {
      en: "The microphone is blocked. Allow it for this site (the icon in the address bar), then tap the orb.",
      zh: "麥克風被封鎖。請在網址列的圖示允許這個網站使用麥克風，再點一下圓球。",
      es: "El micrófono está bloqueado. Permítelo para este sitio (el icono en la barra de direcciones) y luego toca el círculo.",
      hi: "माइक्रोफ़ोन अवरुद्ध है। इस साइट के लिए इसकी अनुमति दें (पता बार में आइकन), फिर गोले पर टैप करें।",
    },
    "sys.micBlockedWindows": {
      en: "Windows is blocking the microphone. Open Settings › Privacy & security › Microphone, turn on “Microphone access” and “Let desktop apps access your microphone”, then tap the orb.",
      zh: "Windows 封鎖了麥克風。請到「設定 › 隱私權與安全性 › 麥克風」開啟「麥克風存取」與「讓桌面應用程式存取您的麥克風」，再點一下圓球。",
      es: "Windows está bloqueando el micrófono. Abre Configuración › Privacidad y seguridad › Micrófono, activa “Acceso al micrófono” y “Permitir que las aplicaciones de escritorio accedan al micrófono”, y luego toca el círculo.",
      hi: "Windows माइक्रोफ़ोन को रोक रहा है। सेटिंग्स › गोपनीयता और सुरक्षा › माइक्रोफ़ोन खोलें, “माइक्रोफ़ोन एक्सेस” और “डेस्कटॉप ऐप्स को माइक्रोफ़ोन एक्सेस करने दें” चालू करें, फिर गोले पर टैप करें।",
    },
    "sys.micNoDevice": { en: "No microphone found. Connect one, then tap the orb.", zh: "找不到麥克風。請接上麥克風後點一下圓球。", es: "No se encontró ningún micrófono. Conecta uno y luego toca el círculo.", hi: "कोई माइक्रोफ़ोन नहीं मिला। एक जोड़ें, फिर गोले पर टैप करें।" },
    "sys.micRetrying": { en: "Microphone not ready, retrying…", zh: "麥克風尚未就緒，重試中…", es: "El micrófono no está listo, reintentando…", hi: "माइक्रोफ़ोन तैयार नहीं है, फिर से कोशिश हो रही है…" },
    "sys.wakeUnavailable": { en: "Wake word unavailable: tap the orb to talk while music plays.", zh: "喚醒詞無法使用：播放音樂時請點圓球說話。", es: "Palabra de activación no disponible: toca el círculo para hablar mientras suena la música.", hi: "वेक वर्ड उपलब्ध नहीं है: संगीत चलते समय बोलने के लिए गोले पर टैप करें।" },
    "sys.tooShort": { en: "Too short: hold while you speak.", zh: "太短了，請按住說話。", es: "Demasiado corto: mantén pulsado mientras hablas.", hi: "बहुत छोटा: बोलते समय दबाए रखें।" },
    "sys.badImage": { en: "Could not read that image.", zh: "無法讀取這張圖片。", es: "No se pudo leer esa imagen.", hi: "वह छवि पढ़ी नहीं जा सकी।" },
    "sys.connection": { en: "Connection problem. Please try again.", zh: "連線問題，請再試一次。", es: "Problema de conexión. Inténtalo de nuevo.", hi: "कनेक्शन में समस्या। कृपया फिर से कोशिश करें।" },
    "sys.newChat": { en: "New conversation.", zh: "新對話。", es: "Nueva conversación.", hi: "नई बातचीत।" },
    "sys.needHttps": { en: "This page needs HTTPS for the camera and microphone.", zh: "相機與麥克風需要 HTTPS。", es: "Esta página necesita HTTPS para la cámara y el micrófono.", hi: "कैमरा और माइक्रोफ़ोन के लिए इस पेज को HTTPS चाहिए।" },
    "sys.errorStatus": { en: "Error {status}", zh: "錯誤 {status}", es: "Error {status}", hi: "त्रुटि {status}" },
    // settings dialog
    "set.title": { en: "Settings", zh: "設定", es: "Ajustes", hi: "सेटिंग्स" },
    "set.uiLang": { en: "Interface language", zh: "介面語言", es: "Idioma de la interfaz", hi: "इंटरफ़ेस भाषा" },
    "set.language": { en: "Speech language", zh: "說話語言", es: "Idioma de voz", hi: "बोलने की भाषा" },
    "set.auto": { en: "Auto", zh: "自動", es: "Automático", hi: "स्वचालित" },
    "set.taigiNote": { en: "台語: replies in Mandarin (text and voice).", zh: "台語：以國語文字與語音回答。", es: "台語: responde en mandarín (texto y voz).", hi: "台語: मैंडरिन में जवाब (टेक्स्ट और आवाज़)।" },
    "set.input": { en: "Input", zh: "輸入方式", es: "Entrada", hi: "इनपुट" },
    "set.handsfree": { en: "Hands-free", zh: "免持", es: "Manos libres", hi: "हैंड्स-फ़्री" },
    "set.hold": { en: "Hold to talk", zh: "按住說話", es: "Mantener para hablar", hi: "दबाकर बोलें" },
    "set.silence": { en: "Silence before sending", zh: "停頓多久後送出", es: "Silencio antes de enviar", hi: "भेजने से पहले चुप्पी" },
    "set.autoPause": { en: "Auto-pause", zh: "無聲自動暫停", es: "Pausa automática", hi: "स्वतः विराम" },
    "set.min1": { en: "1 min", zh: "1 分鐘", es: "1 min", hi: "1 मिनट" },
    "set.min2": { en: "2 min", zh: "2 分鐘", es: "2 min", hi: "2 मिनट" },
    "set.min5": { en: "5 min", zh: "5 分鐘", es: "5 min", hi: "5 मिनट" },
    "set.never": { en: "Never", zh: "不暫停", es: "Nunca", hi: "कभी नहीं" },
    "set.wake": { en: "Wake word", zh: "喚醒詞", es: "Palabra de activación", hi: "वेक वर्ड" },
    "set.wakeOn": { en: "Wake word while music plays or the assistant speaks", zh: "播放音樂或回答時用喚醒詞", es: "Palabra de activación mientras suena música o habla el asistente", hi: "संगीत चलते या सहायक के बोलते समय वेक वर्ड" },
    "set.wakeWords": { en: "Wake words (comma-separated)", zh: "喚醒詞（以逗號分隔）", es: "Palabras de activación (separadas por comas)", hi: "वेक वर्ड (अल्पविराम से अलग)" },
    "set.wakeNote": {
      en: "While busy, the microphone audio goes to the server only to spot the wake word; it is discarded at once, never stored.",
      zh: "忙碌時麥克風聲音只送到伺服器偵測喚醒詞，立即丟棄，不會儲存。",
      es: "Mientras está ocupado, el audio del micrófono va al servidor solo para detectar la palabra de activación; se descarta de inmediato y nunca se guarda.",
      hi: "व्यस्त रहते समय माइक्रोफ़ोन की आवाज़ सर्वर पर केवल वेक वर्ड पहचानने के लिए जाती है; उसे तुरंत हटा दिया जाता है, कभी सहेजा नहीं जाता।",
    },
    "set.holdNote": { en: "Hold to talk is an accessibility option; hands-free is the default.", zh: "「按住說話」是無障礙選項，預設為免持。", es: "«Mantener para hablar» es una opción de accesibilidad; manos libres es lo predeterminado.", hi: "दबाकर बोलना एक सुलभता विकल्प है; हैंड्स-फ़्री डिफ़ॉल्ट है।" },
    "set.display": { en: "Display & sound", zh: "顯示與聲音", es: "Pantalla y sonido", hi: "डिस्प्ले और ध्वनि" },
    "set.speak": { en: "Speak replies", zh: "朗讀回答", es: "Leer las respuestas en voz alta", hi: "जवाब बोलकर सुनाएँ" },
    "set.autoNext": { en: "Autoplay next song", zh: "自動播放下一首", es: "Reproducir la siguiente canción automáticamente", hi: "अगला गाना अपने आप चलाएँ" },
    "set.transcript": { en: "Show transcript", zh: "顯示對話", es: "Mostrar transcripción", hi: "ट्रांसक्रिप्ट दिखाएँ" },
    "set.camera": { en: "Camera", zh: "相機", es: "Cámara", hi: "कैमरा" },
    "set.cameraOn": { en: "Camera on", zh: "開啟相機", es: "Cámara activada", hi: "कैमरा चालू" },
    "set.whichCamera": { en: "Which camera", zh: "鏡頭", es: "Qué cámara", hi: "कौन सा कैमरा" },
    "set.camDefault": { en: "Default", zh: "預設", es: "Predeterminada", hi: "डिफ़ॉल्ट" },
    "set.camFront": { en: "Front", zh: "前鏡頭", es: "Frontal", hi: "सामने वाला" },
    "set.camBack": { en: "Back", zh: "後鏡頭", es: "Trasera", hi: "पीछे वाला" },
    "set.reset": { en: "Reset", zh: "重設", es: "Restablecer", hi: "रीसेट करें" },
    "set.done": { en: "Done", zh: "完成", es: "Listo", hi: "हो गया" },
    "set.privacy": {
      en: "Settings are saved in this browser only; no audio, images or conversations are stored. Your display name and reports you send are kept on this server only.",
      zh: "設定只存在這個瀏覽器，不存任何語音、影像或對話。顯示名稱與你送出的回報只存在這台伺服器。",
      es: "Los ajustes se guardan solo en este navegador; no se almacena audio, imágenes ni conversaciones. Tu nombre visible y los informes que envías se guardan solo en este servidor.",
      hi: "सेटिंग्स केवल इसी ब्राउज़र में सहेजी जाती हैं; कोई ऑडियो, छवि या बातचीत संग्रहीत नहीं होती। आपका प्रदर्शित नाम और आपकी भेजी रिपोर्ट केवल इसी सर्वर पर रखी जाती हैं।",
    },
    // page footer
    "footer.privacy": {
      en: "No audio or images are recorded or stored; conversation text only if you turn on history in Settings. Documents stay until you delete them (unencrypted on the server disk). Tell people in view when the camera is on.",
      zh: "不錄音、不存影像；只有在設定中開啟對話紀錄時才保存對話文字。文件保存到你刪除為止（伺服器硬碟上未加密）。",
      es: "No se graba ni se guarda audio ni imágenes; el texto de las conversaciones solo si activas el historial en Ajustes. Avisa a las personas a la vista cuando la cámara esté encendida.",
      hi: "कोई ऑडियो या छवि रिकॉर्ड या संग्रहीत नहीं होती; बातचीत का टेक्स्ट केवल तब, जब आप सेटिंग्स में इतिहास चालू करें। कैमरा चालू होने पर सामने मौजूद लोगों को बताएँ।",
    },
    "footer.keys": { en: "M mute · Esc stop", zh: "M 靜音 · Esc 停止", es: "M silenciar · Esc detener", hi: "M म्यूट · Esc रोकें" },
    "btn.docUpload": { en: "Upload a document", zh: "上傳文件", es: "Subir un documento", hi: "दस्तावेज़ अपलोड करें" },
    "btn.photoTitle": { en: "Upload a photo", zh: "上傳照片", es: "Subir una foto", hi: "फ़ोटो अपलोड करें" },
    // login page
    "login.pageTitle": { en: "Log in · Vision Voice", zh: "登入 · Vision Voice", es: "Iniciar sesión · Vision Voice", hi: "लॉग इन · Vision Voice" },
    "login.username": { en: "Username", zh: "帳號", es: "Usuario", hi: "उपयोगकर्ता नाम" },
    "login.password": { en: "Password", zh: "密碼", es: "Contraseña", hi: "पासवर्ड" },
    "login.submit": { en: "Log in", zh: "登入", es: "Iniciar sesión", hi: "लॉग इन करें" },
    "login.expired": { en: "Session ended, please log in again.", zh: "連線已逾時，請重新登入。", es: "La sesión terminó, vuelve a iniciar sesión.", hi: "सत्र समाप्त हो गया, कृपया फिर से लॉग इन करें।" },
    "login.loggedOut": { en: "You have logged out.", zh: "已登出。", es: "Has cerrado sesión.", hi: "आपने लॉग आउट कर दिया है।" },
    "login.connection": { en: "Connection problem, please try again.", zh: "無法連線，請稍後再試。", es: "Problema de conexión, inténtalo de nuevo.", hi: "कनेक्शन में समस्या, कृपया फिर से कोशिश करें।" },
  });

  return { LANGS, HTML_LANG, LANG_LABELS, add, has, t, one, apply, setLang, getLang, onChange, keys, entry };
});
