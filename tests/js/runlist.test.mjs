import { test } from "node:test";
import assert from "node:assert/strict";
import { foldEdits } from "../../ui/flask/static/js/modules/runlist.js";

const edit = (id, changed, folder = "/p/shoot") => ({ id, kind: "edit", folder, counts: { changed } });
const run = (id) => ({ id, kind: "run", folder: "/p/shoot", counts: { changed: 3 } });

test("consecutive edits in one folder fold into one row", () => {
  const list = [edit("e3", 1), edit("e2", 5), edit("e1", 1), run("r1")];
  assert.deepEqual(foldEdits(list), [
    { group: true, runs: [list[0], list[1], list[2]], label: "Edits \u00b7 7 photos" },
    list[3],
  ]);
});

test("a run between edits splits the group; a single edit stays as it is", () => {
  const list = [edit("e4", 1), edit("e3", 1), run("r1"), edit("e2", 2), run("r0"), edit("e1", 1), edit("e0", 1)];
  const out = foldEdits(list);
  assert.equal(out.length, 5);
  assert.deepEqual(out[0], { group: true, runs: [list[0], list[1]], label: "Edits \u00b7 2 photos" });
  assert.equal(out[1], list[2]);
  assert.equal(out[2], list[3]);                 // one edit: not a group
  assert.equal(out[3], list[4]);
  assert.deepEqual(out[4].runs, [list[5], list[6]]);
});

test("edits in different folders don't fold together", () => {
  const list = [edit("a", 1, "/p/a"), edit("b", 1, "/p/b"), edit("c", 1, "/p/b")];
  const out = foldEdits(list);
  assert.equal(out[0], list[0]);
  assert.deepEqual(out[1], { group: true, runs: [list[1], list[2]], label: "Edits \u00b7 2 photos" });
});

test("label counts one photo; an empty list stays empty", () => {
  assert.equal(foldEdits([edit("a", 1), edit("b", 0)])[0].label, "Edits \u00b7 1 photo");
  assert.deepEqual(foldEdits([]), []);
});

import { busyFolder } from "../../ui/flask/static/js/modules/runlist.js";

test("busyFolder: Show goes to the folder whose run is busy", () => {
  assert.equal(busyFolder({ kind: "pipeline", folder: "/p/shoot" }, "/p/shoot/day1"), "/p/shoot");
  assert.equal(busyFolder({ kind: "undo", folder: "/p/shoot/" }, "/p/other"), "/p/shoot");
  assert.equal(busyFolder({ kind: "pipeline", folder: "/p/shoot" }, "/p/shoot"), null);       // already there
  assert.equal(busyFolder({ kind: "catalog", folder: "/p/.photoshell/catalog.db" }, "/p"), null);
  assert.equal(busyFolder(null, "/p"), null);
  assert.equal(busyFolder({ kind: "pipeline" }, "/p"), null);
});
