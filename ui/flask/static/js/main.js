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
import { createEditQueue, createSender } from "./modules/editqueue.js";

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

legacy().then((bridge) => {
  initViewMemory(bridge);
  const grid = initGrid({ store, legacy: bridge });
  // One queue for every edit on the page (the viewer and the grid)
  const edits = createEditQueue({
    send: createSender({ postRun: bridge.postRun }),
    onState: ({ state }) => document.dispatchEvent(new CustomEvent("ps:edit-state", { detail: { state } })),
  });
  const viewer = initViewer({ store, legacy: bridge, grid, edits });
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
    inspector: initInspector({ store, legacy: bridge, viewer }),
    drawer: initDrawer({ store, legacy: bridge }),
    header: initHeader({ store, legacy: bridge }),     // last: it reopens the last folder
  };
});
