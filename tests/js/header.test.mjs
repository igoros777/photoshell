import { test } from "node:test";
import assert from "node:assert/strict";
import { insideLibrary } from "../../ui/flask/static/js/modules/header.js";

test("insideLibrary compares normalised paths", () => {
  assert.equal(insideLibrary("/p/lib/shoot", "/p/lib/"), true);
  assert.equal(insideLibrary("/p/lib//shoot/", "/p/lib"), true);
  assert.equal(insideLibrary("/p/lib", "/p/lib//"), true);
  assert.equal(insideLibrary("/p/library", "/p/lib"), false);
  assert.equal(insideLibrary("", "/p/lib"), false);
  assert.equal(insideLibrary("/p/lib/a", ""), false);
  assert.equal(insideLibrary("/anything", "/"), true);
});
