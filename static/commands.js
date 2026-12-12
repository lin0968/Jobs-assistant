// Vision Voice assistant commands in the page: the timer countdown with its alert, and the stopwatch.
// The server decides and answers ("Timer set for 5 minutes."); the turn stream carries a structured action
// {"type":"command","action":{"type":"timer","op":"start","seconds":300}, ...} that this file carries out.
// Nothing fires when no page is open. The state logic (createState) is pure and unit-tested in Node
// (tests/js/commands.test.js); mount() adds the visible badge and the alert (beep + notification if allowed).
"use strict";
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.VVCommands = api;
})(typeof self !== "undefined" ? self : this, function () {
  // now(): ms clock; schedule(fn, ms) -> handle; unschedule(handle); onAlert(): the timer finished.
  function createState(opts) {
    const now = opts.now || (() => Date.now());
    const schedule = opts.schedule || ((fn, ms) => setTimeout(fn, ms));
    const unschedule = opts.unschedule || ((h) => clearTimeout(h));
    const onAlert = opts.onAlert || (() => {});
    const onChange = opts.onChange || (() => {});
    const timer = { endsAt: null, leftMs: null, paused: false, handle: null };
    const sw = { startedAt: null, elapsedMs: 0 };

    function clearTimer() {
      if (timer.handle !== null) unschedule(timer.handle);
      timer.endsAt = null; timer.leftMs = null; timer.paused = false; timer.handle = null;
    }
    function run(ms) {
      if (timer.handle !== null) unschedule(timer.handle);
      timer.paused = false; timer.leftMs = null; timer.endsAt = now() + ms;
      timer.handle = schedule(() => { clearTimer(); onAlert(); onChange(); }, ms);
    }
    function timerLeftMs() {
      if (timer.paused) return timer.leftMs;
      if (timer.endsAt === null) return null;
      return Math.max(0, timer.endsAt - now());
    }
    function stopwatchMs() {
      return sw.elapsedMs + (sw.startedAt !== null ? now() - sw.startedAt : 0);
    }
    function apply(action) {
      if (!action || typeof action !== "object") return false;
      const ms = Math.max(0, Number(action.seconds) || 0) * 1000;
      if (action.type === "timer") {
        if (action.op === "start" || action.op === "resume" || (action.op === "set" && !action.paused)) run(ms);
        else if (action.op === "pause" || (action.op === "set" && action.paused)) {
          if (timer.handle !== null) unschedule(timer.handle);
          timer.handle = null; timer.endsAt = null; timer.paused = true; timer.leftMs = ms;
        } else if (action.op === "cancel" || action.op === "none") clearTimer();
        else return false;
      } else if (action.type === "stopwatch") {
        if (action.op === "start") { if (sw.startedAt === null) sw.startedAt = now(); }
        else if (action.op === "stop") { sw.elapsedMs = stopwatchMs(); sw.startedAt = null; }
        else if (action.op === "reset" || action.op === "none") { sw.startedAt = null; sw.elapsedMs = 0; }
        else return false;
      } else return false;
      onChange();
      return true;
    }
    return { apply, timerLeftMs, stopwatchMs, timerPaused: () => timer.paused,
             stopwatchRunning: () => sw.startedAt !== null };
  }

  // 65000 -> "1:05", 3725000 -> "1:02:05"
  function fmt(ms) {
    const s = Math.ceil(ms / 1000);
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return h ? `${h}:${pad(m)}:${pad(r)}` : `${m}:${pad(r)}`;
  }

  function beep() {
    try {
      const Ctx = self.AudioContext || self.webkitAudioContext;
      const ctx = new Ctx();
      for (let i = 0; i < 3; i++) {
        const o = ctx.createOscillator(), g = ctx.createGain();
        o.frequency.value = 880; o.connect(g); g.connect(ctx.destination);
        const t = ctx.currentTime + i * 0.4;
        g.gain.setValueAtTime(0.3, t); g.gain.setValueAtTime(0, t + 0.25);
        o.start(t); o.stop(t + 0.3);
      }
    } catch (e) { /* no audio: the badge still shows */ }
  }

  // Page glue: a badge (#vvCmdBadge) in `parent` (default document.body). lang() -> "en" | "zh".
  function mount(parent, lang) {
    const doc = self.document;
    const badge = doc.createElement("div");
    badge.id = "vvCmdBadge"; badge.className = "vv-cmd-badge"; badge.hidden = true;
    badge.setAttribute("role", "status"); badge.setAttribute("aria-live", "polite");
    (parent || doc.body).appendChild(badge);
    let tick = null;
    const zh = () => (lang ? lang() : "en") !== "en";
    function render() {
      const left = state.timerLeftMs(), parts = [];
      if (left !== null) parts.push((zh() ? "計時 " : "Timer ") + fmt(left) + (state.timerPaused() ? (zh() ? "（暫停）" : " (paused)") : ""));
      if (state.stopwatchRunning() || state.stopwatchMs() > 0) parts.push((zh() ? "碼錶 " : "Stopwatch ") + fmt(state.stopwatchMs()));
      badge.textContent = parts.join(" · ");
      badge.hidden = parts.length === 0;
      const active = (left !== null && !state.timerPaused()) || state.stopwatchRunning();
      if (active && tick === null) tick = setInterval(render, 250);
      if (!active && tick !== null) { clearInterval(tick); tick = null; }
    }
    function alertNow() {
      beep();
      const text = zh() ? "時間到！" : "Time's up!";
      badge.hidden = false; badge.textContent = text; badge.classList.add("ringing");
      setTimeout(() => badge.classList.remove("ringing"), 6000);
      try {
        if (self.Notification && Notification.permission === "granted") new Notification("Vision Voice", { body: text });
      } catch (e) { /* ignore */ }
    }
    const state = createState({ onAlert: alertNow, onChange: render });
    return { apply: state.apply, state, badge };
  }

  return { createState, fmt, mount };
});
