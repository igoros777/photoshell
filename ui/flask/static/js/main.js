// Workspace entry point (ES module). app.js (classic script) still owns the
// features not yet moved; it publishes window.PS_LEGACY when it's ready.

import { createStore } from "./modules/store.js";
import { initHeader } from "./modules/header.js";
import { initDrawer } from "./modules/drawer.js";
import { initInspector } from "./modules/inspector.js";
import { initPipeline } from "./modules/pipeline.js";
import { initGrid } from "./modules/grid.js";
import { initFilterbar } from "./modules/filterbar.js";
import { initSettings } from "./modules/settings.js";
import { initViewer } from "./modules/viewer.js";
import { initBuilder, restoreOrder } from "./modules/builder.js";
import { createEditQueue, createSender, selectionEdits } from "./modules/editqueue.js";
import { busyFolder, foldEdits } from "./modules/runlist.js";

// app.js (a classic script) renders the Runs tab with this
window.PS_RUNLIST = { foldEdits, busyFolder };
window.PS_BUILDER = { restoreOrder };       // app.js applies presets with it

export const STORE_DEFAULTS = {
  folder: "",
  recent: [],
  library: "",
  view: "thumbs",
  scope: "folder",
  query: "",
  thisLevelOnly: false,
  drawerOpen: false,
  drawerTab: "runs",
  drawerHeight: 280,
  inspectorOpen: true,
};

const PERSISTED = Object.keys(STORE_DEFAULTS);

function safeStorage() {
  try {
    return window.localStorage;
  } catch (e) {
    return null;
  }
}

export const store = createStore(STORE_DEFAULTS, {
  storage: safeStorage(),
  key: "photoshell.ui.v1",
  persist: PERSISTED,
  allowed: { scope: ["folder", "library"], view: ["thumbs", "map", "blur"], drawerTab: ["runs", "log", "preview"] },
});

// Resolves with the legacy bridge once app.js has finished setting up.
export function legacy() {
  if (window.PS_LEGACY) return Promise.resolve(window.PS_LEGACY);
  return new Promise((resolve) => {
    window.addEventListener("ps-legacy-ready", () => resolve(window.PS_LEGACY), { once: true });
  });
}

window.PS_STORE = store;   // for debugging and the legacy bridge

// The Grid / Map / Blur view is remembered and restored when a folder opens.
function initViewMemory(bridge) {
  document.addEventListener("click", (e) => {
    const tab = e.target.closest(".content-tab");
    if (tab && !tab.disabled) store.set({ view: tab.dataset.view });
  });
  document.addEventListener("ps:folder", (e) => {
    const { view } = store.get();
    // the Blur tab is enabled once its results are found: try again shortly
    if (e.detail.path && view !== "thumbs") [0, 800].forEach((ms) => setTimeout(() => bridge.switchView(view), ms));
  });
}

function inField(target) {
  const tag = target && target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (target && target.isContentEditable);
}

// 0-5, X, P, U on the grid's selection: one star edit and/or one pick run
// for all of the selected photos, through the page's edit queue.
function initSelectionKeys({ bridge, grid, edits, viewer }) {
  let busy = false;
  document.addEventListener("keydown", async (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || !/^[0-5xXpPuU]$/.test(e.key)) return;
    if (inField(e.target) || viewer.isOpen() || document.querySelector(".modal.show, dialog[open]")) return;
    if (document.getElementById("photo-thumbs").style.display === "none" || !grid.selection.size()) return;
    e.preventDefault();
    if (busy) return;                      // one key at a time for a selection
    busy = true;
    try {
      const items = (await grid.selectedItems()).filter((it) => !it.missing);
      const list = selectionEdits(e.key, items);
      if (!list.length) {
        const noCatalog = /^[pP]$/.test(e.key) && items.some((it) => !it.badges || it.badges.pick === null);
        bridge.showToast(noCatalog ? "Picks need the library catalog (Settings \u203a Library)" : "Nothing to change", "info");
        return;
      }
      const { scope, library } = store.get();
      const root = scope === "library" ? library : bridge.currentFolder();
      const n = items.length;
      bridge.showToast(`Saving ${n} photo${n === 1 ? "" : "s"}\u2026`, "info");
      const results = await Promise.all(list.map((edit) => edits.push({ ...edit, root, library: library || "" })));
      list.forEach((edit, i) => {
        if (results[i].ok) {
          const change = edit.kind === "pick" ? { pick: edit.pick } : { rating: edit.fields.rating };
          document.dispatchEvent(new CustomEvent("ps:edited", { detail: { paths: edit.paths, change } }));
        }
      });
      const failed = results.find((r) => r.error);
      if (failed) bridge.showToast(failed.error, "danger");
      else bridge.showToast(`Saved ${n} photo${n === 1 ? "" : "s"} \u00b7 undo it in Runs`, "success");
      bridge.refreshRuns();
    } finally {
      busy = false;
    }
  });
}

legacy().then((bridge) => {
  initViewMemory(bridge);
  bridge.refreshRuns(true);           // the Runs tab may have been drawn before PS_RUNLIST existed
  const grid = initGrid({ store, legacy: bridge });
  // One queue for every edit on the page (the viewer and the grid)
  const edits = createEditQueue({
    send: createSender({ postRun: bridge.postRun }),
    onState: ({ state }) => document.dispatchEvent(new CustomEvent("ps:edit-state", { detail: { state } })),
  });
  const viewer = initViewer({ store, legacy: bridge, grid, edits });
  initSelectionKeys({ bridge, grid, edits, viewer });
  grid.hooks.openViewer = (index) => viewer.open(index);
  const settings = initSettings({ store, legacy: bridge });
  // Runs follow the scope (the library's runs in Library scope)
  store.subscribe(["scope", "library"], () => bridge.refreshRuns());
  window.PS_UI = {
    grid,
    viewer,
    edits,
    settings,
    filterbar: initFilterbar({ store, legacy: bridge, grid, settings }),
    pipeline: initPipeline({ store, legacy: bridge, grid }),
    builder: initBuilder({ legacy: bridge }),
    inspector: initInspector({ store, legacy: bridge, viewer }),
    drawer: initDrawer({ store, legacy: bridge }),
    header: initHeader({ store, legacy: bridge }),     // last: it reopens the last folder
  };
});
