import { test } from "node:test";
import assert from "node:assert/strict";
import { runLabel } from "../../ui/flask/static/js/modules/pipeline.js";
import { curatedLine, gpsText } from "../../ui/flask/static/js/modules/inspector.js";

test("runLabel with no steps asks for one", () => {
  assert.equal(runLabel({ steps: 0, selected: 3, folderTotal: 21 }), "Select a step to run");
});

test("runLabel on the whole folder", () => {
  assert.equal(runLabel({ steps: 1, selected: 0, folderTotal: 21 }), "Run 1 step on 21 photos");
  assert.equal(runLabel({ steps: 2, selected: 0, folderTotal: 1 }), "Run 2 steps on 1 photo");
  assert.equal(runLabel({ steps: 2, selected: 0, folderTotal: 0 }), "Run 2 steps");
});

test("runLabel on a selection", () => {
  assert.equal(runLabel({ steps: 2, selected: 3, folderTotal: 21 }), "Run 2 steps on 3 photos");
  assert.equal(runLabel({ steps: 1, selected: 1, folderTotal: 21 }), "Run 1 step on 1 photo");
});

test("runLabel formats thousands", () => {
  assert.equal(runLabel({ steps: 2, selected: 0, folderTotal: 1284 }), "Run 2 steps on 1,284 photos");
  assert.equal(runLabel({ steps: 3, selected: 12000, folderTotal: 20000 }), "Run 3 steps on 12,000 photos");
});

test("curatedLine joins what's known, in a fixed order", () => {
  assert.equal(curatedLine({
    Model: "X-T3", LensModel: "XF16-55mmF2.8 R LM WR", FocalLength: "23.0 mm", FNumber: 8.0,
    ExposureTime: "1/250", ISO: 160, DateTimeOriginal: "2021:07:04 06:08:50",
    City: "Lewes", "Province-State": "DE", "Country-PrimaryLocationName": "USA",
  }), "X-T3 · XF16-55mmF2.8 R LM WR @ 23mm · f/8 · 1/250 · ISO 160 · 2021-07-04 06:08 · Lewes, DE");
  assert.equal(curatedLine({ Model: "iPhone 15", FNumber: 1.78, ExposureTime: "0.5" }), "iPhone 15 · f/1.78 · 0.5s");
  assert.equal(curatedLine({ FocalLength: "35.0 mm", Country: "USA" }), "35mm");
  assert.equal(curatedLine({ "Country-PrimaryLocationName": "Iceland" }), "Iceland");
  assert.equal(curatedLine({}), "");
});

test("gpsText rounds to 5 places and names the hemisphere", () => {
  assert.equal(gpsText(38.7745612, -75.1393), "38.77456° N, 75.13930° W");
  assert.equal(gpsText(-33.9, 18.4), "33.90000° S, 18.40000° E");
  assert.equal(gpsText(undefined, 1), "");
});

import { buildRunRequest, prepareRequest, SelectionChanged } from "../../ui/flask/static/js/modules/pipeline.js";

const FORM = { enable_metadata_copyright: true, mc_credit: "Jane", photo_dir: "/typed/path",
               step_order: ["enable_metadata_copyright"], project_folders: ["/stale"], files: { "/stale": [] } };
const sel = (...paths) => paths.map((p) => ({ path: p, folder: p.slice(0, p.lastIndexOf("/")) }));
const base = { enable_metadata_copyright: true, mc_credit: "Jane", step_order: ["enable_metadata_copyright"] };

test("buildRunRequest: a selection in the open folder itself runs on its listed files", () => {
  assert.deepEqual(buildRunRequest({ form: FORM, folder: "/p/shoot", library: "", scope: "folder", recursive: true,
                                     selected: sel("/p/shoot/a.jpg", "/p/shoot/b.jpg"), photoFolders: [] }),
                   { ...base, photo_dir: "/p/shoot", files: { "/p/shoot": ["/p/shoot/a.jpg", "/p/shoot/b.jpg"] } });
});

