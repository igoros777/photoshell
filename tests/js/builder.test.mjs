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
