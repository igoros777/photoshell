// One queue for every edit made on the page (the viewer and the grid share
// it): edits are sent strictly in order, one at a time; an edit whose folder
// is busy (a run is working there) waits and tries again; consecutive star
// presses on the same photos that haven't been sent yet collapse into the
// last one. Each edit carries its own photos, so a retry never lands on
// another photo.
//
// An edit: {kind: "fields"|"rating"|"pick"|"undo", paths, fields, pick,
// root, library, runId, dir}. ``send`` resolves {ok, runId, dir, warning},
// {busy: true} or {error}.
//
// createEditQueue() and editsForKey() are pure and unit-tested;
// createSender() talks to the server.

import { buildEditRequest } from "./pipeline.js";

const LIMIT_MS = 10 * 60 * 1000;

function samePaths(a, b) {
  return a.length === b.length && a.every((p, i) => p === b[i]);
}

export function createEditQueue({ send, wait = (ms) => new Promise((r) => setTimeout(r, ms)),
                                  delayMs = 2000, limitMs = LIMIT_MS, now = () => Date.now(), onState = () => {} }) {
  const queue = [];            // {edit, resolvers, started}
  let pumping = false;

  async function attempt(edit) {
    const start = now();
    for (;;) {
      onState({ state: "saving", edit });
      let reply;
      try {
        reply = await send(edit);
      } catch (e) {
        return { error: (e && e.message) || "Couldn't save" };
      }
      if (!reply || !reply.busy) return reply || { error: "Couldn't save" };
      if (now() - start >= limitMs) return { error: "The folder is still busy; the edit wasn't saved" };
      onState({ state: "waiting", edit });
      await wait(delayMs);
    }
  }

  async function pump() {
    if (pumping) return;
    pumping = true;
    while (queue.length) {
      const entry = queue[0];
      entry.started = true;
      const result = await attempt(entry.edit);
      queue.shift();
      entry.resolvers.forEach((resolve) => resolve(result));
    }
    pumping = false;
    onState({ state: "idle" });
  }

  function push(edit) {
    return new Promise((resolve) => {
      const last = queue[queue.length - 1];
      if (edit.kind === "rating" && last && !last.started && last.edit.kind === "rating" &&
          samePaths(last.edit.paths, edit.paths)) {
        last.edit = edit;
        last.resolvers.push(resolve);
        return;
      }
      queue.push({ edit, resolvers: [resolve], started: false });
      pump();
    });
  }

  return { push, pending: () => queue.length };
}

// What a Lightroom key does to a photo with this rating and pick (pick is
// null when the photo has no library catalog): 0-5 stars, X rejects, P picks,
// U unflags. Pick and reject exclude each other.
export function editsForKey(key, { rating = 0, pick = null } = {}) {
  const k = String(key).toLowerCase();
  const stars = rating || 0;
  const rate = (n) => ({ kind: "rating", fields: { rating: n } });
  const flag = (on) => ({ kind: "pick", pick: on });
  if (/^[0-5]$/.test(k)) return Number(k) === stars ? [] : [rate(Number(k))];
  if (k === "x") return stars === -1 ? [] : [rate(-1), ...(pick ? [flag(false)] : [])];
  if (k === "p") return pick === null || pick ? [] : [...(stars === -1 ? [rate(0)] : []), flag(true)];
  if (k === "u") return [...(stars === -1 ? [rate(0)] : []), ...(pick ? [flag(false)] : [])];
  return [];
}

async function readJson(res) {
  try {
    return await res.json();
  } catch (e) {
    return {};
  }
}

// The server side of an edit: /api/run (Edit metadata), /api/picks, or a run's undo.
export function createSender({ postRun, fetchFn = (url, opts) => fetch(url, opts), pollMs = 300,
                               sleep = (ms) => new Promise((r) => setTimeout(r, ms)) }) {
  const post = (url, body) => fetchFn(url, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });

  async function finished(jobId) {
    for (;;) {
      const res = await fetchFn("/api/status/" + encodeURIComponent(jobId));
      const data = await readJson(res);
      if (!res.ok) return { status: "failed" };
      if (data.status !== "running") return data;
      await sleep(pollMs);
    }
  }

  function refused(status, data, what) {
    if (status === 409 && data.busy) return { busy: true };
    if (data.needs_confirm) return { error: "This folder can't keep undo information, so PhotoShell doesn't edit here" };
    return { error: data.error || `Couldn't ${what}` };
  }

  return async function send(edit) {
    if (edit.kind === "pick") {
      const res = await post("/api/picks", { library: edit.library, files: edit.paths, pick: edit.pick });
      const data = await readJson(res);
      if (!res.ok) return refused(res.status, data, "save the pick");
      return { ok: true, runId: data.run_id, dir: edit.library };
    }
    if (edit.kind === "undo") {
      const res = await post("/api/runs/" + encodeURIComponent(edit.runId) + "/undo",
                             { dir: edit.dir, library: edit.library || undefined });
      const data = await readJson(res);
      if (!res.ok) return refused(res.status, data, "undo");
      const job = await finished(data.job_id);
      return job.status === "done" ? { ok: true, runId: data.run_id, dir: edit.dir } : { error: "The undo failed (see the Log)" };
    }
    const body = buildEditRequest({ root: edit.root, library: edit.library, paths: edit.paths, fields: edit.fields });
    const { status, data } = await postRun(body);
    if (status >= 400) return refused(status, data, "save");
    const job = await finished(data.job_id);
    if (job.status !== "done") return { error: "The edit failed (see the Log)" };
    const log = Array.isArray(job.log) ? job.log.join("\n") : String(job.log || "");
    return { ok: true, runId: data.run_id, dir: body.photo_dir,
             warning: log.includes("not stored") ? "Some fields can't be stored in this file type" : undefined };
  };
}

// What a key does to the selected photos (their tiles' badges say their
// stars and pick): at most one star edit and one pick change, each for the
// photos it changes.
export function selectionEdits(key, items) {
  const k = String(key).toLowerCase();
  const stars = (it) => (it.badges && it.badges.rating) || 0;
  const picked = (it) => !!(it.badges && it.badges.pick);
  const pickable = (it) => !!it.badges && it.badges.pick === false;
  const paths = (list) => list.map((it) => it.path);
  const out = [];
  const rate = (list, n) => { if (list.length) out.push({ kind: "rating", fields: { rating: n }, paths: paths(list) }); };
  const flag = (list, on) => { if (list.length) out.push({ kind: "pick", pick: on, paths: paths(list) }); };
  if (/^[0-5]$/.test(k)) rate(items.filter((it) => stars(it) !== Number(k)), Number(k));
  else if (k === "x") {
    rate(items.filter((it) => stars(it) !== -1), -1);
    flag(items.filter(picked), false);
  } else if (k === "p") {
    const toPick = items.filter(pickable);
    rate(toPick.filter((it) => stars(it) === -1), 0);
    flag(toPick, true);
  } else if (k === "u") {
    rate(items.filter((it) => stars(it) === -1), 0);
    flag(items.filter(picked), false);
  }
  return out;
}
