import { test } from "node:test";
import assert from "node:assert/strict";
import { initRawNotice, RAW_NOTICE } from "../../ui/flask/static/js/modules/rawnotice.js";
import { fakePage, settle } from "./fakepage.mjs";

function start(settings) {
  const page = fakePage();
  const posts = [];
  globalThis.fetch = async (url, opts = {}) => {
    if (opts.method === "POST") posts.push(JSON.parse(opts.body));
    return { ok: true, json: async () => (opts.method === "POST" ? { ...settings, ...JSON.parse(opts.body) } : settings) };
  };
  const toasts = [];
  initRawNotice({ legacy: { showToast: (t) => toasts.push(t) }, doc: page.doc });
  return { page, posts, toasts };
}

test("the one-time notice after the upgrade: Turn it on / Not now", async () => {
  const { page, posts } = start({ raw_protect: false, raw_protect_notice: true });
  await settle();
  const box = page.els["ps-raw-notice"];
  assert.equal(box.hidden, false);
  assert.equal(page.els["ps-raw-notice-text"].textContent, RAW_NOTICE);
  assert.match(RAW_NOTICE, /^PhotoShell 2\.6 can keep camera files byte for byte as shot/);
  page.els["ps-raw-notice-on"].click();
  await settle();
  assert.deepEqual(posts, [{ raw_protect: true, raw_protect_notice: false }]);
  assert.equal(box.hidden, true);
});

test("Not now just dismisses it; no notice, no banner", async () => {
  const a = start({ raw_protect: false, raw_protect_notice: true });
  await settle();
  a.page.els["ps-raw-notice-later"].click();
  await settle();
  assert.deepEqual(a.posts, [{ raw_protect_notice: false }]);
  const b = start({ raw_protect: true, raw_protect_notice: false });
  await settle();
  assert.equal(b.page.els["ps-raw-notice"].hidden, true);
});
