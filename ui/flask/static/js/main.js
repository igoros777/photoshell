// Workspace entry point (ES module). app.js (classic script) still owns the
// features not yet moved; it publishes window.PS_LEGACY when it's ready.

import { createStore } from "./modules/store.js";
import { initHeader } from "./modules/header.js";
import { initDrawer } from "./modules/drawer.js";
import { initInspector } from "./modules/inspector.js";
import { initPipeline } from "./modules/pipeline.js";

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

legacy().then((bridge) => {
  window.PS_UI = {
    pipeline: initPipeline({ legacy: bridge }),
    inspector: initInspector({ store, legacy: bridge }),
    drawer: initDrawer({ store, legacy: bridge }),
    header: initHeader({ store, legacy: bridge }),
  };
});
