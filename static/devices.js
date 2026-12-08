// Vision Voice device choices (settings v4): microphone, speaker, volume and camera, saved in this browser only
// (localStorage "vv.devices"). Pure helpers (prefs validation, constraints, RMS -> percent, label fallback) need no
// browser APIs and are unit-tested in Node (tests/js/devices.test.js). Loaded in the page as window.VVDevices.
//
// Hooks used by app.js: micConstraints(base) when the microphone starts, attachContext(ctx) for the reply audio
// (returns a GainNode connected to ctx.destination at the chosen volume, and routes the context to the chosen
// speaker where AudioContext.setSinkId exists).
"use strict";
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.VVDevices = api;
})(typeof self !== "undefined" ? self : this, function () {
  const KEY = "vv.devices";
  const DEFAULTS = Object.freeze({ micId: "", speakerId: "", volume: 1, cameraId: "" });
  const ID_MAX = 512;

  const cleanId = (v) => (typeof v === "string" && v.length <= ID_MAX ? v : "");

  // Any input -> a complete, valid prefs object.
  function validatePrefs(p) {
    const o = p && typeof p === "object" ? p : {};
    let vol = Number(o.volume);
    if (!Number.isFinite(vol) || o.volume === null || o.volume === "" || typeof o.volume === "boolean") vol = DEFAULTS.volume;
    vol = Math.min(1, Math.max(0, vol));
    return { micId: cleanId(o.micId), speakerId: cleanId(o.speakerId), volume: Math.round(vol * 100) / 100,
      cameraId: cleanId(o.cameraId) };
  }

  function loadPrefs(storage) {
    try {
      const raw = storage && storage.getItem(KEY);
      return validatePrefs(raw ? JSON.parse(raw) : {});
    } catch { return validatePrefs({}); }
  }

  function savePrefs(storage, p) {
    const clean = validatePrefs(p);
    try { if (storage) storage.setItem(KEY, JSON.stringify(clean)); } catch { /* storage full or blocked */ }
    return clean;
  }

  // getUserMedia constraints with the chosen microphone. base: {audio: {...}} (or an audio constraint object);
  // the base object is never changed. "default" and "" mean the browser's default device.
  function micConstraints(base, prefs) {
    const p = prefs || current();
    const b = base && typeof base === "object" ? base : { audio: true };
    if (!p.micId || p.micId === "default") return b;
    if ("audio" in b) {
      const a = b.audio && typeof b.audio === "object" ? b.audio : {};
      return { ...b, audio: { ...a, deviceId: { exact: p.micId } } };
    }
    return { ...b, deviceId: { exact: p.micId } };
  }

  // RMS (0..1) of time-domain samples (Float32 -1..1, or Uint8 0..255 centred on 128).
  function rms(samples) {
    if (!samples || !samples.length) return 0;
    const u8 = samples instanceof Uint8Array;
    let sum = 0;
    for (let i = 0; i < samples.length; i++) {
      const v = u8 ? (samples[i] - 128) / 128 : samples[i];
      sum += v * v;
    }
    return Math.sqrt(sum / samples.length);
  }

  // RMS -> meter percent on a log scale: -60 dBFS (or quieter) = 0, 0 dBFS = 100.
  function rmsToPercent(r) {
    if (!(r > 0)) return 0;
    const db = 20 * Math.log10(r);
    return Math.round(Math.min(100, Math.max(0, ((db + 60) / 60) * 100)));
  }

  // Meter status from a recent peak percent: "ok" | "low" | "none".
  function levelStatus(peakPercent) {
    if (peakPercent >= 25) return "ok";
    if (peakPercent >= 5) return "low";
    return "none";
  }

  // Device label, or a numbered fallback ("Microphone 1") before permission is granted (labels are empty then).
  // kind: "audioinput" | "audiooutput" | "videoinput"; names: optional {audioinput: "Microphone", ...}.
  function labelFor(device, index, names) {
    const label = device && typeof device.label === "string" ? device.label.trim() : "";
    if (label) return label;
    const n = Object.assign({ audioinput: "Microphone", audiooutput: "Speaker", videoinput: "Camera" }, names || {});
    return `${n[device && device.kind] || "Device"} ${index + 1}`;
  }

  // ---------------------------------------------------------------- browser parts
  const hasWindow = typeof window !== "undefined";
  let prefs = hasWindow ? loadPrefs(window.localStorage) : validatePrefs({});
  const gains = new Set();          // GainNodes from attachContext, kept in step with the volume
  const contexts = new Set();       // AudioContexts routed to the chosen speaker
  const mediaEls = new Set();       // media elements passed to setSink
  const listeners = [];

  function current() { return prefs; }
  function onChange(fn) { listeners.push(fn); }

  function setPrefs(patch) {
    const prev = prefs;
    prefs = savePrefs(hasWindow ? window.localStorage : null, { ...prefs, ...patch });
    if (prev.volume !== prefs.volume) {
      for (const g of gains) { try { g.gain.value = prefs.volume; } catch { /* closed context */ } }
    }
    if (prev.speakerId !== prefs.speakerId) {
      for (const c of contexts) routeContext(c);
      for (const el of mediaEls) setSink(el);
    }
    for (const fn of listeners.slice()) { try { fn(prefs, prev); } catch (e) { console.error(e); } }
    return prefs;
  }

  function sinkSupported() {
    if (!hasWindow) return false;
    const AC = window.AudioContext || window.webkitAudioContext;
    return !!(AC && "setSinkId" in AC.prototype) ||
      !!(window.HTMLMediaElement && "setSinkId" in window.HTMLMediaElement.prototype);
  }
  function ctxSinkSupported(ctx) { return !!ctx && typeof ctx.setSinkId === "function"; }

  function routeContext(ctx) {
    if (!ctxSinkSupported(ctx)) return;
    const id = prefs.speakerId && prefs.speakerId !== "default" ? prefs.speakerId : "";
    try { ctx.setSinkId(id).catch(() => { /* device gone or not allowed: stay on the default output */ }); }
    catch { /* unsupported */ }
  }

  // GainNode -> ctx.destination at the chosen volume; the context is routed to the chosen speaker.
  function attachContext(ctx) {
    const g = ctx.createGain();
    g.gain.value = prefs.volume;
    g.connect(ctx.destination);
    gains.add(g); contexts.add(ctx);
    routeContext(ctx);
    return g;
  }

  // Route a media element (<audio>/<video>) to the chosen speaker and volume where supported.
  function setSink(el) {
    if (!el) return;
    mediaEls.add(el);
    try { el.volume = prefs.volume; } catch { /* ignore */ }
    if (typeof el.setSinkId === "function") {
      const id = prefs.speakerId && prefs.speakerId !== "default" ? prefs.speakerId : "";
      el.setSinkId(id).catch(() => { /* ignore */ });
    }
  }

  async function list(kind) {
    if (!hasWindow || !navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return [];
    try {
      const all = await navigator.mediaDevices.enumerateDevices();
      return all.filter((d) => d.kind === kind);
    } catch { return []; }
  }
  const listInputs = () => list("audioinput");
  const listOutputs = () => list("audiooutput");
  const listCameras = () => list("videoinput");

  // Live level meter. onLevel({percent, status, error}) about 60 times a second; returns {stop()}.
  // error: "denied" | "nodevice" | "failed". Opens its own stream on the chosen mic; stop() releases it.
  function startMeter(onLevel) {
    let stopped = false, stream = null, ctx = null, raf = 0;
    const peaks = [];
    const handle = { stop() {
      stopped = true;
      if (raf) cancelAnimationFrame(raf);
      if (stream) stream.getTracks().forEach((t) => t.stop());
      if (ctx) ctx.close().catch(() => {});
      stream = null; ctx = null;
    } };
    (async () => {
      try {
        const base = { audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } };
        try { stream = await navigator.mediaDevices.getUserMedia(micConstraints(base)); }
        catch (e) {
          if (e && e.name === "OverconstrainedError" && prefs.micId) stream = await navigator.mediaDevices.getUserMedia(base);
          else throw e;
        }
        if (stopped) { stream.getTracks().forEach((t) => t.stop()); return; }
        ctx = new (window.AudioContext || window.webkitAudioContext)();
        const src = ctx.createMediaStreamSource(stream);
        const an = ctx.createAnalyser(); an.fftSize = 1024;
        src.connect(an);
        const buf = new Float32Array(an.fftSize);
        const loop = () => {
          if (stopped) return;
          an.getFloatTimeDomainData(buf);
          const pct = rmsToPercent(rms(buf));
          peaks.push(pct); if (peaks.length > 90) peaks.shift();
          onLevel({ percent: pct, status: levelStatus(Math.max(...peaks)), error: "" });
          raf = requestAnimationFrame(loop);
        };
        loop();
      } catch (e) {
        if (stopped) return;
        const name = e && e.name;
        const error = name === "NotAllowedError" || name === "SecurityError" ? "denied"
          : name === "NotFoundError" || name === "OverconstrainedError" ? "nodevice" : "failed";
        onLevel({ percent: 0, status: "none", error });
      }
    })();
    return handle;
  }

  // Short beep (440 Hz, 0.35 s) through the chosen speaker at the chosen volume.
  async function testSound() {
    const AC = window.AudioContext || window.webkitAudioContext;
    const ctx = new AC();
    if (ctxSinkSupported(ctx) && prefs.speakerId && prefs.speakerId !== "default") {
      try { await ctx.setSinkId(prefs.speakerId); } catch { /* default output */ }
    }
    const out = ctx.createGain(); out.gain.value = prefs.volume; out.connect(ctx.destination);
    const env = ctx.createGain(); env.connect(out);
    const osc = ctx.createOscillator(); osc.type = "sine"; osc.frequency.value = 440; osc.connect(env);
    const t = ctx.currentTime;
    env.gain.setValueAtTime(0.0001, t);
    env.gain.exponentialRampToValueAtTime(0.4, t + 0.02);
    env.gain.exponentialRampToValueAtTime(0.0001, t + 0.35);
    osc.start(t); osc.stop(t + 0.4);
    osc.onended = () => ctx.close().catch(() => {});
    return true;
  }

  return { KEY, DEFAULTS, validatePrefs, loadPrefs, savePrefs, micConstraints, rms, rmsToPercent, levelStatus,
    labelFor, current, setPrefs, onChange, sinkSupported, attachContext, setSink, listInputs, listOutputs,
    listCameras, startMeter, testSound };
});
