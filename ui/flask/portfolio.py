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


# ---------------------------------------------------------------------------
# The pattern: what's kept against what's shot, within shoots
# ---------------------------------------------------------------------------

LOCAL_VALUES = {"saturation": ["low", "medium", "high"], "tonal_range": ["narrow", "wide"],
                "shadows": ["crushed", "open"], "sharpness_where": ["center", "edge", "even"]}
KEPT_RATIO = 1.5
KEPT_MIN = 10
FREQUENT_SHARE = 0.25
FREQUENT_RATIO = 1.1
PAIRS = 3


def _value(traits, rep, trait):
    t = traits.get(rep) or {}
    source = t.get("local") if trait in LOCAL_VALUES else t.get("seen")
    return None if source is None else source.get(trait)


def pattern(bursts, traits, portfolio=None):
    """Per trait value: its share among the bursts shot and among the kept ones (each with its count and
    denominator: the bursts measured for that trait), compared within shoots — the kept count expected if keeping
    ignored the value (Σ over shoots of the shoot's kept bursts × its shot share) and the ratio of the real one to
    it; flagged "kept" (ratio ≥ 1.5 with ≥ 10 kept) or "frequent" (shot share ≥ 25%, ratio ≤ 1.1); up to three
    pairs (a kept burst with the value, the nearest not-exported one of its shoot without it). Shoots with nothing
    kept are listed as not compared and counted in no column. ``portfolio``: [{"seen"}] for a reference column."""
    shoots = []
    for b in bursts:
        if b["shoot"] not in shoots:
            shoots.append(b["shoot"])
    compared = [s for s in shoots if any(b["kept"] for b in bursts if b["shoot"] == s)]
    pool = [b for b in bursts if b["shoot"] in compared]
    rows = []
    values = dict(LOCAL_VALUES, **SEEN)
    for trait, choices in values.items():
        measured = [b for b in pool if _value(traits, b["rep"], trait) is not None]
        for value in choices:
            with_value = [b for b in measured if _value(traits, b["rep"], trait) == value]
            kept_measured = [b for b in measured if b["kept"]]
            kept_with = [b for b in with_value if b["kept"]]
            expected = 0.0
            for s in compared:
                in_shoot = [b for b in measured if b["shoot"] == s]
                if in_shoot:
                    share = sum(1 for b in in_shoot if _value(traits, b["rep"], trait) == value) / len(in_shoot)
                    expected += sum(1 for b in in_shoot if b["kept"]) * share
            ratio = round(len(kept_with) / expected, 4) if expected > 0 else None
            share = len(with_value) / len(measured) if measured else 0.0
            flag = None
            if ratio is not None and ratio >= KEPT_RATIO and len(kept_with) >= KEPT_MIN:
                flag = "kept"
            elif ratio is not None and share >= FREQUENT_SHARE and ratio <= FREQUENT_RATIO:
                flag = "frequent"
            column = None
            if portfolio is not None and trait in SEEN:
                rated = [p for p in portfolio if p.get("seen")]
                column = [sum(1 for p in rated if p["seen"].get(trait) == value), len(rated)]
            if not with_value and not (column and column[0]):
                continue
            pairs = []
            if flag == "kept":
                for k in kept_with:
                    others = [b for b in measured if b["shoot"] == k["shoot"] and not b["kept"]
                              and _value(traits, b["rep"], trait) != value and b.get("time") is not None]
                    if others and k.get("time") is not None:
                        near = min(others, key=lambda b: abs(b["time"] - k["time"]))
                        pairs.append({"kept": k["rep"], "other": near["rep"]})
                    if len(pairs) == PAIRS:
                        break
            rows.append({"trait": trait, "value": value, "shot": [len(with_value), len(measured)],
                         "kept": [len(kept_with), len(kept_measured)], "expected": round(expected, 4),
                         "ratio": ratio, "flag": flag, "portfolio": column, "pairs": pairs})
    measured_any = [b for b in pool if (traits.get(b["rep"]) or {}).get("local") or (traits.get(b["rep"]) or {}).get("seen")]
    return {"rows": rows, "compared": compared, "not_compared": [s for s in shoots if s not in compared],
            "bursts": {"shot": len(pool), "kept": sum(1 for b in pool if b["kept"]), "measured": len(measured_any)}}
