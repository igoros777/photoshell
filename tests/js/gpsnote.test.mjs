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
                   { missing: 12, total: 40, selected: false, unknown: 0 });
  assert.equal(gpsCounts({ scope: "folder", summary: null, selection: { size: 0, items: [] } }), null);
  // Run needs a selection in Library scope
  assert.equal(gpsCounts({ scope: "library", summary, selection: { size: 0, items: [] } }), null);
  const items = [{ badges: { gps: false } }, { badges: { gps: true } }, { badges: {} }];
  assert.deepEqual(gpsCounts({ scope: "folder", summary, selection: { size: 3, items } }),
                   { missing: 1, total: 3, selected: true, unknown: 1 });
  assert.deepEqual(gpsCounts({ scope: "library", summary, selection: { size: 3, items } }),
                   { missing: 1, total: 3, selected: true, unknown: 1 });
  // everything selected: the grid's counts (the later photos' badges may not be loaded)
  assert.deepEqual(gpsCounts({ scope: "folder", summary, selection: { size: 40, items: items } }),
                   { missing: 12, total: 40, selected: true, unknown: 0 });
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

// ---- the note on the page ----

import { initGpsNote } from "../../ui/flask/static/js/modules/gpsnote.js";
import { fakePage, settle } from "./fakepage.mjs";

function pipelineStep(key, label, position) {
  return { key, label, checked: position >= 0, position, disabled: false };
}

function startNote({ scope = "folder" } = {}) {
  const page = fakePage();
  const state = { steps: [pipelineStep("enable_annotate_desc", "Annotate - Description", 0)], selected: [], enable: true };
  const calls = { enabled: [], shown: [], toasts: [] };
  const legacy = {
    steps: () => state.steps,
    enableStep: (key) => { calls.enabled.push(key); return state.enable; },
    showToast: (text, kind) => calls.toasts.push([text, kind]),
    currentFolder: () => "/s",
  };
  const grid = { selection: { size: () => state.selected.length }, selectedItems: async () => state.selected };
  const store = { get: () => ({ scope }), subscribe() {} };
  initGpsNote({ store, legacy, grid, showWithout: async (token) => { calls.shown.push(token); }, doc: page.doc });
  const emit = (type, detail = {}) => page.doc.dispatchEvent({ type, detail });
  const note = () => ({ shown: !page.els["ps-gps-note"].hidden, title: page.els["ps-gps-note-title"].textContent,
                        body: page.els["ps-gps-note-body"].textContent });
  return { page, state, calls, emit, note };
}

test("the note shows when an AI step is ticked, photos lack GPS and no GPS step is in the pipeline", async () => {
  const { state, emit, note } = startNote();
  assert.equal(note().shown, false);                     // no counts yet
  emit("ps:summary", { summary: { total: 40, gps: 28 }, scope: "folder" });
  assert.deepEqual(note(), { shown: true, title: "12 of 40 photos have no GPS",
                             body: "Annotate - Description will run without their place." });
  state.steps = [pipelineStep("enable_gps_gap_fill", "GPS Gap Fill", 0), pipelineStep("enable_annotate_desc", "Annotate - Description", 1)];
  emit("ps:steps", { count: 2 });
  assert.equal(note().shown, false);
});

test("the steps are taken in run order, unticked ones left out", async () => {
  const { state, emit, note } = startNote();
  state.steps = [pipelineStep("enable_annotate_kw", "Annotate - Keywords", 1), pipelineStep("enable_annotate_desc", "Annotate - Description", 0),
                 pipelineStep("enable_annotate_hl", "Annotate - Headline", -1), pipelineStep("enable_gps_set_loc", "Set GPS Location", -1)];
  emit("ps:steps", { count: 2 });
  emit("ps:summary", { summary: { total: 40, gps: 28 }, scope: "folder" });
  assert.equal(note().body, "Annotate - Description and Annotate - Keywords will run without their place.");
});

