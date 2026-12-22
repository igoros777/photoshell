import { test } from "node:test";
import assert from "node:assert/strict";
import { insertCanonical, moveStep } from "../../ui/flask/static/js/modules/builder.js";

const CANON = ["pf", "sync", "gps", "gps_set", "summary", "desc", "blur", "geo", "scrub"];

test("insertCanonical puts a step before the first one that comes after it", () => {
  assert.deepEqual(insertCanonical([], "gps", CANON), ["gps"]);
  assert.deepEqual(insertCanonical(["gps"], "sync", CANON), ["sync", "gps"]);
  assert.deepEqual(insertCanonical(["sync", "blur"], "desc", CANON), ["sync", "desc", "blur"]);
  assert.deepEqual(insertCanonical(["sync", "blur"], "scrub", CANON), ["sync", "blur", "scrub"]);
  // the user's own order is kept: the new step goes before the first one that comes after it
  assert.deepEqual(insertCanonical(["blur", "sync"], "gps", CANON), ["gps", "blur", "sync"]);
  assert.deepEqual(insertCanonical(["sync", "scrub", "blur"], "geo", CANON), ["sync", "geo", "scrub", "blur"]);
  assert.deepEqual(insertCanonical(["sync", "gps"], "gps", CANON), ["sync", "gps"]);
  assert.deepEqual(insertCanonical(["sync"], "unknown", CANON), ["sync", "unknown"]);
  const order = ["sync"];
  insertCanonical(order, "gps", CANON);
  assert.deepEqual(order, ["sync"]);              // never changes its argument
});

test("moveStep moves one step and keeps the rest in order", () => {
  assert.deepEqual(moveStep(["a", "b", "c"], 0, 2), ["b", "c", "a"]);
  assert.deepEqual(moveStep(["a", "b", "c"], 2, 0), ["c", "a", "b"]);
  assert.deepEqual(moveStep(["a", "b", "c"], 1, 1), ["a", "b", "c"]);
  assert.deepEqual(moveStep(["a", "b", "c"], 0, 9), ["b", "c", "a"]);
  assert.deepEqual(moveStep(["a", "b", "c"], 5, 0), ["a", "b", "c"]);
  assert.deepEqual(moveStep(["a", "b", "c"], 1, -1), ["b", "a", "c"]);
});

import { restoreOrder } from "../../ui/flask/static/js/modules/builder.js";

test("restoreOrder: a preset's saved order, then any other enabled step in its place", () => {
  // an old preset (no step_order): the canonical order of its steps
  assert.deepEqual(restoreOrder({ gps: true, sync: true, blur: false }, CANON), ["sync", "gps"]);
  // the saved order wins; a step it doesn't name goes in canonically
  assert.deepEqual(restoreOrder({ step_order: ["blur", "sync"], sync: true, blur: true, gps: true }, CANON),
                   ["gps", "blur", "sync"]);
  // a name in the order that isn't enabled (or not a step at all) is dropped; no duplicates
  assert.deepEqual(restoreOrder({ step_order: ["scrub", "geo", "geo", "nope"], geo: true, scrub: true, desc: false }, CANON),
                   ["scrub", "geo"]);
  assert.deepEqual(restoreOrder({ step_order: ["desc"], desc: false }, CANON), []);
  assert.deepEqual(restoreOrder({}, CANON), []);
});
