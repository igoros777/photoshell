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
    return any(token.rstrip("0123456789") in MERGE_TOKENS for token in re.split(r"[_\-. ]+", stem))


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
    indexes, found = {}, {}             # (found: the shoot's originals/ walked once for all its exports)
    exports = [f for f in critics_shots._tree(processed) if copies.is_full_export(f, indexes)] \
        if os.path.isdir(processed) else []
    critics_shots.warm([e for e in exports if not merge_marked(e)], found)
    for export in exports:
        original = None if merge_marked(export) else critics_shots.camera_preview_of(export, found)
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


# ---------------------------------------------------------------------------
# Bursts and the challenger shortlist (local, free, deterministic)
# ---------------------------------------------------------------------------

SHORTLIST_MAX = 6
WIDEN_BELOW = 3
WINDOW = 600                  # seconds either side of the pick when its burst is thin
NEVER_FROM = {"_rejects", "panoramas"}


def bursts(shots, gap):
    """Consecutive shots (in capture order) at most ``gap`` seconds apart: time only (the Cull's scenes also split on
    look, which would leave a pick only its near-duplicates). A shot without a time is a burst of its own."""
    out, prev = [], None
    for shot in shots:
        if prev is None or shot.get("time") is None or prev.get("time") is None or shot["time"] - prev["time"] > gap:
            out.append([])
        out[-1].append(shot)
        prev = shot
    return out


def _floor(values):
    """The 25th percentile (nearest rank) of ``values``: below it a frame is clearly soft for its neighbours."""
    values = sorted(values)
    if not values:
        return None
    return values[max(0, -(-len(values) // 4) - 1)]


def _outside(path):
    """Whether a frame is under _rejects/ or panoramas/ — below the shoot's originals/ (a library that happens to sit in
    a folder called panoramas isn't); a path without originals/ is looked at whole."""
    parts = [p.casefold() for p in re.split(r"[\\/]+", path) if p]
    if "originals" in parts:
        parts = parts[len(parts) - parts[::-1].index("originals"):]
    return any(part in NEVER_FROM for part in parts)


def shortlist(pick, shots, picks, gap=5, bits=10, window=WINDOW, most=SHORTLIST_MAX, widen_below=WIDEN_BELOW):
    """Up to ``most`` challengers for ``pick`` among ``shots`` (its camera folder's, as cull.shots gives them, in capture
    order): another take of the moment first (its burst, nearest in time), then — when fewer than ``widen_below`` —
    frames within ``window`` seconds; never the pick, another pick (``picks``: shown paths), a reject, a frame under
    _rejects/ or panoramas/, an unscored or unreadable frame, one without a time, a near-duplicate of the pick (hash at
    most ``bits`` apart) or of one already chosen, nor one clearly softer than its neighbours (under the 25th
    percentile of the burst's, or the window's, candidates)."""
    if not pick.get("hash") or pick.get("time") is None:
        return []

    def eligible(s):
        return (s is not pick and s["show"] != pick["show"] and s["show"] not in picks and s.get("rating") != -1
                and not _outside(s["show"]) and s.get("sharpness") is not None and not s.get("error")
                and s.get("time") is not None and s.get("hash") and cull.hamming(pick["hash"], s["hash"]) > bits)

    def nearest(group):
        floor = _floor([s["sharpness"] for s in group])
        kept = [s for s in group if s["sharpness"] >= floor]
        return sorted(kept, key=lambda s: (abs(s["time"] - pick["time"]), s["show"]))

    def different(candidates, out):
        for s in candidates:
            if all(cull.hamming(s["hash"], o["hash"]) > bits for o in out):
                out.append(s)
        return out

    burst = next((b for b in bursts(shots, gap) if any(s["show"] == pick["show"] for s in b)), [pick])
    out = different(nearest([s for s in burst if eligible(s)]), [])
    if len(out) < widen_below:          # (decided after the look-alikes are left out: a burst of them widens)
        in_burst = {s["show"] for s in burst}
        out = different(nearest([s for s in shots if eligible(s) and s["show"] not in in_burst
                                 and abs(s["time"] - pick["time"]) <= window]), out)
    return out[:most]


# ---------------------------------------------------------------------------
# The chooser: one inexpensive critic picks the challenger among the shortlist (never seeing the pick)
# ---------------------------------------------------------------------------

CHOOSER_DEFAULTS = ["cloud:anthropic/claude-haiku-5-5", "cloud:openai/gpt-5.4-mini", "cloud:google/gemini-3.8-flash"]
CHOOSER_EDGE = 768
REASON_CAP = 300
CHOOSER_TASK = ("These pictures are alternatives from one shoot. Which one makes the strongest case for this use? "
                "Judge each on its own merits; ignore what a preview cannot establish.")


def chooser_prompt(texts, n):
    """The chooser's text: the use (as the critics get it), the task, the answer's shape. Nothing about the photos."""
    import critics
    return "\n".join(["The %d pictures above are labelled Picture 1 to Picture %d." % (n, n), "",
                      "The use:", critics._use_line(texts), "", CHOOSER_TASK,
                      "Answer with choice (\"Picture n\") and a one-sentence reason."])


def chooser_schema(n):
    props = {"choice": {"type": "string", "enum": ["Picture %d" % (i + 1) for i in range(n)]},
             "reason": {"type": "string"}}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def validate_choice(obj, n):
    """(index from 0, reason) of the chooser's answer; critics.InvalidAnswer when it names no picture sent."""
    import critics
    if not isinstance(obj, dict):
        raise critics.InvalidAnswer("the answer isn't an object")
    match = re.fullmatch(r"\s*Picture (\d+)\s*", str(obj.get("choice") or ""))
    if not match or not 1 <= int(match.group(1)) <= n:
        raise critics.InvalidAnswer("the answer names no picture that was sent (%s)" % str(obj.get("choice"))[:40])
    reason = obj.get("reason")
    return int(match.group(1)) - 1, (reason.strip()[:REASON_CAP] if isinstance(reason, str) else "")
