// Workspace entry point (ES module). app.js (classic script) still owns the
// features not yet moved; it publishes window.PS_LEGACY when it's ready.

import { createStore } from "./modules/store.js";
import { STORE_DEFAULTS, PERSISTED } from "./modules/uistate.js";
import { initHeader } from "./modules/header.js";
import { initDrawer } from "./modules/drawer.js";
import { initInspector } from "./modules/inspector.js";
import { initPipeline } from "./modules/pipeline.js";
import { initGrid } from "./modules/grid.js";
import { initFilterbar } from "./modules/filterbar.js";
import { initSettings, openBriefForm } from "./modules/settings.js";
import { initViewer } from "./modules/viewer.js";
import { initBuilder, insertCanonical, restoreOrder } from "./modules/builder.js";
import { initMap } from "./modules/map.js";
import { initInbox } from "./modules/inbox.js";
import { initGpsNote } from "./modules/gpsnote.js";
import { initCloudModels } from "./modules/cloudai.js";
import { initRanking } from "./modules/ranking.js";
import { initCritics } from "./modules/critics.js";
import { initNearly } from "./modules/nearly.js";
import { initPortfolio } from "./modules/portfolio.js";
import { initRawNotice } from "./modules/rawnotice.js";
import { initRawRefusal } from "./modules/rawrefusal.js";
import { initIngest } from "./modules/ingest.js";
import { initCull } from "./modules/cull.js";
import { createEditQueue, createSender, editStateEvents, selectionEdits } from "./modules/editqueue.js";
import { busyFolder, foldEdits } from "./modules/runlist.js";

// app.js (a classic script) renders the Runs tab with this
window.PS_RUNLIST = { foldEdits, busyFolder };
window.PS_BUILDER = { restoreOrder, insertCanonical };   // app.js applies presets and chip steps with them

export { STORE_DEFAULTS };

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
  allowed: { scope: ["folder", "library"], view: ["thumbs", "map", "blur", "cull"], drawerTab: ["runs", "log", "preview", "inbox"] },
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
// for all of the selected photos, through the page's edit queue. Every key
// counts: the tiles show the change at once (optimistic), so a key pressed
// before the last one is saved acts on what the tiles show. Only while the
// Thumbnails view is shown: the Cull has its own keys, and the Map's
// selection isn't what the keys would seem to act on.
function initSelectionKeys({ bridge, grid, edits, viewer }) {
  const changeOf = (edit) => (edit.kind === "pick" ? { pick: edit.pick } : { rating: edit.fields.rating });
  const edited = (paths, change) => document.dispatchEvent(new CustomEvent("ps:edited", { detail: { paths, change } }));
  document.addEventListener("keydown", async (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || !/^[0-5xXpPuU]$/.test(e.key)) return;
    if (inField(e.target) || viewer.isOpen() || document.querySelector(".modal.show, dialog[open]")) return;
    if (document.getElementById("photo-thumbs").style.display === "none" || !grid.selection.size()) return;
    if (document.getElementById("photo-thumbs-grid").style.display === "none") return;
    e.preventDefault();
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
    list.forEach((edit) => edited(edit.paths, changeOf(edit)));          // optimistic: the tiles first
    bridge.showToast(`Saving ${n} photo${n === 1 ? "" : "s"}\u2026`, "info");
    const includeOriginals = store.get().showOriginals;
    const results = await Promise.all(list.map((edit) => edits.push({ ...edit, root, library: library || "", includeOriginals })));
    list.forEach((edit, i) => {
      if (!results[i].ok || results[i].warning) edited(edit.paths, null);  // read the photos again
    });
    const failed = results.find((r) => r.error);
    const warned = results.find((r) => r.warning);
    if (failed) bridge.showToast(failed.error, "danger");
    else if (warned) bridge.showToast(warned.warning, "warning");
    else bridge.showToast(`Saved ${n} photo${n === 1 ? "" : "s"} \u00b7 undo it in Runs`, "success");
    bridge.refreshRuns();
  });
}

legacy().then((bridge) => {
  // every folder opened starts with its reference originals left out
  // (registered before the grid and the filter bar, which hear it next)
  document.addEventListener("ps:folder", () => store.set({ showOriginals: false }));
  initViewMemory(bridge);
  bridge.refreshRuns(true);           // the Runs tab may have been drawn before PS_RUNLIST existed
  const grid = initGrid({ store, legacy: bridge });
  // One queue for every edit on the page (the viewer and the grid)
  const edits = createEditQueue({
    send: createSender({ postRun: bridge.postRun }),
    onState: editStateEvents(document),
  });
  const viewer = initViewer({ store, legacy: bridge, grid, edits });
  // a finished run renamed photos: edits still waiting go to the new names
  document.addEventListener("ps:job-finished", (e) => edits.remap(e.detail.renamed || []));
  // edits still waiting (behind a run in their folder) would be lost with the page: ask first
  window.addEventListener("beforeunload", (e) => {
    if (edits.pending()) {
      e.preventDefault();
      e.returnValue = "";
    }
  });
  initSelectionKeys({ bridge, grid, edits, viewer });
  grid.hooks.openViewer = (index) => viewer.open(index);
  const settings = initSettings({ store, legacy: bridge });
  // Runs follow the scope (the library's runs in Library scope)
  store.subscribe(["scope", "library"], () => bridge.refreshRuns());
  const filterbar = initFilterbar({ store, legacy: bridge, grid, settings });
  window.PS_UI = {
    grid,
    viewer,
    edits,
    settings,
    filterbar,
    gpsnote: initGpsNote({ store, legacy: bridge, grid, showWithout: filterbar.showWithout }),
    cloudModels: initCloudModels({ store, grid }),
    ranking: initRanking({ store, legacy: bridge, edits, viewer, settings }),
    critics: initCritics({ store, legacy: bridge, viewer, settings, briefForm: openBriefForm }),
    nearly: initNearly({ store, legacy: bridge }),
    portfolio: initPortfolio({ store, legacy: bridge }),
    rawNotice: initRawNotice({ legacy: bridge }),
    rawRefusal: initRawRefusal({ legacy: bridge }),
    pipeline: initPipeline({ store, legacy: bridge, grid }),
    builder: initBuilder({ legacy: bridge }),
    map: initMap({ store, legacy: bridge, grid, edits }),
    cull: initCull({ store, legacy: bridge, grid, viewer, edits }),
    inbox: initInbox({ store, legacy: bridge, edits }),
    ingest: initIngest({ store, legacy: bridge, settings }),
    inspector: initInspector({ store, legacy: bridge, viewer }),
    drawer: initDrawer({ store, legacy: bridge }),
    header: initHeader({ store, legacy: bridge }),     // last: it reopens the last folder
  };
});
