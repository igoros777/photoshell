import { test } from "node:test";
import assert from "node:assert/strict";
import { timeLabel, sceneHeader, cullKey, summaryText, cropUrl, elsewhereText } from "../../ui/flask/static/js/modules/cull.js";

test("timeLabel: capture time as the camera's clock", () => {
  assert.equal(timeLabel(Date.UTC(2026, 9, 10, 14, 2, 31) / 1000 + 0.61), "14:02:31");
  assert.equal(timeLabel(null), "");
});

test("sceneHeader: position, time, shots, and picks and rejects when there are some", () => {
  const scene = { shots: [{ time: Date.UTC(2026, 9, 10, 14, 2, 31) / 1000, pick: true }, { rating: -1 }, { rating: -1 },
                          {}, {}, {}] };
  assert.equal(sceneHeader(scene, 11, 61), "Scene 12 of 61 \u00b7 14:02:31 \u00b7 6 shots \u00b7 1 picked \u00b7 2 rejected");
  assert.equal(sceneHeader({ shots: [{ time: null }] }, 0, 1, "similar"), "Group 1 of 1 \u00b7 1 shot");
});

test("summaryText", () => {
  assert.equal(summaryText(352, 61, "time"), "352 shots \u00b7 61 scenes");
  assert.equal(summaryText(1, 1, "similar"), "1 shot \u00b7 1 group");
});

test("cullKey: what a key press does in the Cull", () => {
  const k = (key, over = {}) => cullKey({ key, shiftKey: false, ctrlKey: false, metaKey: false, altKey: false, ...over });
  assert.deepEqual(k("ArrowRight"), { type: "move", key: "ArrowRight" });
  assert.deepEqual(k("End"), { type: "move", key: "End" });
  assert.deepEqual(k("3"), { type: "edit", key: "3" });
  assert.deepEqual(k("p"), { type: "edit", key: "p" });
  assert.deepEqual(k("X", { shiftKey: true }), { type: "shiftx" });
  assert.deepEqual(k("x"), { type: "edit", key: "x" });
  assert.deepEqual(k(" "), { type: "viewer" });
  assert.deepEqual(k("z"), { type: "crop" });
  assert.equal(k("3", { ctrlKey: true }), null);
  assert.equal(k("ArrowRight", { metaKey: true }), null);
  assert.equal(k("q"), null);
  assert.equal(k("6"), null);
});

test("cropUrl and elsewhereText", () => {
  const shot = { show: "/s/jpg/DSC 1.JPG", focus: [0.5, 0.7823] };
  assert.equal(cropUrl(shot), "/api/cull/crop?path=%2Fs%2Fjpg%2FDSC%201.JPG&x=0.5&y=0.7823&size=800");
  assert.equal(cropUrl({ show: "/a.jpg", focus: null }), "/api/cull/crop?path=%2Fa.jpg&x=0.5&y=0.5&size=800");
  assert.equal(elsewhereText(3), "\u2248 3 elsewhere");
});

import { pickBestEdit, moveConfirmText, moveEdit } from "../../ui/flask/static/js/modules/cull.js";

test("pickBestEdit: a pick with a library, else 5 stars", () => {
  const best = [{ files: ["/s/jpg/a.JPG", "/s/raw/a.NEF"] }, { files: ["/s/jpg/b.JPG"] }];
  assert.deepEqual(pickBestEdit(best, "/lib"), { kind: "pick", pick: true, paths: ["/s/jpg/a.JPG", "/s/raw/a.NEF", "/s/jpg/b.JPG"] });
  assert.deepEqual(pickBestEdit(best, null), { kind: "rating", fields: { rating: 5 },
                                               paths: ["/s/jpg/a.JPG", "/s/raw/a.NEF", "/s/jpg/b.JPG"] });
  assert.equal(pickBestEdit([], "/lib"), null);
});

test("moveEdit and its confirmation", () => {
  const rejects = [{ files: ["/s/o/jpg/a.JPG", "/s/o/raw/a.NEF"] }, { files: ["/s/o/jpg/b.JPG"] }];
  assert.deepEqual(moveEdit(rejects, "/s"), { kind: "move", root: "/s", shots: [["/s/o/jpg/a.JPG", "/s/o/raw/a.NEF"], ["/s/o/jpg/b.JPG"]],
                                             paths: ["/s/o/jpg/a.JPG", "/s/o/raw/a.NEF", "/s/o/jpg/b.JPG"] });
  assert.equal(moveConfirmText(rejects, "/s"), "Move 2 rejected shots (3 files) to /s/_rejects/? You can undo it in Runs.");
  assert.equal(moveConfirmText([rejects[1]], "/s"), "Move 1 rejected shot (1 file) to /s/_rejects/? You can undo it in Runs.");
});

import { withPending } from "../../ui/flask/static/js/modules/cull.js";

test("withPending: edits still waiting to be saved are laid over a reload", () => {
  const shots = [{ id: "/a.JPG", rating: 0, pick: false }, { id: "/b.JPG", rating: 3, pick: null }];
  const pending = new Map([["/a.JPG", [{ kind: "rating", fields: { rating: -1 } }, { kind: "pick", pick: false }]],
                           ["/gone.JPG", [{ kind: "rating", fields: { rating: 2 } }]]]);
  const out = withPending(shots, pending);
  assert.deepEqual(out.map((s) => [s.id, s.rating, s.pick]), [["/a.JPG", -1, false], ["/b.JPG", 3, null]]);
  assert.equal(withPending(shots, new Map())[0].rating, 0);
});

import { scenePicks } from "../../ui/flask/static/js/modules/cull.js";

test("scenePicks: picked shots in a library, else five-star shots (for the critics)", () => {
  const sc = { shots: [{ show: "/a.jpg", pick: true, rating: 0 }, { show: "/b.jpg", pick: false, rating: 5 },
                       { show: "/c.jpg", pick: null, rating: 5 }, { show: "/d.jpg", rating: 4 }] };
  assert.deepEqual(scenePicks(sc), ["/a.jpg", "/c.jpg"]);
  assert.deepEqual(scenePicks(null), []);
});
