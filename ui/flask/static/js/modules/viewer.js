// The photo viewer: a full-window overlay over the grid's current photos.
// ←/→ move (loading further grid pages as needed, skipping missing photos),
// Home/End jump, Esc closes and puts focus back on the photo's tile. It shows
// the photo at 1600px (Rotate turns the view only; Download fetches the
// original), the curated camera line and every tag grouped, with a filter.
//
// stepIndex(), filterGroups() and valueText() are pure and unit-tested.

import { curatedLine } from "./inspector.js";
import { escapeHtml, formatCount } from "./util.js";

// The next index from ``index`` in direction ``delta`` (+1/-1) whose photo
// isn't missing; ``index`` itself when there's none that way.
export function stepIndex(items, index, delta) {
  for (let i = index + delta; i >= 0 && i < items.length; i += delta) {
    if (items[i] && !items[i].missing) return i;
  }
  return index;
}

export function valueText(value) {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.map(valueText).join(", ");
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

// Rows whose label, tag or value contain ``text`` (any case); empty groups go.
export function filterGroups(groups, text) {
  const needle = String(text || "").trim().toLowerCase();
  if (!needle) return groups;
  const out = [];
  for (const group of groups) {
    const rows = group.rows.filter((r) => [r.label, r.tag, valueText(r.value)]
      .some((s) => String(s).toLowerCase().includes(needle)));
    if (rows.length) out.push({ name: group.name, rows });
  }
  return out;
}

const FOCUSABLE = 'button:not([disabled]), a[href], input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

function inField(target) {
  const tag = target && target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (target && target.isContentEditable);
}

export function initViewer({ store, legacy, grid, doc = document }) {
  const $ = (id) => doc.getElementById(id);
  const root = $("ps-viewer");
  const img = $("ps-viewer-img");
  const title = $("ps-viewer-title");
  const folderEl = $("ps-viewer-folder");
  const position = $("ps-viewer-position");
  const line = $("ps-viewer-line");
  const filter = $("ps-viewer-filter");
  const metaEl = $("ps-viewer-meta");
  const download = $("ps-viewer-download");
  const prev = $("ps-viewer-prev");
  const next = $("ps-viewer-next");

  let index = -1;
  let rotation = 0;
  let groups = [];
  let request = 0;
  let opener = null;           // focus goes back here when no tile is found
  const listeners = [];        // (photo, summary) callbacks, for the editor (Task 6)

  const isOpen = () => !root.hidden;
  const items = () => grid.items();
  const current = () => items()[index] || null;

  function renderMeta() {
    const shown = filterGroups(groups, filter.value);
    if (!groups.length) {
      metaEl.innerHTML = '<div class="ps-muted">Reading metadata\u2026</div>';
      return;
    }
    if (!shown.length) {
      metaEl.innerHTML = '<div class="ps-muted">No tags match.</div>';
      return;
    }
    metaEl.innerHTML = shown.map((g) => `
      <section class="ps-viewer-group" aria-label="${escapeHtml(g.name)}">
        <h3 class="ps-viewer-group-name">${escapeHtml(g.name)}</h3>
        <dl class="ps-viewer-rows">${g.rows.map((r) => `
          <div class="ps-viewer-row" title="${escapeHtml(r.tag)}"><dt>${escapeHtml(r.label)}</dt><dd>${escapeHtml(valueText(r.value))}</dd></div>`).join("")}
        </dl>
      </section>`).join("");
  }

  async function show(i) {
    const item = items()[i];
    if (!item) return;
    index = i;
    rotation = 0;
    img.style.transform = "";
    const mine = ++request;
    const path = item.path;
    img.src = "/api/thumbnail?path=" + encodeURIComponent(path) + "&size=1600";
    img.alt = item.name;
    title.textContent = item.name;
    folderEl.textContent = item.folder || "";
    folderEl.title = item.folder || "";
    download.href = "/api/download?path=" + encodeURIComponent(path);
    position.textContent = `${formatCount(i + 1)} of ${formatCount(grid.total())}`;
    prev.disabled = stepIndex(items(), i, -1) === i;
    next.disabled = stepIndex(items(), i, 1) === i && !grid.hasMore();
    line.textContent = "Reading metadata\u2026";
    groups = [];
    renderMeta();
    // the neighbours, so stepping is instant
    for (const j of [stepIndex(items(), i, 1), stepIndex(items(), i, -1)]) {
      if (j !== i) new Image().src = "/api/thumbnail?path=" + encodeURIComponent(items()[j].path) + "&size=1600";
    }
    const library = store.get().library;
    const query = (group) => "/api/file_metadata?group=" + group + "&path=" + encodeURIComponent(path) +
      (library ? "&library=" + encodeURIComponent(library) : "");
    try {
      const [summary, all] = await Promise.all([
        fetch(query("summary")).then((r) => r.json()),
        fetch(query("all")).then((r) => r.json()),
      ]);
      if (mine !== request) return;
      line.textContent = curatedLine(summary.metadata || {}) || "No camera details";
      groups = all.groups || [];
      renderMeta();
      listeners.forEach((fn) => fn(item, summary));
    } catch (e) {
      if (mine !== request) return;
      line.textContent = "Couldn't read the metadata";
      groups = [];
      metaEl.textContent = "";
    }
  }

  async function step(delta) {
    let target = stepIndex(items(), index, delta);
    while (target === index && delta > 0 && grid.hasMore()) {
      const before = items().length;
      await grid.loadMore();
      if (items().length === before) break;          // the page didn't load
      target = stepIndex(items(), index, delta);
    }
    if (target !== index && isOpen()) show(target);
  }

  function open(i) {
    if (!items()[i] || items()[i].missing) return;
    opener = doc.activeElement;
    root.hidden = false;
    doc.body.classList.add("ps-viewer-open");
    filter.value = "";
    show(i);
    $("ps-viewer-close").focus();
  }

  function openPath(path) {
    const i = items().findIndex((it) => it.path === path);
    if (i < 0) return false;
    open(i);
    return true;
  }

  function close() {
    if (!isOpen()) return;
    root.hidden = true;
    doc.body.classList.remove("ps-viewer-open");
    request += 1;
    img.removeAttribute("src");
    if (!grid.focusTile(index) && opener && opener.focus) opener.focus();
  }

  function trapTab(e) {
    const nodes = [...root.querySelectorAll(FOCUSABLE)].filter((n) => n.offsetParent !== null || n === doc.activeElement);
    if (!nodes.length) return;
    const first = nodes[0];
    const last = nodes[nodes.length - 1];
    if (e.shiftKey && (doc.activeElement === first || !root.contains(doc.activeElement))) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && (doc.activeElement === last || !root.contains(doc.activeElement))) {
      e.preventDefault();
      first.focus();
    }
  }

  // Keys stop here: app.js's shortcuts (R runs the pipeline) must not fire under the viewer
  root.addEventListener("keydown", (e) => {
    e.stopPropagation();
    if (e.key === "Tab") {
      trapTab(e);
      return;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      if (e.target === filter && filter.value) {
        filter.value = "";
        renderMeta();
      } else if (!inField(e.target) || e.target === filter) {
        close();
      }
      return;
    }
    if (inField(e.target)) return;
    if (e.key === "ArrowRight") { e.preventDefault(); step(1); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); step(-1); }
    else if (e.key === "Home") { e.preventDefault(); show(stepIndex(items(), -1, 1)); }
    else if (e.key === "End") { e.preventDefault(); show(stepIndex(items(), items().length, -1)); }
  });

  prev.addEventListener("click", () => step(-1));
  next.addEventListener("click", () => step(1));
  $("ps-viewer-close").addEventListener("click", close);
  $("ps-viewer-rotate").addEventListener("click", () => {
    rotation = (rotation + 90) % 360;
    img.style.transform = rotation ? `rotate(${rotation}deg)` : "";
  });
  filter.addEventListener("input", renderMeta);
  // the grid reloaded (a run renamed or removed photos): close rather than show a stale photo
  doc.addEventListener("ps:folder", close);

  return {
    open,
    openPath,
    close,
    isOpen,
    current,
    show,
    onPhoto: (fn) => listeners.push(fn),
  };
}
