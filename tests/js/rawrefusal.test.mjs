import { test } from "node:test";
import assert from "node:assert/strict";
import { initRawRefusal } from "../../ui/flask/static/js/modules/rawrefusal.js";
import { fakePage, settle } from "./fakepage.mjs";

const OLDER = { file: "/p/2019 Old/DSC_0001.NEF", switch: "sidecars", shoot: "/p/2019 Old",
                reason: "An older shoot: Lightroom may already know this RAW, ..." };
const DNG = { file: "/p/Drone/DJI_0001.DNG", switch: "dng_inside", shoot: "/p/Drone", reason: "A DNG keeps ..." };

function open(refused) {
  const page = fakePage();
  const posts = [];
  globalThis.fetch = async (url, opts = {}) => {
    posts.push([url, JSON.parse(opts.body || "null")]);
    return { ok: true, json: async () => ({}) };
  };
  const retries = [];
  initRawRefusal({ legacy: { showToast() {} }, doc: page.doc });
  page.doc.dispatchEvent(new CustomEvent("ps:raw-refused", {
    detail: { refused, error: "2 camera file(s) …", retry: (extra) => retries.push(extra) } }));
  return { page, posts, retries };
}

test("names the files and offers what each kind allows", async () => {
  const { page } = open([OLDER, DNG]);
  await settle();
  assert.equal(page.els["ps-raw-refusal"].open, true);
  const names = page.els["ps-raw-refusal-list"].children.map((li) => li.children[0].textContent);
  assert.deepEqual(names, ["DSC_0001.NEF", "DJI_0001.DNG"]);
  assert.equal(page.els["ps-raw-refusal-sidecars"].hidden, false);
  assert.equal(page.els["ps-raw-refusal-dng"].hidden, false);
});

test("Allow sidecars for this shoot sets the switch, then runs again", async () => {
  const { page, posts, retries } = open([OLDER]);
  await settle();
  assert.equal(page.els["ps-raw-refusal-dng"].hidden, true);
  page.els["ps-raw-refusal-sidecars"].click();
  await settle();
  assert.deepEqual(posts, [["/api/raw/shoots", { path: "/p/2019 Old", sidecars: true }]]);
  assert.deepEqual(retries, [{}]);
  assert.equal(page.els["ps-raw-refusal"].open, false);
});

test("Leave these out and run; Cancel does nothing", async () => {
  const a = open([OLDER, DNG]);
  await settle();
  a.page.els["ps-raw-refusal-leave"].click();
  await settle();
  assert.deepEqual(a.retries, [{ exclude_refused: [OLDER.file, DNG.file] }]);
  const b = open([DNG]);
  await settle();
  b.page.els["ps-raw-refusal-cancel"].click();
  await settle();
  assert.deepEqual(b.retries, []);
  assert.deepEqual(b.posts, []);
});

test("an edit's dialog: Cancel is reported, and Leave out is hidden when it would leave nothing", async () => {
  const page = fakePage();
  globalThis.fetch = async () => ({ ok: true, json: async () => ({}) });
  initRawRefusal({ legacy: { showToast() {} }, doc: page.doc });
  let cancelled = 0;
  page.doc.dispatchEvent(new CustomEvent("ps:raw-refused", { detail: {
    refused: [OLDER], error: "x", canLeaveOut: false, retry() {}, cancel: () => { cancelled += 1; } } }));
  await settle();
  assert.equal(page.els["ps-raw-refusal-leave"].hidden, true);
  page.els["ps-raw-refusal-cancel"].click();
  await settle();
  assert.equal(cancelled, 1);
});
