import { test } from "node:test";
import assert from "node:assert/strict";
import { createStore } from "../../ui/flask/static/js/modules/store.js";

function fakeStorage(initial = {}) {
  const data = { ...initial };
  return {
    getItem: (k) => (k in data ? data[k] : null),
    setItem: (k, v) => { data[k] = String(v); },
    removeItem: (k) => { delete data[k]; },
    data,
  };
}

const DEFAULTS = { folder: "", recent: [], view: "grid", drawerOpen: false };

test("set and get", () => {
  const s = createStore(DEFAULTS, { storage: fakeStorage(), key: "k", persist: [] });
  s.set({ folder: "/a" });
  assert.equal(s.get().folder, "/a");
  assert.deepEqual(s.get().recent, []);
});

test("subscribe fires only for watched keys", () => {
  const s = createStore(DEFAULTS, { storage: fakeStorage(), key: "k", persist: [] });
  const seen = [];
  s.subscribe(["folder"], (state, changed) => seen.push([state.folder, changed]));
  s.set({ view: "map" });
  s.set({ folder: "/b" });
  s.set({ folder: "/b" });           // no change, no call
  assert.deepEqual(seen, [["/b", ["folder"]]]);
});

test("subscribe with null keys sees every change", () => {
  const s = createStore(DEFAULTS, { storage: fakeStorage(), key: "k", persist: [] });
  let calls = 0;
  s.subscribe(null, () => { calls += 1; });
  s.set({ view: "map" });
  s.set({ drawerOpen: true });
  assert.equal(calls, 2);
});

test("persisted keys round-trip through storage", () => {
  const storage = fakeStorage();
  const a = createStore(DEFAULTS, { storage, key: "ps", persist: ["folder", "recent"] });
  a.set({ folder: "/photos", recent: ["/photos", "/old"], view: "map" });
  const stored = JSON.parse(storage.data.ps);
  assert.deepEqual(stored, { folder: "/photos", recent: ["/photos", "/old"] });
  const b = createStore(DEFAULTS, { storage, key: "ps", persist: ["folder", "recent"] });
  assert.equal(b.get().folder, "/photos");
  assert.deepEqual(b.get().recent, ["/photos", "/old"]);
  assert.equal(b.get().view, "grid");       // not persisted
});

test("store ignores corrupt or mistyped storage", () => {
  const corrupt = createStore(DEFAULTS, { storage: fakeStorage({ ps: "{bad json" }), key: "ps",
                                          persist: ["folder", "recent", "view"] });
  assert.deepEqual(corrupt.get(), DEFAULTS);
  const mistyped = createStore(DEFAULTS, {
    storage: fakeStorage({ ps: JSON.stringify({ recent: "notalist", view: 3, folder: "/ok" }) }),
    key: "ps", persist: ["folder", "recent", "view"] });
  assert.deepEqual(mistyped.get().recent, []);
  assert.equal(mistyped.get().view, "grid");
  assert.equal(mistyped.get().folder, "/ok");
  const notObject = createStore(DEFAULTS, { storage: fakeStorage({ ps: "[1,2]" }), key: "ps", persist: ["folder"] });
  assert.deepEqual(notObject.get(), DEFAULTS);
});

test("storage that throws is ignored", () => {
  const throwing = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("full"); } };
  const s = createStore(DEFAULTS, { storage: throwing, key: "ps", persist: ["folder"] });
  s.set({ folder: "/x" });
  assert.equal(s.get().folder, "/x");
});

test("unsubscribe stops notifications", () => {
  const s = createStore(DEFAULTS, { storage: fakeStorage(), key: "k", persist: [] });
  let calls = 0;
  const off = s.subscribe(null, () => { calls += 1; });
  s.set({ view: "map" });
  off();
  s.set({ view: "grid" });
  assert.equal(calls, 1);
});

test("store ignores values outside their allowed set", () => {
  const storage = fakeStorage({ "photoshell.ui.v1": JSON.stringify({ scope: "x", view: "map", drawerTab: "nope" }) });
  const store = createStore({ scope: "folder", view: "thumbs", drawerTab: "runs" }, {
    storage, persist: ["scope", "view", "drawerTab"],
    allowed: { scope: ["folder", "library"], view: ["thumbs", "map", "blur"], drawerTab: ["runs", "log", "preview"] },
  });
  assert.deepEqual(store.get(), { scope: "folder", view: "map", drawerTab: "runs" });
});

import { STORE_DEFAULTS, PERSISTED } from "../../ui/flask/static/js/modules/uistate.js";

test("Show originals is off by default and never remembered", () => {
  assert.equal(STORE_DEFAULTS.showOriginals, false);
  assert.ok(!PERSISTED.includes("showOriginals"));
  assert.ok(PERSISTED.includes("thisLevelOnly") && PERSISTED.includes("folder"));
});
