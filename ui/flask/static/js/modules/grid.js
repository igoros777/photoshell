// The photo grid: the open folder's photos (and, unless "This level only",
// every photo below it), or search results. Tiles show the thumbnail, the
// file name, the subfolder and badges; photos are selected with click,
// Shift-click, Ctrl/Cmd-click, Ctrl/Cmd-A and Esc, or from the keyboard
// (Ctrl/Cmd+Space toggles). Space or a double-click opens the viewer.
//
// Tiles keep the legacy class "photo-thumb-item" and data-filepath so
// app.js's stock-compliance overlay still finds them.
//
// The pure helpers at the top are unit-tested; initGrid() wires the DOM.

import { createSelection } from "./selection.js";
import { rankButtonState } from "./ranking.js";
import { criticsButtonState, shotCount } from "./critics.js";
import { escapeHtml, formatCount, middleEllipsis } from "./util.js";

export const PER_PAGE = 200;
const NAME_CHARS = 24;
const CONFIRM_OVER = 20;

// A tile's badges from a photo's /api/file_metadata summary (read again after
// an edit whose values the page doesn't know, e.g. an approval or an undo)
export function badgesFromSummary(data) {
  const m = (data && data.metadata) || {};
  const rating = m.Rating === undefined || m.Rating === null || m.Rating === "" ? NaN : Number(m.Rating);
  const words = Array.isArray(m.Keywords) ? m.Keywords.map(String) : m.Keywords ? [String(m.Keywords)] : [];
  const lat = Number(m.GPSLatitude), lon = Number(m.GPSLongitude);
  return {
    rating: Number.isFinite(rating) ? rating : null,
    pick: !data || data.pick === undefined ? null : data.pick,
    keywords: words,
    caption: m["Caption-Abstract"] ? String(m["Caption-Abstract"]) : "",
    gps: m.GPSLatitude !== undefined && Number.isFinite(lat) && Number.isFinite(lon) ? [lat, lon] : null,
  };
}

// The tiles (other than ``paths``) whose base name, without its extension and
// in any case, is one of ``paths``' (the copies of an edited full export)
export function sameNamed(items, paths) {
  const stem = (p) => p.split("/").pop().replace(/\.[^.]*$/, "").toLowerCase();
  const wanted = new Set(paths.map(stem));
  const given = new Set(paths);
  return items.map((it) => it.path).filter((p) => !given.has(p) && wanted.has(stem(p)));
}

export function nextIndex(index, key, columns, count) {
  if (count <= 0) return -1;
  if (index < 0) return 0;
  const last = count - 1;
  switch (key) {
    case "ArrowRight": return Math.min(last, index + 1);
    case "ArrowLeft": return Math.max(0, index - 1);
    case "ArrowDown": return Math.min(last, index + columns);
    case "ArrowUp": return index - columns >= 0 ? index - columns : index;
    case "Home": return 0;
    case "End": return last;
    default: return index;
  }
}

export function folderOf(path) {
  const i = path.lastIndexOf("/");
  return i <= 0 ? "/" : path.slice(0, i);
}

// Badges for a tile, in a fixed order; ``blurScore`` when Blur has scored it.
export function badgeList(item, blurScore) {
  const b = item.badges || {};
  const out = [];
  if (b.pick) out.push({ kind: "pick", label: "Picked", text: "" });
  if (b.rating === -1) out.push({ kind: "reject", label: "Rejected", text: "" });
  else if (b.rating >= 1) out.push({ kind: "rating", label: `${b.rating} star${b.rating === 1 ? "" : "s"}`, text: "\u2605" + b.rating });
  if (b.gps) out.push({ kind: "gps", label: "GPS", text: "" });
  if (b.caption) out.push({ kind: "caption", label: "Caption", text: "" });
  if (b.keywords) out.push({ kind: "keywords", label: `${b.keywords} keyword${b.keywords === 1 ? "" : "s"}`, text: String(b.keywords) });
  if (b.raw) out.push({ kind: "raw", label: "RAW", text: "RAW" });
  if (b.video) out.push({ kind: "video", label: "Video", text: "" });
  if (blurScore !== undefined && blurScore !== null) out.push({ kind: "blur", label: `Blur score ${blurScore}`, text: String(blurScore) });
  return out;
}

