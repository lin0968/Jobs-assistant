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
  };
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
    switch (m.event) {
      case "onReady":
        return { kind: "ready" };
      case "onStateChange":
        return state(info);
      case "infoDelivery":
        return info && typeof info === "object" ? state(info.playerState) : null;
      case "initialDelivery":
        return (info && typeof info === "object" && state(info.playerState)) || { kind: "ready" };
      case "onError":
        return { kind: "error", code: typeof info === "number" ? info : null };
      default:
        return null;
    }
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

  // Results with a valid id only (the rest is dropped).
  function cleanResults(ev) {
    const list = ev && Array.isArray(ev.results) ? ev.results : [];
    return list.filter((r) => r && isValidVideoId(r.id)).slice(0, 3).map((r) => ({
      id: r.id,
      title: typeof r.title === "string" && r.title.trim() ? r.title.trim() : "YouTube",
      channel: typeof r.channel === "string" ? r.channel.trim() : "",
      duration_s: typeof r.duration_s === "number" ? r.duration_s : null,
    }));
  }

  // ---------------------------------------------------------------- icons (constant strings, our own)
  const svg = (d) => `<svg class="mi" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="${d}"/></svg>`;
  const ICON = {
    play: svg("M8 5.5v13a1 1 0 0 0 1.5.86l10.2-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5z"),
    pause: svg("M7 5h3.5v14H7zm6.5 0H17v14h-3.5z"),
    stop: svg("M6.5 6.5h11v11h-11z"),
    open: svg("M14 4h6v6h-2V7.4l-7.3 7.3-1.4-1.4L16.6 6H14zM5 6h6v2H6v10h10v-5h2v6a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1z"),
    search: svg("M10 4a6 6 0 0 1 4.8 9.6l4.8 4.8-1.4 1.4-4.8-4.8A6 6 0 1 1 10 4zm0 2a4 4 0 1 0 0 8 4 4 0 0 0 0-8z"),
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

    // ------------------------------------------------ small DOM helpers
    function el(tag, cls, text) {
      const e = doc.createElement(tag);
      if (cls) e.className = cls;
      if (text != null) e.textContent = text;
      return e;
    }
    // A label kept up to date by refreshTexts(): data-mkey = text key, data-mq = "{q}" value.
    function label(e, key, q) {
      e.setAttribute("data-mkey", key);
      if (q != null) e.setAttribute("data-mq", q);
      e.textContent = fill(t(key), q);
      return e;
    }
    function ariaLabel(e, key) {
      e.setAttribute("data-mkey-aria", key);
      e.setAttribute("aria-label", t(key));
      e.title = t(key);
      return e;
    }
    function fill(s, q) { return q == null ? s : s.split("{q}").join(q); }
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
        cardState.set(c, { ev, results, current: results[0] });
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
      head.append(icon, label(el("p", "mc-ftext"), FALLBACK_KEY[status], status === "empty" ? q : null));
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
      const stopBtn = iconButton("mc-btn mc-stop", "stop", "music.stop", true);
      stopBtn.addEventListener("click", () => { if (active && active.card === c) stop(); });
      actions.append(playBtn, pauseBtn, stopBtn, linkButton("mc-btn mc-open", watchUrl(r.id), "open", "music.open"));

      c.append(media, info, msg, actions);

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

      active = { card: c, result: r, iframe, id, paused: false, heard: false, listenTimer: null, watchTimer: null };
      const a = active;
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
      }
      if (m.kind === "state") {
        if (m.state === 0) finish("ended");
        else if (m.state === 1 && a.paused) { a.paused = false; syncAll(); call("onResume"); }
        else if (m.state === 2 && !a.paused) { a.paused = true; syncAll(); call("onPause"); }
      } else if (m.kind === "error") {
        const c = a.card;
        finish("error", m.code);
        const msg = c.querySelector(".mc-msg");
        if (msg) { label(msg, "music.playerError"); msg.hidden = false; }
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
      if (!teardown()) return;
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
      pill.append(titleBtn, toggle, stopBtn);
      pillParts = { titleBtn, text, toggle };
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
      pill.hidden = false;
    }

    // ------------------------------------------------ language change
    function refreshTexts() {
      for (const e of doc.querySelectorAll(".music-card [data-mkey], .now-playing [data-mkey]")) {
        e.textContent = fill(t(e.getAttribute("data-mkey")), e.getAttribute("data-mq"));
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
      card, play, pause, resume, stop, refreshTexts,
      isPlaying: () => !!active && !active.paused,
      isActive: () => !!active,
      current: () => (active ? { ...active.result, cardEl: active.card } : null),
    };
  }

  return {
    EMBED_ORIGIN, THUMB_ORIGIN, STRINGS,
    isValidVideoId, formatDuration, embedUrl, thumbUrl, watchUrl, searchUrl, safeSearchUrl, cleanResults,
    parsePlayerMessage, commandMessage, listeningMessage, create,
  };
});