test("buildRunRequest: a selection inside one subfolder is a project run of the open folder (listed in Runs)", () => {
  assert.deepEqual(buildRunRequest({ form: FORM, folder: "/p/shoot", library: "", scope: "folder", recursive: true,
                                     selected: sel("/p/shoot/day1/a.jpg", "/p/shoot/day1/b.jpg"), photoFolders: [] }),
                   { ...base, photo_dir: "/p/shoot", project_folders: ["/p/shoot/day1"],
                     files: { "/p/shoot/day1": ["/p/shoot/day1/a.jpg", "/p/shoot/day1/b.jpg"] } });
  // in Library scope the run belongs to the library
  assert.deepEqual(buildRunRequest({ form: FORM, folder: "/p/other", library: "/p", scope: "library", recursive: true,
                                     selected: sel("/p/2025 Beach/y.jpg"), photoFolders: [] }),
                   { ...base, library: "/p", photo_dir: "/p", project_folders: ["/p/2025 Beach"],
                     files: { "/p/2025 Beach": ["/p/2025 Beach/y.jpg"] } });
});

test("buildRunRequest: a selection across folders runs per folder under the open folder", () => {
  assert.deepEqual(buildRunRequest({ form: FORM, folder: "/p/shoot", library: "/p", scope: "folder", recursive: true,
                                     selected: sel("/p/shoot/day1/a.jpg", "/p/shoot/day2/c.jpg", "/p/shoot/day1/b.jpg"),
                                     photoFolders: [] }),
                   { ...base, library: "/p", photo_dir: "/p/shoot", project_folders: ["/p/shoot/day1", "/p/shoot/day2"],
                     files: { "/p/shoot/day1": ["/p/shoot/day1/a.jpg", "/p/shoot/day1/b.jpg"],
                              "/p/shoot/day2": ["/p/shoot/day2/c.jpg"] } });
});

test("buildRunRequest: a library selection runs per folder under the library", () => {
  assert.deepEqual(buildRunRequest({ form: FORM, folder: "/p/2021 Lewes", library: "/p", scope: "library", recursive: true,
                                     selected: sel("/p/2025 Longwood/x.jpg", "/p/2025 Beach/y.jpg"), photoFolders: [] }),
                   { ...base, library: "/p", photo_dir: "/p", project_folders: ["/p/2025 Longwood", "/p/2025 Beach"],
                     files: { "/p/2025 Longwood": ["/p/2025 Longwood/x.jpg"], "/p/2025 Beach": ["/p/2025 Beach/y.jpg"] } });
});

test("buildRunRequest: no selection, photos in several folders below: every photo-holding folder", () => {
  assert.deepEqual(buildRunRequest({ form: FORM, folder: "/p/shoot", library: "", scope: "folder", recursive: true,
                                     selected: [], photoFolders: ["/p/shoot", "/p/shoot/raw/day1"] }),
                   { ...base, photo_dir: "/p/shoot", project_folders: ["/p/shoot", "/p/shoot/raw/day1"] });
  // photos only in one subfolder: that folder, as a project of one (as 1.9.0 did for one subfolder)
  assert.deepEqual(buildRunRequest({ form: FORM, folder: "/p/shoot", library: "", scope: "folder", recursive: true,
                                     selected: [], photoFolders: ["/p/shoot/day1"] }),
                   { ...base, photo_dir: "/p/shoot", project_folders: ["/p/shoot/day1"] });
});

test("buildRunRequest: no selection otherwise runs on the folder as before", () => {
  assert.deepEqual(buildRunRequest({ form: FORM, folder: "/p/shoot", library: "", scope: "folder", recursive: true,
                                     selected: [], photoFolders: ["/p/shoot"] }),
                   { ...base, photo_dir: "/p/shoot" });
  assert.deepEqual(buildRunRequest({ form: FORM, folder: "/p/shoot", library: "", scope: "folder", recursive: false,
                                     selected: [], photoFolders: ["/p/shoot", "/p/shoot/a"] }),
                   { ...base, photo_dir: "/p/shoot" });
});

test("runLabel in Library scope needs a selection", () => {
  assert.equal(runLabel({ steps: 1, selected: 0, folderTotal: 21, needsSelection: true }), "Select photos to run on");
  assert.equal(runLabel({ steps: 1, selected: 2, folderTotal: 21, needsSelection: true }), "Run 1 step on 2 photos");
  assert.equal(runLabel({ steps: 0, selected: 2, needsSelection: true }), "Select a step to run");
});


