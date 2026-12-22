// The pipeline column's Run button: it says what will happen ("Run 2 steps
// on 3 photos") and is disabled, with the reason, when nothing would run.
//
// runLabel() is pure and unit-tested; initPipeline() wires the DOM.

import { formatCount } from "./util.js";

function photos(n) {
  return `${formatCount(n)} photo${n === 1 ? "" : "s"}`;
}

export function runLabel({ steps, selected = 0, folderTotal = 0, needsSelection = false }) {
  if (!steps) return "Select a step to run";
  if (needsSelection && !selected) return "Select photos to run on";
  const what = steps === 1 ? "1 step" : `${steps} steps`;
  if (selected) return `Run ${what} on ${photos(selected)}`;
  if (folderTotal) return `Run ${what} on ${photos(folderTotal)}`;
  return `Run ${what}`;
}

// The /api/run (and /api/preview) body for the form, the open folder and the
// selection: which folder the run belongs to, which photo folders it covers
// (project mode, one record each) and which files in each.
//   selected: [{path, folder}] (folder = the folder holding the photo)
//   photoFolders: folders at or below ``folder`` that hold photos (no selection)
export function buildRunRequest({ form, folder, library, scope, selected, photoFolders, recursive }) {
  const { project_folders: _pf, files: _files, photo_dir: _dir, ...body } = form;
  if (library) body.library = library;
  if (selected.length) {
    const groups = new Map();
    for (const { path, folder: f } of selected) {
      if (!groups.has(f)) groups.set(f, []);
      groups.get(f).push(path);
    }
    for (const paths of groups.values()) paths.sort();
    if (groups.size === 1) {
      const [only] = groups.keys();
      return { ...body, photo_dir: only, files: { [only]: groups.get(only) } };
    }
    return { ...body, photo_dir: scope === "library" ? library : folder,
             project_folders: [...groups.keys()], files: Object.fromEntries(groups) };
  }
  if (recursive && photoFolders.length && !(photoFolders.length === 1 && photoFolders[0] === folder)) {
    return { ...body, photo_dir: folder, project_folders: photoFolders.slice() };
  }
  return { ...body, photo_dir: folder };
}

export function initPipeline({ store, legacy, grid, doc = document }) {
  const button = doc.getElementById("btn-run");
  const label = doc.getElementById("btn-run-label");
  const state = { steps: legacy.stepCount(), selected: 0, folderTotal: 0, running: false, needsSelection: false };

  function render() {
    state.needsSelection = store.get().scope === "library";
    const text = runLabel(state);
    label.textContent = text;
    button.title = state.steps && !(state.needsSelection && !state.selected) ? text + " (R)" : text;
    button.disabled = state.running || !state.steps || (state.needsSelection && !state.selected);
  }

  // What Run and Preview act on (app.js asks before posting)
  async function shapeRequest(form) {
    const { library, scope, thisLevelOnly } = store.get();
    const folder = legacy.currentFolder();
    const selected = grid.selection.size()
      ? (await grid.selectedItems()).filter((it) => !it.missing).map((it) => ({ path: it.path, folder: it.folder }))
      : [];
    let photoFolders = [];
    if (!selected.length && !thisLevelOnly && folder) {
      try {
        const data = await (await fetch("/api/photo_folders?path=" + encodeURIComponent(folder))).json();
        photoFolders = (data.folders || []).map((f) => f.path);
      } catch (e) {
        photoFolders = [];
      }
    }
    return buildRunRequest({ form, folder, library, scope, selected, photoFolders, recursive: !thisLevelOnly });
  }

  doc.addEventListener("ps:steps", (e) => { state.steps = e.detail.count; render(); });
  doc.addEventListener("ps:summary", (e) => {
    if (e.detail.scope === "folder") { state.folderTotal = (e.detail.summary && e.detail.summary.total) || 0; render(); }
  });
  store.subscribe(["scope"], render);
  doc.addEventListener("ps:selection", (e) => { state.selected = e.detail.count || 0; render(); });
  doc.addEventListener("ps:job-started", () => { state.running = true; render(); });
  // app.js re-enables Run right after announcing the end: render after it
  doc.addEventListener("ps:job-finished", () => { state.running = false; setTimeout(render, 0); });
  doc.addEventListener("ps:job-aborted", () => { state.running = false; setTimeout(render, 0); });
  render();
  return { render, state, shapeRequest };
}
