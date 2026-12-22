import { test } from "node:test";
import assert from "node:assert/strict";
import { addRecent, folderName, statusCounts, MAX_RECENT } from "../../ui/flask/static/js/modules/header.js";
import { clampHeight, jobMessage, MIN_HEIGHT } from "../../ui/flask/static/js/modules/drawer.js";

test("addRecent puts the folder first, without duplicates, at most 10", () => {
  assert.deepEqual(addRecent(["/b", "/a"], "/a"), ["/a", "/b"]);
  assert.deepEqual(addRecent([], "/x"), ["/x"]);
  const many = Array.from({ length: 12 }, (_, i) => "/f" + i);
  const out = addRecent(many, "/new");
  assert.equal(out.length, MAX_RECENT);
  assert.equal(out[0], "/new");
  assert.equal(out[9], "/f8");
  assert.deepEqual(addRecent(["/a"], ""), ["/a"]);
});

test("folderName is the last path component", () => {
  assert.equal(folderName("/mnt/c/Photos/2025-05 Longwood Gardens"), "2025-05 Longwood Gardens");
  assert.equal(folderName("/a/b/"), "b");
  assert.equal(folderName("/"), "/");
  assert.equal(folderName(""), "");
});

test("statusCounts picks the most serious level", () => {
  assert.deepEqual(statusCounts({ errors: 1, warnings: 2, advisories: 3 }), { total: 6, level: "error" });
  assert.deepEqual(statusCounts({ warnings: 1 }), { total: 1, level: "warning" });
  assert.deepEqual(statusCounts({ advisories: 2 }), { total: 2, level: "info" });
  assert.deepEqual(statusCounts({}), { total: 0, level: "none" });
});

test("clampHeight keeps the drawer between 120px and 70% of the window", () => {
  assert.equal(clampHeight(50, 800), MIN_HEIGHT);
  assert.equal(clampHeight(300, 800), 300);
  assert.equal(clampHeight(700, 800), 560);
  assert.equal(clampHeight(300, 100), MIN_HEIGHT);
});

test("jobMessage says how a run or preview ended", () => {
  assert.deepEqual(jobMessage({ status: "done" }), { text: "Run finished", kind: "success" });
  assert.deepEqual(jobMessage({ status: "done", warnings: true }), { text: "Run finished with warnings", kind: "warning" });
  assert.deepEqual(jobMessage({ status: "done", preview: true }), { text: "Preview ready", kind: "success" });
  assert.deepEqual(jobMessage({ status: "failed" }), { text: "Run failed", kind: "danger" });
  assert.deepEqual(jobMessage({ status: "cancelled", preview: true }), { text: "Preview cancelled", kind: "warning" });
});
