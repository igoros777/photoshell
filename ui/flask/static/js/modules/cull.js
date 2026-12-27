// The Cull tab: the open folder's shots (a RAW and its JPG are one shot) in
// scenes, by time and look or by similarity across the folder; the sharpest
// of each scene marked "best"; ←/→ within a scene, ↑/↓ between scenes,
// P X U 0-5 on the shot's files through the page's edit queue (optimistic,
// put back when an edit fails), Space for the viewer, Z for a 100% crop at
// the focus point, Shift+X to reject the rest of a scene.
//
// The shots and their scores come from /api/cull; scoring them is a job
// (/api/cull/prepare) started when the tab opens on a folder not scored yet.
// Scenes and groups are worked out here (scenes.js), so the toolbar answers
// at once.
//
// timeLabel(), sceneHeader(), summaryText(), cullKey(), cropUrl() and
// elsewhereText() are pure and unit-tested; initCull() wires the page.

import { escapeHtml, formatCount } from "./util.js";
import {
  scenesByTime, groupsBySimilarity, bestOf, elsewhere, navigate, keyEdits, applyEdit, applyEditResult,
  shiftXRejects, bestToPick, sceneCounts, rejectsOf,
} from "./scenes.js";

const SETTINGS_KEY = "photoshell.cull";
const CROP_SETTLE_MS = 150;
const plural = (n, word) => `${formatCount(n)} ${word}${n === 1 ? "" : "s"}`;
const thumb = (path, size) => `/api/thumbnail?path=${encodeURIComponent(path)}&size=${size}`;

// A capture time (seconds, the camera's clock read as UTC) as HH:MM:SS.
export function timeLabel(t) {
  if (t == null) return "";
  return new Date(t * 1000).toISOString().slice(11, 19);
}

// "Scene 12 of 61 · 14:02:31 · 6 shots · 1 picked · 2 rejected"
export function sceneHeader(scene, index, count, mode = "time") {
  const parts = [`${mode === "similar" ? "Group" : "Scene"} ${index + 1} of ${count}`];
  const first = scene.shots[0];
  if (first && first.time != null) parts.push(timeLabel(first.time));
  parts.push(plural(scene.shots.length, "shot"));
  const { picks, rejects } = sceneCounts(scene);
  if (picks) parts.push(`${picks} picked`);
  if (rejects) parts.push(`${rejects} rejected`);
  return parts.join(" \u00b7 ");
}

export function summaryText(total, sceneCount, mode) {
  return `${plural(total, "shot")} \u00b7 ${plural(sceneCount, mode === "similar" ? "group" : "scene")}`;
}

// What a key press does in the Cull, or null (modifier keys are the page's).
export function cullKey(e) {
  if (e.ctrlKey || e.metaKey || e.altKey) return null;
  if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)) return { type: "move", key: e.key };
  if (e.shiftKey && (e.key === "X" || e.key === "x")) return { type: "shiftx" };
  if (/^[0-5xXpPuU]$/.test(e.key)) return { type: "edit", key: e.key.toLowerCase() };
  if (e.key === " ") return { type: "viewer" };
  if (e.key === "z" || e.key === "Z") return { type: "crop" };
  return null;
}

// The 100% crop of a shot at its focus point (the centre when it has none).
export function cropUrl(shot, size = 800) {
  const [x, y] = shot.focus || [0.5, 0.5];
  return `/api/cull/crop?path=${encodeURIComponent(shot.show)}&x=${x}&y=${y}&size=${size}`;
}

// The Cull's grouping as remembered (the viewer's Similar uses its similarity too).
export function cullSettings(storage) {
  let saved = {};
  try { saved = JSON.parse((storage && storage.getItem(SETTINGS_KEY)) || "{}") || {}; } catch (e) { saved = {}; }
  return {
    mode: saved.mode === "similar" ? "similar" : "time",
    gap: Number.isFinite(saved.gap) && saved.gap >= 0 ? saved.gap : 5,
    bits: Number.isInteger(saved.bits) && saved.bits >= 0 && saved.bits <= 20 ? saved.bits : 10,
  };
}