// prepareRequest with stand-ins for the store, the legacy bridge and the grid
function stubs({ selected = [], resolved = selected, scope = "folder", thisLevelOnly = false, folders = [],
                 showOriginals = false } = {}) {
  const ids = new Set(selected.map((it) => it.path));
  const calls = { retained: null, fetched: [] };
  return {
    calls,
    deps: {
      store: { get: () => ({ library: "", scope, thisLevelOnly, showOriginals }) },
      legacy: { currentFolder: () => "/p/shoot" },
      grid: {
        selection: { size: () => ids.size, retain: (items) => { calls.retained = items.map((i) => i.path); } },
        selectedItems: async () => resolved,
      },
      fetchFn: async (url) => { calls.fetched.push(url); return { json: async () => ({ folders: folders.map((path) => ({ path })) }) }; },
    },
  };
}

test("prepareRequest never widens a selection that went stale", async () => {
  const { deps, calls } = stubs({ selected: sel("/p/shoot/a.jpg", "/p/shoot/b.jpg", "/p/shoot/c.jpg"),
                                  resolved: sel("/p/shoot/a.jpg") });
  await assert.rejects(prepareRequest({ ...base }, deps), (err) => err instanceof SelectionChanged
                       && /2 of the selected photos are no longer here/.test(err.message));
  assert.deepEqual(calls.retained, ["/p/shoot/a.jpg"]);
  const gone = stubs({ selected: sel("/p/shoot/a.jpg"), resolved: [] });
  await assert.rejects(prepareRequest({ ...base }, gone.deps), SelectionChanged);
  assert.deepEqual(gone.calls.fetched, []);           // never fell through to "every folder"
});

test("prepareRequest: a resolved selection runs on exactly those photos", async () => {
  const { deps, calls } = stubs({ selected: sel("/p/shoot/day1/a.jpg", "/p/shoot/day2/c.jpg") });
  assert.deepEqual(await prepareRequest({ ...base }, deps),
                   { ...base, photo_dir: "/p/shoot", project_folders: ["/p/shoot/day1", "/p/shoot/day2"],
                     files: { "/p/shoot/day1": ["/p/shoot/day1/a.jpg"], "/p/shoot/day2": ["/p/shoot/day2/c.jpg"] } });
  assert.deepEqual(calls.fetched, []);
});

test("prepareRequest: no selection asks for the photo folders below", async () => {
  const { deps, calls } = stubs({ folders: ["/p/shoot/a", "/p/shoot/b"] });
  assert.deepEqual(await prepareRequest({ ...base }, deps),
                   { ...base, photo_dir: "/p/shoot", project_folders: ["/p/shoot/a", "/p/shoot/b"] });
  assert.equal(calls.fetched.length, 1);
  const level = stubs({ thisLevelOnly: true, folders: ["/p/shoot/a"] });
  assert.deepEqual(await prepareRequest({ ...base }, level.deps), { ...base, photo_dir: "/p/shoot" });
  assert.deepEqual(level.calls.fetched, []);
});


test("buildRunRequest: a run across folders turns off the steps' own subfolder options", () => {
  const form = { ...base, desc_recursive: true, mc_recursive: true, cs_recursive: true };
  assert.deepEqual(buildRunRequest({ form, folder: "/p/shoot", library: "", scope: "folder", recursive: true,
                                     selected: [], photoFolders: ["/p/shoot", "/p/shoot/a"] }),
                   { ...base, desc_recursive: false, mc_recursive: false, cs_recursive: true,
                     photo_dir: "/p/shoot", project_folders: ["/p/shoot", "/p/shoot/a"] });
  // a run on one folder keeps them
  assert.deepEqual(buildRunRequest({ form, folder: "/p/shoot", library: "", scope: "folder", recursive: false,
                                     selected: [], photoFolders: [] }),
                   { ...form, photo_dir: "/p/shoot" });
});

import { buildEditRequest } from "../../ui/flask/static/js/modules/pipeline.js";

