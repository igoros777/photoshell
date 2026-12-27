"""The portfolio review: the pure core.

Across several shoots, what the photographer keeps (a finished edit, five stars or a flag) against what they shot,
counting a burst once: the traits a pixel can show (measured locally) and those that have to be seen (one look by an
inexpensive model per burst), compared within each shoot with counts and denominators; up to twenty frames worth
another look; one field exercise from the clearest habit. Nothing here talks to a provider or keeps anything:
portfolio_run.py runs a review, portfolio_store.py keeps it. A frame that wasn't exported is "not exported" — never
"rejected".
"""

import os

import cull
import nearly


def _is_shoot(folder):
    return os.path.isdir(os.path.join(folder, "originals")) and os.path.isdir(os.path.join(folder, "processed"))


def shoots_under(folder):
    """The shoots a review covers: ``folder`` itself when it's a shoot, else its direct subfolders that are."""
    folder = os.path.normpath(folder)
    if _is_shoot(folder):
        return [folder]
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [os.path.join(folder, n) for n in names
            if not n.startswith(".") and _is_shoot(os.path.join(folder, n))]


def scenes(shots, gap, bits):
    """The Cull's scenes (scenes.js scenesByTime): consecutive shots, in capture order, at most ``gap`` seconds apart
    and looking alike (hashes at most ``bits`` apart). A shot without a time is a scene of its own; one without a hash
    splits by time only."""
    out, prev = [], None
    for shot in shots:
        apart = (prev is None or shot.get("time") is None or prev.get("time") is None
                 or shot["time"] - prev["time"] > gap
                 or (shot.get("hash") and prev.get("hash") and cull.hamming(prev["hash"], shot["hash"]) > bits))
        if apart:
            out.append([])
        out[-1].append(shot)
        prev = shot
    return out


def _camera_groups(base):
    """{camera folder (the Cull's): [its listed photos]} below ``base``."""
    import listing
    groups = {}
    if not os.path.isdir(base):
        return groups
    for item in listing.list_media(base, True, "photos", include_originals=True):
        groups.setdefault(cull.cull_folder(os.path.dirname(item["path"])), []).append(item)
    return groups


def bursts_of(shoot, gap=5, bits=10, include_rejects=False, library=None):
    """The shoot's bursts, each counted once: [{"shoot", "folder", "frames", "rep", "kept", "rejects", "sharpness",
    "time", "hash"}]. A burst is kept when any of its frames is a pick (nearly.picks_of); its representative is the
    first kept frame, else the sharpest. Frames moved to ``_rejects/`` only with ``include_rejects``. The Cull's
    scores are read, never made, here."""
    picks = {p["show"] for p in nearly.picks_of(shoot, None, library)["picks"]}
    sources = [(os.path.join(shoot, "originals"), False)]
    if include_rejects:
        sources.append((os.path.join(shoot, "_rejects"), True))
    out = []
    for base, rejects in sources:
        for folder, items in sorted(_camera_groups(base).items()):
            shots = cull.shots(folder, items, library)[0]
            for scene in scenes(shots, gap, bits):
                kept = [s for s in scene if s["show"] in picks]
                rep = kept[0] if kept else max(scene, key=lambda s: (s.get("sharpness") is not None,
                                                                      s.get("sharpness") or 0))
                out.append({"shoot": shoot, "folder": folder, "frames": [s["show"] for s in scene],
                            "rep": rep["show"], "kept": bool(kept), "rejects": rejects,
                            "sharpness": rep.get("sharpness"), "time": rep.get("time"), "hash": rep.get("hash")})
    return out
