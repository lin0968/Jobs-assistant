"use strict";
// Unit tests for the pure parts of static/devices.js. Run: $NODE --test tests/js/devices.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const D = require("../../static/devices.js");

function mem() {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), m };
}

test("validatePrefs: defaults, clamping, bad types", () => {
  assert.deepEqual(D.validatePrefs(null), { micId: "", speakerId: "", volume: 1, cameraId: "" });
  assert.deepEqual(D.validatePrefs({ micId: "abc", speakerId: 5, volume: 0.456, cameraId: "x".repeat(600), extra: 1 }),
    { micId: "abc", speakerId: "", volume: 0.46, cameraId: "" });
  assert.equal(D.validatePrefs({ volume: 7 }).volume, 1);
  assert.equal(D.validatePrefs({ volume: -1 }).volume, 0);
  assert.equal(D.validatePrefs({ volume: "nope" }).volume, 1);
  assert.equal(D.validatePrefs({ volume: null }).volume, 1);
  assert.equal(D.validatePrefs({ volume: true }).volume, 1);
  assert.equal(D.validatePrefs({ volume: 0 }).volume, 0);
});

test("load/save prefs round trip under vv.devices; broken JSON -> defaults", () => {
  const s = mem();
  assert.deepEqual(D.loadPrefs(s), D.validatePrefs({}));
  D.savePrefs(s, { micId: "m1", volume: 0.5 });
  assert.equal(D.KEY, "vv.devices");
  assert.deepEqual(JSON.parse(s.m.get("vv.devices")), { micId: "m1", speakerId: "", volume: 0.5, cameraId: "" });
  assert.equal(D.loadPrefs(s).micId, "m1");
  s.setItem("vv.devices", "{oops");
  assert.deepEqual(D.loadPrefs(s), D.validatePrefs({}));
  assert.deepEqual(D.loadPrefs(null), D.validatePrefs({}));
});

test("micConstraints adds deviceId exact only when a mic is chosen; base unchanged", () => {
  const base = { audio: { channelCount: 1, echoCancellation: true } };
  const copy = JSON.parse(JSON.stringify(base));
  assert.equal(D.micConstraints(base, D.validatePrefs({})), base);
  assert.equal(D.micConstraints(base, D.validatePrefs({ micId: "default" })), base);
  const c = D.micConstraints(base, D.validatePrefs({ micId: "abc" }));
  assert.deepEqual(c, { audio: { channelCount: 1, echoCancellation: true, deviceId: { exact: "abc" } } });
  assert.deepEqual(base, copy);
  assert.deepEqual(D.micConstraints({ audio: true }, D.validatePrefs({ micId: "z" })), { audio: { deviceId: { exact: "z" } } });
  assert.deepEqual(D.micConstraints({ channelCount: 1 }, D.validatePrefs({ micId: "z" })), { channelCount: 1, deviceId: { exact: "z" } });
  assert.equal(typeof D.micConstraints(base), "object");   // current prefs (defaults in Node)
});

test("rms and rmsToPercent", () => {
  assert.equal(D.rms(new Float32Array(0)), 0);
  assert.equal(D.rms(new Float32Array([0, 0, 0])), 0);
  assert.ok(Math.abs(D.rms(new Float32Array([1, -1, 1, -1])) - 1) < 1e-9);
  assert.ok(Math.abs(D.rms(new Float32Array([0.5, -0.5])) - 0.5) < 1e-6);
  assert.equal(D.rms(new Uint8Array([128, 128])), 0);
  assert.equal(D.rmsToPercent(0), 0);
  assert.equal(D.rmsToPercent(1), 100);
  assert.equal(D.rmsToPercent(2), 100);
  assert.equal(D.rmsToPercent(0.001), 0);      // -60 dBFS
  assert.equal(D.rmsToPercent(Math.pow(10, -30 / 20)), 50);   // -30 dBFS
  assert.equal(D.rmsToPercent(NaN), 0);
  assert.equal(D.levelStatus(40), "ok");
  assert.equal(D.levelStatus(10), "low");
  assert.equal(D.levelStatus(0), "none");
});

test("labelFor: real label, numbered fallback, custom names", () => {
  assert.equal(D.labelFor({ kind: "audioinput", label: " USB Mic " }, 0), "USB Mic");
  assert.equal(D.labelFor({ kind: "audioinput", label: "" }, 0), "Microphone 1");
  assert.equal(D.labelFor({ kind: "audiooutput", label: "" }, 1), "Speaker 2");
  assert.equal(D.labelFor({ kind: "videoinput" }, 2), "Camera 3");
  assert.equal(D.labelFor({ kind: "videoinput", label: "" }, 0, { videoinput: "鏡頭" }), "鏡頭 1");
  assert.equal(D.labelFor(null, 0), "Device 1");
});

test("attachContext: gain at the volume, connected to destination, setSinkId only where present", () => {
  const calls = [];
  const ctx = {
    destination: { id: "dest" },
    createGain() { return { gain: { value: 0 }, connect(n) { calls.push(["connect", n.id]); } }; },
  };
  const g = D.attachContext(ctx);
  assert.equal(g.gain.value, 1);
  assert.deepEqual(calls, [["connect", "dest"]]);
  const sinks = [];
  const ctx2 = { ...ctx, setSinkId(id) { sinks.push(id); return Promise.resolve(); } };
  D.attachContext(ctx2);
  assert.deepEqual(sinks, [""]);   // default output when no speaker is chosen
});
