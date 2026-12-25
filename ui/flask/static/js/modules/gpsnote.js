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
// selected}, or null when that isn't known. The selection when there is one
// (its loaded tiles' GPS badges; a selection of everything uses the grid's
// counts, as its later photos' badges may not be loaded); otherwise the
// grid's counts (``summary``: the folder summary, {total, gps}). Library
// scope without a selection: null (Run needs one there).
export function gpsCounts({ scope, summary, selection }) {
  const size = (selection && selection.size) || 0;
  if (size) {
    if (summary && summary.total && size >= summary.total) {
      return { missing: summary.total - (summary.gps || 0), total: summary.total, selected: true };
    }
    const missing = (selection.items || []).filter((it) => it && it.badges && it.badges.gps === false).length;
    return { missing, total: size, selected: true };
  }
  if (scope === "library" || !summary || !summary.total) return null;
  return { missing: summary.total - (summary.gps || 0), total: summary.total, selected: false };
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
  const title = `${formatCount(n)} of ${formatCount(counts.total)}${counts.selected ? " selected" : ""} ` +
                `photo${counts.total === 1 ? "" : "s"} ${n === 1 ? "has" : "have"} no GPS`;
  const place = String(fallback || "").trim();
  const body = place && keys.some((k) => FALLBACK_USERS.includes(k))
    ? `They'll get the Location Fallback, \u201c${place}\u201d, as their place.`
    : `${listOf(users.map((s) => s.label))} will run without their place.`;
  return { title, body };
}
