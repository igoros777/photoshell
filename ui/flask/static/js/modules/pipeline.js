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
export function buildRunRequest(args) {
  const out = runRequest(args);
  if (out.project_folders) {
    // each photo folder is its own run: a step's own "include subfolders"
    // option would do nested folders twice (the contact sheet's is about the one sheet)
    for (const key of Object.keys(out)) {
      if (key.endsWith("_recursive") && key !== "cs_recursive" && out[key] === true) out[key] = false;
    }
  }
  return out;
}

function runRequest({ form, folder, library, scope, selected, photoFolders, recursive, includeOriginals = false }) {
  const { project_folders: _pf, files: _files, photo_dir: _dir, include_originals: _io, ...body } = form;
  if (library) body.library = library;
  // the page shows a shoot's reference originals: the run may act on them
  if (includeOriginals) body.include_originals = true;
  if (selected.length) {
    const groups = new Map();
    for (const { path, folder: f } of selected) {
      if (!groups.has(f)) groups.set(f, []);
      groups.get(f).push(path);
    }
    for (const paths of groups.values()) paths.sort();
    // The run belongs to the open folder (or the library), so the Runs tab
    // lists it; photos in other folders make it a project run (one record each).
    const root = scope === "library" ? library : folder;
    if (groups.size === 1 && groups.has(root)) {
      return { ...body, photo_dir: root, files: { [root]: groups.get(root) } };
    }
    return { ...body, photo_dir: root, project_folders: [...groups.keys()], files: Object.fromEntries(groups) };
  }
  if (recursive && photoFolders.length && !(photoFolders.length === 1 && photoFolders[0] === folder)) {
    return { ...body, photo_dir: folder, project_folders: photoFolders.slice() };
  }
  return { ...body, photo_dir: folder };
}

// The /api/run body for an edit (headline, caption, keywords, stars, GPS) of
// ``paths``: a run on ``root`` (the open folder, or the library in Library
// scope) with the hidden Edit metadata step. Every path must sit under root.
// ``values`` ([{path, fields}]) gives each photo its own fields instead;
// ``withCopies`` has each full export's copies written the same way (the
// server may then root the run at the shoot).
export function buildEditRequest({ root, library, paths = [], fields, values = null, withCopies = false,
                                   includeOriginals = false }) {
  if (!root) throw new Error("Open a folder first");
  const base = root.replace(/\/+$/, "") + "/";
  const named = values ? values.map((v) => v.path) : paths;
  const outside = named.find((p) => !p.startsWith(base));
  if (outside) throw new Error(`${outside} isn't in ${root}`);
  const body = values
    ? { enable_edit_metadata: true, photo_dir: root,
        edit_values: values.map((v) => (v.expect ? { file: v.path, fields: v.fields, expect: v.expect }
                                                  : { file: v.path, fields: v.fields })) }
    : { enable_edit_metadata: true, edit_fields: fields, photo_dir: root, files: { [root]: paths.slice() } };
  if (withCopies) body.with_copies = true;
  if (library) body.library = library;
  if (includeOriginals) body.include_originals = true;
  return body;
}

// The selection showed photos that are no longer there (renamed, moved,
// filtered out): Run stops instead of acting on something else.
export class SelectionChanged extends Error {}

// What Run and Preview act on. Never widens a selection: if some selected
// photos can't be found any more, the selection drops them and this throws.
export async function prepareRequest(form, { store, legacy, grid, fetchFn = (url) => fetch(url) }) {
  const { library, scope, thisLevelOnly, showOriginals } = store.get();
  const folder = legacy.currentFolder();
  const count = grid.selection.size();
  let selected = [];
  if (count) {
    const items = (await grid.selectedItems()).filter((it) => !it.missing);
    if (items.length !== count) {
      grid.selection.retain(items);
      throw new SelectionChanged(items.length
        ? `${count - items.length} of the selected photos are no longer here, so the selection now has ` +
          `${items.length}. Check it and press Run again.`
        : "The selected photos are no longer here (renamed or moved?). Select them again.");
    }
    selected = items.map((it) => ({ path: it.path, folder: it.folder }));
  }
  let photoFolders = [];
  if (!selected.length && !thisLevelOnly && folder) {
    try {
      const data = await (await fetchFn("/api/photo_folders?path=" + encodeURIComponent(folder) +
                                        (showOriginals ? "&originals=1" : ""))).json();
      photoFolders = (data.folders || []).map((f) => f.path);
    } catch (e) {
      photoFolders = [];
    }
  }
  return buildRunRequest({ form, folder, library, scope, selected, photoFolders, recursive: !thisLevelOnly,
                          includeOriginals: !!showOriginals });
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
  const shapeRequest = (form) => prepareRequest(form, { store, legacy, grid });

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
