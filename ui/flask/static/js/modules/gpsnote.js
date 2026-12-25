// The GPS note above Run: when the pipeline has a step that uses GPS (the
// Annotate steps read the place Extract Photo Summary works out from it; Geo
// Rename names files by it), no step that fills GPS in, and some of the
// photos the run covers have no GPS. It never stops a run. A GPS step placed
// after a step that uses GPS gets the step-order note instead (app.js's
// ORDER_RULES), so this note only speaks when there's none at all.
//
// gpsCounts() and gpsNote() are pure and unit-tested; initGpsNote() wires
// the page.

import { formatCount } from "./util.js";

export const GPS_STEPS = ["enable_gps_gap_fill", "enable_gps_set_loc", "enable_sync_exif"];
export const GPS_USERS = ["enable_extract_summary", "enable_annotate_desc", "enable_annotate_kw", "enable_annotate_hl",
                          "enable_geo_rename", "enable_gopro"];
// the steps given the Location Fallback (--location) for photos without GPS
const FALLBACK_USERS = ["enable_extract_summary", "enable_geo_rename", "enable_gopro"];

// How many of the photos a run would cover have no GPS: {missing, total,
// selected, unknown}, or null when that isn't known. ``unknown``: photos
// whose GPS isn't known (a catalog that hasn't indexed them yet; selected
// photos past the loaded tiles), so ``missing`` is a lower bound. The
// selection when there is one (the selected tiles' GPS badges; a selection
// of everything uses the grid's counts); otherwise the grid's counts
// (``summary``: the folder summary, {total, gps, indexed?}). Library scope
// without a selection: null (Run needs one there).
export function gpsCounts({ scope, summary, selection }) {
  const size = (selection && selection.size) || 0;
  if (size) {
    if (summary && summary.total && size >= summary.total) return fromSummary(summary, true);
    const known = (selection.items || []).filter((it) => it && it.badges && typeof it.badges.gps === "boolean");
    const missing = known.filter((it) => it.badges.gps === false).length;
    return { missing, total: size, selected: true, unknown: Math.max(0, size - known.length) };
  }
  if (scope === "library" || !summary || !summary.total) return null;
  return fromSummary(summary, false);
}

function fromSummary(summary, selected) {
  // a catalog-backed summary counts GPS among the photos it has indexed
  const counted = typeof summary.indexed === "number" ? Math.min(summary.indexed, summary.total) : summary.total;
  return { missing: Math.max(0, counted - (summary.gps || 0)), total: summary.total, selected,
           unknown: summary.total - counted };
}

function listOf(labels) {
  if (labels.length < 2) return labels.join("");
  return `${labels.slice(0, -1).join(", ")} and ${labels[labels.length - 1]}`;
}

// What the note says ({title, body}), or null for no note. ``steps``: the
// pipeline's steps in run order ([{key, label}]); ``fallback``: the Location
// Fallback text.
export function gpsNote({ steps, counts, fallback = "" }) {
  if (!counts || counts.missing <= 0) return null;
  const keys = steps.map((s) => s.key);
  if (keys.some((k) => GPS_STEPS.includes(k))) return null;
  const users = steps.filter((s) => GPS_USERS.includes(s.key));
  if (!users.length) return null;
  const n = counts.missing;
  const title = `${counts.unknown > 0 ? "At least " : ""}${formatCount(n)} of ${formatCount(counts.total)}` +
                `${counts.selected ? " selected" : ""} photo${counts.total === 1 ? "" : "s"} ${n === 1 ? "has" : "have"} no GPS`;
  // the steps given the fallback use it; the Annotate steps get it through Extract Photo Summary's text
  const place = String(fallback || "").trim();
  const given = users.filter((s) => FALLBACK_USERS.includes(s.key));
  const others = users.filter((s) => !FALLBACK_USERS.includes(s.key));
  const labels = (list) => listOf(list.map((s) => s.label));
  let body = `${labels(users)} will run without their place.`;
  if (place && given.length && (keys.includes("enable_extract_summary") || !others.length)) {
    body = `They'll get the Location Fallback, \u201c${place}\u201d, as their place.`;
  } else if (place && given.length) {
    body = `${labels(others)} will run without their place; ${labels(given)} will use the Location Fallback, \u201c${place}\u201d.`;
  }
  return { title, body };
}

