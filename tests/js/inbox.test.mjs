import { test } from "node:test";
import assert from "node:assert/strict";
import { mergeKeywords, defaultApproval, approvable, approvalEdit } from "../../ui/flask/static/js/modules/inbox.js";

test("mergeKeywords: the photo's keywords first, then the new ones, no duplicates (any case)", () => {
  assert.deepEqual(mergeKeywords(["Tree", "field"], ["field", "sky", "TREE", " dawn "]), ["Tree", "field", "sky", "dawn"]);
  assert.deepEqual(mergeKeywords([], ["a", "a"]), ["a"]);
  assert.deepEqual(mergeKeywords(null, ["a"]), ["a"]);
});

const ITEM = {
  path: "/s/full/a.jpg", missing: false,
  fields: {
    caption: { value: "A field", current: "Old", now: "Old", changed_since: false },
    keywords: { value: ["sky", "tree"], current: ["tree"], now: ["Tree", "hill"], changed_since: true },
    headline: { value: "Dawn", current: "", now: "", changed_since: false },
  },
};

test("defaultApproval: the suggestions, keywords merged into what the photo has now", () => {
  assert.deepEqual(defaultApproval(ITEM), { caption: "A field", keywords: ["Tree", "hill", "sky"], headline: "Dawn" });
});

test("approvable: fields changed since the suggestion (and missing photos) are left out", () => {
  assert.deepEqual(approvable(ITEM), ["caption", "headline"]);
  assert.deepEqual(approvable({ ...ITEM, missing: true }), []);
});

test("approvalEdit: one values edit for every photo, with copies", () => {
  const edit = approvalEdit([{ path: "/s/full/a.jpg", fields: { caption: "A" } },
                             { path: "/s/full/b.jpg", fields: { keywords: ["x"], headline: "B" } }],
                            { root: "/s", library: "" });
  assert.deepEqual(edit, {
    kind: "values", root: "/s", library: "", withCopies: true, paths: ["/s/full/a.jpg", "/s/full/b.jpg"],
    values: [{ path: "/s/full/a.jpg", fields: { caption: "A" } },
             { path: "/s/full/b.jpg", fields: { keywords: ["x"], headline: "B" } }],
  });
});

test("newlyChanged: fields that turned 'changed since' between two loads", async () => {
  const { newlyChanged } = await import("../../ui/flask/static/js/modules/inbox.js");
  const before = { fields: { caption: { changed_since: false }, headline: { changed_since: true }, keywords: { changed_since: false } } };
  const after = { fields: { caption: { changed_since: true }, headline: { changed_since: true }, keywords: { changed_since: false } } };
  assert.deepEqual(newlyChanged(before, after), ["caption"]);
  assert.deepEqual(newlyChanged(null, after), []);              // first load: nothing to untick beyond the default
});
