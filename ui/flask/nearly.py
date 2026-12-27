"""One frame I nearly missed: the pure core.

For each of a shoot's picks, PhotoShell puts a visually different frame from the same burst (or nearby) beside it, at
equal size, sides random, nothing saying which is the pick. The photographer votes which works better for a chosen
use, and why; only then are the pick and the three critics' reviews revealed. Over many rounds the tally shows whether
the usual pick wins on its merits or out of habit.

This module holds what doesn't talk to a provider or keep anything: a shoot's picks (its finished edits, five stars
and flags), the bursts, the challenger shortlist, the chooser's prompt and contract. nearly_run.py runs sessions,
nearly_store.py keeps them.
"""

import os
import re

import copies
import critics_shots
import cull

MERGE_TOKENS = {"pano", "panorama", "hdr"}


def merge_marked(path):
    """Whether an export's name says it was made from several frames (a panorama or an HDR merge)."""
    stem = os.path.splitext(os.path.basename(path))[0].casefold()
    return any(token in MERGE_TOKENS for token in re.split(r"[_\-. ]+", stem))


def _norm(path):
    return os.path.normpath(os.path.abspath(path))


def picks_of(shoot, selection=None, library=None):
    """The shoot's picks: the originals with a finished edit (a full export under processed/, its original found by
    critics_shots.camera_preview_of), plus those with five stars or the P flag. ``selection`` (paths, exports or
    originals) keeps only the picks it names. {"picks": [{"show", "files", "export", "key"}], "skipped":
    [{"show", "reason"}]} — a pick made from several frames, or an export whose original isn't found, is skipped."""
    import listing
    chosen = None if selection is None else {_norm(p) for p in selection}
    picks, skipped = {}, []

    def wanted(paths):
        return chosen is None or any(_norm(p) in chosen for p in paths if p)

    def add(original, export):
        shot, = critics_shots.shots_for([original])
        if shot["show"] not in picks:
            picks[shot["show"]] = {"show": shot["show"], "files": shot["files"], "export": export, "key": shot["key"]}
        elif export and not picks[shot["show"]]["export"]:
            picks[shot["show"]]["export"] = export

    processed = os.path.join(shoot, "processed")
    indexes = {}
    exports = [f for f in critics_shots._tree(processed) if copies.is_full_export(f, indexes)] \
        if os.path.isdir(processed) else []
    for export in exports:
        original = None if merge_marked(export) else critics_shots.camera_preview_of(export)
        partners = critics_shots._partners(original) if original else []
        if not wanted([export, original] + partners):
            continue
        if merge_marked(export):
            skipped.append({"show": export, "reason": "made from several frames"})
        elif original is None:
            skipped.append({"show": export, "reason": "original not found"})
        else:
            add(original, export)

    originals = os.path.join(shoot, "originals")
    if os.path.isdir(originals):
        items = listing.list_media(originals, True, "photos", include_originals=True)
        by_path = {i["path"]: i for i in items}
        shown = [dict(by_path[s["show"]]) for s in cull.pair_shots([i["path"] for i in items])]
        try:
            listing.add_badges(shown, library)
        except Exception:                 # noqa: BLE001 - exiftool failed: stars and flags can't be read
            shown = []
        for item in shown:
            badges = item.get("badges") or {}
            if (badges.get("rating") == 5 or badges.get("pick") is True) and wanted(
                    [item["path"]] + critics_shots._partners(item["path"])):
                add(item["path"], None)
    return {"picks": list(picks.values()), "skipped": skipped}
