import { test } from "node:test";
import assert from "node:assert/strict";
import { tokenAt, applySuggestion, quoteValue, isEmptyQuery, suggestionKind, folderChangeAction } from "../../ui/flask/static/js/modules/filterbar.js";
import { parseQuery } from "../../ui/flask/static/js/modules/query.js";

test("tokenAt finds the token under the caret", () => {
  assert.deepEqual(tokenAt("sunrise in:long", 15), { start: 8, end: 15, token: "in:long" });
  assert.deepEqual(tokenAt("sunrise in:long", 3), { start: 0, end: 7, token: "sunrise" });
  assert.deepEqual(tokenAt("a  b", 2), { start: 2, end: 2, token: "" });
  assert.deepEqual(tokenAt('in:"Longwood Ga', 15), { start: 0, end: 15, token: 'in:"Longwood Ga' });
  assert.deepEqual(tokenAt('x in:"Long Wood" y', 9), { start: 2, end: 16, token: 'in:"Long Wood"' });
});

test("quoteValue quotes values with spaces", () => {
  assert.equal(quoteValue("2025"), "2025");
  assert.equal(quoteValue("Longwood Gardens"), '"Longwood Gardens"');
});

test("applySuggestion replaces the token and leaves the caret after it", () => {
  assert.deepEqual(applySuggestion("fountain in:long", 16, "in", "2025-05 Longwood Gardens"),
                   { text: 'fountain in:"2025-05 Longwood Gardens" ', caret: 39 });
  assert.deepEqual(applySuggestion("camera:x iso:>3200", 8, "camera", "X-T3"),
                   { text: "camera:X-T3 iso:>3200", caret: 11 });
});

test("suggestionKind recognises in:, camera: and lens:", () => {
  assert.deepEqual(suggestionKind("in:long"), { key: "in", prefix: "long" });
  assert.deepEqual(suggestionKind('IN:"Long Wo'), { key: "in", prefix: "Long Wo" });
  assert.deepEqual(suggestionKind("camera:"), { key: "camera", prefix: "" });
  assert.deepEqual(suggestionKind("lens:16"), { key: "lens", prefix: "16" });
  assert.equal(suggestionKind("iso:>3"), null);
  assert.equal(suggestionKind("word"), null);
});

test("isEmptyQuery", () => {
  assert.equal(isEmptyQuery(parseQuery("")), true);
  assert.equal(isEmptyQuery(parseQuery("   ")), true);
  assert.equal(isEmptyQuery(parseQuery("in:2025")), false);
  assert.equal(isEmptyQuery(parseQuery("!caption")), false);
  assert.equal(isEmptyQuery(parseQuery("type:video")), false);
  assert.equal(isEmptyQuery(parseQuery("exif:fuji")), false);
});


test("folderChangeAction: reopening the last folder on load keeps Library scope", () => {
  assert.deepEqual(folderChangeAction({ scope: "library", query: "in:2025 fountain", restored: true }),
                   { scope: "library", action: "search" });
  assert.deepEqual(folderChangeAction({ scope: "library", query: "", restored: true }),
                   { scope: "library", action: "search" });
});

test("folderChangeAction: opening a folder yourself goes there", () => {
  assert.deepEqual(folderChangeAction({ scope: "library", query: "fountain", restored: false }),
                   { scope: "folder", action: "search" });
  assert.deepEqual(folderChangeAction({ scope: "library", query: "  ", restored: false }),
                   { scope: "folder", action: "folder" });
  assert.deepEqual(folderChangeAction({ scope: "folder", query: "!caption", restored: true }),
                   { scope: "folder", action: "search" });
  assert.deepEqual(folderChangeAction({ scope: "folder", query: "", restored: false }),
                   { scope: "folder", action: "folder" });
});