// The note above Run. Listens to what the other parts of the page announce:
// the steps (ps:steps), the grid's counts (ps:summary), the selection
// (ps:selection), another folder (ps:folder), and the Location Fallback as
// it's typed. "×" hides it until the steps or the folder change.
export function initGpsNote({ store, legacy, grid, showWithout, doc = document }) {
  const $ = (id) => doc.getElementById(id);
  const box = $("ps-gps-note");
  const title = $("ps-gps-note-title");
  const body = $("ps-gps-note-body");
  const fallback = $("location_override");
  const showButton = $("ps-gps-note-show");

  let summary = null;                         // the open folder's counts; null until they arrive
  let selection = { size: 0, items: [] };
  let selectionRequest = 0;
  let dismissed = null;                       // the steps (and folder) the note was hidden for

  const ticked = () => (legacy.steps() || []).filter((s) => s.checked).sort((a, b) => a.position - b.position);
  const situation = () => [legacy.currentFolder() || "", ...ticked().map((s) => s.key)].join("\n");

  function render() {
    const note = gpsNote({ steps: ticked(), counts: gpsCounts({ scope: store.get().scope, summary, selection }),
                           fallback: fallback ? fallback.value : "" });
    box.hidden = !note || situation() === dismissed;
    // (it runs a search, which clears the selection the note is counting)
    showButton.hidden = selection.size > 0;
    if (note) {
      title.textContent = note.title;
      body.textContent = note.body;
    }
  }

  // the selected photos' GPS badges (not needed when everything is selected: the grid's counts say it)
  async function readSelection() {
    const mine = ++selectionRequest;
    const size = grid.selection.size();
    let items = [];
    if (size && !(summary && summary.total && size >= summary.total)) {
      try {
        items = await grid.selectedItems();
      } catch (e) {
        items = [];
      }
      // past the loaded pages selectedItems() has no badges: the loaded tiles have them
      const loaded = new Map((grid.items ? grid.items() || [] : []).map((it) => [it.id, it]));
      items = items.map((it) => (it && it.badges && typeof it.badges.gps === "boolean" ? it : loaded.get(it && it.id) || it));
    }
    if (mine !== selectionRequest) return;
    selection = { size, items };
    render();
  }

  $("ps-gps-note-add").addEventListener("click", () => {
    if (!legacy.enableStep("enable_gps_gap_fill")) {
      legacy.showToast("GPS Gap Fill can't be turned on with the steps already ticked", "warning");
    }
  });
  showButton.addEventListener("click", () => showWithout("!gps"));
  $("ps-gps-note-close").addEventListener("click", () => {
    dismissed = situation();
    render();
  });
  if (fallback) fallback.addEventListener("input", render);

  doc.addEventListener("ps:steps", render);
  doc.addEventListener("ps:summary", (e) => {
    // only a count for the scope shown now (not a late one from before a switch)
    if (!e.detail || e.detail.scope !== store.get().scope) return;
    summary = e.detail.summary || null;
    // GPS written (a run, the map): the selected tiles' badges have changed too
    if (grid.selection.size()) readSelection();
    else render();
  });
  doc.addEventListener("ps:selection", readSelection);
  doc.addEventListener("ps:folder", () => {
    summary = null;
    dismissed = null;
    render();
  });
  // the grid counts again for another scope or options: until then, no count
  store.subscribe(["scope", "thisLevelOnly", "showOriginals", "library"], () => {
    summary = null;
    render();
  });
  render();
  return { render };
}