// What Esc closes: an open dialog (settings, the viewer, a modal) first,
// then the selection; null when there's nothing for the grid to do.
export function escTarget({ dialogOpen, selected }) {
  if (dialogOpen) return "dialog";
  return selected > 0 ? "selection" : null;
}

// Selected ids after a run renamed photos: each follows its renames, in order.
export function mapThroughRenames(ids, pairs) {
  if (!pairs || !pairs.length) return ids.slice();
  return ids.map((id) => {
    let current = id;
    for (const [from, to] of pairs) if (current === from) current = to;
    return current;
  });
}

export function countLabel(total, recursive) {
  const photos = `${formatCount(total)} photo${total === 1 ? "" : "s"}`;
  return recursive ? `${photos} in this folder and below` : photos;
}

const BADGE_ICONS = {
  pick: "bi-flag-fill", reject: "bi-x-circle-fill", rating: "",
  gps: "bi-geo-alt-fill", caption: "bi-chat-square-text", keywords: "bi-tags",
  raw: "", video: "bi-camera-video", blur: "bi-eye",
};

function inField(target) {
  const tag = target && target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (target && target.isContentEditable);
}

// The toast after "Copy selected to…" / "Copy without location…": [text, kind]. A copy that still has a
// location field after "without location" is named with its fields (checked by reading it back).
export function copyResultToast(data, dest) {
  const located = data.still_located || [];
  if (located.length) {
    const first = located[0];
    const more = located.length > 1 ? ` and ${formatCount(located.length - 1)} more` : "";
    return [`Still has a location: ${first.file.split("/").pop()} (${first.fields.join(", ")})${more}. ` +
            "Check it before sharing.", "danger"];
  }
  const skipped = (data.skipped || []).length;
  const where = dest.replace(/\/+$/, "").split("/").pop() || dest;
  return [`Copied ${formatCount(data.copied)} photo${data.copied === 1 ? "" : "s"} to ${where}` +
          (data.still_located ? " without location" : "") +
          (skipped ? ` · ${formatCount(skipped)} skipped` : ""), skipped ? "warning" : "success"];
}

