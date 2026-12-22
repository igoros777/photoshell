import { test } from "node:test";
import assert from "node:assert/strict";
import { parseQuery, describeQuery, removeToken } from "../../ui/flask/static/js/modules/query.js";

const EMPTY = {
  in: [], text: [], regex: [], filters: [], has: [], missing: [], type: null, tags: [], is: [],
  groups: { exif: [], iptc: [] }, errors: [],
};

function core(parsed) {
  const { tokens, ...rest } = parsed;   // tokens are for describeQuery
  return rest;
}

test("empty query", () => {
  assert.deepEqual(core(parseQuery("")), EMPTY);
  assert.deepEqual(core(parseQuery("   ")), EMPTY);
});

test("folder limits and free text", () => {
  assert.deepEqual(core(parseQuery('in:2025 in:"Longwood Gardens" sunrise')),
                   { ...EMPTY, in: ["2025", "Longwood Gardens"], text: ["sunrise"] });
});

test("field filters, comparisons and ranges", () => {
  assert.deepEqual(parseQuery("camera:X-T3 iso:>3200 f:2.8..5.6 focal:=35").filters, [
    { field: "camera", op: "contains", value: "X-T3" },
    { field: "iso", op: ">", value: 3200 },
    { field: "f", op: "range", min: 2.8, max: 5.6 },
    { field: "focal", op: "=", value: 35 },
  ]);
  assert.deepEqual(parseQuery("iso:<=800 iso:100").filters, [
    { field: "iso", op: "<=", value: 800 },
    { field: "iso", op: "=", value: 100 },
  ]);
});

test("dates: prefix and range", () => {
  assert.deepEqual(parseQuery("date:2025-06 date:2025-06-01..2025-06-09").filters, [
    { field: "date", op: "prefix", value: "2025-06" },
    { field: "date", op: "range", min: "2025-06-01", max: "2025-06-09" },
  ]);
});

test("presence, absence and media type", () => {
  assert.deepEqual(core(parseQuery("has:gps !caption type:video")),
                   { ...EMPTY, has: ["gps"], missing: ["caption"], type: "video" });
});

test("tag tokens", () => {
  assert.deepEqual(parseQuery("tag:EXIF:LensModel=XF16-55 tag:Headline~^Sun").tags, [
    { tag: "EXIF:LensModel", op: "eq", value: "XF16-55" },
    { tag: "Headline", op: "re", value: "^Sun" },
  ]);
});

test("regex and group words", () => {
  const q = parseQuery("/^DSC_\\d+/ exif:Fujifilm iptc:wedding");
  assert.deepEqual(q.regex, ["^DSC_\\d+"]);
  assert.deepEqual(q.groups, { exif: ["Fujifilm"], iptc: ["wedding"] });
});

test("quoted field values and quoted free text", () => {
  const q = parseQuery('caption:"red barn" "golden hour"');
  assert.deepEqual(q.filters, [{ field: "caption", op: "contains", value: "red barn" }]);
  assert.deepEqual(q.text, ["golden hour"]);
});

test("unknown field is an error and stays as text", () => {
  assert.deepEqual(core(parseQuery("foo:bar")),
                   { ...EMPTY, text: ["foo:bar"], errors: ["unknown field: foo"] });
});

test("bad numbers and bad has: are errors", () => {
  const q = parseQuery("iso:lots has:color");
  assert.deepEqual(q.filters, []);
  assert.deepEqual(q.errors, ["not a number: iso:lots", "unknown has: color"]);
  assert.deepEqual(q.text, ["iso:lots", "has:color"]);
});

test("unterminated quote takes the rest of the text", () => {
  assert.deepEqual(parseQuery('in:"Longwood Gar').in, ["Longwood Gar"]);
});

test("field names are case-insensitive", () => {
  assert.deepEqual(parseQuery("Camera:X-T3 IN:2025").filters, [{ field: "camera", op: "contains", value: "X-T3" }]);
  assert.deepEqual(parseQuery("IN:2025").in, ["2025"]);
});

test("describeQuery gives one chip per structured token, in order", () => {
  assert.deepEqual(describeQuery(parseQuery('in:2025 sunrise camera:X-T3 !caption in:"Longwood Gardens"')), [
    { kind: "in", label: "in: 2025", token: "in:2025" },
    { kind: "filter", label: "camera: X-T3", token: "camera:X-T3" },
    { kind: "missing", label: "no caption", token: "!caption" },
    { kind: "in", label: "in: Longwood Gardens", token: 'in:"Longwood Gardens"' },
  ]);
});

test("removeToken removes exactly that token", () => {
  assert.equal(removeToken("in:2025 sunrise", "in:2025"), "sunrise");
  assert.equal(removeToken('a in:"Longwood Gardens" b', 'in:"Longwood Gardens"'), "a b");
  assert.equal(removeToken("in:2025x in:2025", "in:2025"), "in:2025x");
});


test("ratings: rating:, has:rating, !rating, is:reject, is:pick", () => {
  const q = parseQuery("rating:>=3 is:reject has:rating !rating is:pick rating:1..2");
  assert.deepEqual(q.filters, [{ field: "rating", op: ">=", value: 3 }, { field: "rating", op: "range", min: 1, max: 2 }]);
  assert.deepEqual(q.is, ["reject", "pick"]);
  assert.deepEqual(q.has, ["rating"]);
  assert.deepEqual(q.missing, ["rating"]);
  assert.deepEqual(parseQuery("is:blue").errors, ["unknown is: blue"]);
  assert.deepEqual(describeQuery(parseQuery("is:reject is:pick")).map((c) => c.label), ["rejected", "picked"]);
});
