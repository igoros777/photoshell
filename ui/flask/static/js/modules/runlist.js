// The Runs tab: consecutive edits (the viewer's and the grid's star presses,
// captions, keywords) in one folder fold into one row, "Edits · N photos",
// that opens to show each edit with its own Log, Changes and Undo.
//
// foldEdits() is pure and unit-tested; app.js renders the rows.

import { formatCount } from "./util.js";

// ``runs`` newest first. Two or more edits in a row, in the same folder,
// become {group: true, runs, label}; every other run passes through.
export function foldEdits(runs) {
  const out = [];
  let group = [];
  const flush = () => {
    if (group.length > 1) {
      const photos = group.reduce((n, r) => n + ((r.counts && r.counts.changed) || 0), 0);
      out.push({ group: true, runs: group, label: `Edits \u00b7 ${formatCount(photos)} photo${photos === 1 ? "" : "s"}` });
    } else {
      out.push(...group);
    }
    group = [];
  };
  for (const run of runs) {
    if (run.kind === "edit" && (!group.length || (group[0].folder || "") === (run.folder || ""))) {
      group.push(run);
      continue;
    }
    flush();
    if (run.kind === "edit") group.push(run);
    else out.push(run);
  }
  flush();
  return out;
}
