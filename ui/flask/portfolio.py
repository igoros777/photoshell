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


# ---------------------------------------------------------------------------
# What a pixel can show (measured locally, free)
# ---------------------------------------------------------------------------

LOCAL_TRAITS = ("saturation", "tonal_range", "shadows", "sharpness_where")
_LAPLACIAN = (0, 1, 0, 1, -4, 1, 0, 1, 0)


def _percentile(hist, total, share):
    seen = 0
    for value, count in enumerate(hist):
        seen += count
        if seen >= share * total:
            return value
    return len(hist) - 1


def local_traits(jpeg):
    """The traits a pixel can show, from a camera preview's JPEG bytes: saturation (mean HSV S: low < 0.25 ≤ medium
    < 0.45 ≤ high), tonal range (luminance 98th − 2nd percentile: narrow < 120 ≤ wide), shadows (share of pixels
    darker than 16: crushed ≥ 5%, else open) and where the sharpness is (the Laplacian's variance in a 3×3 grid:
    even when the sharpest cell is under twice the softest, else center or edge)."""
    import io
    from PIL import Image, ImageFilter, ImageStat
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    sat = ImageStat.Stat(img.convert("HSV").getchannel("S")).mean[0] / 255.0
    gray = img.convert("L")
    hist = gray.histogram()
    total = gray.width * gray.height
    spread = _percentile(hist, total, 0.98) - _percentile(hist, total, 0.02)
    dark = sum(hist[:16]) / total
    edges = gray.filter(ImageFilter.Kernel((3, 3), _LAPLACIAN, scale=1, offset=128))
    w, h = edges.size
    cells = []
    for row in range(3):
        for col in range(3):
            box = (col * w // 3, row * h // 3, (col + 1) * w // 3, (row + 1) * h // 3)
            cells.append(ImageStat.Stat(edges.crop(box)).var[0])
    sharpest = max(range(9), key=lambda i: cells[i])
    even = cells[sharpest] < 2 * (min(cells) + 1e-6)
    return {"saturation": "low" if sat < 0.25 else ("medium" if sat < 0.45 else "high"),
            "tonal_range": "narrow" if spread < 120 else "wide",
            "shadows": "crushed" if dark >= 0.05 else "open",
            "sharpness_where": "even" if even else ("center" if sharpest == 4 else "edge")}


# ---------------------------------------------------------------------------
# What has to be seen (one look by an inexpensive model per burst, blind)
# ---------------------------------------------------------------------------

SEEN = {
    "horizon": ["none", "upper_third", "middle", "lower_third"],
    "subject_scale": ["no_clear_subject", "small", "medium", "large", "fills_frame"],
    "foreground_anchor": [True, False],
    "weather": ["clear", "partly_cloudy", "overcast", "fog_mist", "rain_snow", "storm", "night", "indoors"],
    "people": ["none", "incidental", "prominent"],
    "negative_space": ["little", "some", "much"],
    "symmetry": ["symmetric", "balanced", "asymmetric"],
}
SEEN_EDGE = 768


def seen_prompt():
    """The look's text: what to describe, and the values to choose from. Nothing about the photo itself."""
    lines = ["Describe what this photograph shows, as it is. Choose one value for each field; judge only what's "
             "visible.", ""]
    for trait, values in SEEN.items():
        shown = ", ".join("true" if v is True else "false" if v is False else v for v in values)
        lines.append("- %s: %s" % (trait, shown))
    return "\n".join(lines)


def seen_schema():
    props = {}
    for trait, values in SEEN.items():
        props[trait] = {"type": "boolean"} if values == [True, False] else {"type": "string", "enum": list(values)}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def validate_seen(obj):
    """The look's answer, every field one of its values; critics.InvalidAnswer otherwise."""
    import critics
    if not isinstance(obj, dict):
        raise critics.InvalidAnswer("the answer isn't an object")
    out = {}
    for trait, values in SEEN.items():
        value = obj.get(trait)
        if isinstance(value, bool) != (values == [True, False]) or value not in values:
            raise critics.InvalidAnswer("%s: %s isn't one of its values" % (trait, str(value)[:40]))
        out[trait] = value
    return out
