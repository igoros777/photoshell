import { test } from "node:test";
import assert from "node:assert/strict";
import { mergeKeywords, defaultApproval, approvable, approvalEdit, chipsToList, listToChips } from "../../ui/flask/static/js/modules/inbox.js";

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

test("syncCard: a card's drafts and ticks follow each suggestion, not just the photo", async () => {
  const { syncCard } = await import("../../ui/flask/static/js/modules/inbox.js");
  const caption = { value: "A field", current: "", now: "", changed_since: false, created_at: 1 };
  let item = { path: "/s/a.jpg", missing: false, fields: { caption } };
  let state = syncCard(null, item, null);
  assert.deepEqual(state.draft, { caption: "A field" });
  assert.deepEqual([...state.ticks], ["caption"]);
  state.draft.caption = "Edited by me";                                      // the user's edit is kept...
  const later = { ...item, fields: { caption, keywords: { value: ["sky"], current: [], now: ["tree"], changed_since: false, created_at: 2 } } };
  state = syncCard(item, later, state);
  assert.equal(state.draft.caption, "Edited by me");
  assert.deepEqual(state.draft.keywords, ["tree", "sky"]);                   // ...a field suggested later gets its own draft
  assert.ok(state.ticks.has("keywords"));
  const replaced = { ...later, fields: { ...later.fields, caption: { ...caption, value: "A newer caption", created_at: 3 } } };
  state = syncCard(later, replaced, state);
  assert.equal(state.draft.caption, "A newer caption");                      // a replaced suggestion starts again
  const edited = { ...replaced, fields: { ...replaced.fields, caption: { ...replaced.fields.caption, changed_since: true } } };
  state = syncCard(replaced, edited, state);
  assert.ok(!state.ticks.has("caption"));                                    // edited since: unticked
  const gone = { ...edited, fields: { keywords: edited.fields.keywords } };
  state = syncCard(edited, gone, state);
  assert.deepEqual(Object.keys(state.draft), ["keywords"]);
});

test("approvalEdit: each photo's values carry what the page saw (expect), for the fields written", () => {
  const edit = approvalEdit([{ path: "/s/full/a.jpg", fields: { caption: "A" },
                               now: { caption: "Old", headline: "H", keywords: ["k"] } },
                             { path: "/s/full/b.jpg", fields: { keywords: ["x"] }, now: { keywords: [] } },
                             { path: "/s/full/c.jpg", fields: { headline: "C" } }],
                            { root: "/s", library: "" });
  assert.deepEqual(edit.values, [
    { path: "/s/full/a.jpg", fields: { caption: "A" }, expect: { caption: "Old" } },
    { path: "/s/full/b.jpg", fields: { keywords: ["x"] }, expect: { keywords: [] } },
    { path: "/s/full/c.jpg", fields: { headline: "C" } },
  ]);
});

test("keyword chips: a list becomes chips and back, without blanks or repeats", () => {
  const chips = listToChips(["Tree", " sky ", "", "tree", "dawn"]);
  assert.deepEqual(chips.map((c) => c.word), ["Tree", "sky", "dawn"]);
  assert.deepEqual(chipsToList(chips), ["Tree", "sky", "dawn"]);
  assert.deepEqual(chipsToList(listToChips([])), []);
  assert.deepEqual(chipsToList([{ word: "a" }, { word: "A" }, { word: "b" }]), ["a", "b"]);
});