export function initGrid({ store, legacy, doc = document }) {
  const $ = (id) => doc.getElementById(id);
  const container = $("photo-thumbs");
  const listbox = $("photo-thumbs-grid");
  const footer = $("photo-thumbs-footer");
  const countEl = $("ps-grid-count");
  const thisLevel = $("ps-this-level");
  const levelToggle = $("ps-this-level-toggle");
  const originals = $("ps-show-originals");
  const originalsLabel = $("ps-show-originals-label");
  const originalsCount = $("ps-show-originals-count");
  const bar = $("ps-selection-bar");
  const barCount = $("ps-selection-count");
  const scroller = doc.querySelector(".ps-canvas");
  const selection = createSelection();

  let state = { source: null, items: [], total: 0, page: 0, hasMore: false, loading: false, active: -1, all: null };
  let generation = 0;
  const blurScores = new Map();      // folder -> Map(file name -> score) | "pending"

  const thumbObserver = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      const img = entry.target;
      img.src = img.dataset.src;
      thumbObserver.unobserve(img);
    }
  }, { root: scroller, rootMargin: "400px" });

  const moreObserver = new IntersectionObserver((entries) => {
    if (entries.some((e) => e.isIntersecting)) loadMore();
  }, { root: scroller, rootMargin: "800px" });

  function list() {
    return state.items;
  }

  function columns() {
    const cols = getComputedStyle(listbox).gridTemplateColumns.split(" ").filter(Boolean).length;
    return Math.max(1, cols);
  }

  // ---- Fetching ----

  async function fetchPage(source, page, { badges = true, perPage = PER_PAGE } = {}) {
    if (source.kind === "items") {           // a fixed list (AI search results)
      const items = source.items.slice((page - 1) * perPage, page * perPage)
        .map((it) => ({ ...it, id: it.path, folder: folderOf(it.path), label: it.folder }));
      return { items, total: source.items.length, hasMore: page * perPage < source.items.length };
    }
    if (source.kind === "folder") {
      const params = new URLSearchParams({ path: source.path, page: String(page), per_page: String(perPage),
                                           recursive: source.recursive ? "1" : "0", badges: badges ? "1" : "0" });
      if (store.get().library) params.set("library", store.get().library);
      if (source.originals) params.set("originals", "1");
      const res = await fetch("/api/photos?" + params.toString());
      const data = await res.json();
      if (data.error) throw new Error(data.error);
      return { items: data.files.map((f) => ({ ...f, id: f.path, folder: folderOf(f.path), label: f.folder })),
               total: data.total, hasMore: data.has_more };
    }
    const res = await fetch("/api/query", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...source.body, page, per_page: perPage }),
    });
    const data = await res.json();
    if (data.error) throw new Error(data.error);
    if (source.onResult) source.onResult(data);
    return { items: (data.items || []).map((it) => ({ ...it, id: it.path, folder: folderOf(it.path), label: it.folder })),
             total: data.total || 0, hasMore: !!data.has_more };
  }

  async function load(source, { keepSelection = false } = {}) {
    const mine = ++generation;
    if (!keepSelection) selection.clear();
    state = { source, items: [], total: 0, page: 0, hasMore: false, loading: true, active: -1, all: null };
    listbox.removeAttribute("aria-activedescendant");
    footer.textContent = "Loading photos\u2026";
    try {
      const page = await fetchPage(source, 1);
      if (mine !== generation) return;
      listbox.textContent = "";
      state.total = page.total;
      state.hasMore = page.hasMore;
      state.page = 1;
      append(page.items);
      // keep only selected photos that are still listed (renamed or moved ones drop out)
      if (keepSelection && selection.size()) {
        if (!state.hasMore) selection.retain(list());
        else allMatching().then((items) => { if (mine === generation) selection.retain(items); }).catch(() => {});
      }
    } catch (err) {
      if (mine !== generation) return;
      listbox.textContent = "";
      footer.textContent = err.message || "Couldn't load the photos";
      state.total = 0;
    } finally {
      if (mine === generation) {
        state.loading = false;
        renderCount();
        renderFooter();
      }
    }
  }

  // The next page; one at a time (callers awaiting it share the request)
  let morePromise = null;
  function loadMore() {
    if (morePromise) return morePromise;
    if (!state.hasMore || state.loading || !state.source) return Promise.resolve();
    morePromise = loadNextPage().finally(() => { morePromise = null; });
    return morePromise;
  }

  async function loadNextPage() {
    const mine = generation;
    state.loading = true;
    renderFooter();
    try {
      const page = await fetchPage(state.source, state.page + 1);
      if (mine !== generation) return;
      state.page += 1;
      state.hasMore = page.hasMore;
      append(page.items);
    } catch (err) {
      if (mine === generation) footer.textContent = err.message || "Couldn't load more photos";
    } finally {
      if (mine === generation) {
        state.loading = false;
        renderFooter();
      }
    }
  }

  // Every matching photo (for Ctrl/Cmd-A), without rendering them.
  async function allMatching() {
    if (!state.hasMore) return list();
    if (state.all) return state.all;
    const source = state.source;
    let items = [];
    if (source.kind === "items") {
      items = source.items.map((it) => ({ ...it, id: it.path, folder: folderOf(it.path) }));
    } else if (source.kind === "query") {
      const res = await fetch("/api/query", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...source.body, paths_only: true }),
      });
      const data = await res.json();
      const missing = new Set(data.missing || []);
      items = (data.paths || []).map((p) => ({ id: p, path: p, folder: folderOf(p), missing: missing.has(p) }));
      if (data.truncated) legacy.showToast(`Selected the first ${formatCount(items.length)} matches`, "warning");
    } else {
      for (let page = 1; ; page += 1) {
        const got = await fetchPage(source, page, { badges: false });
        items = items.concat(got.items);
        if (!got.hasMore) break;
      }
    }
    if (source === state.source) state.all = items;
    return items;
  }

  // ---- Rendering ----

  function renderCount() {
    const source = state.source;
    if (!source) {
      countEl.textContent = "";
      return;
    }
    countEl.textContent = source.kind === "folder"
      ? countLabel(state.total, source.recursive)
      : `${formatCount(state.total)} match${state.total === 1 ? "" : "es"}${source.kind === "items" ? " (AI search)" : ""}`;
    levelToggle.hidden = source.kind !== "folder";
  }

  function renderFooter() {
    footer.textContent = "";
    if (state.loading) {
      footer.textContent = "Loading photos\u2026";
    } else if (state.hasMore) {
      const btn = doc.createElement("button");
      btn.type = "button";
      btn.className = "btn-load-more";
      btn.textContent = `Load more (${formatCount(state.total - state.items.length)} remaining)`;
      btn.addEventListener("click", loadMore);
      footer.appendChild(btn);
      moreObserver.observe(footer);
    } else if (!state.items.length && state.source) {
      footer.textContent = state.source.kind === "folder" ? "No photos here." : "No photos match.";
    }
  }

  function badgesHtml(item) {
    const scores = blurScores.get(item.folder);
    const score = scores instanceof Map ? scores.get(item.name) : undefined;
    return badgeList(item, score).map((b) => {
      const icon = BADGE_ICONS[b.kind] ? `<i class="bi ${BADGE_ICONS[b.kind]}" aria-hidden="true"></i>` : "";
      const text = ["keywords", "blur", "raw", "rating"].includes(b.kind) ? b.text : "";
      return `<span class="ps-badge ps-badge-${b.kind}" title="${escapeHtml(b.label)}" aria-label="${escapeHtml(b.label)}">${icon}${escapeHtml(text)}</span>`;
    }).join("");
  }

  function tileLabel(item) {
    const parts = [item.name];
    if (item.label) parts.push("in " + item.label);
    if (item.missing) parts.push("missing");
    const b = item.badges || {};
    if (b.pick) parts.push("picked");
    if (b.rating === -1) parts.push("rejected");
    else if (b.rating >= 1) parts.push(`${b.rating} star${b.rating === 1 ? "" : "s"}`);
    return parts.join(", ");
  }

  function isRejected(item) {
    return !!(item.badges && item.badges.rating === -1);
  }

  // After an edit: the tiles of ``paths`` show the new stars and flags
  // (``change`` null: read them again, e.g. after an undo)
  async function updateBadges(paths, change) {
    const wanted = new Set(paths);
    const library = store.get().library;
    for (const [index, item] of state.items.entries()) {
      if (!wanted.has(item.path)) continue;
      let next = change;
      if (!next) {
        try {
          const params = new URLSearchParams({ group: "summary", path: item.path });
          if (library) params.set("library", library);
          next = badgesFromSummary(await (await fetch("/api/file_metadata?" + params.toString())).json());
        } catch (e) {
          continue;
        }
      }
      item.badges = { ...(item.badges || {}) };
      if ("rating" in next) item.badges.rating = next.rating;
      if ("pick" in next) item.badges.pick = next.pick;
      if ("keywords" in next && Array.isArray(next.keywords)) item.badges.keywords = next.keywords.length;
      if ("caption" in next) item.badges.caption = !!next.caption;
      if ("gps" in next) item.badges.gps = next.gps !== null;
      const tile = $("ps-tile-" + index);
      if (!tile) continue;
      tile.querySelector(".ps-tile-badges").innerHTML = badgesHtml(item);
      tile.classList.toggle("ps-tile-rejected", isRejected(item));
      tile.setAttribute("aria-label", tileLabel(item));
    }
  }
  doc.addEventListener("ps:edited", (e) => {
    const paths = e.detail.paths || [];
    // an edit with copies wrote the same-named versions too (Instagram copies): their tiles change as well
    updateBadges(e.detail.copies ? paths.concat(sameNamed(state.items, paths)) : paths, e.detail.change);
  });

  function append(items) {
    const start = state.items.length;
    state.items = state.items.concat(items);
    const frag = doc.createDocumentFragment();
    const library = state.source && state.source.kind !== "folder" && state.source.library;
    items.forEach((item, i) => {
      const index = start + i;
      const tile = doc.createElement("div");
      tile.className = "photo-thumb-item ps-tile" + (item.missing ? " ps-tile-missing" : "") +
        (isRejected(item) ? " ps-tile-rejected" : "");
      tile.id = "ps-tile-" + index;
      tile.setAttribute("role", "option");
      tile.setAttribute("aria-selected", selection.has(item.id) ? "true" : "false");
      tile.setAttribute("aria-label", tileLabel(item));
      if (item.missing) tile.setAttribute("aria-disabled", "true");
      tile.dataset.index = String(index);
      tile.dataset.filepath = item.path;
      tile.title = item.path;
      const folderLabel = item.missing
        ? '<span class="ps-tile-folder ps-tile-missing-label">missing</span>'
        : item.label
          ? (library
              ? `<button type="button" class="ps-tile-folder ps-tile-folder-link" tabindex="-1" title="Open ${escapeHtml(item.folder)}">${escapeHtml(item.label)}</button>`
              : `<span class="ps-tile-folder" title="${escapeHtml(item.label)}">${escapeHtml(item.label)}</span>`)
          : "";
      tile.innerHTML = `
        <div class="ps-tile-img"><img alt="" data-src="/api/thumbnail?path=${encodeURIComponent(item.path)}&amp;size=200"></div>
        <div class="ps-tile-badges">${badgesHtml(item)}</div>
        <span class="ps-tile-check" aria-hidden="true"><i class="bi bi-check-lg"></i></span>
        <div class="thumb-meta">
          <div class="ps-tile-name">${escapeHtml(middleEllipsis(item.name, NAME_CHARS))}</div>
          ${folderLabel}
        </div>`;
      if (selection.has(item.id)) tile.classList.add("ps-tile-selected");
      thumbObserver.observe(tile.querySelector("img"));
      frag.appendChild(tile);
    });
    listbox.appendChild(frag);
    fetchBlurScores(items);
    doc.dispatchEvent(new CustomEvent("ps:grid-rendered", { detail: { path: state.source && state.source.path } }));
  }

  // Blur scores, once per folder that has Blur results
  function fetchBlurScores(items) {
    const folders = [...new Set(items.map((it) => it.folder))].filter((f) => !blurScores.has(f));
    for (const folder of folders) {
      blurScores.set(folder, "pending");
      fetch("/api/blur_results?path=" + encodeURIComponent(folder))
        .then((res) => res.json())
        .then((data) => {
          const map = new Map((data.analyzed || []).map((a) => [a.filename, a.score]));
          blurScores.set(folder, map);
          if (!map.size) return;
          listbox.querySelectorAll(".ps-tile").forEach((tile) => {
            const item = state.items[Number(tile.dataset.index)];
            if (item && item.folder === folder && map.has(item.name)) {
              tile.querySelector(".ps-tile-badges").innerHTML = badgesHtml(item);
            }
          });
        })
        .catch(() => blurScores.set(folder, new Map()));
    }
  }

  function renderSelection() {
    listbox.querySelectorAll(".ps-tile").forEach((tile) => {
      const item = state.items[Number(tile.dataset.index)];
      const on = !!item && selection.has(item.id);
      tile.setAttribute("aria-selected", on ? "true" : "false");
      tile.classList.toggle("ps-tile-selected", on);
    });
    const n = selection.size();
    bar.hidden = n === 0;
    barCount.textContent = `${formatCount(n)} selected`;
    const rank = bar.querySelector('[data-action="rank"]');
    if (rank) Object.assign(rank, rankButtonState(n));
    const critics = bar.querySelector('[data-action="critics"]');
    if (critics) {                        // (shots: a RAW beside its JPG is one; files not loaded yet count one each)
      const known = list().filter((it) => selection.has(it.id));
      Object.assign(critics, criticsButtonState(shotCount(known.map((it) => it.path)) + (n - known.length)));
    }
    const nearlyButton = bar.querySelector('[data-action="nearly"]');
    if (nearlyButton) nearlyButton.disabled = n < 1;
    doc.dispatchEvent(new CustomEvent("ps:selection", { detail: { count: n } }));
  }
  selection.onChange(renderSelection);

  function setActive(index, { scroll = true } = {}) {
    const old = listbox.querySelector(".ps-tile-active");
    if (old) old.classList.remove("ps-tile-active");
    state.active = index;
    const tile = $("ps-tile-" + index);
    if (!tile) return;
    tile.classList.add("ps-tile-active");
    listbox.setAttribute("aria-activedescendant", tile.id);
    if (scroll) tile.scrollIntoView({ block: "nearest" });
  }

  function showInInspector(index) {
    const item = state.items[index];
    if (!item || item.missing) return;
    doc.dispatchEvent(new CustomEvent("ps:photo", { detail: {
      path: item.path, name: item.name, ext: item.ext,
      list: state.items.filter((it) => !it.missing).map((it) => it.path),
      index: state.items.filter((it) => !it.missing).indexOf(item),
    } }));
  }

  // ---- Interaction ----

  listbox.addEventListener("click", (e) => {
    const tile = e.target.closest(".ps-tile");
    if (!tile) return;
    const index = Number(tile.dataset.index);
    const item = state.items[index];
    if (!item) return;
    if (e.target.closest(".ps-tile-folder-link")) {
      openFolder(item.folder);
      return;
    }
    listbox.focus({ preventScroll: true });
    setActive(index, { scroll: false });
    if (e.shiftKey) selection.click(item.id, list(), { shift: true });
    else if (e.ctrlKey || e.metaKey) selection.click(item.id, list(), { toggle: true });
    else {
      selection.click(item.id, list());
      showInInspector(index);
    }
  });

  function openViewer(index) {
    const item = state.items[index];
    if (item && !item.missing && hooks.openViewer) hooks.openViewer(index);
  }

  listbox.addEventListener("dblclick", (e) => {
    const tile = e.target.closest(".ps-tile");
    if (!tile || e.target.closest(".ps-tile-folder-link")) return;
    openViewer(Number(tile.dataset.index));
  });

  listbox.addEventListener("keydown", (e) => {
    const count = state.items.length;
    if (["ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) {
      e.preventDefault();
      const index = nextIndex(state.active, e.key, columns(), count);
      setActive(index);
      const item = state.items[index];
      if (e.shiftKey && item) selection.click(item.id, list(), { shift: true });
      if (index >= count - columns() * 2) loadMore();
    } else if (e.key === " " && state.active >= 0) {
      e.preventDefault();
      const item = state.items[state.active];
      if (e.ctrlKey || e.metaKey) {
        if (item) selection.click(item.id, list(), { toggle: true });
      } else {
        openViewer(state.active);
      }
    } else if (e.key === "Enter" && state.active >= 0) {
      e.preventDefault();
      showInInspector(state.active);
    }
  });

  listbox.addEventListener("focus", () => {
    if (state.active < 0 && state.items.length) setActive(0, { scroll: false });
  });

  async function selectAll() {
    const items = await allMatching();
    selection.selectAll(items);
  }

  // Ctrl/Cmd-A selects every matching photo; Esc clears a selection (and only
  // that: it must not also cancel a running pipeline, so it stops here).
  doc.addEventListener("keydown", (e) => {
    if (inField(e.target) || container.style.display === "none" || !state.source) return;
    const dialogOpen = !!doc.querySelector(".modal.show, dialog[open]") || doc.body.classList.contains("ps-viewer-open");
    if (dialogOpen) return;               // the dialog gets Esc (and Ctrl/Cmd-A) first
    if ((e.ctrlKey || e.metaKey) && (e.key === "a" || e.key === "A")) {
      e.preventDefault();
      selectAll();
    } else if (e.key === "Escape" && escTarget({ dialogOpen, selected: selection.size() }) === "selection") {
      e.preventDefault();
      e.stopPropagation();
      selection.clear();
    }
  }, true);

  async function selectedItems() {
    const loaded = new Set(list().map((it) => it.id));
    const items = selection.ids().some((id) => !loaded.has(id)) ? await allMatching() : list();
    return items.filter((it) => selection.has(it.id));
  }

  // A job's final status (polled)
  async function finishedJob(jobId) {
    for (;;) {
      const job = await (await fetch("/api/status/" + encodeURIComponent(jobId))).json();
      if (!job.status || job.status !== "running") return job;
      await new Promise((resolve) => setTimeout(resolve, 400));
    }
  }

  // Copies only (never overwrites), so there's nothing to undo.
  async function copySelected({ withoutLocation = false } = {}) {
    const items = (await selectedItems()).filter((it) => !it.missing);
    if (!items.length) return;
    const start = state.source && state.source.kind === "folder" ? state.source.path : undefined;
    const dest = await legacy.pickFolder(start);
    if (!dest) return;
    try {
      const res = await fetch("/api/copy_files", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ files: items.map((it) => it.path), dest,
                               ...(withoutLocation ? { without_location: true } : {}) }),
      });
      const started = await res.json();
      if (!res.ok) {
        legacy.showToast(started.error || "Couldn't copy the photos", "danger");
        return;
      }
      legacy.showToast(`Copying ${formatCount(items.length)} photo${items.length === 1 ? "" : "s"}\u2026`, "info");
      const job = await finishedJob(started.job_id);
      const data = job.result || { copied: 0, skipped: [] };
      if (job.status !== "done") {
        legacy.showToast(`Copy ${job.status}: ${formatCount(data.copied)} copied`, "warning");
        return;
      }
      const [text, kind] = copyResultToast(data, dest);
      legacy.showToast(text, kind);
      const shown = state.source && state.source.kind === "folder" && state.source.path;
      if (shown && (dest === shown || dest.startsWith(shown + "/"))) load(state.source, { keepSelection: true });
    } catch (e) {
      legacy.showToast("Couldn't copy the photos", "danger");
    }
  }

  bar.addEventListener("click", (e) => {
    const action = e.target.closest("[data-action]");
    if (!action) return;
    if (action.dataset.action === "copy") copySelected();
    if (action.dataset.action === "copy-noloc") copySelected({ withoutLocation: true });
    else if (action.dataset.action === "all") selectAll();
    else if (action.dataset.action === "none") selection.clear();
    else if (action.dataset.action === "rank") {
      // Rank with AI (ranking.js): the selected photos, 2 to 10
      selectedItems().then((items) => doc.dispatchEvent(new CustomEvent("ps:rank", {
        detail: { paths: items.filter((it) => !it.missing).map((it) => it.path) } })));
    }
    else if (action.dataset.action === "critics") {
      // Three critics (critics.js): the selected photos, 1 to 20 shots
      selectedItems().then((items) => doc.dispatchEvent(new CustomEvent("ps:critics", {
        detail: { paths: items.filter((it) => !it.missing).map((it) => it.path) } })));
    }
    else if (action.dataset.action === "nearly") {
      // One frame I nearly missed (nearly.js): the selected picks, each beside another frame from the same burst
      selectedItems().then((items) => doc.dispatchEvent(new CustomEvent("ps:nearly", {
        detail: { path: legacy.currentFolder(), selection: items.filter((it) => !it.missing).map((it) => it.path) } })));
    }
    else if (action.dataset.action === "invert") {
      allMatching().then((items) => selection.invert(items));
    }
  });

  // ---- Folder, level and refresh ----

  function confirmLeave() {
    const n = selection.size();
    return n <= CONFIRM_OVER || window.confirm(`Clear the selection of ${formatCount(n)} photos?`);
  }

  const hooks = { beforeOpenFolder: null, folderChanged: null, openViewer: null };

  function openFolder(path) {
    if (!confirmLeave()) return;
    if (hooks.beforeOpenFolder) hooks.beforeOpenFolder(path);
    legacy.openFolder(path);
  }

  function showFolder(path) {
    const { thisLevelOnly, showOriginals } = store.get();
    return load({ kind: "folder", path, recursive: !thisLevelOnly, originals: showOriginals });
  }

  // "Show originals (N)": a shoot's reference originals (originals/ beside
  // processed/) are left out until this is ticked. Hidden while there are
  // none below the open folder; N is what ticking it would add.
  let hiddenOriginals = 0;
  function renderOriginals() {
    const on = store.get().showOriginals;
    originals.checked = on;
    originalsCount.textContent = hiddenOriginals ? `(${formatCount(hiddenOriginals)})` : "";
    originalsLabel.hidden = !hiddenOriginals && !on;
  }
  originals.addEventListener("change", () => store.set({ showOriginals: originals.checked }));
  store.subscribe(["showOriginals"], () => {
    renderOriginals();
    // a search shown instead follows the switch itself (filterbar.js)
    const source = state.source;
    if (source && source.kind === "folder" && source.path === legacy.currentFolder()) showFolder(source.path);
  });
  doc.addEventListener("ps:summary", (e) => {
    const summary = e.detail.summary;
    // with the originals shown the summary counts them in, and none as hidden: keep the last count
    if (!summary) hiddenOriginals = 0;
    else if (summary.originals > 0 || !store.get().showOriginals) hiddenOriginals = summary.originals || 0;
    renderOriginals();
  });
  renderOriginals();

  thisLevel.checked = store.get().thisLevelOnly;
  thisLevel.addEventListener("change", () => store.set({ thisLevelOnly: thisLevel.checked }));
  store.subscribe(["thisLevelOnly"], () => {
    thisLevel.checked = store.get().thisLevelOnly;
    if (state.source && state.source.kind === "folder") showFolder(state.source.path);
  });

  doc.addEventListener("ps:folder", (e) => {
    const path = e.detail.path;
    if (!path) {
      generation += 1;
      selection.clear();
      state = { source: null, items: [], total: 0, page: 0, hasMore: false, loading: false, active: -1, all: null };
      listbox.textContent = "";
      footer.textContent = "";
      renderCount();
      return;
    }
    if (state.source && state.source.kind === "folder" && state.source.path === path) return;
    if (selection.size() > CONFIRM_OVER) {
      legacy.showToast(`Cleared the selection of ${formatCount(selection.size())} photos`, "info");
    }
    blurScores.clear();
    // an active search follows the new folder instead (filterbar.js)
    if (hooks.folderChanged && hooks.folderChanged(path, e.detail)) return;
    showFolder(path);
  });

  // Whether a run in ``folders`` may have changed what's on screen
  function shows(folders) {
    const source = state.source;
    if (!source) return false;
    if (source.kind !== "folder" || !folders.length) return true;
    const near = (a, b) => a === b || a.startsWith(b + "/") || b.startsWith(a + "/");
    return folders.some((f) => near(f, source.path));
  }

  function refresh() {
    blurScores.clear();
    if (state.source) load(state.source, { keepSelection: true });
    doc.dispatchEvent(new CustomEvent("ps:content-changed"));
  }

  // After a run: reload what's shown (keeping the selection, which follows
  // the run's renames) only if the run touched it
  doc.addEventListener("ps:job-finished", (e) => {
    if (e.detail.preview || !shows(e.detail.folders || [])) return;
    if ((e.detail.renamed || []).length && selection.size()) {
      selection.replace(mapThroughRenames(selection.ids(), e.detail.renamed));
    }
    refresh();
  });
  doc.addEventListener("ps:grid-refresh", refresh);

  return {
    load,
    refresh,
    shows,
    selection,
    confirmLeave,
    showQuery: (body, { library = false, onResult } = {}) => load({ kind: "query", body, library, onResult }),
    showItems: (items, { library = false } = {}) => load({ kind: "items", items, library }),
    hooks,
    showFolder,
    current: () => state.source,
    // The selected photos (all of them, also ones not loaded), in visible order
    selectedItems,
    selectAll,
    // for the viewer
    items: () => state.items,
    total: () => state.total,
    hasMore: () => state.hasMore,
    loadMore,
    focusTile(index) {
      const tile = $("ps-tile-" + index);
      if (!tile) return false;
      setActive(index);
      listbox.focus({ preventScroll: true });
      return true;
    },
  };
}
