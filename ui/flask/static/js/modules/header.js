// The header: the open folder (with recent folders), what's in it, the
// library catalog's state, and a badge for validation results and
// advisories (shown in a popover instead of cards above the photos).
//
// The pure helpers at the top are unit-tested; initHeader() wires the DOM.

import { escapeHtml, formatCount } from "./util.js";
import { headerParts } from "./chips.js";

export const MAX_RECENT = 10;

// ``path`` first, no duplicates, at most ``max`` entries.
// Whether ``folder`` is the library or below it (paths compared without
// trailing or doubled slashes).
export function insideLibrary(folder, library) {
  const norm = (p) => String(p || "").replace(/\/{2,}/g, "/").replace(/(.)\/+$/, "$1");
  const f = norm(folder);
  const lib = norm(library);
  if (!f || !lib) return false;
  if (lib === "/") return f.startsWith("/");
  return f === lib || f.startsWith(lib + "/");
}

export function addRecent(list, path, max = MAX_RECENT) {
  if (!path) return list.slice(0, max);
  return [path, ...list.filter((p) => p !== path)].slice(0, max);
}

// The last component of a path ("/a/b/" -> "b"; "/" -> "/").
export function folderName(path) {
  const trimmed = String(path || "").replace(/\/+$/, "");
  if (!trimmed) return path ? "/" : "";
  return trimmed.slice(trimmed.lastIndexOf("/") + 1);
}

// Counts behind the status badge, from the validation result and advisory panel.
export function statusCounts({ errors = 0, warnings = 0, advisories = 0 }) {
  const total = errors + warnings + advisories;
  const level = errors ? "error" : warnings ? "warning" : advisories ? "info" : "none";
  return { total, level };
}

function shown(el) {
  return !!el && el.style.display !== "none" && el.textContent.trim() !== "";
}