test("buildEditRequest: an edit is a run on the open folder, or on the library", () => {
  assert.deepEqual(buildEditRequest({ root: "/p/shoot", library: "", paths: ["/p/shoot/day1/a.jpg"], fields: { rating: 3 } }), {
    enable_edit_metadata: true, edit_fields: { rating: 3 }, photo_dir: "/p/shoot", files: { "/p/shoot": ["/p/shoot/day1/a.jpg"] },
  });
  assert.deepEqual(buildEditRequest({ root: "/p", library: "/p", paths: ["/p/s/a.jpg", "/p/t/b.jpg"], fields: { headline: "H" } }), {
    enable_edit_metadata: true, edit_fields: { headline: "H" }, photo_dir: "/p", files: { "/p": ["/p/s/a.jpg", "/p/t/b.jpg"] },
    library: "/p",
  });
  assert.throws(() => buildEditRequest({ root: "/p/shoot", paths: ["/p/shooting/a.jpg"], fields: {} }), /isn't in/);
  assert.throws(() => buildEditRequest({ root: "", paths: ["/p/a.jpg"], fields: {} }), /folder/);
});

test("buildRunRequest: include_originals only when the originals are shown", () => {
  assert.deepEqual(buildRunRequest({ form: FORM, folder: "/p/shoot", library: "", scope: "folder", recursive: true,
                                     selected: [], photoFolders: [] }), { ...base, photo_dir: "/p/shoot" });
  assert.deepEqual(buildRunRequest({ form: FORM, folder: "/p/shoot", library: "", scope: "folder", recursive: true,
                                     selected: [], photoFolders: [], includeOriginals: true }),
                   { ...base, photo_dir: "/p/shoot", include_originals: true });
  assert.deepEqual(buildRunRequest({ form: FORM, folder: "/p/shoot", library: "", scope: "folder", recursive: true,
                                     selected: sel("/p/shoot/originals/x/a.jpg"), photoFolders: [], includeOriginals: true }),
                   { ...base, photo_dir: "/p/shoot", project_folders: ["/p/shoot/originals/x"],
                     files: { "/p/shoot/originals/x": ["/p/shoot/originals/x/a.jpg"] }, include_originals: true });
});

test("prepareRequest: shown originals are in the photo folders and the request", async () => {
  const { deps, calls } = stubs({ folders: ["/p/shoot/a", "/p/shoot/originals/b"], showOriginals: true });
  assert.deepEqual(await prepareRequest({ ...base }, deps),
                   { ...base, photo_dir: "/p/shoot", project_folders: ["/p/shoot/a", "/p/shoot/originals/b"],
                     include_originals: true });
  assert.deepEqual(calls.fetched, ["/api/photo_folders?path=%2Fp%2Fshoot&originals=1"]);
  const hidden = stubs({ folders: ["/p/shoot/a", "/p/shoot/b"] });
  await prepareRequest({ ...base }, hidden.deps);
  assert.deepEqual(hidden.calls.fetched, ["/api/photo_folders?path=%2Fp%2Fshoot"]);
});

test("buildEditRequest: an edit made while originals are shown says so", async () => {
  const { buildEditRequest } = await import("../../ui/flask/static/js/modules/pipeline.js");
  const plain = buildEditRequest({ root: "/p/shoot", library: "", paths: ["/p/shoot/originals/a.jpg"], fields: { rating: 3 } });
  assert.equal(plain.include_originals, undefined);
  const shown = buildEditRequest({ root: "/p/shoot", library: "", paths: ["/p/shoot/originals/a.jpg"], fields: { rating: 3 },
                                   includeOriginals: true });
  assert.equal(shown.include_originals, true);
});

test("buildEditRequest: per-photo values and copies", async () => {
  const { buildEditRequest } = await import("../../ui/flask/static/js/modules/pipeline.js");
  assert.deepEqual(buildEditRequest({ root: "/s/full", library: "", withCopies: true,
                                      values: [{ path: "/s/full/a.jpg", fields: { caption: "A" } },
                                               { path: "/s/full/b.jpg", fields: { gps: [1, 2] } }] }),
                   { enable_edit_metadata: true, photo_dir: "/s/full", with_copies: true,
                     edit_values: [{ file: "/s/full/a.jpg", fields: { caption: "A" } },
                                   { file: "/s/full/b.jpg", fields: { gps: [1, 2] } }] });
  assert.throws(() => buildEditRequest({ root: "/s/full", values: [{ path: "/t/a.jpg", fields: { caption: "A" } }] }),
                /isn't in/);
  assert.equal(buildEditRequest({ root: "/s", paths: ["/s/a.jpg"], fields: { rating: 1 } }).with_copies, undefined);
});

test("starText: 1-5 stars; out-of-range ratings are clamped, never thrown", async () => {
  const { starText } = await import("../../ui/flask/static/js/modules/inspector.js");
  assert.deepEqual(starText(3), { n: 3, filled: "\u2605\u2605\u2605", empty: "\u2606\u2606" });
  assert.deepEqual(starText(7), { n: 5, filled: "\u2605".repeat(5), empty: "" });
  assert.deepEqual(starText(2.6), { n: 3, filled: "\u2605".repeat(3), empty: "\u2606\u2606" });
  assert.equal(starText(0).n, 0);
});
