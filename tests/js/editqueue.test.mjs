import { test } from "node:test";
import assert from "node:assert/strict";
import { createEditQueue, editsForKey } from "../../ui/flask/static/js/modules/editqueue.js";

const instant = () => Promise.resolve();

function recorder(replies) {
  const sent = [];
  const send = async (edit) => {
    sent.push(edit);
    const reply = replies.length ? replies.shift() : { ok: true };
    return typeof reply === "function" ? reply(edit) : reply;
  };
  return { sent, send };
}

test("serialises: one edit at a time, in order", async () => {
  let active = 0;
  let most = 0;
  const order = [];
  const q = createEditQueue({
    send: async (edit) => {
      active += 1; most = Math.max(most, active);
      await new Promise((r) => setTimeout(r, 5));
      order.push(edit.id); active -= 1;
      return { ok: true, runId: "r" + edit.id };
    },
    wait: instant,
  });
  const results = await Promise.all([1, 2, 3].map((id) => q.push({ id, kind: "fields", paths: ["/f/" + id] })));
  assert.deepEqual(order, [1, 2, 3]);
  assert.equal(most, 1);
  assert.deepEqual(results.map((r) => r.runId), ["r1", "r2", "r3"]);
  assert.equal(q.pending(), 0);
});

test("retries while busy then succeeds", async () => {
  const { sent, send } = recorder([{ busy: true }, { busy: true }, { ok: true, runId: "x" }]);
  const states = [];
  const waits = [];
  const q = createEditQueue({ send, wait: (ms) => { waits.push(ms); return instant(); }, onState: (s) => states.push(s.state) });
  const result = await q.push({ kind: "rating", paths: ["/f/a.jpg"], fields: { rating: 4 } });
  assert.deepEqual(result, { ok: true, runId: "x" });
  assert.equal(sent.length, 3);
  assert.deepEqual(waits, [2000, 2000]);
  assert.ok(states.includes("waiting") && states[states.length - 1] === "idle");
});

test("keeps each edit on its photo", async () => {
  const { sent, send } = recorder([{ busy: true }, { ok: true }, { ok: true }]);
  const q = createEditQueue({ send, wait: instant });
  const a = q.push({ kind: "rating", paths: ["/f/a.jpg"], fields: { rating: 1 } });
  const b = q.push({ kind: "rating", paths: ["/f/b.jpg"], fields: { rating: 2 } });
  await Promise.all([a, b]);
  assert.deepEqual(sent.map((e) => [e.paths[0], e.fields.rating]), [["/f/a.jpg", 1], ["/f/a.jpg", 1], ["/f/b.jpg", 2]]);
});

test("collapses unsent rating presses on one photo into the last", async () => {
  let release;
  const gate = new Promise((r) => { release = r; });
  const sent = [];
  const q = createEditQueue({
    send: async (edit) => { sent.push(edit.fields.rating); if (sent.length === 1) await gate; return { ok: true }; },
    wait: instant,
  });
  const first = q.push({ kind: "rating", paths: ["/f/a.jpg"], fields: { rating: 1 } });   // starts at once
  const p2 = q.push({ kind: "rating", paths: ["/f/a.jpg"], fields: { rating: 2 } });
  const p3 = q.push({ kind: "rating", paths: ["/f/a.jpg"], fields: { rating: 3 } });
  const other = q.push({ kind: "rating", paths: ["/f/b.jpg"], fields: { rating: 5 } });
  const p4 = q.push({ kind: "rating", paths: ["/f/b.jpg"], fields: { rating: 4 } });
  assert.equal(q.pending(), 3);
  release();
  await Promise.all([first, p2, p3, other, p4]);
  assert.deepEqual(sent, [1, 3, 4]);
  assert.deepEqual(await p2, await p3);
});

test("does not collapse across another edit", async () => {
  const { sent, send } = recorder([]);
  const q = createEditQueue({ send, wait: instant });
  await Promise.all([
    q.push({ kind: "rating", paths: ["/f/a.jpg"], fields: { rating: 1 } }),
    q.push({ kind: "fields", paths: ["/f/a.jpg"], fields: { headline: "H" } }),
    q.push({ kind: "rating", paths: ["/f/a.jpg"], fields: { rating: 2 } }),
  ]);
  assert.equal(sent.length, 3);
});

test("gives up after the limit", async () => {
  let clock = 0;
  const { sent, send } = recorder(Array(100).fill({ busy: true }));
  const q = createEditQueue({ send, wait: (ms) => { clock += ms; return instant(); }, now: () => clock, delayMs: 60000 });
  const result = await q.push({ kind: "rating", paths: ["/f/a.jpg"], fields: { rating: 3 } });
  assert.match(result.error, /still busy/);
  assert.equal(sent.length, 11);
  const next = await q.push({ kind: "rating", paths: ["/f/a.jpg"], fields: { rating: 3 } });
  assert.ok(next.error);            // the queue keeps working after giving up
});

test("a send that throws becomes an error result", async () => {
  const q = createEditQueue({ send: async () => { throw new Error("offline"); }, wait: instant });
  assert.deepEqual(await q.push({ kind: "fields", paths: ["/f/a.jpg"], fields: {} }), { error: "offline" });
});

