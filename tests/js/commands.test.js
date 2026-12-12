"use strict";
// Unit tests for static/commands.js (timer/stopwatch state in the page). Run: $NODE --test tests/js/commands.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const C = require("../../static/commands.js");

function fake() {
  let t = 0, seq = 0;
  const jobs = new Map();
  const f = {
    alerts: 0,
    now: () => t,
    schedule: (fn, ms) => { jobs.set(++seq, { fn, at: t + ms }); return seq; },
    unschedule: (h) => jobs.delete(h),
    advance(ms) {
      t += ms;
      for (const [h, j] of [...jobs]) if (j.at <= t) { jobs.delete(h); j.fn(); }
    },
    pending: () => jobs.size,
  };
  f.state = C.createState({ now: f.now, schedule: f.schedule, unschedule: f.unschedule, onAlert: () => f.alerts++ });
  return f;
}

test("timer start, pause, resume, alert", () => {
  const f = fake();
  assert.ok(f.state.apply({ type: "timer", op: "start", seconds: 60 }));
  f.advance(20000);
  assert.equal(f.state.timerLeftMs(), 40000);
  f.state.apply({ type: "timer", op: "pause", seconds: 40 });
  f.advance(100000);
  assert.equal(f.alerts, 0);
  assert.equal(f.state.timerLeftMs(), 40000);
  assert.equal(f.state.timerPaused(), true);
  f.state.apply({ type: "timer", op: "resume", seconds: 40 });
  f.advance(39999);
  assert.equal(f.alerts, 0);
  f.advance(1);
  assert.equal(f.alerts, 1);
  assert.equal(f.state.timerLeftMs(), null);
});

test("cancel and server 'none' clear the timer; restart replaces it", () => {
  const f = fake();
  f.state.apply({ type: "timer", op: "start", seconds: 10 });
  f.state.apply({ type: "timer", op: "start", seconds: 30 });
  assert.equal(f.pending(), 1);
  f.state.apply({ type: "timer", op: "cancel" });
  f.advance(60000);
  assert.equal(f.alerts, 0);
  f.state.apply({ type: "timer", op: "set", seconds: 5, paused: false });
  f.state.apply({ type: "timer", op: "none" });
  f.advance(10000);
  assert.equal(f.alerts, 0);
  assert.equal(f.state.apply({ type: "other" }), false);
  assert.equal(f.state.apply(null), false);
});

test("stopwatch", () => {
  const f = fake();
  f.state.apply({ type: "stopwatch", op: "start" });
  f.advance(1500);
  assert.equal(f.state.stopwatchMs(), 1500);
  f.state.apply({ type: "stopwatch", op: "stop" });
  f.advance(1000);
  assert.equal(f.state.stopwatchMs(), 1500);
  f.state.apply({ type: "stopwatch", op: "reset" });
  assert.equal(f.state.stopwatchMs(), 0);
});

test("fmt", () => {
  assert.equal(C.fmt(65000), "1:05");
  assert.equal(C.fmt(3725000), "1:02:05");
  assert.equal(C.fmt(400), "0:01");
});
