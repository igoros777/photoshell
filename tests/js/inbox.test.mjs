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

// ---- 2.4.2: approving shows how the save is going ----

import { savingStatus, initInbox } from "../../ui/flask/static/js/modules/inbox.js";
import { fakePage, settle } from "./fakepage.mjs";

test("savingStatus: what the inbox says while its approval saves", () => {
  assert.deepEqual(savingStatus({ photos: 40 }), { text: "Saving 40 photos: recording them for undo\u2026", value: null });
  assert.deepEqual(savingStatus({ photos: 40, waiting: true }),
                   { text: "Saving 40 photos: waiting for the run in this folder to finish\u2026", value: null });
  assert.deepEqual(savingStatus({ photos: 40, progress: { i: 3, n: 40, file: "a.jpg" } }),
                   { text: "Saving 40 photos: writing 3 of 40", value: 2 / 40 });
  // a run with copies writes more files than the photos approved
  assert.deepEqual(savingStatus({ photos: 40, progress: { i: 11, n: 80, file: "a.jpg" } }),
                   { text: "Saving 40 photos and their copies: writing 11 of 80", value: 10 / 80 });
  assert.equal(savingStatus({ photos: 1, progress: { i: 1, n: 2, file: "a.jpg" } }).text, "Saving 1 photo and its copy: writing 1 of 2");
  assert.equal(savingStatus({ photos: 1, progress: { i: 1, n: 3, file: "a.jpg" } }).text, "Saving 1 photo and its copies: writing 1 of 3");
  assert.deepEqual(savingStatus({ photos: 1, progress: { i: 2, n: 2, file: "a.jpg" } }),
                   { text: "Saving 1 photo: finishing up\u2026", value: null });
  assert.deepEqual(savingStatus({ photos: 1, progress: { i: 0, n: 0, file: "" } }),
                   { text: "Saving 1 photo: recording it for undo\u2026", value: null });
});

function suggestion(name) {
  const f = (value, now) => ({ value, current: now, now, changed_since: false, created_at: "t1" });
  return { path: `/s/full/${name}`, name, folder: "", missing: false,
           fields: { caption: f(`About ${name}`, ""), keywords: f(["winter"], []) } };
}

function startInbox(items) {
  const page = fakePage();
  const calls = [];
  globalThis.fetch = async (url, opts = {}) => {
    calls.push({ url, body: opts.body ? JSON.parse(opts.body) : null });
    const reply = url.startsWith("/api/inbox?") ? { items: JSON.parse(JSON.stringify(items)) } : {};
    return { ok: true, status: 200, json: async () => reply };
  };
  const pushes = [];
  const edits = { push: (edit) => new Promise((resolve) => pushes.push({ edit, resolve })) };
  const toasts = [];
  const legacy = { currentFolder: () => "/s/full", showToast: (t, kind, action) => toasts.push([t, kind, action]), refreshRuns() {} };
  const store = { get: () => ({ scope: "folder", library: "", showOriginals: false, thisLevelOnly: false, drawerTab: "inbox" }),
                  subscribe() {} };
  initInbox({ store, legacy, edits, doc: page.doc, win: page.win });
  const cards = () => page.els["ps-inbox-list"].children;
  const state = (detail) => page.doc.dispatchEvent({ type: "ps:edit-state", detail });
  return { page, calls, pushes, toasts, cards, state };
}

