// The Map view: markers for the grid's photos with GPS (what the grid shows:
// the open folder and below, or the search), a "No GPS (N)" tray of the
// ones without, and geotagging by hand: drag tray photos (or the selection)
// onto the map, drag a marker to move it, or "Place selected photos…" and
// pick a point with a click or Enter. Every placement is one Edit metadata
// run through the page's edit queue (a full export's copies get the same
// position in the same run), so it waits behind a running step and can be
// undone like any edit.
//
// placementTargets(), roundCoord(), colorFor() and sourceFor() are pure and
// unit-tested; initMap() needs Leaflet (window.L) and the page.

import { escapeHtml, formatCount } from "./util.js";

export const CAMERA_COLORS = ["#d4845e", "#e09570", "#c9a227", "#6b9b6b", "#7ba3c9",
                              "#b07bc9", "#c97b8e", "#8bc97b", "#c9b07b", "#7bc9c2"];
const DRAG_TYPE = "application/x-photoshell-paths";

// What a drop places: the dragged photo alone, or, when it is part of the
// selection, the selected photos that have no GPS (in the selection's order).
export function placementTargets({ dragged, selectedIds, noGpsIds }) {
  if (!selectedIds.includes(dragged)) return [dragged];
  const without = new Set(noGpsIds);
  const targets = selectedIds.filter((id) => without.has(id));
  return targets.length ? targets : [dragged];
}

// Six decimals: about 0.1 m, more than any camera's GPS is worth.
// The ps:edited detail of a placement: its copies were written too, so the
// grid refreshes their tiles as well
export function placementDetail(paths, result, gps) {
  return { paths, change: result && result.ok ? { gps } : null, copies: true };
}

export function roundCoord(x) {
  return Math.round(x * 1e6) / 1e6 + 0;          // (+ 0 turns -0 into 0)
}

// A camera's marker colour: the same model always gets the same colour.
export function colorFor(model, palette = CAMERA_COLORS) {
  const name = model || "Unknown";
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
  return palette[h % palette.length];
}

// What dragging a marker moves: a copy's full export (which takes all its copies
// along) when the open folder ``root`` holds it, else the photo itself.
export function dragTarget(point, root) {
  const base = String(root || "").replace(/\/+$/, "") + "/";
  return point.export && point.export.startsWith(base) ? point.export : point.path;
}

// The /api/map_points source for what the grid shows (grid.current()).
export function sourceFor(current) {
  if (!current) return null;
  if (current.kind === "folder") return { kind: "folder", path: current.path, recursive: !!current.recursive };
  if (current.kind === "query") return { kind: "query", body: current.body };
  if (current.kind === "items") return { kind: "paths", paths: current.items.map((it) => it.path) };
  return null;
}

function formatDate(value) {
  const m = /^(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2})/.exec(String(value || ""));
  return m ? `${m[1]}-${m[2]}-${m[3]} ${m[4]}:${m[5]}` : "";
}

function thumb(path, size) {
  return `/api/thumbnail?path=${encodeURIComponent(path)}&size=${size}`;
}

const plural = (n) => `${formatCount(n)} photo${n === 1 ? "" : "s"}`;
// "the photo was" / "the 3 photos were"
const theyWere = (n) => (n === 1 ? "the photo was" : `the ${plural(n)} were`);