test("Add GPS Gap Fill adds the step (a toast when it can't); Show them filters the grid", async () => {
  const { page, state, calls, emit, note } = startNote();
  emit("ps:summary", { summary: { total: 40, gps: 28 }, scope: "folder" });
  page.els["ps-gps-note-add"].click();
  assert.deepEqual(calls.enabled, ["enable_gps_gap_fill"]);
  state.enable = false;
  page.els["ps-gps-note-add"].click();
  assert.equal(calls.toasts.length, 1);
  assert.equal(calls.toasts[0][1], "warning");
  assert.equal(note().shown, true);
  page.els["ps-gps-note-show"].click();
  await settle();
  assert.deepEqual(calls.shown, ["!gps"]);
});

test("x hides the note until the steps or the folder change", async () => {
  const { page, state, emit, note } = startNote();
  emit("ps:summary", { summary: { total: 40, gps: 28 }, scope: "folder" });
  page.els["ps-gps-note-close"].click();
  assert.equal(note().shown, false);
  emit("ps:summary", { summary: { total: 40, gps: 27 }, scope: "folder" });
  emit("ps:steps", { count: 1 });                        // the same steps
  assert.equal(note().shown, false);
  state.steps = [...state.steps, pipelineStep("enable_annotate_kw", "Annotate - Keywords", 1)];
  emit("ps:steps", { count: 2 });
  assert.equal(note().shown, true);
  // another folder: nothing until its counts arrive (never the last folder's)
  emit("ps:folder", { path: "/t" });
  assert.equal(note().shown, false);
  emit("ps:summary", { summary: { total: 5, gps: 0 }, scope: "folder" });
  assert.equal(note().title, "5 of 5 photos have no GPS");
});

test("a selection is what the run covers: its photos are counted", async () => {
  const { state, emit, note } = startNote();
  emit("ps:summary", { summary: { total: 40, gps: 28 }, scope: "folder" });
  state.selected = [{ badges: { gps: false } }, { badges: { gps: false } }, { badges: { gps: true } }];
  emit("ps:selection", { count: 3 });
  await settle();
  assert.equal(note().title, "2 of 3 selected photos have no GPS");
  state.selected = [{ badges: { gps: true } }];
  emit("ps:selection", { count: 1 });
  await settle();
  assert.equal(note().shown, false);
});

test("Library scope without a selection: no note", async () => {
  const { emit, note } = startNote({ scope: "library" });
  emit("ps:summary", { summary: { total: 400, gps: 100 }, scope: "library" });
  assert.equal(note().shown, false);
});

test("the Location Fallback, typed, changes what the note says", async () => {
  const { page, state, emit, note } = startNote();
  state.steps = [pipelineStep("enable_extract_summary", "Extract Photo Summary", 0),
                 pipelineStep("enable_annotate_desc", "Annotate - Description", 1)];
  emit("ps:steps", { count: 2 });
  emit("ps:summary", { summary: { total: 40, gps: 28 }, scope: "folder" });
  page.els["location_override"].value = "Longwood Gardens, PA";
  page.els["location_override"].dispatch("input");
  assert.equal(note().body, "They'll get the Location Fallback, \u201cLongwood Gardens, PA\u201d, as their place.");
});

// ---- final review fixes ----

test("gpsCounts: photos the catalog hasn't indexed yet are unknown, not 'no GPS'", () => {
  const selection = { size: 0, items: [] };
  assert.deepEqual(gpsCounts({ scope: "folder", summary: { total: 400, gps: 70, indexed: 100 }, selection }),
                   { missing: 30, total: 400, selected: false, unknown: 300 });
  assert.deepEqual(gpsCounts({ scope: "folder", summary: { total: 400, gps: 100, indexed: 100 }, selection }),
                   { missing: 0, total: 400, selected: false, unknown: 300 });
});

test("gpsNote: some photos unknown: 'At least'", () => {
  assert.equal(gpsNote({ steps: [DESC], counts: { missing: 30, total: 400, selected: false, unknown: 300 }, fallback: "" }).title,
               "At least 30 of 400 photos have no GPS");
  assert.equal(gpsNote({ steps: [DESC], counts: { missing: 0, total: 400, selected: false, unknown: 300 }, fallback: "" }), null);
});

