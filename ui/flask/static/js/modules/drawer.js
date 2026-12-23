// The bottom drawer: Runs, Log, Preview and Inbox tabs. Closed until something
// happens; a run, preview or undo opens it; it remembers its height.
//
// The pure helpers at the top are unit-tested; initDrawer() wires the DOM.

export const TABS = ["runs", "log", "preview", "inbox"];
export const MIN_HEIGHT = 120;

export function clampHeight(height, viewportHeight) {
  const max = Math.max(MIN_HEIGHT, Math.round(viewportHeight * 0.7));
  return Math.max(MIN_HEIGHT, Math.min(max, Math.round(height)));
}

// What the drawer's status line and toast say when a job ends.
export function jobMessage({ status, warnings, preview }) {
  const what = preview ? "Preview" : "Run";
  if (status === "done") {
    if (preview) return { text: "Preview ready", kind: "success" };
    return warnings ? { text: "Run finished with warnings", kind: "warning" } : { text: "Run finished", kind: "success" };
  }
  if (status === "cancelled") return { text: `${what} cancelled`, kind: "warning" };
  return { text: `${what} failed`, kind: "danger" };
}

export function initDrawer({ store, legacy, doc = document, win = window }) {
  const $ = (id) => doc.getElementById(id);
  const drawer = $("ps-drawer");
  const body = $("ps-drawer-body");
  const toggle = $("ps-drawer-toggle");
  const status = $("ps-drawer-status");
  const handle = $("ps-drawer-resize");
  const previewPanel = $("preview-panel");
  const tabs = TABS.map((name) => ({ name, button: $("ps-tab-" + name), panel: $("ps-drawer-" + name) }));

  function render() {
    const { drawerOpen, drawerTab, drawerHeight } = store.get();
    const tab = TABS.includes(drawerTab) ? drawerTab : "runs";
    drawer.classList.toggle("open", drawerOpen);
    body.hidden = !drawerOpen;
    toggle.setAttribute("aria-expanded", drawerOpen ? "true" : "false");
    const action = drawerOpen ? "Close the panel" : "Open the panel";
    toggle.setAttribute("aria-label", action);
    toggle.title = action;
    drawer.style.setProperty("--ps-drawer-height", clampHeight(drawerHeight, win.innerHeight) + "px");
    for (const t of tabs) {
      const selected = t.name === tab;
      t.button.setAttribute("aria-selected", selected ? "true" : "false");
      t.button.tabIndex = selected ? 0 : -1;
      t.panel.hidden = !selected;
    }
    legacy.setRunsOpen(drawerOpen && tab === "runs");
  }

  function openDrawer(tab) {
    store.set({ drawerOpen: true, drawerTab: TABS.includes(tab) ? tab : store.get().drawerTab });
  }

  function closeDrawer() {
    store.set({ drawerOpen: false });
  }

  store.subscribe(["drawerOpen", "drawerTab", "drawerHeight"], render);
  render();

  toggle.addEventListener("click", () => (store.get().drawerOpen ? closeDrawer() : openDrawer()));
  tabs.forEach((t, i) => {
    t.button.addEventListener("click", () => openDrawer(t.name));
    t.button.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      e.preventDefault();
      const next = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
      next.button.focus();
      openDrawer(next.name);
    });
  });

  // ---- Resizing (drag the top edge, or arrow keys on it) ----

  handle.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    const startY = e.clientY;
    const startHeight = body.getBoundingClientRect().height;
    let height = startHeight;
    handle.setPointerCapture(e.pointerId);
    const move = (ev) => {
      height = clampHeight(startHeight + (startY - ev.clientY), win.innerHeight);
      drawer.style.setProperty("--ps-drawer-height", height + "px");
    };
    const up = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", up);
      store.set({ drawerHeight: height });
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up);
  });
  handle.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
    e.preventDefault();
    const delta = e.key === "ArrowUp" ? 24 : -24;
    store.set({ drawerHeight: clampHeight(store.get().drawerHeight + delta, win.innerHeight) });
  });

  // ---- What opens it ----

  doc.addEventListener("ps:job-started", (e) => {
    status.textContent = e.detail.kind === "preview" ? "Previewing\u2026" : "Running\u2026";
    openDrawer("log");
  });

  doc.addEventListener("ps:job-aborted", (e) => {
    status.textContent = "Not started" + (e.detail.error ? ": " + e.detail.error : "");
  });

  doc.addEventListener("ps:job-finished", (e) => {
    const msg = jobMessage(e.detail);
    status.textContent = msg.text;
    if (!store.get().drawerOpen) {
      const tab = e.detail.preview && e.detail.status === "done" ? "preview" : "runs";
      legacy.showToast(msg.text, msg.kind, { label: "Show", onClick: () => openDrawer(tab) });
    }
  });

  // A preview's results appearing switch an open drawer to the Preview tab
  // (a drawer the user closed stays closed: the toast offers "Show")
  new MutationObserver(() => {
    if (!previewPanel.hidden && store.get().drawerOpen) openDrawer("preview");
  }).observe(previewPanel, { attributes: true, attributeFilter: ["hidden"] });

  return { openDrawer, closeDrawer };
}
