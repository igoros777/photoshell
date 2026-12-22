// Workspace entry point (ES module). app.js (classic script) still owns the
// features not yet moved; it publishes window.PS_LEGACY when it's ready.

import { createStore } from "./modules/store.js";
import { initHeader } from "./modules/header.js";
import { initDrawer } from "./modules/drawer.js";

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

// The inspector on the right: collapsible; clicking a step opens it.
function initInspector() {
  const app = document.getElementById("ps-app");
  const toggle = document.getElementById("ps-inspector-toggle");
  function render() {
    const open = store.get().inspectorOpen;
    app.classList.toggle("ps-inspector-collapsed", !open);
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    const action = open ? "Hide inspector" : "Show inspector";
    toggle.setAttribute("aria-label", action);
    toggle.title = action;
  }
  store.subscribe(["inspectorOpen"], render);
  render();
  toggle.addEventListener("click", () => store.set({ inspectorOpen: !store.get().inspectorOpen }));
  document.addEventListener("click", (e) => {
    if (e.target.closest(".sidebar-step")) store.set({ inspectorOpen: true });
  });
}

window.PS_STORE = store;   // for debugging and the legacy bridge

legacy().then((bridge) => {
  window.PS_UI = {
    header: initHeader({ store, legacy: bridge }),
    drawer: initDrawer({ store, legacy: bridge }),
  };
  initInspector();
});
