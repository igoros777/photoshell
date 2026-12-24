import { test } from "node:test";
import assert from "node:assert/strict";
import { placementTargets, roundCoord, colorFor, sourceFor, placementDetail } from "../../ui/flask/static/js/modules/map.js";

test("placementTargets: a dragged photo alone, or the selection's photos without GPS", () => {
  const noGpsIds = ["/s/a.jpg", "/s/b.jpg", "/s/c.jpg"];
  assert.deepEqual(placementTargets({ dragged: "/s/a.jpg", selectedIds: [], noGpsIds }), ["/s/a.jpg"]);
  assert.deepEqual(placementTargets({ dragged: "/s/a.jpg", selectedIds: ["/s/b.jpg", "/s/c.jpg"], noGpsIds }), ["/s/a.jpg"]);
  // dragged inside the selection: the selected photos that have no GPS (in the selection's order)
  assert.deepEqual(placementTargets({ dragged: "/s/b.jpg", selectedIds: ["/s/c.jpg", "/s/x.jpg", "/s/b.jpg"], noGpsIds }),
                   ["/s/c.jpg", "/s/b.jpg"]);
});

test("roundCoord: 6 decimals (about 0.1 m)", () => {
  assert.equal(roundCoord(41.123456789), 41.123457);
  assert.equal(roundCoord(-75.1393004), -75.1393);
  assert.equal(roundCoord(0), 0);
});

test("colorFor: the same camera always gets the same colour; none is 'Unknown'", () => {
  const palette = ["#1", "#2", "#3"];
  assert.equal(colorFor("NIKON Z 9", palette), colorFor("NIKON Z 9", palette));
  assert.ok(palette.includes(colorFor("X-T3", palette)));
  assert.equal(colorFor("", palette), colorFor(null, palette));
});

test("sourceFor: the map asks for what the grid shows", () => {
  assert.deepEqual(sourceFor({ kind: "folder", path: "/s", recursive: true, originals: true }),
                   { kind: "folder", path: "/s", recursive: true });
  assert.deepEqual(sourceFor({ kind: "query", body: { scope: "folder", text: ["x"] }, onResult: () => {} }),
                   { kind: "query", body: { scope: "folder", text: ["x"] } });
  assert.deepEqual(sourceFor({ kind: "items", items: [{ path: "/s/a.jpg" }, { path: "/s/b.jpg" }] }),
                   { kind: "paths", paths: ["/s/a.jpg", "/s/b.jpg"] });
  assert.equal(sourceFor(null), null);
});

test("dragTarget: moving a copy's marker moves its full export (and so every copy)", async () => {
  const { dragTarget } = await import("../../ui/flask/static/js/modules/map.js");
  assert.equal(dragTarget({ path: "/s/processed/insta/a.jpg", export: "/s/processed/full/a.jpg" }, "/s"), "/s/processed/full/a.jpg");
  assert.equal(dragTarget({ path: "/s/processed/full/a.jpg", export: null }, "/s"), "/s/processed/full/a.jpg");
  // the open folder doesn't hold the export (only the Instagram folder is open): that photo alone
  assert.equal(dragTarget({ path: "/s/processed/insta/a.jpg", export: "/s/processed/full/a.jpg" }, "/s/processed/insta"),
               "/s/processed/insta/a.jpg");
});

test("placementDetail: the ps:edited detail of a placement names the copies too", () => {
  assert.deepEqual(placementDetail(["/s/full/a.jpg"], { ok: true }, [41.5, -70.2]),
                   { paths: ["/s/full/a.jpg"], change: { gps: [41.5, -70.2] }, copies: true });
  assert.deepEqual(placementDetail(["/s/full/a.jpg"], { ok: false }, [41.5, -70.2]),
                   { paths: ["/s/full/a.jpg"], change: null, copies: true });
});