test("Approve all: the inbox shows how the save is going, and the cards wait, until it's done", async () => {
  const { page, pushes, toasts, cards, state } = startInbox([suggestion("A.JPG"), suggestion("B.JPG")]);
  await settle();
  const all = page.els["ps-inbox-approve-all"];
  const status = page.els["ps-inbox-status"];
  const text = page.els["ps-inbox-status-text"];
  const bar = page.els["ps-inbox-bar"];
  assert.equal(all.textContent, "Approve all (2)");
  assert.equal(status.hidden, true);
  all.click();
  await settle();
  assert.equal(pushes.length, 1);
  const edit = pushes[0].edit;
  assert.equal(status.hidden, false);
  assert.equal(text.textContent, "Saving 2 photos: recording them for undo\u2026");
  assert.equal(all.disabled, true);
  assert.equal(all.textContent, "Saving\u2026");
  assert.equal(cards().length, 2);
  for (const li of cards()) {
    assert.match(li.className, /ps-inbox-saving/);
    assert.match(li.innerHTML, /data-action="approve" disabled>Saving\u2026</);
  }
  state({ state: "progress", edit, progress: { i: 3, n: 4, file: "A.JPG" } });
  assert.equal(text.textContent, "Saving 2 photos and their copies: writing 3 of 4");
  assert.equal(bar.value, 2 / 4);
  // another edit on the page (the viewer's stars) doesn't move it
  state({ state: "progress", edit: { kind: "rating", paths: ["/s/full/C.JPG"] }, progress: { i: 1, n: 1, file: "C.JPG" } });
  assert.equal(text.textContent, "Saving 2 photos and their copies: writing 3 of 4");
  // a reload meanwhile (another edit landed) keeps the cards waiting and Approve all off
  page.doc.dispatchEvent({ type: "ps:inbox" });
  await settle();
  assert.equal(all.disabled, true);
  assert.ok(cards().every((li) => /ps-inbox-saving/.test(li.className)));
  pushes[0].resolve({ ok: true, runId: "r1", dir: "/s" });
  await settle(12);
  assert.equal(status.hidden, true);
  assert.notEqual(all.textContent, "Saving\u2026");
  assert.ok(cards().every((li) => !/ps-inbox-saving/.test(li.className)));
  assert.deepEqual(toasts.map(([t]) => t), ["Approved 2 photos"]);
});

test("a save waiting behind a run in the folder says so; a failed save clears the status", async () => {
  const { page, pushes, state } = startInbox([suggestion("A.JPG")]);
  await settle();
  page.els["ps-inbox-approve-all"].click();
  await settle();
  const edit = pushes[0].edit;
  state({ state: "waiting", edit });
  assert.equal(page.els["ps-inbox-status-text"].textContent,
               "Saving 1 photo: waiting for the run in this folder to finish\u2026");
  pushes[0].resolve({ error: "The folder is still busy; the edit wasn't saved" });
  await settle(12);
  assert.equal(page.els["ps-inbox-status"].hidden, true);
  assert.equal(page.els["ps-inbox-approve-all"].disabled, false);
});

test("savingStatus: an approval being undone", () => {
  assert.deepEqual(savingStatus({ photos: 39, undo: true }), { text: "Undoing the approval of 39 photos\u2026", value: null });
  assert.deepEqual(savingStatus({ photos: 1, undo: true, waiting: true }),
                   { text: "Undoing the approval of 1 photo: waiting for the run in this folder to finish\u2026", value: null });
  // an undo has no count of its own to show
  assert.deepEqual(savingStatus({ photos: 39, undo: true, progress: null }), savingStatus({ photos: 39, undo: true }));
});

test("the toast's Undo: the inbox says the approval is being undone until it's done", async () => {
  const { page, pushes, toasts, state } = startInbox([suggestion("A.JPG"), suggestion("B.JPG")]);
  await settle();
  const all = page.els["ps-inbox-approve-all"];
  const status = page.els["ps-inbox-status"];
  const text = page.els["ps-inbox-status-text"];
  all.click();
  await settle();
  pushes[0].resolve({ ok: true, runId: "r1", dir: "/s" });
  await settle(12);
  const [, , undo] = toasts.find(([t]) => t === "Approved 2 photos");
  assert.equal(status.hidden, true);
  undo.onClick();
  await settle();
  assert.equal(pushes.length, 2);
  assert.equal(pushes[1].edit.kind, "undo");
  assert.equal(status.hidden, false);
  assert.equal(text.textContent, "Undoing the approval of 2 photos\u2026");
  // the cards left are still the user's to approve meanwhile
  assert.notEqual(all.textContent, "Saving\u2026");
  state({ state: "waiting", edit: pushes[1].edit });
  assert.equal(text.textContent, "Undoing the approval of 2 photos: waiting for the run in this folder to finish\u2026");
  pushes[1].resolve({ ok: true, runId: "u1", dir: "/s" });
  await settle(12);
  assert.equal(status.hidden, true);
  assert.equal(toasts[toasts.length - 1][0], "Approval undone (the suggestions stay dismissed)");
});
