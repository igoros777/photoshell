import { test } from "node:test";
import assert from "node:assert/strict";
import { initCull, cullSettings } from "../../ui/flask/static/js/modules/cull.js";
import { similarUrl } from "../../ui/flask/static/js/modules/viewer.js";
import { fakePage, settle } from "./fakepage.mjs";

function shot(name, over = {}) {
  return { id: `/s/jpg/${name}`, show: `/s/jpg/${name}`, files: [`/s/jpg/${name}`, `/s/raw/${name.replace(".JPG", ".NEF")}`],
           name, folder: "jpg", time: 1000, sharpness: 0.5, hash: "0000000000000000", focus: [0.5, 0.5], error: null,
           rating: 0, pick: false, ...over };
}

function start(server) {
  const page = fakePage();
  const calls = [];
  globalThis.fetch = async (url, opts = {}) => {
    calls.push({ url, body: opts.body ? JSON.parse(opts.body) : null });
    const reply = url.startsWith("/api/cull?") ? JSON.parse(JSON.stringify(server.cull))
      : url === "/api/cull/prepare" ? { job_id: null } : {};
    return { ok: true, status: 200, json: async () => reply };
  };
  const pushes = [];
  const edits = { push: (edit) => new Promise((resolve) => pushes.push({ edit, resolve })) };
  const toasts = [];
  const legacy = { currentFolder: () => "/s", showToast: (t) => toasts.push(t), refreshRuns() {}, openPhotoPreview() {} };
  const store = { get: () => ({ scope: "folder", library: "/lib", showOriginals: false }), subscribe() {} };
  const viewer = { isOpen: () => false, openPath: () => true };
  const cull = initCull({ store, legacy, viewer, edits, doc: page.doc, win: page.win });
  page.els["cull-view"].style.display = "block";
  page.doc.dispatchEvent({ type: "ps:view", detail: { view: "cull" } });
  return { page, cull, calls, pushes, toasts };
}

function server(shots, over = {}) {
  return { cull: { folder: "/s", opened: "/s", rejects_root: "/s", total: shots.length, prepared: shots.length,
                   errors: shots.filter((s) => s.error).length, job_id: null, shots, ...over } };
}

test("a failed edit shows the shot as the server has it (not a collapsed press's value)", async () => {
  const srv = server([shot("A.JPG")]);
  const { page, cull, pushes } = start(srv);
  await settle();
  assert.equal(cull.current().name, "A.JPG");
  page.key("3");
  page.key("4");
  await settle();
  assert.equal(cull.current().rating, 4);                        // shown at once
  pushes.forEach((p) => p.resolve({ error: "The folder is still busy; the edit wasn't saved" }));
  await settle(12);
  assert.equal(cull.current().rating, 0);                        // the server's, not the first press's 3
});

test("shots that couldn't be read can be tried again", async () => {
  const srv = server([shot("A.JPG"), shot("B.JPG", { error: "can't read the image", sharpness: null, hash: null })]);
  const { page, calls } = start(srv);
  await settle();
  assert.match(page.els["ps-cull-status-text"].textContent, /couldn't be read/);
  const button = page.els["ps-cull-prepare"];
  assert.equal(button.hidden, false);
  assert.equal(button.textContent, "Try again");
  button.click();
  await settle();
  const post = calls.find((c) => c.url === "/api/cull/prepare");
  assert.equal(post.body.retry_errors, true);
});

test("cullSettings: the Cull's grouping, remembered; defaults otherwise", () => {
  const storage = (value) => ({ getItem: () => value });
  assert.deepEqual(cullSettings(storage(null)), { mode: "time", gap: 5, bits: 10 });
  assert.deepEqual(cullSettings(storage('{"mode":"similar","gap":2,"bits":6}')), { mode: "similar", gap: 2, bits: 6 });
  assert.deepEqual(cullSettings(storage('{"bits":99}')), { mode: "time", gap: 5, bits: 10 });
  assert.deepEqual(cullSettings(storage("{broken")), { mode: "time", gap: 5, bits: 10 });
  assert.deepEqual(cullSettings(null), { mode: "time", gap: 5, bits: 10 });
});

test("similarUrl: the viewer asks with the Cull's similarity", () => {
  assert.equal(similarUrl("/s/a b.JPG", 6), "/api/cull/similar?path=%2Fs%2Fa%20b.JPG&bits=6");
});

test("with Z on, only the shot you stop on asks for its crop, and a failed crop is tried once more", async () => {
  const shots = ["A.JPG", "B.JPG", "C.JPG", "D.JPG"].map((n, i) => shot(n, { time: 1000 + i * 0.1 }));
  const { page, cull } = start(server(shots));
  await settle();
  const img = page.els["ps-cull-crop-img"];
  const asked = [];
  let src = null;
  Object.defineProperty(img, "attrs", { value: {}, writable: true });
  img.setAttribute = (k, v) => { if (k === "src") { src = String(v); asked.push(src); } };
  img.getAttribute = (k) => (k === "src" ? src : null);
  page.key("z");
  page.key("ArrowRight");
  page.key("ArrowRight");
  page.key("ArrowRight");
  assert.equal(cull.current().name, "D.JPG");
  assert.deepEqual(asked, []);                                   // not while the keys go by
  await new Promise((resolve) => setTimeout(resolve, 250));
  assert.equal(asked.length, 1);
  assert.match(asked[0], /D\.JPG/);
  img.onerror();                                                 // e.g. 503: busy cutting other crops
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.equal(asked.length, 2);
  assert.match(asked[1], /D\.JPG.*retry=1/);
  img.onerror();
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.equal(asked.length, 2);                                 // once only
});