test("gpsNote: the Location Fallback reaches only the steps that take it (Annotate: through Extract Photo Summary)", () => {
  const counts = { missing: 12, total: 40, selected: false, unknown: 0 };
  const GEO = step("enable_geo_rename", "Geo Rename Photos");
  assert.equal(gpsNote({ steps: [GEO], counts, fallback: "Winterthur" }).body,
               "They'll get the Location Fallback, \u201cWinterthur\u201d, as their place.");
  assert.equal(gpsNote({ steps: [DESC, GEO], counts, fallback: "Winterthur" }).body,
               "Annotate - Description will run without their place; Geo Rename Photos will use the Location Fallback, \u201cWinterthur\u201d.");
  assert.equal(gpsNote({ steps: [SUMMARY, DESC, GEO], counts, fallback: "Winterthur" }).body,
               "They'll get the Location Fallback, \u201cWinterthur\u201d, as their place.");
});

function startPage({ scope = "folder", loaded = [], selected = [] } = {}) {
  const page = fakePage();
  const subscribers = [];
  let state = { scope, thisLevelOnly: false, showOriginals: false, library: "" };
  const store = {
    get: () => state,
    set: (patch) => { state = { ...state, ...patch }; subscribers.forEach(([keys, fn]) => { if (keys.some((k) => k in patch)) fn(); }); },
    subscribe: (keys, fn) => subscribers.push([keys, fn]),
  };
  const steps = [pipelineStep("enable_annotate_desc", "Annotate - Description", 0)];
  const legacy = { steps: () => steps, enableStep: () => true, showToast() {}, currentFolder: () => "/s" };
  const sel = { items: selected };
  const grid = { selection: { size: () => sel.items.length }, selectedItems: async () => sel.items, items: () => loaded };
  initGpsNote({ store, legacy, grid, showWithout: async () => {}, doc: page.doc });
  const emit = (type, detail = {}) => page.doc.dispatchEvent({ type, detail });
  const note = () => ({ shown: !page.els["ps-gps-note"].hidden, title: page.els["ps-gps-note-title"].textContent });
  return { page, store, sel, emit, note };
}

test("a long selection: badges come from the loaded tiles; the rest are unknown", async () => {
  // selectedItems() past the loaded pages returns items without badges
  const loaded = [{ id: "/s/a", badges: { gps: false } }, { id: "/s/b", badges: { gps: false } }, { id: "/s/c", badges: { gps: true } }];
  const selected = ["/s/a", "/s/b", "/s/c", "/s/d", "/s/e"].map((id) => ({ id, path: id }));
  const { emit, note } = startPage({ loaded, selected });
  emit("ps:summary", { summary: { total: 500, gps: 350 }, scope: "folder" });
  emit("ps:selection", { count: 5 });
  await settle();
  assert.deepEqual(note(), { shown: true, title: "At least 2 of 5 selected photos have no GPS" });
});

test("counts from another scope, or from before the options changed, aren't used", async () => {
  const { store, emit, note } = startPage();
  emit("ps:summary", { summary: { total: 4000, gps: 1000 }, scope: "library" });
  assert.equal(note().shown, false);                     // the folder's counts haven't come yet
  emit("ps:summary", { summary: { total: 40, gps: 28 }, scope: "folder" });
  assert.equal(note().title, "12 of 40 photos have no GPS");
  store.set({ thisLevelOnly: true });                    // the grid counts again: until then, nothing
  assert.equal(note().shown, false);
  emit("ps:summary", { summary: { total: 10, gps: 9 }, scope: "folder" });
  assert.equal(note().title, "1 of 10 photos has no GPS");
  store.set({ scope: "library" });
  assert.equal(note().shown, false);
});

test("Show them is offered only without a selection (it would clear it)", async () => {
  const { page, sel, emit } = startPage();
  emit("ps:summary", { summary: { total: 40, gps: 28 }, scope: "folder" });
  assert.equal(page.els["ps-gps-note-show"].hidden, false);
  sel.items = [{ id: "/s/a", badges: { gps: false } }];
  emit("ps:selection", { count: 1 });
  await settle();
  assert.equal(page.els["ps-gps-note-show"].hidden, true);
});
