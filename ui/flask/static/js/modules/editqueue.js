// One queue for every edit made on the page (the viewer and the grid share
// it): edits are sent strictly in order, one at a time; an edit whose folder
// is busy (a run is working there) waits and tries again; consecutive star
// presses on the same photos that haven't been sent yet collapse into the
// last one. Each edit carries its own photos, so a retry never lands on
// another photo.
//
// An edit: {kind: "fields"|"rating"|"pick"|"undo"|"values", paths, fields,
// values ([{path, fields}]: each photo its own), withCopies, pick, root,
// library, runId, dir}. ``send(edit, report)`` resolves {ok, runId, dir,
// warning, changedSince}, {busy: true} or {error}. ``changedSince`` ([{file,
// fields}]) names the fields of a values edit the server left out because the
// photo changed since the page looked (their ``expect``); runId is null when
// that left nothing to write. While the edit's run works, ``report(progress)``
// passes on the job's progress ({i, n, file}, or null before the script's
// first photo) as onState({state: "progress", edit, progress}); onState also
// says "saving", "waiting" (the folder is busy) and "idle".
//
// createEditQueue() and editsForKey() are pure and unit-tested;
// createSender() talks to the server.

import { buildEditRequest } from "./pipeline.js";
import { mapThroughRenames } from "./grid.js";

const LIMIT_MS = 10 * 60 * 1000;

function samePaths(a, b) {
  return a.length === b.length && a.every((p, i) => p === b[i]);
}

