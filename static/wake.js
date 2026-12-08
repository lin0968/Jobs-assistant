// Wake-word client (UI v4). While the assistant is busy (music plays or it speaks), the microphone audio is sent as
// 16 kHz int16 frames over a WebSocket to the server, which runs a keyword spotter (sherpa-onnx KWS) and discards the
// audio at once. Nothing is sent while the assistant is not busy. Loaded in the page as window.VVWake.
// Protocol (vv/server.py /api/wake): text {"type":"start","phrases":[...],"busy":true} | {"type":"busy","busy":b} |
// {"type":"stop"}; binary frames = int16 LE PCM; server -> {"type":"ready"} | {"type":"wake","phrase":"..."} |
// {"type":"error","message":"..."}. A dropped connection is re-opened (backoff) while still active.
"use strict";
(function (root) {
  const RETRY_MS = [1000, 2000, 5000, 10000];
  function create({ getStream, onWake, onError, onReady }) {
    let ws = null, ctx = null, modReady = null, node = null, src = null, phrases = [], active = false, gen = 0;
    let retries = 0, retryTimer = null;

    function ensureCtx() {   // one AudioContext with the worklet module; a failed load is retried next time
      if (!ctx) ctx = new (root.AudioContext || root.webkitAudioContext)();
      if (!modReady) modReady = ctx.audioWorklet.addModule("/static/wake-worklet.js").catch((e) => { modReady = null; throw e; });
      return modReady;
    }

    function connect(my) {
      if (my !== gen || !active) return;
      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      const sock = new WebSocket(`${proto}//${location.host}/api/wake`);
      sock.binaryType = "arraybuffer";
      ws = sock;
      sock.onopen = () => sock.send(JSON.stringify({ type: "start", phrases, busy: true }));
      sock.onmessage = (e) => {
        if (typeof e.data !== "string") return;
        let m; try { m = JSON.parse(e.data); } catch { return; }
        if (m.type === "wake" && active && sock === ws) onWake && onWake(m.phrase);
        else if (m.type === "ready") { retries = 0; onReady && onReady(); }
        else if (m.type === "error") onError && onError(m.message || "error");
      };
      sock.onclose = (e) => {
        if (sock !== ws || !active || my !== gen) return;
        ws = null;
        if (e.code === 1008) { onError && onError("not allowed"); return; }   // logged out / other site: give up
        const wait = e.code === 1013 ? 30000 : RETRY_MS[Math.min(retries, RETRY_MS.length - 1)];
        retries += 1;
        if (retries === 3) onError && onError(`connection closed (${e.code})`);
        retryTimer = setTimeout(() => connect(my), wait);
      };
    }

    async function start(list) {
      phrases = list.slice(0, 5);
      if (active) return;
      active = true;
      const my = ++gen;
      try {
        const stream = await getStream();
        if (my !== gen) return;
        await ensureCtx();
        if (my !== gen) return;
        if (ctx.state === "suspended") await ctx.resume().catch(() => {});
        if (my !== gen) return;
        src = ctx.createMediaStreamSource(stream);
        node = new AudioWorkletNode(ctx, "vv-wake-tap");
        node.port.onmessage = (e) => { if (active && ws && ws.readyState === 1) ws.send(e.data); };
        src.connect(node);                                  // not connected to the speakers
        connect(my);
      } catch (e) {
        if (my === gen) { active = false; teardown(); onError && onError(e.message || String(e)); }
      }
    }

    function teardown() {
      clearTimeout(retryTimer); retryTimer = null;
      try { if (src) src.disconnect(); } catch { /* ignore */ }
      try { if (node) { node.port.onmessage = null; node.disconnect(); } } catch { /* ignore */ }
      src = null; node = null;
      if (ws) {
        const sock = ws; ws = null;
        try { if (sock.readyState === 1) sock.send(JSON.stringify({ type: "stop" })); } catch { /* ignore */ }
        try { sock.close(1000); } catch { /* ignore */ }
      }
    }

    function stop() { active = false; gen++; retries = 0; teardown(); }

    return { start, stop, get active() { return active; } };
  }
  root.VVWake = { create };
})(typeof self !== "undefined" ? self : this);
