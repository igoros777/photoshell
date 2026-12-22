import { test } from "node:test";
import assert from "node:assert/strict";
import { chipsFromSummary, dateRangeLabel, camerasLabel, headerParts } from "../../ui/flask/static/js/modules/chips.js";

test("chipsFromSummary: one chip per field, with its filter token and fixing step", () => {
  assert.deepEqual(chipsFromSummary({ total: 21, gps: 13, caption: 0, keywords: 2, headline: 0 }), [
    { key: "gps", label: "GPS 13/21", count: 13, total: 21, token: "!gps", step: "enable_gps_gap_fill", action: "Fill GPS" },
    { key: "caption", label: "Caption 0/21", count: 0, total: 21, token: "!caption", step: "enable_annotate_desc", action: "Annotate" },
    { key: "keywords", label: "Keywords 2/21", count: 2, total: 21, token: "!keywords", step: "enable_annotate_kw", action: "Annotate" },
    { key: "headline", label: "Headline 0/21", count: 0, total: 21, token: "!headline", step: "enable_annotate_hl", action: "Annotate" },
  ]);
});

test("chipsFromSummary formats thousands and handles an empty folder", () => {
  const chips = chipsFromSummary({ total: 1284, gps: 1200, caption: 0, keywords: 0, headline: 0 });
  assert.equal(chips[0].label, "GPS 1,200/1,284");
  assert.deepEqual(chipsFromSummary({ total: 0, gps: 0, caption: 0, keywords: 0, headline: 0 }), []);
  assert.deepEqual(chipsFromSummary(null), []);
});

test("dateRangeLabel", () => {
  assert.equal(dateRangeLabel("2013-06-30", "2021-07-16"), "Jun 30, 2013 \u2013 Jul 16, 2021");
  assert.equal(dateRangeLabel("2025-06-01", "2025-06-09"), "Jun 1 \u2013 Jun 9, 2025");
  assert.equal(dateRangeLabel("2025-06-01", "2025-06-01"), "Jun 1, 2025");
  assert.equal(dateRangeLabel(null, null), "");
});

test("camerasLabel lists the most used first", () => {
  assert.equal(camerasLabel({ "NIKON D750": 7, "X-T3": 8 }), "X-T3 (8), NIKON D750 (7)");
  assert.equal(camerasLabel({ a: 5, b: 4, c: 3, d: 2, e: 1 }), "a (5), b (4) +3 more");
  assert.equal(camerasLabel({}), "");
});

test("headerParts: count, GPS share and dates", () => {
  assert.deepEqual(headerParts({ total: 21, gps: 13, date_min: "2013-06-30", date_max: "2021-07-16" }),
                   ["21 photos", "GPS 62%", "Jun 30, 2013 \u2013 Jul 16, 2021"]);
  assert.deepEqual(headerParts({ total: 1, gps: 0, date_min: null, date_max: null }), ["1 photo", "GPS 0%"]);
  assert.deepEqual(headerParts({ total: 0, gps: 0 }), ["No photos"]);
});

test("chipsFromSummary: a Rated chip (no step) when the summary counts stars", () => {
  const chips = chipsFromSummary({ total: 21, gps: 0, caption: 0, keywords: 0, headline: 0, rated: 3, rejected: 1 });
  assert.deepEqual(chips[chips.length - 1],
    { key: "rating", label: "Rated 3/21", count: 3, total: 21, token: "has:rating", step: null, action: null });
  assert.equal(chips.length, 5);
});