export function createEditQueue({ send, wait = (ms) => new Promise((r) => setTimeout(r, ms)),
                                  delayMs = 2000, limitMs = LIMIT_MS, now = () => Date.now(), onState = () => {} }) {
  const queue = [];            // {edit, resolvers, started}
  let pumping = false;

  async function attempt(entry) {
    const start = now();
    for (;;) {
      const edit = entry.edit;               // (remap may have moved it to new names)
      onState({ state: "saving", edit });
      let reply;
      try {
        reply = await send(edit, (progress) => onState({ state: "progress", edit, progress }));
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
      const result = await attempt(entry);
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

  // A run renamed photos: edits not yet saved follow them to their new names
  function remap(pairs) {
    if (!pairs || !pairs.length) return;
    for (const entry of queue) {
      const edit = { ...entry.edit, paths: mapThroughRenames(entry.edit.paths, pairs) };
      if (edit.shots) edit.shots = edit.shots.map((files) => mapThroughRenames(files, pairs));
      if (edit.values) {
        const moved = mapThroughRenames(edit.values.map((v) => v.path), pairs);
        edit.values = edit.values.map((v, i) => ({ ...v, path: moved[i] }));
      }
      entry.edit = edit;
    }
  }

  return { push, pending: () => queue.length, remap };
}

// The queue's onState for the page: each state ({state, edit, progress})
// becomes a "ps:edit-state" event on ``doc`` with the whole state as its detail.
export function editStateEvents(doc) {
  return (state) => doc.dispatchEvent(new CustomEvent("ps:edit-state", { detail: state }));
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
// The photos an edit names (its paths, or each photo's own values)
function named(edit) {
  return edit.values ? edit.values.map((v) => v.path) : edit.paths || [];
}

// The refusal dialog (rawrefusal.js), asked from the page: resolves the extra body (allowed: {}; left out:
// {exclude_refused}) or null (Cancel)
function askRefusedInPage(refused, { canLeaveOut = true } = {}) {
  if (typeof document === "undefined") return Promise.resolve(null);
  return new Promise((resolve) => {
    document.dispatchEvent(new CustomEvent("ps:raw-refused", { detail: {
      refused, canLeaveOut, retry: (extra) => resolve(extra || {}), cancel: () => resolve(null) } }));
  });
}

export function createSender({ postRun, fetchFn = (url, opts) => fetch(url, opts), pollMs = 300,
                               sleep = (ms) => new Promise((r) => setTimeout(r, ms)),
                               confirmFn = (text) => (typeof confirm === "function" ? confirm(text) : false),
                               askRefused = askRefusedInPage }) {
  const post = (url, body) => fetchFn(url, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });

  async function finished(jobId, report) {
    for (;;) {
      const res = await fetchFn("/api/status/" + encodeURIComponent(jobId));
      const data = await readJson(res);
      if (!res.ok) return { status: "failed" };
      if (data.status !== "running") return data;
      report(data.progress || null);
      await sleep(pollMs);
    }
  }

  function refused(status, data, what) {
    if (status === 409 && data.busy) return { busy: true };
    if (data.needs_confirm) return { error: "This folder can't keep undo information, so PhotoShell doesn't edit here" };
    return { error: data.error || `Couldn't ${what}` };
  }

  return async function send(edit, report = () => {}) {
    if (edit.kind === "pick") {
      const res = await post("/api/picks", { library: edit.library, files: edit.paths, pick: edit.pick });
      const data = await readJson(res);
      if (!res.ok) return refused(res.status, data, "save the pick");
      return { ok: true, runId: data.run_id, dir: edit.library };
    }
    if (edit.kind === "move") {
      // the Cull's Move rejects: one run at the shoot, every shot whole or not at all
      const body = { enable_move_rejects: true, photo_dir: edit.root, move_shots: edit.shots, include_originals: true };
      if (edit.library) body.library = edit.library;
      const { status, data } = await postRun(body);
      if (status >= 400) return refused(status, data, "move the rejects");
      const job = await finished(data.job_id, report);
      if (job.status !== "done") return { error: "The move failed (see the Log)" };
      const done = { ok: true, runId: data.run_id, dir: data.photo_dir || edit.root };
      return job.warnings ? { ...done, warning: "Some shots weren't moved (see the Log)" } : done;
    }
    if (edit.kind === "undo") {
      const url = "/api/runs/" + encodeURIComponent(edit.runId) + "/undo";
      const body = { dir: edit.dir, library: edit.library || undefined };
      let res = await post(url, body);
      let data = await readJson(res);
      if (res.status === 409 && data.needs_camera_confirm) {
        // Protect RAW originals: a run from before protection wrote into camera files; undoing it does too
        if (!confirmFn(data.error)) return { error: "Undo cancelled: the camera files are left as they are" };
        res = await post(url, { ...body, confirm_camera_writes: true });
        data = await readJson(res);
      }
      if (!res.ok) return refused(res.status, data, "undo");
      const job = await finished(data.job_id, report);
      return job.status === "done" ? { ok: true, runId: data.run_id, dir: edit.dir } : { error: "The undo failed (see the Log)" };
    }
    const body = buildEditRequest({ root: edit.root, library: edit.library, paths: edit.paths, fields: edit.fields,
                                    values: edit.values || null, withCopies: !!edit.withCopies,
                                    includeOriginals: !!edit.includeOriginals });
    let { status, data } = await postRun(body);
    if (status === 409 && data.refused) {
      // Protect RAW originals: the dialog lets the shoot allow it (or leaves the refused photos out)
      const extra = await askRefused(data.refused, { canLeaveOut: data.refused.length < named(edit).length });
      if (!extra) return { error: data.error || "These camera files are protected" };
      ({ status, data } = await postRun({ ...body, ...extra }));
    }
    if (status >= 400) return refused(status, data, "save");
    const changedSince = data.changed_since || [];
    if (!data.job_id) return { ok: true, runId: null, dir: data.photo_dir || body.photo_dir, changedSince };
    const job = await finished(data.job_id, report);
    if (job.status !== "done") return { error: "The edit failed (see the Log)" };
    const log = Array.isArray(job.log) ? job.log.join("\n") : String(job.log || "");
    // the run's folder: the server roots an edit with copies at the shoot
    const dir = data.photo_dir || body.photo_dir;
    const done = { ok: true, runId: data.run_id, dir, ...(changedSince.length ? { changedSince } : {}) };
    if (!job.warnings) return done;
    // the script failed some photos (exit 3): the run record says how many it changed
    let changed = null;
    if (data.run_id) {
      const res = await fetchFn("/api/runs/" + encodeURIComponent(data.run_id) + "?dir=" + encodeURIComponent(dir));
      const run = await readJson(res);
      if (res.ok && run.counts) changed = run.counts.changed || 0;
    }
    const n = edit.paths.length;
    const name = (edit.paths[0] || "").split("/").pop();
    if (changed === 0) {
      return { error: n === 1 ? `Couldn't save ${name} (it was moved or can't be written; see the Log)`
                              : `Couldn't save the ${n} photos (see the Log)` };
    }
    if (log.includes("not stored")) return { ...done, warning: "Some fields can't be stored in this file type" };
    return { ...done, warning: changed === null ? "Some photos couldn't be saved (see the Log)"
                                                : `Saved ${changed} of ${n}; the rest couldn't be written (see the Log)` };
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

// The viewer's Ctrl/Cmd+Z history. A press is recorded when it's made (with
// the promise of the runs it saved), so an undo right after a press waits for
// that press instead of undoing an older one. Presses that collapsed into one
// run are undone once; a press that saved nothing is skipped.
export function createEditHistory() {
  const entries = [];                  // {path, library, done: Promise<[{runId, dir}]>}, newest last
  const undone = new Set();
  let chain = Promise.resolve();

  async function next() {
    while (entries.length) {
      const entry = entries.pop();
      let runs = [];
      try {
        runs = await entry.done;
      } catch (e) {
        runs = [];
      }
      runs = (runs || []).filter((r) => r && r.runId && !undone.has(r.runId));
      if (runs.length) {
        runs.forEach((r) => undone.add(r.runId));
        return { ...entry, runs };
      }
    }
    return null;
  }

  return {
    record(entry) {
      entries.push(entry);
    },
    // The newest change still to undo (null when there's none); calls run in order
    takeLast() {
      const result = chain.then(next);
      chain = result.catch(() => null);
      return result;
    },
    size: () => entries.length,
  };
}
