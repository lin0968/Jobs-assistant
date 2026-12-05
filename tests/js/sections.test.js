"use strict";
// Unit tests for the pure parts of static/sections.js (route parsing, registry) and the section modules.
// Run: $NODE --test tests/js/sections.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const S = require("../../static/sections.js");

function reg(...defs) {
  const r = S.createRegistry();
  for (const d of defs) r.add(d);
  return r;
}
const cam = { id: "camera", route: "#/camera", order: 10 };
const drive = { id: "drive", route: "#/drive", order: 20 };

test("parseRoute: home, launcher, sections, unknown", () => {
  const r = reg(cam, drive);
  for (const h of ["", "#", "#/", "#/home", "#home", "#/home/", "#/HOME", undefined, null]) {
    assert.equal(S.parseRoute(h, r), "home", String(h));
  }
  assert.equal(S.parseRoute("#/sections", r), "sections");
  assert.equal(S.parseRoute("#/sections/", r), "sections");
  assert.equal(S.parseRoute("#/camera", r), "camera");
  assert.equal(S.parseRoute("#/Camera?x=1", r), "camera");
  assert.equal(S.parseRoute("#/drive", r), "drive");
  for (const h of ["#/nope", "#/documents", "#/camera/extra", "#settings", "#/../camera"]) {
    assert.equal(S.parseRoute(h, r), "home", h);
  }
});

test("register: sorted by order then id; default route and order", () => {
  const r = S.createRegistry();
  assert.equal(r.add({ id: "zeta" }), true);           // order 1000, route #/zeta
  assert.equal(r.add({ id: "butler", order: 40 }), true);
  assert.equal(r.add(drive), true);
  assert.equal(r.add(cam), true);
  assert.equal(r.add({ id: "alpha" }), true);
  assert.deepEqual(r.list().map((d) => d.id), ["camera", "drive", "butler", "alpha", "zeta"]);
  assert.equal(r.get("zeta").route, "#/zeta");
  assert.equal(S.parseRoute("#/zeta", r), "zeta");
});

test("register: duplicates and bad defs are rejected, first one wins", () => {
  const r = reg(cam);
  assert.equal(r.add({ id: "camera", route: "#/cam2", order: 1 }), false);  // same id
  assert.equal(r.add({ id: "cam2", route: "#/camera" }), false);            // same route
  assert.equal(r.add({ id: "cam3", route: "#/CAMERA/" }), false);           // same route, normalised
  assert.equal(r.get("camera").order, 10);
  for (const bad of [null, {}, { id: "" }, { id: "Bad Id" }, { id: "home" }, { id: "sections" },
    { id: "x", route: "#/sections" }, { id: "y", route: "#/" }]) {
    assert.equal(r.add(bad), false, JSON.stringify(bad));
  }
  assert.deepEqual(r.list().map((d) => d.id), ["camera"]);
});

test("the four section modules register in the right order, with both languages", () => {
  const queue = [];
  const sandbox = { window: { VVSectionsQueue: queue } };
  vm.createContext(sandbox);
  const dir = path.join(__dirname, "../../static/sections");
  for (const f of ["smart_butler.js", "documents.js", "cloud_camera.js", "cloud_drive.js"]) {
    vm.runInContext(fs.readFileSync(path.join(dir, f), "utf8"), sandbox, { filename: f });
  }
  assert.equal(queue.length, 4);
  const r = S.createRegistry();
  for (const d of queue) assert.equal(r.add(d), true, d.id);
  assert.deepEqual(r.list().map((d) => d.id), ["camera", "drive", "documents", "butler"]);
  for (const d of r.list()) {
    assert.ok(d.title.en && d.title.zh && d.desc.en && d.desc.zh, d.id);
    assert.match(d.icon, /^<svg [^>]*viewBox="0 0 24 24"/);
    assert.doesNotMatch(d.icon, /style=|<script|on\w+=/i, d.id);
    assert.equal(S.parseRoute(d.route, r), d.id);
  }
});

test("module API in Node: global registry and strings", () => {
  assert.equal(typeof S.register, "function");
  assert.equal(typeof S.init, "function");
  assert.equal(S.parseRoute("#/whatever"), "home");
  for (const k of ["sections.title", "sections.home", "sections.homeBtn", "sections.back", "sections.soon"]) {
    assert.ok(S.STRINGS[k].en && S.STRINGS[k].zh, k);
  }
});
