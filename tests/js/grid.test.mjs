import { test } from "node:test";
import assert from "node:assert/strict";
import { nextIndex, folderOf, badgeList, countLabel, sameNamed, badgesFromSummary } from "../../ui/flask/static/js/modules/grid.js";

test("nextIndex moves by one sideways and by a row up and down, within bounds", () => {
  assert.equal(nextIndex(0, "ArrowRight", 4, 10), 1);
  assert.equal(nextIndex(9, "ArrowRight", 4, 10), 9);
  assert.equal(nextIndex(0, "ArrowLeft", 4, 10), 0);
  assert.equal(nextIndex(1, "ArrowDown", 4, 10), 5);
  assert.equal(nextIndex(7, "ArrowDown", 4, 10), 9);
  assert.equal(nextIndex(5, "ArrowUp", 4, 10), 1);
  assert.equal(nextIndex(2, "ArrowUp", 4, 10), 2);
  assert.equal(nextIndex(4, "Home", 4, 10), 0);
  assert.equal(nextIndex(4, "End", 4, 10), 9);
  assert.equal(nextIndex(-1, "ArrowRight", 4, 10), 0);
  assert.equal(nextIndex(3, "x", 4, 10), 3);
});

test("folderOf is the folder holding the photo", () => {
  assert.equal(folderOf("/p/shoot/day1/a.jpg"), "/p/shoot/day1");
  assert.equal(folderOf("/a.jpg"), "/");
});

test("badgeList shows what's known, in a fixed order", () => {
  assert.deepEqual(badgeList({ badges: { gps: true, caption: true, keywords: 3, raw: true, video: false } }, 412),
    [{ kind: "gps", label: "GPS", text: "" }, { kind: "caption", label: "Caption", text: "" },
     { kind: "keywords", label: "3 keywords", text: "3" }, { kind: "raw", label: "RAW", text: "RAW" },
     { kind: "blur", label: "Blur score 412", text: "412" }]);
  assert.deepEqual(badgeList({ badges: { gps: false, caption: false, keywords: 1, raw: false, video: true } }),
    [{ kind: "keywords", label: "1 keyword", text: "1" }, { kind: "video", label: "Video", text: "" }]);
  assert.deepEqual(badgeList({}), []);
});

test("countLabel", () => {
  assert.equal(countLabel(1284, false), "1,284 photos");
  assert.equal(countLabel(1, false), "1 photo");
  assert.equal(countLabel(63, true), "63 photos in this folder and below");
});

test("badgeList: pick, reject and stars come first", () => {
  assert.deepEqual(badgeList({ badges: { gps: true, rating: 3, pick: true } }),
    [{ kind: "pick", label: "Picked", text: "" }, { kind: "rating", label: "3 stars", text: "\u26053" },
     { kind: "gps", label: "GPS", text: "" }]);
  assert.deepEqual(badgeList({ badges: { rating: 1 } }), [{ kind: "rating", label: "1 star", text: "\u26051" }]);
  assert.deepEqual(badgeList({ badges: { rating: -1, pick: false } }), [{ kind: "reject", label: "Rejected", text: "" }]);
  assert.deepEqual(badgeList({ badges: { rating: 0, pick: null } }), []);
});

import { escTarget, mapThroughRenames } from "../../ui/flask/static/js/modules/grid.js";

test("escTarget: an open dialog takes Esc before the selection", () => {
  assert.equal(escTarget({ dialogOpen: true, selected: 3 }), "dialog");
  assert.equal(escTarget({ dialogOpen: false, selected: 3 }), "selection");
  assert.equal(escTarget({ dialogOpen: false, selected: 0 }), null);
  assert.equal(escTarget({ dialogOpen: true, selected: 0 }), "dialog");
});

test("mapThroughRenames follows each selected photo to its new name, chains and swaps included", () => {
  assert.deepEqual(mapThroughRenames(["/f/a.jpg", "/f/x.jpg"], [["/f/a.jpg", "/f/b.jpg"], ["/f/b.jpg", "/f/c.jpg"]]),
                   ["/f/c.jpg", "/f/x.jpg"]);
  assert.deepEqual(mapThroughRenames(["/f/a.jpg", "/f/b.jpg"],
                                     [["/f/b.jpg", "/f/t.jpg"], ["/f/a.jpg", "/f/b.jpg"], ["/f/t.jpg", "/f/a.jpg"]]),
                   ["/f/b.jpg", "/f/a.jpg"]);
  assert.deepEqual(mapThroughRenames(["/f/a.jpg"], []), ["/f/a.jpg"]);
  assert.deepEqual(mapThroughRenames(["/f/a.jpg"], null), ["/f/a.jpg"]);
});

test("sameNamed: the tiles whose base name matches an edited photo's (its copies)", () => {
  const items = [{ path: "/s/processed/photos/exports/full/DSC_1.jpg" }, { path: "/s/processed/social/instagram/DSC_1.JPG" },
                 { path: "/s/processed/social/instagram/DSC_2.jpg" }, { path: "/s/processed/social/instagram/posted/dsc_1.jpeg" }];
  assert.deepEqual(sameNamed(items, ["/s/processed/photos/exports/full/DSC_1.jpg"]),
                   ["/s/processed/social/instagram/DSC_1.JPG", "/s/processed/social/instagram/posted/dsc_1.jpeg"]);
  assert.deepEqual(sameNamed(items, []), []);
});

test("badgesFromSummary: a re-read photo's stars, pick, keywords, caption and GPS (after an approval or undo)", () => {
  assert.deepEqual(badgesFromSummary({ metadata: { Rating: 3, Keywords: ["a", "b"], "Caption-Abstract": "C",
                                                   GPSLatitude: 41.5, GPSLongitude: -70.2 }, pick: true }),
                   { rating: 3, pick: true, keywords: ["a", "b"], caption: "C", gps: [41.5, -70.2] });
  assert.deepEqual(badgesFromSummary({ metadata: { Keywords: "one" }, pick: null }),
                   { rating: null, pick: null, keywords: ["one"], caption: "", gps: null });
  assert.deepEqual(badgesFromSummary({}), { rating: null, pick: null, keywords: [], caption: "", gps: null });
});

import { copyResultToast } from "../../ui/flask/static/js/modules/grid.js";

test("copyResultToast: copies, skips, and a copy that still has a location", () => {
  assert.deepEqual(copyResultToast({ copied: 2, skipped: [] }, "/p/share"), ["Copied 2 photos to share", "success"]);
  assert.deepEqual(copyResultToast({ copied: 1, skipped: [{}] }, "/p/share/"), ["Copied 1 photo to share · 1 skipped", "warning"]);
  assert.deepEqual(copyResultToast({ copied: 2, skipped: [], still_located: [] }, "/p/share"),
                   ["Copied 2 photos to share without location", "success"]);
  assert.deepEqual(copyResultToast({ copied: 2, skipped: [], still_located: [
    { file: "/p/share/DSC_0001.NEF", fields: ["MakerNotes:GPSLatitude", "IPTC:City"] }] }, "/p/share"),
  ["Still has a location: DSC_0001.NEF (MakerNotes:GPSLatitude, IPTC:City). Check it before sharing.", "danger"]);
});
