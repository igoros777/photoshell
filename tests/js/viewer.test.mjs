import { test } from "node:test";
import assert from "node:assert/strict";
import { stepIndex, filterGroups, valueText } from "../../ui/flask/static/js/modules/viewer.js";

const items = [{ path: "a" }, { path: "b", missing: true }, { path: "c" }, { path: "d", missing: true }];

test("stepIndex skips missing photos and stops at the ends", () => {
  assert.equal(stepIndex(items, 0, 1), 2);
  assert.equal(stepIndex(items, 2, -1), 0);
  assert.equal(stepIndex(items, 2, 1), 2);          // only a missing one after it
  assert.equal(stepIndex(items, 0, -1), 0);
  assert.equal(stepIndex(items, -1, 1), 0);         // Home: the first one there
  assert.equal(stepIndex(items, items.length, -1), 2);   // End: the last one there
  assert.equal(stepIndex([], 0, 1), 0);
  assert.equal(stepIndex([{ missing: true }], -1, 1), -1);
});

const groups = [
  { name: "Exposure", rows: [{ tag: "ExifIFD:ISO", label: "ISO", value: 160 },
                             { tag: "ExifIFD:FNumber", label: "FNumber", value: 8 }] },
  { name: "XMP", rows: [{ tag: "XMP-dc:Subject", label: "Subject", value: ["Beach", "sun"] }] },
  { name: "File", rows: [{ tag: "System:FileName", label: "FileName", value: "a.jpg" }] },
];

test("filterGroups matches label, tag and value without case and drops empty groups", () => {
  assert.deepEqual(filterGroups(groups, ""), groups);
  assert.deepEqual(filterGroups(groups, "  "), groups);
  assert.deepEqual(filterGroups(groups, "iso"), [{ name: "Exposure", rows: [groups[0].rows[0]] }]);
  assert.deepEqual(filterGroups(groups, "beach"), [groups[1]]);
  assert.deepEqual(filterGroups(groups, "exififd:fn"), [{ name: "Exposure", rows: [groups[0].rows[1]] }]);
  assert.deepEqual(filterGroups(groups, "160"), [{ name: "Exposure", rows: [groups[0].rows[0]] }]);
  assert.deepEqual(filterGroups(groups, "zzz"), []);
});

test("valueText shows lists, numbers and empty values", () => {
  assert.equal(valueText(["a", "b"]), "a, b");
  assert.equal(valueText(8), "8");
  assert.equal(valueText(null), "");
  assert.equal(valueText({ a: 1 }), '{"a":1}');
});

import { keywordsOf, addKeywords } from "../../ui/flask/static/js/modules/viewer.js";

test("keywordsOf and addKeywords", () => {
  assert.deepEqual(keywordsOf(["a", 2025]), ["a", "2025"]);
  assert.deepEqual(keywordsOf("Lewes, DE"), ["Lewes, DE"]);       // one keyword
  assert.deepEqual(keywordsOf(undefined), []);
  assert.deepEqual(addKeywords(["beach"], " sun, beach ,, sea"), ["beach", "sun", "sea"]);
  assert.deepEqual(addKeywords([], "  "), []);
});
