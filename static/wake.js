// Wake-word client (UI v4). While the assistant is busy (music plays or it speaks), the microphone audio is sent as
// 16 kHz int16 frames over a WebSocket to the server, which runs a keyword spotter (sherpa-onnx KWS) and discards the
// audio at once. Nothing is sent while the assistant is not busy. Loaded in the page as window.VVWake.
// Protocol (vv/server.py /api/wake): text {"type":"start","phrases":[...],"busy":true} | {"type":"busy","busy":b} |
// {"type":"stop"}; binary frames = int16 LE PCM; server -> {"type":"ready"} | {"type":"wake","phrase":"..."} |
// {"type":"error","message":"..."}.
"use strict";
(function (root) {
  function create({ getStream, onWake, onError, onReady }) {
    let ws = null, ctx = null, node = null, src = null, phrases = [], active = false, gen = 0;

    async function start(list) {
      phrases = list.slice(0, 5);
      if (active) return;
      active = true;
      const my = ++gen;
      try {
        const stream = await getStream();
        if (my !== gen) return;
        if (!ctx) {
          ctx = new (root.AudioContext || root.webkitAudioContext)();
          await ctx.audioWorklet.addModule("/static/wake-worklet.js");
        }
        if (ctx.state === "suspended") await ctx.resume().catch(() => {});
        if (my !== gen) return;
        const proto = location.protocol === "https:" ? "wss:" : "ws:";
        ws = new WebSocket(`${proto}//${location.host}/api/wake`);
        ws.binaryType = "arraybuffer";
        const sock = ws;
        sock.onopen = () => sock.send(JSON.stringify({ type: "start", phrases, busy: true }));
        sock.onmessage = (e) => {
          if (typeof e.data !== "string") return;
          let m; try { m = JSON.parse(e.data); } catch { return; }
          if (m.type === "wake" && active) onWake && onWake(m.phrase);
          else if (m.type === "ready") onReady && onReady();
          else if (m.type === "error") onError && onError(m.message || "error");
        };
        sock.onclose = (e) => { if (sock === ws && active && e.code !== 1000) onError && onError(`closed ${e.code}`); };
        src = ctx.createMediaStreamSource(stream);
        node = new AudioWorkletNode(ctx, "vv-wake-tap");
        node.port.onmessage = (e) => { if (active && sock.readyState === 1) sock.send(e.data); };
        src.connect(node);                                  // not connected to the speakers
      } catch (e) {
        active = false;
        onError && onError(e.message || String(e));
      }
    }

    function stop() {
      active = false; gen++;
      try { if (src) src.disconnect(); } catch { /* ignore */ }
      try { if (node) { node.port.onmessage = null; node.disconnect(); } } catch { /* ignore */ }
      src = null; node = null;
      if (ws) {
        const sock = ws; ws = null;
        try { if (sock.readyState === 1) sock.send(JSON.stringify({ type: "stop" })); } catch { /* ignore */ }
        try { sock.close(1000); } catch { /* ignore */ }
      }
    }

    return { start, stop, get active() { return active; } };
  }
  root.VVWake = { create };
})(typeof self !== "undefined" ? self : this);