// "Pick suggested best": a pick of the best shots' files (with a library), else 5 stars.
export function pickBestEdit(best, library) {
  if (!best.length) return null;
  const paths = best.flatMap((s) => s.files);
  return library ? { kind: "pick", pick: true, paths } : { kind: "rating", fields: { rating: 5 }, paths };
}

// "Move rejects": one move of every rejected shot (each moves whole), rooted at the shoot.
export function moveEdit(rejects, root) {
  return { kind: "move", root, shots: rejects.map((s) => s.files), paths: rejects.flatMap((s) => s.files) };
}

export function moveConfirmText(rejects, root) {
  const files = rejects.reduce((n, s) => n + s.files.length, 0);
  return `Move ${plural(rejects.length, "rejected shot")} (${plural(files, "file")}) to ${root}/_rejects/? ` +
    "You can undo it in Runs.";
}

// The shots of a reload with the edits still waiting to be saved laid over them
// (``pending``: shot id -> edits, in order), so a reload doesn't undo what the strip showed.
export function withPending(shots, pending) {
  if (!pending.size) return shots;
  return shots.map((s) => (pending.has(s.id) ? pending.get(s.id).reduce((x, e) => applyEdit(x, e), s) : s));
}

export function elsewhereText(n) {
  return `\u2248 ${formatCount(n)} elsewhere`;
}

function inField(target) {
  const tag = target && target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || !!(target && target.isContentEditable);
}

function stars(rating) {
  if (rating === -1) return "Rejected";
  if (!rating) return "No stars";
  return "\u2605".repeat(rating) + "\u2606".repeat(5 - rating);
}

// The scene's picks, for the critics: the P flag in a library, else 5 stars (the Cull's own "best")
export function scenePicks(sc) {
  return ((sc && sc.shots) || []).filter((s) => s.pick === true
    || ((s.pick === null || s.pick === undefined) && s.rating === 5)).map((s) => s.show);
}