test("editsForKey: stars, reject, pick and unflag the way Lightroom does", () => {
  const r = (n) => ({ kind: "rating", fields: { rating: n } });
  const p = (on) => ({ kind: "pick", pick: on });
  assert.deepEqual(editsForKey("3", { rating: 0, pick: null }), [r(3)]);
  assert.deepEqual(editsForKey("3", { rating: 3, pick: null }), []);
  assert.deepEqual(editsForKey("0", { rating: 2, pick: false }), [r(0)]);
  assert.deepEqual(editsForKey("x", { rating: 4, pick: true }), [r(-1), p(false)]);
  assert.deepEqual(editsForKey("X", { rating: -1, pick: false }), []);
  assert.deepEqual(editsForKey("p", { rating: -1, pick: false }), [r(0), p(true)]);
  assert.deepEqual(editsForKey("p", { rating: 2, pick: true }), []);
  assert.deepEqual(editsForKey("p", { rating: 2, pick: null }), []);          // no library catalog
  assert.deepEqual(editsForKey("u", { rating: -1, pick: true }), [r(0), p(false)]);
  assert.deepEqual(editsForKey("u", { rating: 3, pick: false }), []);
  assert.deepEqual(editsForKey("q", { rating: 0, pick: false }), []);
});

import { createSender } from "../../ui/flask/static/js/modules/editqueue.js";

function fakeServer(routes) {
  const calls = [];
  const fetchFn = async (url, opts = {}) => {
    calls.push([url, opts.body ? JSON.parse(opts.body) : null]);
    const [status, body] = routes(url, calls.length);
    return { ok: status < 400, status, json: async () => body };
  };
  return { calls, fetchFn };
}

test("createSender: an edit is a run; the reply has its id, and a field the file can't hold warns", async () => {
  const runs = [];
  const postRun = async (body) => { runs.push(body); return { status: 200, data: { job_id: "j1", run_id: "r1" } }; };
  const log = "Run r1\nFAIL a.webp: not stored (the file type can't hold it): IPTC:Headline\n";
  let polls = 0;
  const { fetchFn } = fakeServer(() => (++polls < 2 ? [200, { status: "running", log: "" }] : [200, { status: "done", log }]));
  const send = createSender({ postRun, fetchFn, sleep: async () => {} });
  const reply = await send({ kind: "fields", root: "/p/s", library: "", paths: ["/p/s/a.webp"], fields: { headline: "H" } });
  assert.deepEqual(reply, { ok: true, runId: "r1", dir: "/p/s", warning: "Some fields can't be stored in this file type" });
  assert.equal(runs[0].photo_dir, "/p/s");
  const clean = createSender({ postRun, fetchFn: fakeServer(() => [200, { status: "done", log: "Run r1\n" }]).fetchFn,
                              sleep: async () => {} });
  assert.deepEqual(await clean({ kind: "rating", root: "/p/s", paths: ["/p/s/a.jpg"], fields: { rating: 2 } }),
                   { ok: true, runId: "r1", dir: "/p/s", warning: undefined });
});

test("createSender: busy, refused, picks and undo", async () => {
  const busy = createSender({ postRun: async () => ({ status: 409, data: { busy: { job_id: "x" } } }), fetchFn: null });
  assert.deepEqual(await busy({ kind: "rating", root: "/p", paths: ["/p/a.jpg"], fields: { rating: 1 } }), { busy: true });
  const noUndo = createSender({ postRun: async () => ({ status: 409, data: { needs_confirm: true, error: "x" } }) });
  assert.match((await noUndo({ kind: "rating", root: "/p", paths: ["/p/a.jpg"], fields: { rating: 1 } })).error, /undo/);
  const server = fakeServer((url) => url === "/api/picks" ? [200, { run_id: "p1", changed: 1 }]
    : url.startsWith("/api/runs/") ? [202, { job_id: "u1", run_id: "r9" }] : [200, { status: "done", log: "" }]);
  const send = createSender({ postRun: null, fetchFn: server.fetchFn, sleep: async () => {} });
  assert.deepEqual(await send({ kind: "pick", library: "/lib", paths: ["/lib/a.jpg"], pick: true }), { ok: true, runId: "p1", dir: "/lib" });
  assert.deepEqual(server.calls[0], ["/api/picks", { library: "/lib", files: ["/lib/a.jpg"], pick: true }]);
  assert.deepEqual(await send({ kind: "undo", runId: "p1", dir: "/lib", library: "/lib", paths: ["/lib/a.jpg"] }),
                   { ok: true, runId: "r9", dir: "/lib" });
  assert.deepEqual(server.calls[1], ["/api/runs/p1/undo", { dir: "/lib", library: "/lib" }]);
});

import { selectionEdits } from "../../ui/flask/static/js/modules/editqueue.js";

test("selectionEdits: one edit (or pick) for the whole selection", () => {
  const items = [
    { path: "/f/a.jpg", badges: { rating: 0, pick: false } },
    { path: "/f/b.jpg", badges: { rating: 4, pick: true } },
    { path: "/f/c.jpg", badges: { rating: -1, pick: false } },
    { path: "/f/d.jpg", badges: { rating: 4, pick: null } },
  ];
  assert.deepEqual(selectionEdits("4", items), [{ kind: "rating", fields: { rating: 4 }, paths: ["/f/a.jpg", "/f/c.jpg"] }]);
  assert.deepEqual(selectionEdits("x", items), [
    { kind: "rating", fields: { rating: -1 }, paths: ["/f/a.jpg", "/f/b.jpg", "/f/d.jpg"] },
    { kind: "pick", pick: false, paths: ["/f/b.jpg"] }]);
  assert.deepEqual(selectionEdits("P", items), [
    { kind: "rating", fields: { rating: 0 }, paths: ["/f/c.jpg"] },
    { kind: "pick", pick: true, paths: ["/f/a.jpg", "/f/c.jpg"] }]);
  assert.deepEqual(selectionEdits("u", items), [
    { kind: "rating", fields: { rating: 0 }, paths: ["/f/c.jpg"] },
    { kind: "pick", pick: false, paths: ["/f/b.jpg"] }]);
  assert.deepEqual(selectionEdits("0", [{ path: "/f/a.jpg", badges: {} }]), []);
  assert.deepEqual(selectionEdits("q", items), []);
});