export function initHeader({ store, legacy, doc = document }) {
  const $ = (id) => doc.getElementById(id);
  const button = $("ps-folder-button");
  const menu = $("ps-folder-menu");
  const label = $("ps-folder-label");
  const recentList = $("ps-recent-list");
  const badge = $("ps-status-badge");
  const badgeCount = $("ps-status-count");
  const popover = $("ps-status-popover");
  const validation = $("validation-result");
  const advisory = $("advisory-panel");
  const catalogState = $("ps-catalog-state");

  // ---- Folder menu ----

  function renderRecent() {
    recentList.textContent = "";
    for (const path of store.get().recent) {
      const li = doc.createElement("li");
      const item = doc.createElement("button");
      item.type = "button";
      item.className = "ps-recent-item";
      item.title = path;
      item.innerHTML = `<span>${escapeHtml(folderName(path))}</span><span class="ps-recent-path">${escapeHtml(path)}</span>`;
      item.addEventListener("click", () => {
        setMenu(false);
        legacy.openFolder(path);
      });
      li.appendChild(item);
      recentList.appendChild(li);
    }
  }

  function setMenu(open) {
    menu.hidden = !open;
    button.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) renderRecent();
  }

  button.addEventListener("click", () => setMenu(menu.hidden));
  doc.addEventListener("ps:folder-menu", () => setMenu(true));
  menu.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.stopPropagation();          // Esc here must not cancel a running pipeline
      setMenu(false);
      button.focus();
    }
  });

  // ---- Status badge and popover ----

  function setPopover(open) {
    popover.hidden = !open;
    badge.setAttribute("aria-expanded", open ? "true" : "false");
  }

  badge.addEventListener("click", () => setPopover(popover.hidden));
  popover.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      setPopover(false);
      badge.focus();
    }
  });

  doc.addEventListener("click", (e) => {
    if (!menu.hidden && !menu.contains(e.target) && !button.contains(e.target)
        && !e.target.closest(".modal")) setMenu(false);
    if (!popover.hidden && !popover.contains(e.target) && !badge.contains(e.target)) setPopover(false);
  });

  let lastValidation = "";
  let lastAdvisories = "";

  function updateBadge() {
    const validationShown = shown(validation);
    const counts = {
      errors: validationShown ? validation.querySelectorAll(".vr-error").length : 0,
      warnings: validationShown ? validation.querySelectorAll(".vr-warning").length : 0,
      advisories: shown(advisory) ? advisory.querySelectorAll(".adv-item").length : 0,
    };
    const { total, level } = statusCounts(counts);
    badge.hidden = total === 0;
    badge.classList.toggle("ps-status-error", level === "error");
    badge.classList.toggle("ps-status-info", level === "info");
    badgeCount.textContent = String(total);
    const parts = [];
    if (counts.errors) parts.push(`${counts.errors} problem${counts.errors === 1 ? "" : "s"}`);
    if (counts.warnings) parts.push(`${counts.warnings} warning${counts.warnings === 1 ? "" : "s"}`);
    if (counts.advisories) parts.push(`${counts.advisories} advisory note${counts.advisories === 1 ? "" : "s"}`);
    badge.setAttribute("aria-label", parts.join(", ") || "Checks and advisories");
    badge.title = parts.join(" · ") || "Checks and advisories";
    if (total === 0) setPopover(false);

    // A new validation result: show it (the user just asked for it, or a run was refused)
    const v = validationShown ? validation.innerHTML : "";
    if (v && v !== lastValidation) {
      if (counts.errors || counts.warnings) setPopover(true);
      else legacy.showToast(validation.textContent.trim(), "success");
    }
    lastValidation = v;
    // New advisories (after a folder loads): a toast that can open them
    const a = shown(advisory) ? advisory.innerHTML : "";
    if (a && a !== lastAdvisories && counts.advisories) {
      legacy.showToast(parts[parts.length - 1], "warning", { label: "Show", onClick: () => setPopover(true) });
    }
    lastAdvisories = a;
  }

  // A run or preview that started passed validation: an old result is stale
  doc.addEventListener("ps:job-started", () => {
    if (shown(validation)) validation.style.display = "none";
  });

  const observer = new MutationObserver(updateBadge);
  for (const el of [validation, advisory]) {
    observer.observe(el, { childList: true, subtree: true, characterData: true, attributes: true,
                           attributeFilter: ["style", "class"] });
  }
  updateBadge();

  // ---- Library catalog state (and keeping it fresh) ----

  let catalogExists = false;
  let updating = false;
  let resolvedLibrary = "";        // the library as the server resolved it

  async function updateCatalogState() {
    const { library } = store.get();
    if (!library) {
      catalogState.hidden = true;
      catalogExists = false;
      return;
    }
    catalogState.hidden = false;
    if (updating) return;
    try {
      const res = await fetch("/api/catalog/status?path=" + encodeURIComponent(library));
      const data = await res.json();
      resolvedLibrary = data.path || library;
      catalogExists = !!data.exists && !data.paths_elsewhere;
      if (data.exists && data.paths_elsewhere) {
        catalogState.innerHTML = '<i class="bi bi-exclamation-circle" aria-hidden="true"></i> Library catalog needs a rebuild';
        catalogState.title = `It lists photos under ${data.paths_elsewhere}; rebuild it in Settings`;
      } else if (data.exists && data.stats) {
        catalogState.innerHTML = `<i class="bi bi-check-circle-fill" aria-hidden="true"></i> Library · ${formatCount(data.stats.total_files || 0)} photos`;
        catalogState.title = `Library catalog of ${library}`;
      } else {
        catalogState.innerHTML = '<i class="bi bi-exclamation-circle" aria-hidden="true"></i> Library not indexed';
        catalogState.title = "Build the library catalog in Settings";
      }
    } catch (e) {
      catalogState.hidden = true;
    }
  }
  store.subscribe(["library"], updateCatalogState);
  const catalogReady = updateCatalogState();

  // Opening a folder inside the library brings its catalog rows up to date
  // (new, changed and deleted photos) in the background.
  async function freshen(folder) {
    const { library } = store.get();
    if (!library || !insideLibrary(folder, resolvedLibrary || library)) return;
    await catalogReady;
    if (!catalogExists || updating) return;
    let res;
    try {
      res = await fetch("/api/catalog/update", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ library, folder }),
      });
    } catch (e) {
      return;
    }
    if (res.status !== 202) return;               // busy or not indexable: nothing to show
    const { job_id: jobId } = await res.json();
    updating = true;
    catalogState.innerHTML = '<i class="bi bi-arrow-repeat" aria-hidden="true"></i> Library \u00b7 updating\u2026';
    for (let i = 0; i < 600; i += 1) {
      await new Promise((r) => setTimeout(r, 1000));
      try {
        const job = await (await fetch("/api/status/" + encodeURIComponent(jobId))).json();
        if (job.status !== "running") break;
      } catch (e) {
        break;
      }
    }
    updating = false;
    updateCatalogState();
  }

  // ---- The open folder ----

  // The folder's photo count, GPS share and dates (from the coverage summary)
  const meta = $("header-meta");
  doc.addEventListener("ps:summary", (e) => {
    if (e.detail.scope !== "folder") return;           // in Library scope the header still describes the folder
    meta.textContent = "";
    if (!e.detail.summary) return;
    for (const part of headerParts(e.detail.summary)) {
      const span = doc.createElement("span");
      span.className = "header-meta-item";
      span.textContent = part;
      meta.appendChild(span);
    }
  });

  doc.addEventListener("ps:folder", (e) => {
    const path = e.detail.path;
    if (!path) {
      label.textContent = "Choose a folder";
      button.title = "Open a folder (/)";
      meta.textContent = "";
      if (e.detail.cleared) store.set({ folder: "" });
      return;
    }
    label.textContent = folderName(path);
    button.title = path + " (/ to change)";
    store.set({ folder: path, recent: addRecent(store.get().recent, path) });
    if (!menu.hidden) renderRecent();
    freshen(path);
  });

  // Reopen the last folder
  const { folder } = store.get();
  if (folder && !legacy.currentFolder()) legacy.openFolder(folder, { restored: true });

  return { setMenu, setPopover, updateBadge };
}
