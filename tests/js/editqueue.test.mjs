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
  // the script exits 3 for a field it couldn't store: the job has a warning, the run changed the photo
  const { fetchFn } = fakeServer((url) => url.startsWith("/api/runs/") ? [200, { counts: { changed: 1 } }]
    : (++polls < 2 ? [200, { status: "running", log: "" }] : [200, { status: "done", warnings: 1, log }]));
  const send = createSender({ postRun, fetchFn, sleep: async () => {} });
  const reply = await send({ kind: "fields", root: "/p/s", library: "", paths: ["/p/s/a.webp"], fields: { headline: "H" } });
  assert.deepEqual(reply, { ok: true, runId: "r1", dir: "/p/s", warning: "Some fields can't be stored in this file type" });
  assert.equal(runs[0].photo_dir, "/p/s");
  const clean = createSender({ postRun, fetchFn: fakeServer(() => [200, { status: "done", log: "Run r1\n" }]).fetchFn,
                              sleep: async () => {} });
  assert.deepEqual(await clean({ kind: "rating", root: "/p/s", paths: ["/p/s/a.jpg"], fields: { rating: 2 } }),
                   { ok: true, runId: "r1", dir: "/p/s" });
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

// ---- final review C1: an edit that wrote nothing must not read "Saved" ----

function editServer({ warnings = 0, changed = 1, log = "" } = {}) {
  return fakeServer((url) => {
    if (url.startsWith("/api/status/")) return [200, { status: "done", warnings, log }];
    if (url.startsWith("/api/runs/")) return [200, { id: "r1", counts: { changed } }];
    return [404, {}];
  });
}
const postOk = async () => ({ status: 200, data: { job_id: "j1", run_id: "r1" } });

