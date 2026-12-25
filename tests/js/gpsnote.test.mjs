import { test } from "node:test";
import assert from "node:assert/strict";
import { gpsCounts, gpsNote, GPS_STEPS, GPS_USERS } from "../../ui/flask/static/js/modules/gpsnote.js";

const step = (key, label) => ({ key, label });
const DESC = step("enable_annotate_desc", "Annotate - Description");
const KW = step("enable_annotate_kw", "Annotate - Keywords");
const HL = step("enable_annotate_hl", "Annotate - Headline");
const SUMMARY = step("enable_extract_summary", "Extract Photo Summary");
const GAP = step("enable_gps_gap_fill", "GPS Gap Fill");

test("the GPS steps and the steps that use GPS", () => {
  assert.deepEqual([...GPS_STEPS].sort(), ["enable_gps_gap_fill", "enable_gps_set_loc", "enable_sync_exif"]);
  assert.deepEqual([...GPS_USERS].sort(), ["enable_annotate_desc", "enable_annotate_hl", "enable_annotate_kw",
                                           "enable_extract_summary", "enable_geo_rename", "enable_gopro"]);
});

test("gpsCounts: what the run covers, from the grid's counts or the selection", () => {
  const summary = { total: 40, gps: 28 };
  assert.deepEqual(gpsCounts({ scope: "folder", summary, selection: { size: 0, items: [] } }),
                   { missing: 12, total: 40, selected: false });
  assert.equal(gpsCounts({ scope: "folder", summary: null, selection: { size: 0, items: [] } }), null);
  // Run needs a selection in Library scope
  assert.equal(gpsCounts({ scope: "library", summary, selection: { size: 0, items: [] } }), null);
  const items = [{ badges: { gps: false } }, { badges: { gps: true } }, { badges: {} }];
  assert.deepEqual(gpsCounts({ scope: "folder", summary, selection: { size: 3, items } }),
                   { missing: 1, total: 3, selected: true });
  assert.deepEqual(gpsCounts({ scope: "library", summary, selection: { size: 3, items } }),
                   { missing: 1, total: 3, selected: true });
  // everything selected: the grid's counts (the later photos' badges may not be loaded)
  assert.deepEqual(gpsCounts({ scope: "folder", summary, selection: { size: 40, items: items } }),
                   { missing: 12, total: 40, selected: true });
});

test("gpsNote: what the note says, and when there's none", () => {
  const counts = { missing: 12, total: 40, selected: false };
  assert.deepEqual(gpsNote({ steps: [DESC, KW], counts, fallback: "" }), {
    title: "12 of 40 photos have no GPS",
    body: "Annotate - Description and Annotate - Keywords will run without their place.",
  });
  assert.equal(gpsNote({ steps: [SUMMARY, DESC, KW], counts, fallback: "" }).body,
               "Extract Photo Summary, Annotate - Description and Annotate - Keywords will run without their place.");
  assert.equal(gpsNote({ steps: [HL], counts: { missing: 12, total: 30, selected: true }, fallback: "" }).title,
               "12 of 30 selected photos have no GPS");
  assert.equal(gpsNote({ steps: [HL], counts: { missing: 1, total: 40, selected: false }, fallback: "" }).title,
               "1 of 40 photos has no GPS");
  assert.equal(gpsNote({ steps: [HL], counts: { missing: 1200, total: 4000, selected: false }, fallback: "" }).title,
               "1,200 of 4,000 photos have no GPS");
  // a GPS step in the pipeline (wherever it is: a misplaced one gets the step-order note)
  assert.equal(gpsNote({ steps: [DESC, GAP], counts, fallback: "" }), null);
  assert.equal(gpsNote({ steps: [step("enable_contact_sheet", "Contact Sheet")], counts, fallback: "" }), null);
  assert.equal(gpsNote({ steps: [DESC], counts: { missing: 0, total: 40, selected: false }, fallback: "" }), null);
  assert.equal(gpsNote({ steps: [DESC], counts: null, fallback: "" }), null);
  // the Location Fallback reaches them through a step that takes it
  assert.equal(gpsNote({ steps: [SUMMARY, DESC], counts, fallback: "  Longwood Gardens, PA " }).body,
               "They'll get the Location Fallback, \u201cLongwood Gardens, PA\u201d, as their place.");
  assert.equal(gpsNote({ steps: [DESC], counts, fallback: "Longwood Gardens, PA" }).body,
               "Annotate - Description will run without their place.");
});