export function initMap({ store, legacy, grid, edits, doc = document, L = window.L }) {
  const $ = (id) => doc.getElementById(id);
  const view = $("map-view");
  const container = $("map-container");
  const banner = $("map-coverage-banner");
  const badge = $("map-count-badge");
  const tray = $("ps-map-tray");
  const trayHeading = $("ps-map-tray-heading");
  const trayList = $("ps-map-tray-list");
  const placeButton = $("ps-map-place");
  const pickHint = $("ps-map-pick-hint");

  let map = null;
  let cluster = null;
  let loadedKey = null;          // what the markers show (the grid's source, as sent)
  let stale = true;
  let request = 0;
  let noGps = [];                // tray photos: [{path, name, folder}]
  let picking = null;            // the photos "Place selected photos…" will place

  const visible = () => view.style.display !== "none";

  function ensureMap() {
    if (map) return;
    container.classList.toggle("ps-darken-tiles", !!(window.PS_CONFIG && window.PS_CONFIG.darkenTiles));
    map = L.map(container).setView([20, 0], 2);
    // Tile source comes from the server (PHOTOSHELL_TILE_URL)
    L.tileLayer(window.PS_CONFIG.tileUrl, { attribution: window.PS_CONFIG.tileAttribution, maxZoom: 19 }).addTo(map);
    cluster = L.markerClusterGroup();
    map.addLayer(cluster);
    // Clicking a cluster selects its photos in the grid (and zooms in, as before)
    cluster.on("clusterclick", (e) => {
      const paths = e.layer.getAllChildMarkers().map((m) => m.options.psPath);
      grid.selection.replace(paths);
      legacy.showToast(`Selected ${plural(paths.length)}`, "info");
    });
    map.on("click", (e) => {
      if (picking) place(picking, e.latlng);
    });
  }

  function request_body(source) {
    const { library, showOriginals } = store.get();
    return { source, library: library || undefined, include_originals: showOriginals || undefined };
  }

  async function load({ fit = true } = {}) {
    const source = sourceFor(grid.current());
    if (!source) {
      banner.textContent = "Open a folder to see its photos on the map.";
      return;
    }
    ensureMap();
    const body = request_body(source);
    const key = JSON.stringify(body);
    fit = fit && key !== loadedKey;
    loadedKey = key;
    stale = false;
    const mine = ++request;
    banner.textContent = "Loading GPS data\u2026";
    let data;
    try {
      const res = await fetch("/api/map_points", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      data = await res.json();
      if (!res.ok) throw new Error(data.error || "Couldn't load the map");
    } catch (e) {
      if (mine === request) banner.textContent = e.message || "Couldn't load the map";
      return;
    }
    if (mine !== request) return;
    render(data, fit);
  }

  function render(data, fit) {
    const n = data.points.length;
    banner.textContent = `${formatCount(n)} of ${plural(data.total)} have GPS coordinates` +
      (data.truncated ? ` (showing the first ${formatCount(n)})` : "");
    badge.textContent = formatCount(n);
    badge.style.display = n ? "inline" : "none";
    cluster.clearLayers();
    const bounds = [];
    for (const p of data.points) {
      const icon = L.divIcon({
        className: "ps-map-marker",
        html: `<div class="ps-map-dot" style="background:${colorFor(p.model)}"></div>`,
        iconSize: [12, 12], iconAnchor: [6, 6],
      });
      const marker = L.marker([p.lat, p.lon], { icon, draggable: true, psPath: p.path,
                                                title: p.name, alt: p.name, keyboard: true });
      marker.bindPopup(`<div class="ps-map-tooltip"><img src="${thumb(p.path, 120)}" alt="">` +
        `<div class="ps-map-tooltip-name">${escapeHtml(p.name)}</div>` +
        (p.date ? `<div class="ps-map-tooltip-meta">${escapeHtml(formatDate(p.date))}</div>` : "") +
        (p.model ? `<div class="ps-map-tooltip-meta">${escapeHtml(p.model)}</div>` : "") +
        `<div class="ps-map-tooltip-meta">Drag the marker to move it</div></div>`,
        { maxWidth: 160, className: "ps-map-popup" });
      // dragging a marker moves that photo (and its copies; a copy's marker moves its full export)
      marker.on("dragend", () => {
        const { scope, library } = store.get();
        place([dragTarget(p, scope === "library" ? library : legacy.currentFolder())], marker.getLatLng(), { moved: p.name });
      });
      cluster.addLayer(marker);
      bounds.push([p.lat, p.lon]);
    }
    if (fit && bounds.length) map.fitBounds(bounds, { padding: [30, 30], maxZoom: 16 });
    noGps = data.no_gps;
    renderTray();
  }

  function renderTray() {
    trayHeading.textContent = `No GPS (${formatCount(noGps.length)})`;
    tray.hidden = false;
    trayList.textContent = "";
    if (!noGps.length) {
      const li = doc.createElement("li");
      li.className = "ps-map-tray-empty";
      li.textContent = "Every photo here has a position.";
      trayList.appendChild(li);
      return;
    }
    const frag = doc.createDocumentFragment();
    for (const item of noGps) {
      const li = doc.createElement("li");
      li.className = "ps-map-tray-item";
      li.draggable = true;
      li.dataset.path = item.path;
      li.title = (item.folder ? item.folder + "/" : "") + item.name + " \u2014 drag onto the map";
      li.classList.toggle("ps-selected", grid.selection.has(item.path));
      li.innerHTML = `<img alt="" loading="lazy" src="${thumb(item.path, 96)}"><span>${escapeHtml(item.name)}</span>`;
      frag.appendChild(li);
    }
    trayList.appendChild(frag);
  }

  // ---- Dragging tray photos onto the map ----

  trayList.addEventListener("dragstart", (e) => {
    const li = e.target.closest(".ps-map-tray-item");
    if (!li) return;
    const paths = placementTargets({ dragged: li.dataset.path, selectedIds: grid.selection.ids(),
                                     noGpsIds: noGps.map((it) => it.path) });
    e.dataTransfer.setData(DRAG_TYPE, JSON.stringify(paths));
    e.dataTransfer.setData("text/plain", paths.length === 1 ? li.dataset.path : `${paths.length} photos`);
    e.dataTransfer.effectAllowed = "copy";
    // the drag label says how many photos land
    const label = doc.createElement("div");
    label.className = "ps-map-drag-label";
    label.textContent = paths.length === 1 ? `Place ${li.querySelector("span").textContent}` : `Place ${plural(paths.length)}`;
    doc.body.appendChild(label);
    if (e.dataTransfer.setDragImage) e.dataTransfer.setDragImage(label, 10, 10);
    setTimeout(() => label.remove(), 0);
  });
  // a click selects the photo in the grid (Ctrl/Cmd adds it), so a group can be dragged
  trayList.addEventListener("click", (e) => {
    const li = e.target.closest(".ps-map-tray-item");
    if (!li) return;
    const path = li.dataset.path;
    if (e.ctrlKey || e.metaKey) {
      const ids = new Set(grid.selection.ids());
      if (ids.has(path)) ids.delete(path);
      else ids.add(path);
      grid.selection.replace([...ids]);
    } else {
      grid.selection.replace([path]);
    }
  });
  container.addEventListener("dragover", (e) => {
    if (![...e.dataTransfer.types].includes(DRAG_TYPE)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
    container.classList.add("ps-map-drop");
  });
  container.addEventListener("dragleave", () => container.classList.remove("ps-map-drop"));
  container.addEventListener("drop", (e) => {
    container.classList.remove("ps-map-drop");
    const raw = e.dataTransfer.getData(DRAG_TYPE);
    if (!raw || !map) return;
    e.preventDefault();
    const rect = container.getBoundingClientRect();
    const latlng = map.containerPointToLatLng(L.point(e.clientX - rect.left, e.clientY - rect.top));
    place(JSON.parse(raw), latlng);
  });

  // ---- "Place selected photos…": pick a point (click, or Enter for the centre) ----

  function renderPlaceButton() {
    const n = grid.selection.size();
    placeButton.disabled = !n;
    placeButton.title = n ? `Pick the point on the map where ${theyWere(n)} taken`
                          : "Select photos in the grid (or the tray) first";
    trayList.querySelectorAll(".ps-map-tray-item").forEach((li) =>
      li.classList.toggle("ps-selected", grid.selection.has(li.dataset.path)));
  }
  doc.addEventListener("ps:selection", renderPlaceButton);

  function startPicking(paths) {
    picking = paths;
    container.classList.add("ps-map-picking");
    pickHint.hidden = false;
    pickHint.textContent = `Click where ${theyWere(paths.length)} taken \u00b7 Enter: the centre \u00b7 Esc: cancel`;
    container.focus();
  }

  function stopPicking() {
    picking = null;
    container.classList.remove("ps-map-picking");
    pickHint.hidden = true;
  }

  placeButton.addEventListener("click", async () => {
    const items = (await grid.selectedItems()).filter((it) => !it.missing);
    if (!items.length || !map) return;
    startPicking(items.map((it) => it.path));
  });
  // ahead of the grid's own Esc (which would clear the selection)
  doc.defaultView.addEventListener("keydown", (e) => {
    if (!picking || !visible()) return;
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopImmediatePropagation();
      stopPicking();
    } else if (e.key === "Enter" && (e.target === container || container.contains(e.target))) {
      e.preventDefault();
      e.stopImmediatePropagation();
      place(picking, map.getCenter());
    }
  }, true);

  // ---- Placing: one edit through the queue; copies follow ----

  async function place(paths, latlng, { moved = null } = {}) {
    stopPicking();
    const at = latlng.wrap ? latlng.wrap() : latlng;
    const gps = [roundCoord(at.lat), roundCoord(at.lng)];
    const { scope, library, showOriginals } = store.get();
    const root = scope === "library" ? library : legacy.currentFolder();
    if (!root) return;
    const what = moved || plural(paths.length);
    legacy.showToast(`${moved ? "Moving" : "Placing"} ${what}\u2026`, "info");
    const result = await edits.push({ kind: "fields", paths, fields: { gps }, root, library: library || "",
                                      withCopies: true, includeOriginals: showOriginals });
    doc.dispatchEvent(new CustomEvent("ps:edited", { detail: placementDetail(paths, result, gps) }));
    if (!result.ok) {
      legacy.showToast(result.error || "Couldn't place the photos", "danger");
      return;
    }
    const undo = { label: "Undo", onClick: () => undoPlacement(result, paths, library) };
    legacy.showToast(result.warning || `${moved ? "Moved" : "Placed"} ${what}`, result.warning ? "warning" : "success", undo);
    legacy.refreshRuns();
  }

  async function undoPlacement(result, paths, library) {
    const reply = await edits.push({ kind: "undo", runId: result.runId, dir: result.dir, library: library || "", paths });
    doc.dispatchEvent(new CustomEvent("ps:edited", { detail: { paths, change: null, copies: true } }));
    legacy.showToast(reply.ok ? "Placement undone" : reply.error || "Couldn't undo", reply.ok ? "success" : "danger");
    legacy.refreshRuns();
  }

  // ---- Following the grid ----

  function sourceChanged() {
    const source = sourceFor(grid.current());
    const key = source ? JSON.stringify(request_body(source)) : null;
    if (key !== loadedKey) stale = true;
    if (stale && visible()) load();
  }
  doc.addEventListener("ps:view", (e) => {
    if (e.detail.view !== "map") {
      stopPicking();
      return;
    }
    ensureMap();
    map.invalidateSize();
    renderPlaceButton();
    if (stale || loadedKey === null) load();
    else sourceChanged();
  });
  doc.addEventListener("ps:grid-rendered", sourceChanged);
  doc.addEventListener("ps:folder", () => {
    loadedKey = null;
    stale = true;
  });
  // photos edited (stars, captions, positions) or a run finished: read the positions again
  let editedTimer = null;
  const later = () => {
    stale = true;
    clearTimeout(editedTimer);
    editedTimer = setTimeout(() => { if (visible()) load({ fit: false }); }, 800);
  };
  doc.addEventListener("ps:edited", later);
  doc.addEventListener("ps:content-changed", later);
  store.subscribe(["showOriginals", "library"], () => { stale = true; });
  // a placement queued behind a run in its folder says so until it lands
  doc.addEventListener("ps:edit-state", (e) => {
    const { state, edit } = e.detail || {};
    if (state === "waiting" && edit && edit.fields && "gps" in edit.fields) {
      banner.textContent = `Waiting for the run in this folder to finish, then placing ${plural(edit.paths.length)}\u2026`;
    }
  });
  renderPlaceButton();

  // (leaflet(): the map and its marker layer, for debugging)
  return { load, isPicking: () => !!picking, leaflet: () => ({ map, cluster }) };
}