export function initCull({ store, legacy, grid = null, viewer, edits, doc = document, win = window }) {
  const $ = (id) => doc.getElementById(id);
  const view = $("cull-view");
  const summary = $("ps-cull-summary");
  const groupSelect = $("ps-cull-group");
  const gapInput = $("ps-cull-gap");
  const bitsInput = $("ps-cull-similarity");
  const bitsValue = $("ps-cull-similarity-value");
  const pickBest = $("ps-cull-pick-best");
  const rankButton = $("ps-cull-rank");
  const criticsButton = $("ps-cull-critics");
  const nearlyButton = $("ps-cull-nearly");
  const moveRejects = $("ps-cull-move-rejects");
  const statusText = $("ps-cull-status-text");
  const bar = $("ps-cull-bar");
  const cancelButton = $("ps-cull-cancel");
  const prepareButton = $("ps-cull-prepare");
  const empty = $("ps-cull-empty");
  const sceneEl = $("ps-cull-scene");
  const sceneHead = $("ps-cull-scene-head");
  const strip = $("ps-cull-strip");
  const focusEl = $("ps-cull-focus");
  const image = $("ps-cull-image");
  const crop = $("ps-cull-crop");
  const cropImg = $("ps-cull-crop-img");
  const nameEl = $("ps-cull-name");
  const facts = $("ps-cull-facts");
  const elsewhereButton = $("ps-cull-elsewhere");

  const settings = cullSettings(win.localStorage);
  groupSelect.value = settings.mode;
  gapInput.value = String(settings.gap);
  bitsInput.value = String(settings.bits);
  bitsValue.textContent = String(settings.bits);

  let data = null;                 // the last /api/cull answer
  let shots = [];                  // its shots (edited in place: the optimistic change)
  let scenes = [];
  let pos = { scene: 0, shot: 0 };
  let loadedFor = null;            // the folder the shots are of
  let stale = true;
  let request = 0;
  let jobId = null;
  let declined = null;             // a folder whose preparing was cancelled: not restarted by itself
  let cropOn = false;
  let cropTimer = null;
  let cropRetried = false;
  const pending = new Map();       // shot id -> its edits not saved yet (laid over a reload)

  const visible = () => view.style.display !== "none";
  const folderNow = () => (store.get().scope === "library" ? null : legacy.currentFolder());
  const library = () => store.get().library || null;
  const scene = () => scenes[pos.scene] || null;
  const current = () => (scene() ? scene().shots[pos.shot] || null : null);

  function saveSettings() {
    try { win.localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings)); } catch (e) { /* private mode */ }
  }

  function setStatus(text, { busy = false, progress = null } = {}) {
    statusText.textContent = text;
    bar.hidden = progress === null;
    if (progress !== null) bar.value = progress;
    cancelButton.hidden = !busy;
    prepareButton.hidden = true;
  }

  function idleStatus() {
    if (!data) return;
    const left = data.total - data.prepared;
    const errors = data.errors || 0;
    if (left > 0) {
      setStatus(`${plural(left, "shot")} not scored yet: no sharpness or similarity for ${left === 1 ? "it" : "them"}`);
      prepareButton.textContent = "Score them";
      prepareButton.dataset.retry = "";
      prepareButton.hidden = false;
    } else if (errors > 0) {
      setStatus(`${plural(errors, "shot")} couldn't be read (no sharpness or similarity)`);
      prepareButton.textContent = "Try again";            // a file locked for a moment, a slow drive
      prepareButton.dataset.retry = "1";
      prepareButton.hidden = false;
    } else {
      setStatus("");
    }
  }

  function showEmpty(text) {
    empty.textContent = text;
    empty.hidden = !text;
    sceneEl.hidden = !!text;
    focusEl.hidden = !!text;
  }

  // ---- Loading and preparing ----

  async function load({ prepare = true } = {}) {
    const folder = folderNow();
    if (!folder) {
      data = null;
      shots = [];
      scenes = [];
      loadedFor = null;
      renderToolbar();
      setStatus("");
      showEmpty("Open a folder to cull it: the Cull works on one folder and the folders below it.");
      return;
    }
    const mine = ++request;
    const keep = loadedFor === folder && current() ? current().id : null;
    if (!data || loadedFor !== folder) setStatus("Reading the shots\u2026");
    const params = new URLSearchParams({ path: folder });
    if (store.get().showOriginals) params.set("originals", "1");
    if (library()) params.set("library", library());
    let reply;
    try {
      const res = await fetch("/api/cull?" + params.toString());
      reply = await res.json();
      if (!res.ok) throw new Error(reply.error || "Couldn't read the shots");
    } catch (e) {
      if (mine === request) {
        setStatus("");
        showEmpty(e.message || "Couldn't read the shots");
      }
      return;
    }
    if (mine !== request) return;
    data = reply;
    shots = withPending(reply.shots || [], pending);
    loadedFor = folder;
    stale = false;
    regroup(keep);
    if (reply.job_id) watch(reply.job_id);
    else if (prepare && reply.prepared < reply.total && declined !== folder) startPrepare();
    else if (!jobId) idleStatus();
  }

  async function startPrepare({ retry = false } = {}) {
    const folder = loadedFor;
    if (!folder) return;
    declined = null;
    setStatus("Preparing the cull\u2026", { busy: false, progress: 0 });
    let res, reply;
    try {
      res = await fetch("/api/cull/prepare", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: folder, originals: !!store.get().showOriginals, retry_errors: retry }),
      });
      reply = await res.json();
    } catch (e) {
      setStatus("Couldn't start preparing the cull");
      return;
    }
    if (folder !== loadedFor) return;
    if (res.ok && reply.job_id) watch(reply.job_id);
    else if (res.ok) load({ prepare: false });
    else if (reply.job_id) watch(reply.job_id);
    else {
      setStatus(reply.error || "Couldn't start preparing the cull");
      prepareButton.hidden = false;
    }
  }

  async function watch(id) {
    if (jobId === id) return;
    jobId = id;
    const folder = loadedFor;
    for (;;) {
      let job;
      try {
        job = await (await fetch("/api/status/" + encodeURIComponent(id))).json();
      } catch (e) {
        job = null;
      }
      if (jobId !== id) return;
      if (!job || job.error) break;
      if (job.status !== "running") {
        if (job.status === "cancelled") declined = folder;
        break;
      }
      const p = job.progress;
      if (p && p.n) setStatus(`Preparing the cull: ${formatCount(p.i)} of ${plural(p.n, "shot")}`,
                              { busy: true, progress: p.i / p.n });
      else setStatus("Preparing the cull\u2026", { busy: true, progress: 0 });
      await new Promise((resolve) => setTimeout(resolve, 700));
    }
    jobId = null;
    cancelButton.hidden = true;
    if (folder === folderNow()) load({ prepare: false });
  }

  cancelButton.addEventListener("click", async () => {
    if (!jobId) return;
    declined = loadedFor;
    cancelButton.hidden = true;
    try {
      await fetch("/api/cancel/" + encodeURIComponent(jobId), { method: "POST" });
    } catch (e) { /* the poll sees how it ended */ }
  });
  prepareButton.addEventListener("click", () => startPrepare({ retry: prepareButton.dataset.retry === "1" }));

  // ---- Scenes ----

  function regroup(keepId = null) {
    scenes = settings.mode === "similar" ? groupsBySimilarity(shots, settings.bits)
                                         : scenesByTime(shots, { gap: settings.gap, bits: settings.bits });
    pos = { scene: 0, shot: 0 };
    let found = false;
    if (keepId) {
      scenes.some((s, i) => {
        const j = s.shots.findIndex((x) => x.id === keepId);
        if (j >= 0) { pos = { scene: i, shot: j }; found = true; }
        return found;
      });
    }
    if (!found && scenes.length) pos = navigate(pos, "Home", scenes);
    render();
  }

  groupSelect.addEventListener("change", () => {
    settings.mode = groupSelect.value === "similar" ? "similar" : "time";
    saveSettings();
    regroup(current() && current().id);
  });
  gapInput.addEventListener("input", () => {
    const gap = Number(gapInput.value);
    if (!Number.isFinite(gap) || gap < 0) return;
    settings.gap = gap;
    saveSettings();
    regroup(current() && current().id);
  });
  bitsInput.addEventListener("input", () => {
    settings.bits = Number(bitsInput.value);
    bitsValue.textContent = String(settings.bits);
    saveSettings();
    regroup(current() && current().id);
  });

  // ---- Drawing ----

  function renderToolbar() {
    const where = data && data.folder !== data.opened ? ` of ${data.folder.split("/").pop()}/ (raw and jpg together)` : "";
    summary.textContent = data ? `Cull${where} \u00b7 ${summaryText(shots.length, scenes.length, settings.mode)}` : "Cull";
    const best = bestToPick(scenes, { library: library() }).length;
    pickBest.textContent = `Pick suggested best (${formatCount(best)})`;
    pickBest.disabled = !best;
    const rejects = rejectsOf(shots).length;
    moveRejects.textContent = `Move ${plural(rejects, "reject")}\u2026`;
    moveRejects.disabled = !rejects;
    gapInput.disabled = settings.mode === "similar";
    if (criticsButton) criticsButton.disabled = !current();
    if (nearlyButton) nearlyButton.disabled = !folderNow();
    if (rankButton) {
      const candidates = scene() ? scene().shots.filter((s) => s.rating !== -1).length : 0;
      rankButton.disabled = candidates < 2;
      rankButton.textContent = candidates > 10 ? "Rank the 10 sharpest with AI" : "Rank with AI";
      rankButton.title = candidates < 2 ? "A scene of 2 or more shots that aren't rejected"
        : "Rank this scene's shots with a cloud model (Settings \u203a AI)";
    }
  }

  function shotLabel(s, isBest) {
    const parts = [s.name];
    if (s.sharpness != null) parts.push(`sharpness ${s.sharpness.toFixed(2)}`);
    if (isBest) parts.push("best");
    if (s.pick) parts.push("picked");
    if (s.rating === -1) parts.push("rejected");
    else if (s.rating > 0) parts.push(`${s.rating} star${s.rating === 1 ? "" : "s"}`);
    return parts.join(", ");
  }

  function renderStrip() {
    const sc = scene();
    if (!sc) {
      sceneHead.textContent = "";
      strip.innerHTML = "";
      return;
    }
    sceneHead.textContent = sceneHeader(sc, pos.scene, scenes.length, settings.mode);
    const best = bestOf(sc);
    strip.innerHTML = sc.shots.map((s, i) => {
      const on = i === pos.shot;
      const cls = ["ps-cull-shot", on ? "is-focused" : "", s.rating === -1 ? "is-rejected" : "", s === best ? "is-best" : ""]
        .filter(Boolean).join(" ");
      const sharp = s.sharpness != null ? s.sharpness.toFixed(2) : (s.error ? "error" : "\u2013");
      return `<div role="option" id="ps-cull-shot-${i}" class="${cls}" data-index="${i}" aria-selected="${on}"
                   aria-label="${escapeHtml(shotLabel(s, s === best))}">
        <img alt="" src="${thumb(s.show, 200)}" draggable="false">
        <span class="ps-cull-shot-meta"><span class="ps-cull-sharp">${escapeHtml(sharp)}</span>${
          s === best ? '<span class="ps-cull-best">\u2605 best</span>' : ""}${
          s.pick ? '<span class="ps-cull-flag" title="Picked">\u2691</span>' : ""}${
          s.rating > 0 ? `<span class="ps-cull-stars">${s.rating}\u2605</span>` : ""}${
          s.rating === -1 ? '<span class="ps-cull-x" aria-hidden="true">\u2715</span>' : ""}</span>
      </div>`;
    }).join("");
    strip.setAttribute("aria-activedescendant", `ps-cull-shot-${pos.shot}`);
    const el = $(`ps-cull-shot-${pos.shot}`);
    if (el && el.scrollIntoView) el.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  function renderFocus() {
    const s = current();
    doc.dispatchEvent(new CustomEvent("ps:cull-focus", { detail: { shot: s ? s.show : null } }));
    if (!s) {
      image.removeAttribute("src");
      nameEl.textContent = "";
      facts.innerHTML = "";
      elsewhereButton.hidden = true;
      crop.hidden = true;
      return;
    }
    const src = thumb(s.show, 1600);
    if (image.getAttribute("src") !== src) image.setAttribute("src", src);
    image.alt = s.name;
    nameEl.textContent = s.files.length > 1 ? `${s.name} + ${s.files.slice(1).map((f) => f.split("/").pop()).join(", ")}` : s.name;
    const best = bestOf(scene());
    const rows = [
      ["Sharpness", s.sharpness != null ? `${s.sharpness.toFixed(2)}${s === best ? " (best in the scene)" : ""}`
                                       : (s.error ? `not scored: ${s.error}` : "not scored yet")],
      ["Stars", stars(s.rating)],
      ["Pick", s.pick === null || s.pick === undefined ? "no library catalog" : (s.pick ? "picked" : "\u2013")],
    ];
    if (s.time != null) rows.push(["Taken", timeLabel(s.time)]);
    if (s.folder) rows.push(["Folder", s.folder]);
    facts.innerHTML = rows.map(([k, v]) => `<div><dt>${escapeHtml(k)}</dt><dd>${escapeHtml(v)}</dd></div>`).join("");
    facts.setAttribute("role", "list");
    const near = settings.mode === "time" ? elsewhere(s, scenes, pos.scene, settings.bits) : [];
    elsewhereButton.hidden = !near.length;
    elsewhereButton.textContent = elsewhereText(near.length);
    focusEl.classList.toggle("is-rejected", s.rating === -1);
    crop.hidden = !cropOn;
    clearTimeout(cropTimer);
    if (cropOn) {
      // as many photo pixels as the stage has screen pixels: a true 100% view
      const dpr = win.devicePixelRatio || 1;
      const side = Math.min(crop.clientWidth || 800, crop.clientHeight || 800);
      const size = Math.max(200, Math.min(2000, Math.round(side * dpr)));
      const url = cropUrl(s, size);
      cropImg.style.width = cropImg.style.height = `${size / dpr}px`;
      // asked for once the keys stop (each crop decodes the whole frame; the server cuts two at a time)
      if (cropImg.getAttribute("src") !== url) {
        cropTimer = setTimeout(() => { cropRetried = false; cropImg.setAttribute("src", url); }, CROP_SETTLE_MS);
      }
    }
  }

  // a crop the server couldn't cut just then (busy): asked for once more
  cropImg.onerror = () => {
    const url = cropImg.getAttribute("src");
    if (!cropOn || cropRetried || !url) return;
    cropRetried = true;
    setTimeout(() => cropImg.setAttribute("src", url + "&retry=1"), 0);
  };

  function preload() {
    const next = scenes[pos.scene + 1];
    if (!next) return;
    for (const s of next.shots) new win.Image().src = thumb(s.show, 200);
    const first = bestOf(next) || next.shots[0];
    if (first) new win.Image().src = thumb(first.show, 1600);
  }

  function render() {
    renderToolbar();
    if (data && !shots.length) {
      showEmpty("No photos here to cull.");
      return;
    }
    if (!data) return;
    showEmpty("");
    renderStrip();
    renderFocus();
    preload();
  }

  function moveTo(next) {
    const sceneChanged = next.scene !== pos.scene;
    pos = next;
    renderStrip();
    renderFocus();
    if (sceneChanged) preload();
  }

  strip.addEventListener("click", (e) => {
    const el = e.target.closest(".ps-cull-shot");
    if (!el) return;
    moveTo({ scene: pos.scene, shot: Number(el.dataset.index) });
    strip.focus({ preventScroll: true });
  });
  strip.addEventListener("dblclick", (e) => { if (e.target.closest(".ps-cull-shot")) openViewer(); });
  elsewhereButton.addEventListener("click", () => {
    const s = current();
    const [first] = s ? elsewhere(s, scenes, pos.scene, settings.bits) : [];
    if (!first) return;
    scenes.some((sc, i) => {
      const j = sc.shots.indexOf(first);
      if (j >= 0) moveTo({ scene: i, shot: j });
      return j >= 0;
    });
  });

  // ---- Acting on shots ----

  const edited = (paths, change) => doc.dispatchEvent(new CustomEvent("ps:edited", {
    detail: { paths, change, source: "cull" },
  }));
  const byId = (id) => shots.find((x) => x.id === id) || null;

  // An edit of these shots: shown at once, kept over reloads until the server answers, then
  // (saved) applied to the shot as it is now, or (failed) put back with ``undo(shot, i)``.
  async function editShots(targets, edit, undo) {
    targets.forEach((s) => {
      Object.assign(s, applyEdit(s, edit));
      if (!pending.has(s.id)) pending.set(s.id, []);
      pending.get(s.id).push(edit);
    });
    render();
    const result = await pushEdit(edit);
    targets.forEach((s, i) => {
      const list = pending.get(s.id) || [];
      list.splice(list.indexOf(edit), 1);
      if (!list.length) pending.delete(s.id);
      const now = byId(s.id) || s;           // (a reload since may have replaced the object)
      if (result.ok) Object.assign(now, applyEdit(now, edit));
      else undo(now, i);
    });
    return result;
  }

  // edits are rooted at the culled folder (photos/ when raw/ or jpg/ is open: a shot's files are in both)
  async function pushEdit(edit) {
    return edits.push({ ...edit, root: (data && data.folder) || loadedFor, library: library() || "",
                        includeOriginals: true });
  }

  async function pressEdit(key) {
    const s = current();
    if (!s) return;
    const list = keyEdits(key, s, { library: library() });
    if (!list.length) {
      if (key === "p" && !library()) legacy.showToast("Picks need the library catalog (Settings \u203a Library)", "info");
      return;
    }
    list.forEach((edit) => edited(edit.paths, edit.kind === "pick" ? { pick: edit.pick } : { rating: edit.fields.rating }));
    const results = await Promise.all(list.map((edit) => editShots([s], edit, (now) => {
      Object.assign(now, applyEditResult(now, edit, { ok: false }));
      edited(edit.paths, null);
    })));
    const failed = results.find((r) => !r.ok) || null;
    if (failed) {
      legacy.showToast(failed.error || "Couldn't save the shot", "danger");
      render();
      load({ prepare: false });          // the shots as the server has them (presses may have collapsed)
    }
    legacy.refreshRuns();
  }

  async function rejectRest() {
    const sc = scene();
    if (!sc) return;
    const targets = shiftXRejects(sc, current());
    if (!targets.length) {
      legacy.showToast("Nothing else to reject in this scene", "info");
      return;
    }
    const before = targets.map((s) => s.rating ?? null);
    const paths = targets.flatMap((s) => s.files);
    edited(paths, { rating: -1 });
    const result = await editShots(targets, { kind: "rating", fields: { rating: -1 }, paths },
                                   (now, i) => { now.rating = before[i]; });
    if (!result.ok) {
      edited(paths, null);
      legacy.showToast(result.error || "Couldn't reject the shots", "danger");
      render();
      load({ prepare: false });
    } else {
      legacy.showToast(`Rejected ${plural(targets.length, "shot")} \u00b7 undo it in Runs`, "success");
    }
    legacy.refreshRuns();
  }

  // ---- Pick suggested best, Move rejects ----

  // One frame I nearly missed (nearly.js): this shoot's picks, each beside another frame from the same burst
  if (nearlyButton) {
    nearlyButton.addEventListener("click", () => {
      const folder = folderNow();
      if (folder) doc.dispatchEvent(new CustomEvent("ps:nearly", { detail: { path: folder } }));
    });
  }

  // Three critics (critics.js): the focused shot, or (a choice in the dialog) this scene's picks
  if (criticsButton) {
    criticsButton.addEventListener("click", () => {
      const s = current();
      if (!s) return;
      doc.dispatchEvent(new CustomEvent("ps:critics", { detail: { shot: s.show, picks: scenePicks(scene()) } }));
    });
  }

  if (rankButton) {
    rankButton.addEventListener("click", () => {
      const sc = scene();
      if (!sc) return;
      doc.dispatchEvent(new CustomEvent("ps:rank", { detail: { shots: sc.shots.map((s) => ({
        show: s.show, files: s.files, sharpness: s.sharpness, rating: s.rating })) } }));
    });
  }

  pickBest.addEventListener("click", async () => {
    const lib = library();
    const best = bestToPick(scenes, { library: lib });
    const edit = pickBestEdit(best, lib);
    if (!edit) return;
    const before = best.map((s) => ({ rating: s.rating ?? null, pick: s.pick ?? null }));
    edited(edit.paths, lib ? { pick: true } : { rating: 5 });
    pickBest.disabled = true;
    const result = await editShots(best, edit, (now, i) => Object.assign(now, before[i]));
    if (!result.ok) {
      edited(edit.paths, null);
      legacy.showToast(result.error || "Couldn't pick the best shots", "danger");
      load({ prepare: false });
    } else if (lib) {
      legacy.showToast(`Picked ${plural(best.length, "best shot")} \u00b7 undo it in Runs`, "success");
    } else {
      legacy.showToast(`No library: the best got 5 stars instead of a pick (${plural(best.length, "shot")})`, "info");
    }
    render();
    legacy.refreshRuns();
  });

  moveRejects.addEventListener("click", async () => {
    const rejects = rejectsOf(shots);
    if (!rejects.length || !data) return;
    const root = data.rejects_root;
    if (!win.confirm(moveConfirmText(rejects, root))) return;
    moveRejects.disabled = true;
    legacy.showToast(`Moving ${plural(rejects.length, "rejected shot")} to _rejects/\u2026`, "info");
    const result = await edits.push({ ...moveEdit(rejects, root), library: library() || "" });
    if (!result.ok) {
      legacy.showToast(result.error || "Couldn't move the rejects", "danger");
      render();
      return;
    }
    const undo = { label: "Undo", onClick: () => undoMove(result, rejects) };
    legacy.showToast(result.warning || `Moved ${plural(rejects.length, "rejected shot")} to _rejects/`,
                     result.warning ? "warning" : "success", undo);
    afterMove();
  });

  async function undoMove(result, rejects) {
    const reply = await edits.push({ kind: "undo", runId: result.runId, dir: result.dir, library: library() || "",
                                     paths: rejects.flatMap((s) => s.files) });
    legacy.showToast(reply.ok ? "The rejects are back" : reply.error || "Couldn't undo", reply.ok ? "success" : "danger");
    afterMove();
  }

  function afterMove() {
    legacy.refreshRuns();
    if (grid && grid.refresh) grid.refresh();            // (fires ps:content-changed: the map, the chips)
    load({ prepare: false });
  }

  function openViewer() {
    const s = current();
    if (!s) return;
    if (!viewer.openPath(s.show)) legacy.openPhotoPreview(scene().shots.map((x) => x.show), pos.shot);
  }

  doc.addEventListener("keydown", (e) => {
    if (!visible() || !shots.length) return;
    if (inField(e.target) || viewer.isOpen() || doc.querySelector(".modal.show, dialog[open]")) return;
    const action = cullKey(e);
    if (!action) return;
    // Space and Enter on a focused button press it
    if (action.type === "viewer" && e.target && e.target.closest && e.target.closest("button, a, summary")) return;
    e.preventDefault();
    if (action.type === "move") moveTo(navigate(pos, action.key, scenes));
    else if (action.type === "edit") pressEdit(action.key);
    else if (action.type === "shiftx") rejectRest();
    else if (action.type === "viewer") openViewer();
    else if (action.type === "crop") {
      cropOn = !cropOn;
      renderFocus();
    }
  });

  // ---- Following the page ----

  doc.addEventListener("ps:view", (e) => {
    if (e.detail.view !== "cull") return;
    if (stale || loadedFor !== folderNow()) load();
    else render();
  });
  doc.addEventListener("ps:folder", () => {
    stale = true;
    declined = null;
    cropOn = false;
    jobId = null;
    if (visible()) load();
  });
  // edits elsewhere (the grid, the viewer, the map) and finished runs: read the shots again
  let timer = null;
  const later = (e) => {
    if (e && e.detail && e.detail.source === "cull") return;
    stale = true;
    clearTimeout(timer);
    timer = setTimeout(() => { if (visible() && !jobId) load({ prepare: false }); }, 800);
  };
  doc.addEventListener("ps:edited", later);
  doc.addEventListener("ps:content-changed", later);
  store.subscribe(["showOriginals", "library", "scope"], () => {
    stale = true;
    if (visible()) load();
  });

  return {
    load, current, scenes: () => scenes, shots: () => shots, position: () => ({ ...pos }),
    data: () => data,
  };
}
