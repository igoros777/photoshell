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

// ---- final review I2: a key pressed before the photo's metadata arrives isn't lost ----
import { seedFromItem } from "../../ui/flask/static/js/modules/viewer.js";

test("seedFromItem: stars and pick are known from the tile at once", () => {
  assert.deepEqual(seedFromItem({ path: "/f/a.jpg", badges: { rating: 3, pick: false } }),
                   { path: "/f/a.jpg", rating: 3, pick: false, headline: "", caption: "", keywords: [], partial: true });
  assert.deepEqual(seedFromItem({ path: "/f/b.jpg", badges: { rating: null, pick: null } }),
                   { path: "/f/b.jpg", rating: 0, pick: null, headline: "", caption: "", keywords: [], partial: true });
  assert.deepEqual(seedFromItem({ path: "/f/c.jpg" }).pick, null);
});

test("suggestionRows: what the inbox suggests that the photo doesn't already have", async () => {
  const { suggestionRows } = await import("../../ui/flask/static/js/modules/viewer.js");
  const item = { fields: {
    caption: { value: "A misty field" }, headline: { value: "Dawn" },
    keywords: { value: ["Field", "sky", "mist"] },
  } };
  const photo = { caption: "Old caption", headline: "Dawn ", keywords: ["field", "tree"] };
  assert.deepEqual(suggestionRows(item, photo), [
    { field: "caption", text: "A misty field", value: "A misty field" },
    { field: "keywords", text: "+ sky, mist", value: ["field", "tree", "sky", "mist"] },
  ]);
  // nothing new: no rows
  assert.deepEqual(suggestionRows({ fields: { keywords: { value: ["TREE"] } } }, photo), []);
  assert.deepEqual(suggestionRows(null, photo), []);
});

test("refind: the photo shown keeps its place in a reloaded grid, by path", async () => {
  const { refind } = await import("../../ui/flask/static/js/modules/viewer.js");
  const list = ["/f/a.jpg", "/f/b.jpg", "/f/c.jpg"].map((path) => ({ path }));
  assert.equal(refind(list, "/f/b.jpg", 1), 1);
  assert.equal(refind(list, "/f/c.jpg", 0), 2);                 // moved
  assert.equal(refind(list, "/f/gone.jpg", 1), -1);             // removed (or renamed away)
  assert.equal(refind([], "/f/a.jpg", 0), -1);
});

import { similarRows } from "../../ui/flask/static/js/modules/viewer.js";

test("similarRows: nearest first, labelled; nothing when not prepared", () => {
  assert.deepEqual(similarRows({ prepared: false, items: [] }), []);
  assert.deepEqual(similarRows(null), []);
  const rows = similarRows({ prepared: true, items: [{ path: "/s/b.JPG", name: "b.JPG", distance: 3 },
                                                     { path: "/s/a.JPG", name: "a.JPG", distance: 0 }] });
  assert.deepEqual(rows.map((r) => [r.name, r.label]), [["a.JPG", "a.JPG \u00b7 the same look"],
                                                        ["b.JPG", "b.JPG \u00b7 3 bits apart"]]);
  assert.equal(similarRows({ prepared: true, items: [{ path: "/s/c.jpg", name: "c.jpg", distance: 1 }] })[0].label,
               "c.jpg \u00b7 1 bit apart");
});

import { fieldState, hiddenRows } from "../../ui/flask/static/js/modules/viewer.js";

test("fieldState: hidden, a conflict, or shown (Protect RAW originals)", () => {
  const summary = { hidden: ["caption", "gps"], conflicts: ["caption"] };
  assert.equal(fieldState(summary, "caption"), "conflict");
  assert.equal(fieldState(summary, "gps"), "hidden");
  assert.equal(fieldState(summary, "headline"), "shown");
  assert.equal(fieldState({}, "gps"), "shown");
});

test("hiddenRows: the labels and what each button sends", () => {
  const rows = hiddenRows({ hidden: ["caption", "gps"], conflicts: ["caption"] });
  assert.deepEqual(rows.map((r) => [r.label, r.text, r.note]), [
    ["Caption", "Changed outside PhotoShell", "Hidden in PhotoShell, then given a new value by another app"],
    ["GPS position", "Hidden in PhotoShell", "Other apps reading the camera file may still see it"],
  ]);
  assert.deepEqual(rows[0].actions, [
    { label: "Keep hidden", fields: { conflict: { field: "caption", choice: "keep" } } },
    { label: "Use the new value", fields: { conflict: { field: "caption", choice: "use" } } },
  ]);
  assert.deepEqual(rows[1].actions, [{ label: "Restore", fields: { restore: "gps" } }]);
  assert.deepEqual(hiddenRows({ hidden: [], conflicts: [] }), []);
});

import { isCameraFile } from "../../ui/flask/static/js/modules/viewer.js";

test("isCameraFile: a save of one re-reads it (its hidden fields may change)", () => {
  assert.equal(isCameraFile("/p/DSC_0001.NEF"), true);
  assert.equal(isCameraFile("/p/DJI_0001.dng"), true);
  assert.equal(isCameraFile("/p/x.CR3"), true);
  assert.equal(isCameraFile("/p/a.jpg"), false);
  assert.equal(isCameraFile("/p/DSC_0001.xmp"), false);
});
