// Vision Voice music (UI v3): the "music" card in the chat, the embedded YouTube player and the now-playing
// pill in the header. Loaded in the page as window.VVMusic; the pure helpers are also exported for Node tests
// (tests/js/music.test.js).
//
// Security/privacy notes:
//  - No YouTube script is loaded. The official embedded player (www.youtube-nocookie.com, allowed by the CSP
//    frame-src) is driven with the same postMessage protocol the IFrame API uses.
//  - Titles and channel names come from YouTube: they are only ever set with textContent / attributes.
//    innerHTML is used only for our own constant SVG icon strings.
//  - Every YouTube URL (embed, thumbnail, watch, search) is rebuilt here from a validated video id or an
//    encoded query; URLs from the server event are not used as-is.
"use strict";
(function (root, factory) {
  const api = factory(root);
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.VVMusic = api;
})(typeof self !== "undefined" ? self : this, function (root) {
  const EMBED_ORIGIN = "https://www.youtube-nocookie.com";
  const THUMB_ORIGIN = "https://i.ytimg.com";
  const STATES = new Set([-1, 0, 1, 2, 3, 5]); // unstarted, ended, playing, paused, buffering, cued
  const LISTEN_EVERY_MS = 250;
  const LISTEN_FOR_MS = 5000;
  const DUCK_LEVEL = 20;          // duck(): default volume while the wake word's command is heard
  const VOLUME_SETTLE_MS = 1500;  // after a setVolume, ignore the player's volume reports for this long (stale)

  // ---------------------------------------------------------------- strings (registered with VVI18n)
  const STRINGS = {
    "music.play": { en: "Play", zh: "播放" },
    "music.pause": { en: "Pause", zh: "暫停" },
    "music.resume": { en: "Resume", zh: "繼續" },
    "music.stop": { en: "Stop", zh: "停止" },
    "music.open": { en: "Open on YouTube", zh: "在 YouTube 開啟" },
    "music.search": { en: "Search on YouTube", zh: "在 YouTube 搜尋" },
    "music.others": { en: "Other results", zh: "其他結果" },
    "music.retry": { en: "Try again", zh: "再試一次" },
    "music.noKey": { en: "YouTube search isn't available here.", zh: "這裡無法使用 YouTube 搜尋。" },
    "music.error": { en: "YouTube search didn't work just now.", zh: "YouTube 搜尋暫時無法使用。" },
    "music.quota": { en: "YouTube search has reached today's limit.", zh: "今天的 YouTube 搜尋次數已用完。" },
    "music.rateLimited": { en: "Too many searches. Please wait a moment.", zh: "搜尋太頻繁，請稍等一下。" },
    "music.empty": { en: "No results for “{q}”.", zh: "找不到「{q}」的結果。" },
    "music.playerError": { en: "This video can't be played here.", zh: "這部影片無法在這裡播放。" },
    "music.nowPlaying": { en: "Now playing", zh: "正在播放" },
    "music.showPlayer": { en: "Show the player", zh: "顯示播放器" },
    "music.next": { en: "Next", zh: "下一首" },
    "music.previous": { en: "Previous", zh: "上一首" },
    "music.showAll": { en: "Show all ({n})", zh: "顯示全部（{n}）" },
    "music.showLess": { en: "Show less", zh: "收起" },
    "music.queue": { en: "Up next", zh: "播放清單" },
    "music.unavailable": { en: "Unavailable", zh: "無法播放" },
  };
  const MAX_SINGLE = 3;   // results kept on a single-song card
  const MAX_LIST = 10;    // results kept on a song-list card
  const QUEUE_FOLD = 5;   // queue rows shown before "Show all"
  const QUEUE_FOLD_PHONE = 3;   // on phones (<= 480 px) the queue folds to 3; "Show all" opens a bottom sheet
  const PHONE_QUERY = "(max-width: 480px)";
  // Queue fold for the current window width (pure: pass the matchMedia result for tests).
  function queueFold(isPhone) { return isPhone ? QUEUE_FOLD_PHONE : QUEUE_FOLD; }
  function isPhoneWidth() {
    try { return !!(root && root.matchMedia && root.matchMedia(PHONE_QUERY).matches); } catch { return false; }
  }
  const FALLBACK_KEY = { no_key: "music.noKey", error: "music.error", quota: "music.quota",
    rate_limited: "music.rateLimited", empty: "music.empty" };

  if (root && root.VVI18n && typeof root.VVI18n.add === "function") root.VVI18n.add(STRINGS);

  // ---------------------------------------------------------------- pure helpers
  function isValidVideoId(id) {
    return typeof id === "string" && /^[A-Za-z0-9_-]{11}$/.test(id);
  }

  // 269 -> "4:29", 3723 -> "1:02:03"; null / invalid -> "".
  function formatDuration(s) {
    if (s === null || s === undefined || s === "" || typeof s === "boolean") return "";
    const n = Math.round(Number(s));
    if (!Number.isFinite(n) || n < 0) return "";
    const h = Math.floor(n / 3600), m = Math.floor((n % 3600) / 60), sec = n % 60;
    const pad = (x) => String(x).padStart(2, "0");
    return h ? `${h}:${pad(m)}:${pad(sec)}` : `${m}:${pad(sec)}`;
  }

  // The player URL. `origin` (this page's origin) is required by the player for postMessage control.
  function embedUrl(id, origin) {
    if (!isValidVideoId(id)) return null;
    let u = `${EMBED_ORIGIN}/embed/${id}?enablejsapi=1&autoplay=1&playsinline=1&rel=0`;
    if (typeof origin === "string" && /^https?:\/\/[A-Za-z0-9.\-[\]:]+$/.test(origin)) u += `&origin=${encodeURIComponent(origin)}`;
    return u;
  }

  function thumbUrl(id) {
    return isValidVideoId(id) ? `${THUMB_ORIGIN}/vi/${id}/mqdefault.jpg` : null;
  }

  function watchUrl(id) {
    return isValidVideoId(id) ? `https://www.youtube.com/watch?v=${id}` : null;
  }

  function searchUrl(query) {
    const q = encodeURIComponent(String(query == null ? "" : query).trim()).replace(/%20/g, "+");
    return `https://www.youtube.com/results?search_query=${q}`;
  }

  // Player -> page message (event.data, usually a JSON string) -> a small description, or null.
  function parsePlayerMessage(data) {
    let m = data;
    if (typeof m === "string") {
      if (m.length > 200000) return null;
      try { m = JSON.parse(m); } catch { return null; }
    }
    if (!m || typeof m !== "object" || Array.isArray(m) || typeof m.event !== "string") return null;
    const info = m.info;
    const state = (v) => (typeof v === "number" && STATES.has(v) ? { kind: "state", state: v } : null);
    // infoDelivery / initialDelivery may also report the player's volume (0-100): added as `volume` to the state,
    // or {kind: "volume", volume} when it comes alone.
    const withVolume = (r, o) => {
      const v = o && typeof o === "object" ? cleanVolume(o.volume) : null;
      if (v === null) return r;
      return r ? { ...r, volume: v } : { kind: "volume", volume: v };
    };
    switch (m.event) {
      case "onReady":
        return { kind: "ready" };
      case "onStateChange":
        return state(info);
      case "infoDelivery":
        return info && typeof info === "object" ? withVolume(state(info.playerState), info) : null;
      case "initialDelivery":
        return withVolume((info && typeof info === "object" && state(info.playerState)) || { kind: "ready" }, info);
      case "onError":
        return { kind: "error", code: typeof info === "number" ? info : null };
      default:
        return null;
    }
  }

  // A player volume 0-100 (rounded), or null.
  function cleanVolume(v) {
    return typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 100 ? Math.round(v) : null;
  }

  // Page -> player messages (the IFrame API's wire format).
  function commandMessage(func, args = [], id = 1) {
    return JSON.stringify({ event: "command", func: String(func), args: Array.isArray(args) ? args : [], id, channel: "widget" });
  }

  function listeningMessage(id = 1) {
    return JSON.stringify({ event: "listening", id, channel: "widget" });
  }

  // The server's search_url if it is a plain YouTube search link; else rebuilt from the query.
  function safeSearchUrl(ev) {
    const s = ev && ev.search_url;
    if (typeof s === "string" && /^https:\/\/www\.youtube\.com\/results\?search_query=[^#\s"<>]*$/.test(s)) return s;
    return searchUrl(ev && ev.query);
  }

  function isListMode(ev) { return !!ev && ev.mode === "list"; }

  // Results with a valid id only (the rest is dropped); at most 3 (single mode) or 10 (list mode).
  function cleanResults(ev) {
    const list = ev && Array.isArray(ev.results) ? ev.results : [];
    return list.filter((r) => r && isValidVideoId(r.id)).slice(0, isListMode(ev) ? MAX_LIST : MAX_SINGLE).map((r) => ({
      id: r.id,
      title: typeof r.title === "string" && r.title.trim() ? r.title.trim() : "YouTube",
      channel: typeof r.channel === "string" ? r.channel.trim() : "",
      duration_s: typeof r.duration_s === "number" ? r.duration_s : null,
    }));
  }

  // ---------------------------------------------------------------- queue model (song lists)
  // Index after / before i in a queue of n, skipping the indexes in `skip` (a Set or an array, optional);
  // -1 when there is none. An i outside 0..n-1 has no neighbours (-1).
  const skipped = (skip, j) => !!skip && (typeof skip.has === "function" ? skip.has(j) : Array.isArray(skip) && skip.includes(j));
  function validIndex(i, n) { return Number.isInteger(i) && Number.isInteger(n) && i >= 0 && i < n; }
  function queueNext(i, n, skip) {
    if (!validIndex(i, n)) return -1;
    for (let j = i + 1; j < n; j++) if (!skipped(skip, j)) return j;
    return -1;
  }
  function queuePrev(i, n, skip) {
    if (!validIndex(i, n)) return -1;
    for (let j = i - 1; j >= 0; j--) if (!skipped(skip, j)) return j;
    return -1;
  }
  // How many queue rows to show: all when expanded or short; folded = the first `fold` rows, more if the current
  // song is further down (it stays visible).
  function queueVisible(n, current, expanded, fold = QUEUE_FOLD) {
    if (!Number.isInteger(n) || n <= 0) return 0;
    if (expanded || n <= fold) return n;
    return Math.min(n, Math.max(fold, Number.isInteger(current) ? current + 1 : 0));
  }
  // What to do when the player stops by itself: {action: "next", index} or {action: "end", reason, code}.
  // kind: "ended" (state 0) or "error" (code = the player's error number). Song lists move on (auto-next for
  // "ended" only when autoNext is on; every error skips to the next playable song); single cards just end.
  function afterStop({ kind, code = null, list = false, autoNext = true, index = 0, n = 0, skip = null }) {
    const reason = kind === "error" ? "error" : "ended";
    if (list && (reason === "error" || autoNext)) {
      const j = queueNext(index, n, skip);
      if (j >= 0) return { action: "next", index: j };
    }
    return reason === "error" ? { action: "end", reason, code } : { action: "end", reason };
  }

  // ---------------------------------------------------------------- icons (constant strings, our own)
  const svg = (d) => `<svg class="mi" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="${d}"/></svg>`;
  const ICON = {
    play: svg("M8 5.5v13a1 1 0 0 0 1.5.86l10.2-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5z"),
    pause: svg("M7 5h3.5v14H7zm6.5 0H17v14h-3.5z"),
    stop: svg("M6.5 6.5h11v11h-11z"),
    open: svg("M14 4h6v6h-2V7.4l-7.3 7.3-1.4-1.4L16.6 6H14zM5 6h6v2H6v10h10v-5h2v6a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1z"),
    search: svg("M10 4a6 6 0 0 1 4.8 9.6l4.8 4.8-1.4 1.4-4.8-4.8A6 6 0 1 1 10 4zm0 2a4 4 0 1 0 0 8 4 4 0 0 0 0-8z"),
    next: svg("M6 6.2v11.6a.8.8 0 0 0 1.2.7l8.3-5.8a.8.8 0 0 0 0-1.4L7.2 5.5a.8.8 0 0 0-1.2.7zM16 6h2.2v12H16z"),
    prev: svg("M18 6.2v11.6a.8.8 0 0 1-1.2.7l-8.3-5.8a.8.8 0 0 1 0-1.4l8.3-5.8a.8.8 0 0 1 1.2.7zM5.8 6H8v12H5.8z"),
    note: svg("M17 3v11.5a3.5 3.5 0 1 1-2-3.16V7H9v9.5a3.5 3.5 0 1 1-2-3.16V5z"),
  };

  // ---------------------------------------------------------------- the controller (browser only)
  function create(opts = {}) {
    const doc = root.document;
    if (!doc) throw new Error("VVMusic.create needs a document");
    if (root.VVI18n && typeof root.VVI18n.add === "function") root.VVI18n.add(STRINGS);

    const t = (key) => {
      if (typeof opts.t === "function") { const s = opts.t(key); if (s && s !== key) return s; }
      if (root.VVI18n && typeof root.VVI18n.t === "function") { const s = root.VVI18n.t(key); if (s && s !== key) return s; }
      const e = STRINGS[key];
      return e ? `${e.en} ${e.zh}` : key;
    };
    const call = (name, ...args) => {
      if (typeof opts[name] !== "function") return undefined;
      try { return opts[name](...args); } catch (err) { console.error(`VVMusic ${name}`, err); return undefined; }
    };
    const pill = opts.nowPlayingEl || null;
    let seq = 0;
    let active = null; // { card, result, iframe, win, id, paused, heard, listenTimer, watchTimer }
    const cardState = new WeakMap(); // card element -> { ev, results, current }
    // Ducking (hands-free wake word): the music is turned down while a command is heard, then restored.
    // volume = the user's volume as last reported by the player (default 100), not updated while ducked.
    // The duck belongs to the controller, not to one player: next / previous / auto-next keep it (the new player
    // gets the ducked volume as soon as it answers) until unduck(); stop / end / error clear it.
    const duckState = { ducked: false, level: DUCK_LEVEL, restore: 100, volume: 100, settleUntil: 0 };

    // ------------------------------------------------ small DOM helpers
    function el(tag, cls, text) {
      const e = doc.createElement(tag);
      if (cls) e.className = cls;
      if (text != null) e.textContent = text;
      return e;
    }
    // A label kept up to date by refreshTexts(): data-mkey = text key, data-mvars = JSON placeholder values
    // ({q}, {n}, ...).
    function label(e, key, vars) {
      e.setAttribute("data-mkey", key);
      if (vars) e.setAttribute("data-mvars", JSON.stringify(vars));
      else e.removeAttribute("data-mvars");
      e.textContent = fill(t(key), vars);
      return e;
    }
    function ariaLabel(e, key) {
      e.setAttribute("data-mkey-aria", key);
      e.setAttribute("aria-label", t(key));
      e.title = t(key);
      return e;
    }
    // Placeholders are filled here (opts.t takes a key only). Values are plain text (set with textContent).
    function fill(s, vars) {
      if (!vars || typeof vars !== "object") return s;
      return s.replace(/\{(\w+)\}/g, (m, k) => (Object.prototype.hasOwnProperty.call(vars, k) ? String(vars[k]) : m));
    }
    function varsOf(e) {
      const v = e.getAttribute("data-mvars");
      if (!v) return null;
      try { return JSON.parse(v); } catch { return null; }
    }
    function iconButton(cls, icon, key, withText) {
      const b = el("button", cls);
      b.type = "button";
      b.innerHTML = ICON[icon]; // constant
      if (withText) b.appendChild(label(el("span", "ml"), key));
      else ariaLabel(b, key);
      return b;
    }
    function linkButton(cls, href, icon, key) {
      const a = el("a", cls);
      a.href = href;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.innerHTML = ICON[icon]; // constant
      a.appendChild(label(el("span", "ml"), key));
      return a;
    }
    function thumbImg(id, alt, cls) {
      const img = el("img", cls);
      img.loading = "lazy";
      img.decoding = "async";
      img.alt = alt;
      img.src = thumbUrl(id);
      return img;
    }

    // ------------------------------------------------ cards
    function card(ev) {
      const c = el("div", "music-card");
      const results = cleanResults(ev);
      const status = ev && ev.status === "ok" && results.length ? "ok" : (ev && FALLBACK_KEY[ev.status] ? ev.status : "error");
      c.setAttribute("data-status", status);
      if (status === "ok") {
        // list: song-list card (queue); unavailable: indexes the player refused; expanded: queue unfolded
        cardState.set(c, { ev, results, current: results[0], list: isListMode(ev), unavailable: new Set(), expanded: false });
        c.classList.toggle("is-list", isListMode(ev));
        renderOk(c);
      } else {
        renderFallback(c, ev || {}, status);
      }
      return c;
    }

    function renderFallback(c, ev, status) {
      c.textContent = "";
      const q = typeof ev.query === "string" ? ev.query : "";
      const head = el("div", "mc-fallback");
      const icon = el("span", "mc-ficon");
      icon.innerHTML = ICON.note; // constant
      head.append(icon, label(el("p", "mc-ftext"), FALLBACK_KEY[status], status === "empty" ? { q } : null));
      const actions = el("div", "mc-actions");
      actions.appendChild(linkButton("mc-btn mc-primary", safeSearchUrl(ev), "search", "music.search"));
      if (typeof opts.searchMore === "function" && q && status !== "no_key" && status !== "empty") {
        const retry = iconButton("mc-btn", "search", "music.retry", true);
        retry.addEventListener("click", () => retrySearch(c, q, retry));
        actions.appendChild(retry);
      }
      c.append(head, actions);
    }

    async function retrySearch(c, q, btn) {
      btn.disabled = true;
      let ev = null;
      try { ev = await opts.searchMore(q); } catch (err) { console.error("VVMusic searchMore", err); }
      if (!ev) { btn.disabled = false; return; }
      const fresh = card(ev);
      c.replaceWith(fresh);
    }

    function renderOk(c) {
      const st = cardState.get(c);
      const r = st.current;
      c.textContent = "";

      const media = el("div", "mc-media");
      const thumbBtn = el("button", "mc-thumb");
      thumbBtn.type = "button";
      ariaLabel(thumbBtn, "music.play");
      thumbBtn.appendChild(thumbImg(r.id, r.title, "mc-img"));
      const overlay = el("span", "mc-overlay");
      overlay.innerHTML = ICON.play; // constant
      thumbBtn.appendChild(overlay);
      const dur = formatDuration(r.duration_s);
      if (dur) thumbBtn.appendChild(el("span", "mc-dur", dur));
      thumbBtn.addEventListener("click", () => play(r, c));
      media.appendChild(thumbBtn);

      const info = el("div", "mc-info");
      info.appendChild(el("div", "mc-title", r.title));
      const sub = [r.channel, dur].filter(Boolean).join(" · ");
      if (sub) info.appendChild(el("div", "mc-sub", sub));

      const msg = el("p", "mc-msg");
      msg.hidden = true;

      const actions = el("div", "mc-actions");
      const playBtn = iconButton("mc-btn mc-play", "play", "music.play", true);
      playBtn.addEventListener("click", () => play(r, c));
      const pauseBtn = iconButton("mc-btn mc-toggle", "pause", "music.pause", true);
      pauseBtn.addEventListener("click", () => (active && active.card === c && active.paused ? resume() : pause()));
      // List cards: ⏹ is icon-only like ⏮/⏭, so the ⏮ ⏸ ⏭ ⏹ row stays on one line on phones.
      const stopBtn = st.list ? iconButton("mc-btn mc-icon mc-stop", "stop", "music.stop", false)
        : iconButton("mc-btn mc-stop", "stop", "music.stop", true);
      stopBtn.addEventListener("click", () => { if (active && active.card === c) stop(); });
      if (st.list) {
        // ⏮ ⏸/▶ ⏭ ⏹ (+ Play before the first start).
        const prevBtn = iconButton("mc-btn mc-icon mc-prev", "prev", "music.previous", false);
        prevBtn.addEventListener("click", () => step(c, -1));
        const nextBtn = iconButton("mc-btn mc-icon mc-next", "next", "music.next", false);
        nextBtn.addEventListener("click", () => step(c, 1));
        actions.append(playBtn, prevBtn, pauseBtn, nextBtn, stopBtn, linkButton("mc-btn mc-open", watchUrl(r.id), "open", "music.open"));
      } else {
        actions.append(playBtn, pauseBtn, stopBtn, linkButton("mc-btn mc-open", watchUrl(r.id), "open", "music.open"));
      }

      c.append(media, info, msg, actions);

      if (st.list) {
        renderQueue(c, st);
        syncCard(c);
        return;
      }
      const others = st.results.filter((x) => x.id !== r.id).slice(0, 2);
      if (others.length) {
        const box = el("div", "mc-others");
        box.appendChild(label(el("div", "mc-others-h"), "music.others"));
        const ul = el("ul", "mc-olist");
        for (const o of others) {
          const li = el("li");
          const b = el("button", "mc-other");
          b.type = "button";
          b.appendChild(thumbImg(o.id, "", "mc-othumb"));
          const txt = el("span", "mc-otext");
          txt.appendChild(el("span", "mc-otitle", o.title));
          const od = [o.channel, formatDuration(o.duration_s)].filter(Boolean).join(" · ");
          if (od) txt.appendChild(el("span", "mc-osub", od));
          b.appendChild(txt);
          b.addEventListener("click", () => play(o, c));
          li.appendChild(b);
          ul.appendChild(li);
        }
        box.appendChild(ul);
        c.appendChild(box);
      }
      syncCard(c);
    }

    // The numbered queue of a song-list card: every result, the current one highlighted, tap to jump.
    function renderQueue(c, st) {
      const cur = indexOf(st, st.current);
      const phone = isPhoneWidth();
      const fold = queueFold(phone);
      const sheet = phone && st.expanded;   // phones: the full list is a bottom sheet, not a longer card
      const box = el("div", "mc-queue" + (sheet ? " is-sheet" : ""));
      if (sheet) { box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true"); }
      box.appendChild(label(el("div", "mc-others-h"), "music.queue"));
      const ol = el("ol", "mc-qlist");
      const shown = queueVisible(st.results.length, cur, st.expanded, fold);
      st.results.slice(0, shown).forEach((o, i) => {
        const li = el("li");
        const b = el("button", "mc-qrow");
        b.type = "button";
        if (i === cur) { b.classList.add("is-current"); b.setAttribute("aria-current", "true"); }
        const bad = st.unavailable.has(i);
        if (bad) b.classList.add("is-unavailable");
        b.appendChild(el("span", "mc-qnum", String(i + 1)));
        b.appendChild(thumbImg(o.id, "", "mc-qthumb"));
        // queue rows have their own classes (mc-q*); mc-otext/mc-otitle stay for older selectors and tests
        const txt = el("span", "mc-otext mc-qtext");
        txt.appendChild(el("span", "mc-otitle mc-qtitle", o.title));
        const d = formatDuration(o.duration_s);
        if (bad) txt.appendChild(label(el("span", "mc-osub mc-qsub mc-qbad"), "music.unavailable"));
        else if (o.channel || d) {
          const sub = el("span", "mc-osub mc-qsub", o.channel || "");
          if (d) sub.appendChild(el("span", "mc-qdur-inline", d));   // shown under the title on phones
          txt.appendChild(sub);
        }
        b.appendChild(txt);
        if (d) b.appendChild(el("span", "mc-qdur", d));
        b.addEventListener("click", () => { if (sheet) closeSheet(c, st); play(o, c); });
        li.appendChild(b);
        ol.appendChild(li);
      });
      box.appendChild(ol);
      if (shown < st.results.length || (st.expanded && st.results.length > fold)) {
        const more = el("button", "mc-qmore");
        more.type = "button";
        more.setAttribute("aria-expanded", st.expanded ? "true" : "false");
        if (st.expanded) label(more, "music.showLess");
        else label(more, "music.showAll", { n: st.results.length });
        more.addEventListener("click", () => {
          st.expanded = !st.expanded;
          rerenderQueue(c, st);
          const btn = c.querySelector(".mc-qmore");
          if (btn) btn.focus();
        });
        box.appendChild(more);
      }
      if (sheet) {
        box.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); closeSheet(c, st); } });
        const scrim = el("div", "mc-scrim");
        scrim.addEventListener("click", () => closeSheet(c, st));
        c.appendChild(scrim);
      }
      if (root.document && root.document.body) root.document.body.classList.toggle("mc-sheet-open", sheet);
      c.appendChild(box);
    }
    function rerenderQueue(c, st) {
      for (const x of c.querySelectorAll(".mc-queue, .mc-scrim")) x.remove();
      renderQueue(c, st);
    }
    function closeSheet(c, st) {
      st.expanded = false;
      rerenderQueue(c, st);
      const btn = c.querySelector(".mc-qmore");
      if (btn) btn.focus();
    }

    function indexOf(st, r) { return r ? st.results.findIndex((x) => x.id === r.id) : -1; }

    // Card buttons and classes after a state change.
    function syncCard(c) {
      const mine = active && active.card === c;
      c.classList.toggle("is-playing", !!mine);
      c.classList.toggle("is-paused", !!(mine && active.paused));
      const tg = c.querySelector(".mc-toggle");
      if (tg) {
        const paused = !!(mine && active.paused);
        tg.innerHTML = paused ? ICON.play : ICON.pause; // constant
        tg.appendChild(label(el("span", "ml"), paused ? "music.resume" : "music.pause"));
      }
      const st = cardState.get(c);
      if (st && st.list) {
        const i = indexOf(st, st.current), n = st.results.length;
        const pv = c.querySelector(".mc-prev"), nx = c.querySelector(".mc-next");
        if (pv) pv.disabled = queuePrev(i, n, st.unavailable) < 0;
        if (nx) nx.disabled = queueNext(i, n, st.unavailable) < 0;
      }
    }

    // ⏮ / ⏭ on a card (dir -1 / +1): the previous / next playable song of that card's queue.
    function step(c, dir) {
      const st = cardState.get(c);
      if (!st || !st.list) return false;
      const i = indexOf(st, st.current), n = st.results.length;
      const j = dir > 0 ? queueNext(i, n, st.unavailable) : queuePrev(i, n, st.unavailable);
      if (j < 0) return false;
      return play(st.results[j], c);
    }
    function activeList() {
      const st = active && cardState.get(active.card);
      return st && st.list ? st : null;
    }
    function hasStep(dir) {
      const st = activeList();
      if (!st) return false;
      const i = indexOf(st, st.current), n = st.results.length;
      return (dir > 0 ? queueNext(i, n, st.unavailable) : queuePrev(i, n, st.unavailable)) >= 0;
    }

    // ------------------------------------------------ player
    function play(result, cardEl) {
      const c = cardEl || (active && active.card);
      const st = c && cardState.get(c);
      if (!st || !result || !isValidVideoId(result.id)) return false;
      const r = st.results.find((x) => x.id === result.id) || cleanResults({ results: [result] })[0];
      // Only one player: the previous song stops; "replaced" tells the app not to resume listening in between.
      if (teardown()) call("onPlayEnd", "replaced");

      st.current = r;
      renderOk(c);
      const id = `vv-yt-${++seq}`;
      const iframe = el("iframe", "mc-frame");
      iframe.id = id;
      iframe.title = r.title;
      iframe.allow = "autoplay; encrypted-media; picture-in-picture";
      iframe.referrerPolicy = "strict-origin-when-cross-origin";
      iframe.loading = "eager";
      iframe.allowFullscreen = true;
      const origin = root.location && root.location.origin;
      iframe.src = embedUrl(r.id, origin);
      const media = c.querySelector(".mc-media");
      media.querySelector(".mc-thumb").hidden = true;
      media.appendChild(iframe);

      active = { card: c, result: r, iframe, id, paused: false, heard: false, listenTimer: null, watchTimer: null,
        wantVolume: null };
      const a = active;
      if (duckState.ducked) setVolume(a, duckState.level);
      iframe.addEventListener("load", () => startListening(a));
      // The card can be removed from the page (e.g. "New chat" clears the log): then the player is gone too.
      a.watchTimer = setInterval(() => { if (active === a && !c.isConnected) finish("stopped"); }, 1000);
      syncCard(c);
      syncPill();
      call("onPlayStart", { id: r.id, title: r.title, channel: r.channel, duration_s: r.duration_s, url: watchUrl(r.id), cardEl: c });
      return true;
    }

    // Tell the player we listen (repeat until it answers; it may not be ready right after "load").
    function startListening(a) {
      if (active !== a || a.heard) return;
      clearInterval(a.listenTimer);
      const started = Date.now();
      const send = () => {
        if (active !== a || a.heard || Date.now() - started > LISTEN_FOR_MS) { clearInterval(a.listenTimer); return; }
        post(a, listeningMessage(a.id));
      };
      send();
      a.listenTimer = setInterval(send, LISTEN_EVERY_MS);
    }

    function post(a, msg) {
      try {
        const w = a.iframe.contentWindow;
        if (w) w.postMessage(msg, EMBED_ORIGIN);
      } catch { /* frame gone */ }
    }

    function onMessage(e) {
      const a = active;
      if (!a || e.origin !== EMBED_ORIGIN || e.source !== a.iframe.contentWindow) return;
      const m = parsePlayerMessage(e.data);
      if (!m) return;
      if (!a.heard) {
        a.heard = true;
        clearInterval(a.listenTimer);
        post(a, commandMessage("addEventListener", ["onStateChange"], a.id));
        post(a, commandMessage("addEventListener", ["onError"], a.id));
        // A volume asked before the player answered (duck / unduck around a song change) is sent again now.
        if (a.wantVolume !== null) post(a, commandMessage("setVolume", [a.wantVolume], a.id));
      }
      if (typeof m.volume === "number" && !duckState.ducked && Date.now() >= duckState.settleUntil) {
        duckState.volume = m.volume;
      }
      if (m.kind === "state") {
        if (m.state === 0) stoppedByPlayer(a, "ended", null);
        else if (m.state === 1 && a.paused) { a.paused = false; syncAll(); call("onResume"); }
        else if (m.state === 2 && !a.paused) { a.paused = true; syncAll(); call("onPause"); }
      } else if (m.kind === "error") {
        stoppedByPlayer(a, "error", m.code);
      }
    }

    // The song ended or the player refused/failed it. Song lists move on to the next playable song (the app sees
    // onPlayEnd("replaced") then onPlayStart, as for any play()); otherwise onPlayEnd("ended" | "error", code).
    function stoppedByPlayer(a, kind, code) {
      const c = a.card;
      const st = cardState.get(c);
      const i = st ? indexOf(st, st.current) : -1;
      if (st && st.list && kind === "error" && i >= 0) st.unavailable.add(i);   // greyed "Unavailable" row
      const autoNext = typeof opts.autoNext === "function" ? call("autoNext") !== false : true;
      const d = afterStop({ kind, code, list: !!(st && st.list), autoNext, index: i, n: st ? st.results.length : 0,
        skip: st ? st.unavailable : null });
      if (d.action === "next" && c.isConnected) { play(st.results[d.index], c); return; }
      if (d.reason === "error") {
        finish("error", code);
        if (st && st.list) renderOk(c);   // show the "Unavailable" mark on the last row too
        const msg = c.querySelector(".mc-msg");
        if (msg) { label(msg, "music.playerError"); msg.hidden = false; }
      } else {
        finish("ended");
      }
    }
    if (typeof root.addEventListener === "function") root.addEventListener("message", onMessage);

    function syncAll() { if (active) syncCard(active.card); syncPill(); }

    function pause() {
      if (!active || active.paused) return;
      post(active, commandMessage("pauseVideo", [], active.id));
      active.paused = true; // optimistic: also right when the player never answers
      syncAll();
      call("onPause");
    }

    function resume() {
      if (!active || !active.paused) return;
      post(active, commandMessage("playVideo", [], active.id));
      active.paused = false;
      syncAll();
      call("onResume");
    }

    function stop() { if (active) finish("stopped"); }

    // ------------------------------------------------ ducking
    function setVolume(a, v) {
      a.wantVolume = v;
      duckState.settleUntil = Date.now() + VOLUME_SETTLE_MS;
      post(a, commandMessage("setVolume", [v], a.id));
    }

    // Turn the music down to `level` (0-100, default 20). Remembers the volume to restore; ducking again (even at
    // another level) keeps the first one. Returns false (no-op) when there is no player.
    function duck(level = DUCK_LEVEL) {
      if (!active) return false;
      const v = cleanVolume(Number(level));
      const lvl = v === null ? DUCK_LEVEL : v;
      if (!duckState.ducked) {
        duckState.ducked = true;
        duckState.restore = duckState.volume;
      }
      duckState.level = lvl;
      setVolume(active, lvl);
      return true;
    }

    // Restore the volume remembered by duck(). Returns false (no-op) when not ducked.
    function unduck() {
      if (!duckState.ducked) return false;
      duckState.ducked = false;
      if (active) setVolume(active, duckState.restore);
      return true;
    }

    // Song lists: the next / previous playable song of the active card (false when there is none or the active
    // card is a single-song card).
    function next() { return hasStep(1) ? step(active.card, 1) : false; }
    function previous() { return hasStep(-1) ? step(active.card, -1) : false; }

    // Remove the player (the card stays) without telling the app.
    function teardown() {
      const a = active;
      if (!a) return null;
      active = null;
      clearInterval(a.listenTimer);
      clearInterval(a.watchTimer);
      a.iframe.remove();
      const th = a.card.querySelector(".mc-thumb");
      if (th) th.hidden = false;
      syncCard(a.card);
      return a;
    }

    function finish(reason, code) {   // code: the player's error number (101/150/153 = embedding refused)
      if (!active) return;
      // The song is over (stopped / ended / error / card gone): the duck ends with it. The player is told the
      // normal volume first (YouTube may remember the volume for the next embed).
      if (duckState.ducked) unduck();
      teardown();
      syncPill();
      call("onPlayEnd", reason, code);
    }

    // ------------------------------------------------ now-playing pill
    let pillParts = null;
    function buildPill() {
      pill.textContent = "";
      pill.setAttribute("role", "group");
      ariaLabel(pill, "music.nowPlaying");
      pill.removeAttribute("title");
      const titleBtn = el("button", "np-title");
      titleBtn.type = "button";
      titleBtn.setAttribute("data-mkey-title", "music.showPlayer");
      titleBtn.title = t("music.showPlayer");
      titleBtn.innerHTML = ICON.note; // constant
      const text = el("span", "np-text");
      titleBtn.appendChild(text);
      titleBtn.addEventListener("click", () => {
        if (!active) return;
        if (typeof opts.onReveal === "function") call("onReveal", active.card); // e.g. switch back to home first
        else active.card.scrollIntoView({ block: "nearest", behavior: "smooth" });
      });
      const toggle = el("button", "np-btn np-toggle");
      toggle.type = "button";
      toggle.addEventListener("click", () => (active && active.paused ? resume() : pause()));
      const stopBtn = iconButton("np-btn np-stop", "stop", "music.stop", false);
      stopBtn.addEventListener("click", stop);
      // ⏮ / ⏭: song lists only (hidden otherwise; ⏮ is also hidden on narrow phones, see music.css).
      const prevBtn = iconButton("np-btn np-prev", "prev", "music.previous", false);
      prevBtn.addEventListener("click", previous);
      const nextBtn = iconButton("np-btn np-next", "next", "music.next", false);
      nextBtn.addEventListener("click", next);
      pill.append(titleBtn, prevBtn, toggle, nextBtn, stopBtn);
      pillParts = { titleBtn, text, toggle, prevBtn, nextBtn };
    }

    function syncPill() {
      if (!pill) return;
      if (!pillParts) buildPill();
      if (!active) {
        pill.hidden = true;
        pill.classList.remove("is-paused");
        pillParts.text.textContent = "";
        return;
      }
      pillParts.text.textContent = active.result.title;
      pillParts.titleBtn.setAttribute("aria-label", `${t("music.showPlayer")}: ${active.result.title}`);
      pillParts.toggle.innerHTML = active.paused ? ICON.play : ICON.pause; // constant
      ariaLabel(pillParts.toggle, active.paused ? "music.resume" : "music.pause");
      pill.classList.toggle("is-paused", active.paused);
      const list = !!activeList();
      pill.classList.toggle("is-list", list);
      pillParts.prevBtn.hidden = !list;
      pillParts.nextBtn.hidden = !list;
      pillParts.prevBtn.disabled = !hasStep(-1);
      pillParts.nextBtn.disabled = !hasStep(1);
      pill.hidden = false;
    }

    // ------------------------------------------------ language change
    function refreshTexts() {
      for (const e of doc.querySelectorAll(".music-card [data-mkey], .now-playing [data-mkey]")) {
        e.textContent = fill(t(e.getAttribute("data-mkey")), varsOf(e));
      }
      for (const e of doc.querySelectorAll(".music-card [data-mkey-aria], .now-playing[data-mkey-aria], .now-playing [data-mkey-aria]")) {
        const s = t(e.getAttribute("data-mkey-aria"));
        e.setAttribute("aria-label", s);
        if (e !== pill) e.title = s;
      }
      for (const e of doc.querySelectorAll(".now-playing [data-mkey-title]")) e.title = t(e.getAttribute("data-mkey-title"));
      syncPill();
    }

    if (pill) syncPill();

    return {
      card, play, pause, resume, stop, next, previous, refreshTexts, duck, unduck,
      isDucked: () => duckState.ducked,
      hasNext: () => hasStep(1),
      hasPrevious: () => hasStep(-1),
      isPlaying: () => !!active && !active.paused,
      isActive: () => !!active,
      current: () => (active ? { ...active.result, cardEl: active.card } : null),
    };
  }

  return {
    EMBED_ORIGIN, THUMB_ORIGIN, STRINGS,
    isValidVideoId, formatDuration, embedUrl, thumbUrl, watchUrl, searchUrl, safeSearchUrl, cleanResults, isListMode,
    queueNext, queuePrev, queueVisible, queueFold, afterStop,
    parsePlayerMessage, commandMessage, listeningMessage, cleanVolume, create,
  };
});
