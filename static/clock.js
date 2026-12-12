// Vision Voice header clock (settings v4): date and time in Taiwan (Asia/Taipei), 24-hour, whatever the
// browser's own time zone is. format() is pure (Intl only) so it is unit-tested in Node (tests/js/clock.test.js).
// Loaded in the page as window.VVClock; mount() inserts <time id="vvClock" class="vv-clock"> into the header.
"use strict";
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.VVClock = api;
})(typeof self !== "undefined" ? self : this, function () {
  const TZ = "Asia/Taipei";
  const WD_EN = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const WD_ZH = ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"];
  const MON_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  let fmt = null;

  // Numeric date/time fields in Taipei: {year, month (1-12), day, hour (0-23), minute, weekday (0 = Sunday)}.
  function parts(date) {
    if (!fmt) {
      fmt = new Intl.DateTimeFormat("en-US", {
        timeZone: TZ, year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric",
        weekday: "short", hourCycle: "h23",
      });
    }
    const o = {};
    for (const p of fmt.formatToParts(date)) o[p.type] = p.value;
    return {
      year: Number(o.year), month: Number(o.month), day: Number(o.day),
      hour: Number(o.hour) % 24, minute: Number(o.minute), weekday: WD_EN.indexOf(o.weekday),
    };
  }

  const pad = (n) => String(n).padStart(2, "0");

  // Pieces of the formatted text, so the page can hide some on a phone: [{cls, text}]. cls "d" = weekday,
  // "y" = year, "" = always shown.
  function pieces(date, lang) {
    const p = parts(date);
    const time = `${pad(p.hour)}:${pad(p.minute)}`;
    if (lang === "zh") {
      return [{ cls: "y", text: `${p.year}年` }, { cls: "", text: `${p.month}月${p.day}日` },
        { cls: "d", text: ` ${WD_ZH[p.weekday]}` }, { cls: "", text: ` ${time}` }];
    }
    if (lang === "es" || lang === "hi") {
      // Spanish / Hindi: weekday and day-month names from Intl (es-ES, hi-IN), same pieces as English.
      const loc = lang === "hi" ? "hi-IN" : "es-ES";
      const wd = date.toLocaleDateString(loc, { timeZone: TZ, weekday: "short" });
      const dm = date.toLocaleDateString(loc, { timeZone: TZ, day: "numeric", month: "short" });
      return [{ cls: "d", text: `${wd} ` }, { cls: "", text: dm }, { cls: "y", text: ` ${p.year}` },
        { cls: "", text: ` ${time}` }];
    }
    return [{ cls: "d", text: `${WD_EN[p.weekday]} ` }, { cls: "", text: `${p.day} ${MON_EN[p.month - 1]}` },
      { cls: "y", text: ` ${p.year}` }, { cls: "", text: ` ${time}` }];
  }

  // en "Tue 8 Dec 2026 09:15", zh "2026年12月8日 星期二 09:15", es/hi via Intl es-ES / hi-IN (Asia/Taipei, 24-hour).
  function format(date, lang) { return pieces(date, lang).map((x) => x.text).join(""); }

  // ISO 8601 with the Taipei offset for the <time datetime> attribute, e.g. "2026-12-08T09:15+08:00".
  function isoTaipei(date) {
    const p = parts(date);
    return `${p.year}-${pad(p.month)}-${pad(p.day)}T${pad(p.hour)}:${pad(p.minute)}+08:00`;
  }

  // Milliseconds until the next minute boundary (+50 ms so the minute has surely changed).
  function msToNextMinute(nowMs) { return 60000 - (nowMs % 60000) + 50; }

  function currentLang() {
    const I = typeof window !== "undefined" ? window.VVI18n : null;
    if (I && typeof I.getLang === "function") return I.getLang();
    try {
      const l = JSON.parse(localStorage.getItem("vv.settings.v1") || "{}").uiLang;
      return ["zh", "es", "hi"].includes(l) ? l : "en";
    }
    catch { return "en"; }
  }

  // Insert the clock into the header (before .spacer) and keep it current. Returns the <time> element.
  function mount(headerEl, getLang) {
    const doc = document;
    const top = headerEl || doc.querySelector("header.top");
    if (!top) return null;
    let el = doc.getElementById("vvClock");
    if (!el) {
      el = doc.createElement("time");
      el.id = "vvClock"; el.className = "vv-clock";
      const spacer = top.querySelector(".spacer");
      top.insertBefore(el, spacer || null);
    }
    const lang = () => (getLang ? getLang() : currentLang());
    let timer = null;
    function render() {
      const now = new Date();
      el.replaceChildren();
      for (const x of pieces(now, lang())) {
        const s = doc.createElement("span");
        if (x.cls) s.className = `vc-${x.cls}`;
        s.textContent = x.text;
        el.appendChild(s);
      }
      el.dateTime = isoTaipei(now);
      el.title = format(now, lang()) + " (Asia/Taipei)";
    }
    function tick() { render(); clearTimeout(timer); timer = setTimeout(tick, msToNextMinute(Date.now())); }
    tick();
    document.addEventListener("visibilitychange", () => { if (!document.hidden) tick(); });
    const I = window.VVI18n;
    if (I && typeof I.onChange === "function") I.onChange(() => render());
    return el;
  }

  return { TZ, parts, pieces, format, isoTaipei, msToNextMinute, mount };
});