test("createSender: a run whose photo failed (exit 3, nothing changed) is an error", async () => {
  const send = createSender({ postRun: postOk, fetchFn: editServer({ warnings: 1, changed: 0 }).fetchFn, sleep: async () => {} });
  const reply = await send({ kind: "rating", root: "/p/s", paths: ["/p/s/gone.jpg"], fields: { rating: 4 } });
  assert.ok(reply.error && !reply.ok, JSON.stringify(reply));
  assert.match(reply.error, /gone\.jpg|couldn't/i);
});

test("createSender: some photos failed: saved, with a warning saying how many", async () => {
  const send = createSender({ postRun: postOk, fetchFn: editServer({ warnings: 1, changed: 2 }).fetchFn, sleep: async () => {} });
  const reply = await send({ kind: "rating", root: "/p/s", paths: ["/p/s/a.jpg", "/p/s/b.jpg", "/p/s/c.jpg"], fields: { rating: 2 } });
  assert.equal(reply.ok, true);
  assert.match(reply.warning, /2 of 3/);
});

test("createSender: no warnings: saved, whatever the count", async () => {
  const send = createSender({ postRun: postOk, fetchFn: editServer({ warnings: 0, changed: 0 }).fetchFn, sleep: async () => {} });
  const reply = await send({ kind: "rating", root: "/p/s", paths: ["/p/s/a.jpg"], fields: { rating: 2 } });
  assert.equal(reply.ok, true);
});

test("queue.remap: edits waiting behind a run follow the photos it renamed", async () => {
  const sent = [];
  let busyOnce = true;
  let remapNow;
  const q = createEditQueue({
    send: async (edit) => {
      sent.push(edit.paths.slice());
      if (busyOnce) { busyOnce = false; return { busy: true }; }
      return { ok: true };
    },
    wait: async () => { remapNow(); },
  });
  remapNow = () => q.remap([["/f/a-Edit.jpg", "/f/a.jpg"], ["/f/b-Edit.jpg", "/f/b.jpg"]]);
  const first = q.push({ kind: "rating", paths: ["/f/a-Edit.jpg"], fields: { rating: 1 } });
  const second = q.push({ kind: "rating", paths: ["/f/b-Edit.jpg"], fields: { rating: 2 } });
  await Promise.all([first, second]);
  assert.deepEqual(sent, [["/f/a-Edit.jpg"], ["/f/a.jpg"], ["/f/b.jpg"]]);
});

// ---- final review I1: Ctrl+Z right after a press undoes that press, not an older one ----
import { createEditHistory } from "../../ui/flask/static/js/modules/editqueue.js";

test("createEditHistory: undo waits for the press it undoes, never an older one", async () => {
  const h = createEditHistory();
  h.record({ path: "a", done: Promise.resolve([{ runId: "r1" }]) });
  let resolveB;
  h.record({ path: "b", done: new Promise((r) => { resolveB = r; }) });
  const take = h.takeLast();
  setTimeout(() => resolveB([{ runId: "r2" }]), 10);
  const last = await take;
  assert.equal(last.path, "b");
  assert.deepEqual(last.runs, [{ runId: "r2" }]);
  assert.deepEqual((await h.takeLast()).runs, [{ runId: "r1" }]);
  assert.equal(await h.takeLast(), null);
});

test("createEditHistory: collapsed presses (one run) undo once; a press that saved nothing is skipped", async () => {
  const h = createEditHistory();
  h.record({ path: "a", done: Promise.resolve([{ runId: "r1" }]) });
  h.record({ path: "b", done: Promise.resolve([{ runId: "r2" }]) });
  h.record({ path: "b", done: Promise.resolve([{ runId: "r2" }]) });       // collapsed into the same run
  h.record({ path: "c", done: Promise.resolve([]) });                       // failed
  const [x, y] = await Promise.all([h.takeLast(), h.takeLast()]);           // two quick Ctrl+Z, in order
  assert.deepEqual([x.path, x.runs[0].runId, y.path, y.runs[0].runId], ["b", "r2", "a", "r1"]);
  assert.equal(await h.takeLast(), null);
});

test("createSender: a run rooted elsewhere (a shoot, for copies) is undone there", async () => {
  const runs = [];
  const postRun = async (body) => { runs.push(body); return { status: 200, data: { job_id: "j1", run_id: "r1", photo_dir: "/s" } }; };
  const send = createSender({ postRun, fetchFn: fakeServer(() => [200, { status: "done", log: "" }]).fetchFn,
                              sleep: async () => {} });
  const reply = await send({ kind: "values", root: "/s/full", library: "", withCopies: true,
                             paths: ["/s/full/a.jpg"], values: [{ path: "/s/full/a.jpg", fields: { gps: [1, 2] } }] });
  assert.deepEqual(reply, { ok: true, runId: "r1", dir: "/s" });
  assert.deepEqual(runs[0].edit_values, [{ file: "/s/full/a.jpg", fields: { gps: [1, 2] } }]);
  assert.equal(runs[0].with_copies, true);
});

test("createEditQueue: a values edit waiting behind a rename follows it", async () => {
  const { createEditQueue } = await import("../../ui/flask/static/js/modules/editqueue.js");
  const sent = [];
  let release;
  const gate = new Promise((r) => { release = r; });
  const q = createEditQueue({ send: async (e) => { sent.push(e); if (sent.length === 1) await gate; return { ok: true }; } });
  q.push({ kind: "rating", paths: ["/s/x.jpg"], fields: { rating: 1 } });
  const later = q.push({ kind: "values", paths: ["/s/a.jpg"], values: [{ path: "/s/a.jpg", fields: { caption: "A" } }] });
  q.remap([["/s/a.jpg", "/s/b.jpg"]]);
  release();
  await later;
  assert.deepEqual(sent[1].paths, ["/s/b.jpg"]);
  assert.deepEqual(sent[1].values, [{ path: "/s/b.jpg", fields: { caption: "A" } }]);
});

test("createSender: fields changed since the page looked come back as changedSince; nothing left means no run", async () => {
  const changed = [{ file: "/p/s/a.jpg", fields: ["caption"] }];
  const values = [{ path: "/p/s/a.jpg", fields: { caption: "S", headline: "H" }, expect: { caption: "Old", headline: "" } }];
  const bodies = [];
  let reply = { status: 200, data: { job_id: "j1", run_id: "r1", photo_dir: "/p/s", changed_since: changed } };
  const postRun = async (body) => { bodies.push(body); return reply; };
  const { fetchFn } = fakeServer(() => [200, { status: "done", log: "Run r1\n" }]);
  const send = createSender({ postRun, fetchFn, sleep: async () => {} });
  assert.deepEqual(await send({ kind: "values", root: "/p/s", library: "", paths: ["/p/s/a.jpg"], values }),
                   { ok: true, runId: "r1", dir: "/p/s", changedSince: changed });
  assert.deepEqual(bodies[0].edit_values[0].expect, { caption: "Old", headline: "" });
  reply = { status: 200, data: { job_id: null, run_id: null, photo_dir: "/p/s", changed_since: changed } };
  assert.deepEqual(await send({ kind: "values", root: "/p/s", library: "", paths: ["/p/s/a.jpg"], values }),
                   { ok: true, runId: null, dir: "/p/s", changedSince: changed });
});

test("createSender: a move is a Move rejects run of the shots, rooted at the shoot", async () => {
  const runs = [];
  const postRun = async (body) => { runs.push(body); return { status: 200, data: { job_id: "j1", run_id: "r1", photo_dir: "/lib/s" } }; };
  const { fetchFn } = fakeServer(() => [200, { status: "done", log: "Run r1\n" }]);
  const send = createSender({ postRun, fetchFn, sleep: async () => {} });
  const shots = [["/lib/s/o/jpg/a.JPG", "/lib/s/o/raw/a.NEF"], ["/lib/s/o/jpg/b.JPG"]];
  const reply = await send({ kind: "move", root: "/lib/s", library: "/lib", shots, paths: shots.flat() });
  assert.deepEqual(reply, { ok: true, runId: "r1", dir: "/lib/s" });
  assert.deepEqual(runs[0], { enable_move_rejects: true, photo_dir: "/lib/s", move_shots: shots, include_originals: true,
                              library: "/lib" });
  const partly = createSender({ postRun, fetchFn: fakeServer(() => [200, { status: "done", warnings: 1, log: "" }]).fetchFn,
                                sleep: async () => {} });
  assert.match((await partly({ kind: "move", root: "/lib/s", shots, paths: shots.flat() })).warning, /weren't moved/);
  const refused = createSender({ postRun: async () => ({ status: 400, data: { error: "x is outside /lib/s" } }) });
  assert.deepEqual(await refused({ kind: "move", root: "/lib/s", shots, paths: shots.flat() }), { error: "x is outside /lib/s" });
});

test("a waiting move follows renames", async () => {
  let release;
  const gate = new Promise((r) => { release = r; });
  const sent = [];
  const q = createEditQueue({ send: async (edit) => { sent.push(edit); if (sent.length === 1) await gate; return { ok: true }; },
                              wait: instant });
  const first = q.push({ kind: "rating", paths: ["/p/x.jpg"], fields: { rating: 1 } });
  const move = q.push({ kind: "move", root: "/p", shots: [["/p/a.jpg", "/p/a.nef"]], paths: ["/p/a.jpg", "/p/a.nef"] });
  q.remap([["/p/a.jpg", "/p/b.jpg"]]);
  release();
  await first;
  await move;
  assert.deepEqual(sent[1].shots, [["/p/b.jpg", "/p/a.nef"]]);
});

// ---- 2.4.2: the page shows how a long edit is going ----

test("createSender: while an edit's run works, each poll reports the job's progress", async () => {
  let polls = 0;
  const { fetchFn } = fakeServer((url) => {
    if (!url.startsWith("/api/status/")) return [404, {}];
    polls += 1;
    if (polls === 1) return [200, { status: "running", progress: null, log: "" }];
    if (polls === 2) return [200, { status: "running", progress: { i: 3, n: 80, file: "a.jpg" }, log: "" }];
    return [200, { status: "done", progress: { i: 80, n: 80, file: "z.jpg" }, log: "" }];
  });
  const send = createSender({ postRun: postOk, fetchFn, sleep: async () => {} });
  const seen = [];
  const reply = await send({ kind: "values", root: "/p/s", library: "", paths: ["/p/s/a.jpg"],
                             values: [{ path: "/p/s/a.jpg", fields: { caption: "c" } }] }, (p) => seen.push(p));
  assert.equal(reply.ok, true);
  assert.deepEqual(seen, [null, { i: 3, n: 80, file: "a.jpg" }]);
});

test("createEditQueue: the progress a send reports goes out as a progress state, with its edit", async () => {
  const states = [];
  const send = async (edit, report) => {
    report({ i: 1, n: 2, file: "a.jpg" });
    report({ i: 2, n: 2, file: "b.jpg" });
    return { ok: true };
  };
  const q = createEditQueue({ send, wait: instant, onState: (s) => states.push(s) });
  const edit = { kind: "values", paths: ["/a.jpg", "/b.jpg"] };
  await q.push(edit);
  assert.deepEqual(states.map((s) => [s.state, s.progress === undefined ? null : s.progress]),
                   [["saving", null], ["progress", { i: 1, n: 2, file: "a.jpg" }], ["progress", { i: 2, n: 2, file: "b.jpg" }],
                    ["idle", null]]);
  assert.equal(states[1].edit, edit);
});

import { editStateEvents } from "../../ui/flask/static/js/modules/editqueue.js";

test("editStateEvents: the queue's states reach the page as ps:edit-state, progress and all", () => {
  const sent = [];
  const doc = { dispatchEvent: (ev) => { sent.push(ev); return true; } };
  const edit = { kind: "values", paths: ["/a.jpg"] };
  const onState = editStateEvents(doc);
  onState({ state: "progress", edit, progress: { i: 2, n: 5, file: "a.jpg" } });
  onState({ state: "idle" });
  assert.deepEqual(sent.map((ev) => ev.type), ["ps:edit-state", "ps:edit-state"]);
  assert.deepEqual(sent[0].detail, { state: "progress", edit, progress: { i: 2, n: 5, file: "a.jpg" } });
  assert.equal(sent[0].detail.edit, edit);
  assert.deepEqual(sent[1].detail, { state: "idle" });
});

test("createSender: an undo that would write into camera files asks first (Protect RAW originals)", async () => {
  const ask = "This undo writes into 2 camera files changed before protection was on: …";
  const server = fakeServer((url, n) => n === 1 ? [409, { needs_camera_confirm: true, count: 2, error: ask }]
    : url.startsWith("/api/runs/") ? [202, { job_id: "u1", run_id: "r9" }] : [200, { status: "done", log: "" }]);
  const asked = [];
  const yes = createSender({ postRun: null, fetchFn: server.fetchFn, sleep: async () => {},
                             confirmFn: (text) => { asked.push(text); return true; } });
  assert.deepEqual(await yes({ kind: "undo", runId: "p1", dir: "/lib" }), { ok: true, runId: "r9", dir: "/lib" });
  assert.deepEqual(asked, [ask]);
  assert.deepEqual(server.calls[1], ["/api/runs/p1/undo", { dir: "/lib", confirm_camera_writes: true }]);
  const again = fakeServer(() => [409, { needs_camera_confirm: true, count: 2, error: ask }]);
  const no = createSender({ postRun: null, fetchFn: again.fetchFn, confirmFn: () => false });
  assert.deepEqual(await no({ kind: "undo", runId: "p1", dir: "/lib" }),
                   { error: "Undo cancelled: the camera files are left as they are" });
  assert.equal(again.calls.length, 1);
});

test("createSender: a refused edit asks (allow the shoot) and is sent again (Protect RAW originals)", async () => {
  const refused = [{ file: "/p/2019 Old/DSC_0001.NEF", switch: "sidecars", shoot: "/p/2019 Old", reason: "An older shoot" }];
  const bodies = [];
  const postRun = async (body) => {
    bodies.push(body);
    return bodies.length === 1 ? { status: 409, data: { refused, error: "1 camera file(s) … protected" } }
                               : { status: 200, data: { job_id: null, run_id: null, photo_dir: "/p/2019 Old" } };
  };
  const asked = [];
  const send = createSender({ postRun, askRefused: async (list, opts) => { asked.push([list, opts]); return {}; } });
  const reply = await send({ kind: "fields", root: "/p/2019 Old", paths: ["/p/2019 Old/DSC_0001.NEF"], fields: { rating: 3 } });
  assert.equal(reply.ok, true);
  assert.deepEqual(asked, [[refused, { canLeaveOut: false }]]);
  assert.equal(bodies.length, 2);
  const no = createSender({ postRun: async () => ({ status: 409, data: { refused, error: "protected" } }),
                            askRefused: async () => null });
  assert.deepEqual(await no({ kind: "fields", root: "/p", paths: ["/p/a.NEF"], fields: { rating: 3 } }),
                   { error: "protected" });
});
