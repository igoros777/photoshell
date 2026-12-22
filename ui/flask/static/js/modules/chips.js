// Coverage chips: what share of the photos has GPS, a caption, keywords, a
// headline. Each chip filters to the photos that lack it (its token) and
// names the step that fills it in. Pure: unit-tested.

import { formatCount } from "./util.js";

const FIELDS = [
  { key: "gps", name: "GPS", token: "!gps", step: "enable_gps_gap_fill", action: "Fill GPS" },
  { key: "caption", name: "Caption", token: "!caption", step: "enable_annotate_desc", action: "Annotate" },
  { key: "keywords", name: "Keywords", token: "!keywords", step: "enable_annotate_kw", action: "Annotate" },
  { key: "headline", name: "Headline", token: "!headline", step: "enable_annotate_hl", action: "Annotate" },
];

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function chipsFromSummary(summary) {
  if (!summary || !summary.total) return [];
  const total = summary.total;
  const chips = FIELDS.map(({ key, name, token, step, action }) => {
    const count = summary[key] || 0;
    return { key, label: `${name} ${formatCount(count)}/${formatCount(total)}`, count, total, token, step, action };
  });
  // Stars: filters to the rated photos; no step fills them in
  if (summary.rated !== undefined) {
    const count = summary.rated || 0;
    chips.push({ key: "rating", label: `Rated ${formatCount(count)}/${formatCount(total)}`, count, total,
                 token: "has:rating", step: null, action: null });
  }
  return chips;
}

function day(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return { y, label: `${MONTHS[m - 1]} ${d}` };
}

// "Jun 1 – Jun 9, 2025", "Jun 30, 2013 – Jul 16, 2021", "Jun 1, 2025"
export function dateRangeLabel(min, max) {
  if (!min || !max) return "";
  const a = day(min);
  const b = day(max);
  if (min === max) return `${a.label}, ${a.y}`;
  if (a.y === b.y) return `${a.label} \u2013 ${b.label}, ${b.y}`;
  return `${a.label}, ${a.y} \u2013 ${b.label}, ${b.y}`;
}

export function camerasLabel(cameras) {
  const names = Object.keys(cameras || {}).sort((x, y) => cameras[y] - cameras[x]);
  const shown = names.slice(0, names.length > 3 ? 2 : 3).map((n) => `${n} (${cameras[n]})`).join(", ");
  return names.length > 3 ? `${shown} +${names.length - 2} more` : shown;
}

// The header's line: photo count, GPS share, date range.
export function headerParts(summary) {
  if (!summary || !summary.total) return ["No photos"];
  const parts = [`${formatCount(summary.total)} photo${summary.total === 1 ? "" : "s"}`,
                 `GPS ${Math.round((100 * (summary.gps || 0)) / summary.total)}%`];
  const dates = dateRangeLabel(summary.date_min, summary.date_max);
  if (dates) parts.push(dates);
  return parts;
}
