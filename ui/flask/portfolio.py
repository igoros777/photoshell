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
    culled = {}                         # (a folder's camera folder, found once: it lists the folder's parent)
    for item in listing.list_media(base, True, "photos", include_originals=True):
        where = os.path.dirname(item["path"])
        if where not in culled:
            culled[where] = cull.cull_folder(where)
        groups.setdefault(culled[where], []).append(item)
    return groups


def camera_groups(shoot, include_rejects=False):
    """[(camera folder, its photos, from _rejects/)] of a shoot (originals/, and _rejects/ when asked)."""
    out = []
    for base, rejects in [(os.path.join(shoot, "originals"), False)] + (
            [(os.path.join(shoot, "_rejects"), True)] if include_rejects else []):
        for folder, items in sorted(_camera_groups(base).items()):
            out.append((folder, items, rejects))
    return out


def bursts_of(shoot, gap=5, bits=10, include_rejects=False, library=None, groups=None):
    """The shoot's bursts, each counted once: [{"shoot", "folder", "frames", "rep", "kept", "rejects", "sharpness",
    "time", "hash"}]. A burst is kept when any of its frames is a pick (nearly.picks_of); its representative is the
    first kept frame, else the sharpest. Frames moved to ``_rejects/`` only with ``include_rejects``. The Cull's
    scores are read, never made, here. ``groups``: camera_groups(shoot, include_rejects), if already listed."""
    picks = {p["show"] for p in nearly.picks_of(shoot, None, library)["picks"]}
    out = []
    for folder, items, rejects in (groups if groups is not None else camera_groups(shoot, include_rejects)):
        shots = cull.shots(folder, items, library)[0]
        for scene in scenes(shots, gap, bits):
            kept = [s for s in scene if s["show"] in picks]
            rep = kept[0] if kept else max(scene, key=lambda s: (s.get("sharpness") is not None,
                                                                  s.get("sharpness") or 0))
            out.append({"shoot": shoot, "folder": folder, "frames": [s["show"] for s in scene],
                        "rep": rep["show"], "kept": bool(kept), "rejects": rejects,
                        "sharpness": rep.get("sharpness"), "time": rep.get("time"), "hash": rep.get("hash"),
                        "hashes": [s["hash"] for s in scene if s.get("hash")]})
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


def _round_robin(groups):
    """[[a1, a2], [b1]] → [[a1], [b1], [a2]]: one from each group in turn."""
    out, i = [], 0
    while any(i < len(g) for g in groups):
        out += [[g[i]] for g in groups if i < len(g)]
        i += 1
    return out


def pattern(bursts, traits, portfolio=None):
    """Per trait value: its share among the bursts shot and among the kept ones (each with its count and
    denominator: the bursts measured for that trait), compared within shoots — the kept count expected if keeping
    ignored the value (Σ over shoots of the shoot's kept bursts × its shot share) and the ratio of the real one to
    it; flagged "kept" (ratio ≥ 1.5 with ≥ 10 kept) or "frequent" (shot share ≥ 25%, ratio ≤ 1.1); up to three
    pairs (a kept burst with the value, the nearest not-exported one of its shoot without it); neither flag with fewer
    than ten kept bursts measured. Shoots with nothing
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
            elif (ratio is not None and share >= FREQUENT_SHARE and ratio <= FREQUENT_RATIO
                  and len(kept_measured) >= KEPT_MIN):              # (with fewer kept bursts, nothing can be called)
                flag = "frequent"
            column = None
            if portfolio is not None and trait in SEEN:
                rated = [p for p in portfolio if p.get("seen")]
                column = [sum(1 for p in rated if p["seen"].get(trait) == value), len(rated)]
            if not with_value and not (column and column[0]):
                continue
            pairs = []
            if flag == "kept":
                by_shoot = {}
                for k in kept_with:
                    by_shoot.setdefault(k["shoot"], []).append(k)
                turns = [k for row in _round_robin(list(by_shoot.values())) for k in row]
                for k in turns:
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
    looked = sum(1 for b in pool if (traits.get(b["rep"]) or {}).get("seen"))
    local = sum(1 for b in pool if (traits.get(b["rep"]) or {}).get("local"))
    return {"rows": rows, "compared": compared, "not_compared": [s for s in shoots if s not in compared],
            "bursts": {"shot": len(pool), "kept": sum(1 for b in pool if b["kept"]), "measured": looked,
                       "local": local}}


# ---------------------------------------------------------------------------
# The exceptions: frames worth another look
# ---------------------------------------------------------------------------

SHORTLIST_MOST = 40
SHORTLIST_PER_SHOOT = 3
EXCEPTIONS_MOST = 20
# Seen traits that suit a use (other than the usual one, they hint at another use).
USE_HINTS = {("negative_space", "much"): ("stock", "advertising", "wallpaper"),
             ("people", "prominent"): ("editorial", "travel"),
             ("subject_scale", "fills_frame"): ("social", "wildlife"),
             ("weather", "fog_mist"): ("fine_art", "large_print"),
             ("symmetry", "symmetric"): ("advertising", "wallpaper")}


def _lacks(traits, rep, flagged):
    """How many of the flagged kept values the frame is known not to have."""
    n = 0
    for trait, value in flagged:
        have = _value(traits, rep, trait)
        if have is not None and have != value:
            n += 1
    return n


def _hinted(traits, rep, usual_use, asked=None):
    for (trait, value), uses in USE_HINTS.items():
        if _value(traits, rep, trait) == value and any(u != usual_use and (asked is None or u in asked)
                                                         for u in uses):
            return True
    return False


def _p25(values):
    values = sorted(values)
    return values[int(0.25 * (len(values) - 1))] if values else None


def shortlist(bursts, traits, flagged_values, usual_use, bits=10, most=SHORTLIST_MOST, per_shoot=SHORTLIST_PER_SHOOT,
              uses=None):
    """Up to ``most`` not-exported bursts worth the critics' time: sharp enough (at least their shoot's 25th
    percentile), not a near-duplicate of a kept frame; in three thirds — stylistic departures (the most flagged kept
    values lacking), other-use hints (for one of ``uses``, the critics' uses, other than the usual one), then the
    sharpest — at most ``per_shoot`` per shoot and no two within ``bits``.
    Each a copy of its burst with "why" ("departure", "other_use", "sharp") and "lacks"."""
    import cull
    kept_ints = [int(h, 16) for b in bursts if b["kept"] for h in (b.get("hashes") or [b.get("hash")]) if h]
    # (parsed once: every candidate is checked against every frame of every kept burst)
    floors = {}
    for b in bursts:
        if b.get("sharpness") is not None:
            floors.setdefault(b["shoot"], []).append(b["sharpness"])
    floors = {s: _p25(v) for s, v in floors.items()}
    candidates = []
    for b in bursts:
        if b["kept"] or b.get("sharpness") is None or b["sharpness"] < floors[b["shoot"]]:
            continue
        if b.get("hash") and any((int(b["hash"], 16) ^ k).bit_count() <= bits for k in kept_ints):
            continue
        candidates.append(dict(b, lacks=_lacks(traits, b["rep"], flagged_values)))
    third = -(-most // 3)
    groups = [("departure", sorted((c for c in candidates if c["lacks"] > 0),
                                   key=lambda c: (-c["lacks"], -c["sharpness"])), third),
              ("other_use", sorted((c for c in candidates if _hinted(traits, c["rep"], usual_use, uses)),
                                   key=lambda c: -c["sharpness"]), third),
              ("sharp", sorted(candidates, key=lambda c: -c["sharpness"]), most)]
    out, per = [], {}
    for why, group, room in groups:
        taken = 0
        for c in group:
            if len(out) == most or taken == room:
                break
            if any(o["rep"] == c["rep"] for o in out) or per.get(c["shoot"], 0) >= per_shoot:
                continue
            if c.get("hash") and any(o.get("hash") and cull.hamming(o["hash"], c["hash"]) <= bits for o in out):
                continue
            out.append(dict(c, why=why))
            per[c["shoot"]] = per.get(c["shoot"], 0) + 1
            taken += 1
    return out


def classify(comparison, usual_use, lacks):
    """The kind of exception the critics' comparison makes a frame, or None: a strong fit for another use (a use other
    than the usual one with a median ≥ 7), a credible minority favourite (one critic ≥ 8 while the median ≤ 6), a
    stylistic departure (lacks ≥ 2 flagged kept values, median ≥ 5). {"class", "use", "median"}."""
    uses = [u for u in (comparison or {}).get("uses") or [] if u.get("median") is not None]
    other = [u for u in uses if u["purpose"] != usual_use and u["median"] >= 7]
    if other:
        best = max(other, key=lambda u: u["median"])
        return {"class": "other_use", "use": best["purpose"], "median": best["median"]}
    for u in sorted(uses, key=lambda u: -max((s["score"] or 0) for s in u["scores"])):
        if u["median"] <= 6 and any((s["score"] or 0) >= 8 for s in u["scores"]):
            return {"class": "minority", "use": u["purpose"], "median": u["median"]}
    if uses and lacks >= 2:
        best = max(uses, key=lambda u: u["median"])
        if best["median"] >= 5:
            return {"class": "departure", "use": best["purpose"], "median": best["median"]}
    return None


def pick_exceptions(items, most=EXCEPTIONS_MOST):
    """The exceptions shown: classified items, best first (median, then how far they depart), one per burst."""
    ranked = sorted((i for i in items if i.get("class")), key=lambda i: (-(i.get("median") or 0), -(i.get("lacks") or 0)))
    out, seen = [], set()
    for item in ranked:
        if item["rep"] in seen:
            continue
        seen.add(item["rep"])
        out.append(item)
        if len(out) == most:
            break
    return out


CONTRAST_PROMPT = ("Two photographs from one shoot. In one or two sentences each: what does Picture A do better than "
                   "Picture B, and what does Picture B offer that Picture A doesn't? Judge only what's visible. "
                   "Don't name the pictures by letter in your answer: describe each by what it shows.")
_LETTER = None


def unletter(text, kept_letter):
    """The answer with "Picture A/B" (a model may still write them) named for the reader: the usual pick, this frame."""
    import re
    global _LETTER
    if _LETTER is None:
        _LETTER = re.compile(r"\b(picture|image|photo(?:graph)?|frame) ([AB])\b", re.IGNORECASE)

    def name(m):
        who = "your usual pick" if m.group(2).upper() == kept_letter else "this frame"
        return who[0].upper() + who[1:] if m.group(0)[0].isupper() else who
    return _LETTER.sub(name, text)
CONTRAST_CAP = 400


def contrast_prompt(texts):
    import critics
    return "\n".join(["The use:"] + [critics._use_line(t) for t in texts[:1]] + ["", CONTRAST_PROMPT])


def contrast_schema():
    return {"type": "object", "properties": {"a_does_better": {"type": "string"}, "b_offers": {"type": "string"}},
            "required": ["a_does_better", "b_offers"], "additionalProperties": False}


def validate_contrast(obj):
    import critics
    if not isinstance(obj, dict) or not all(isinstance(obj.get(k), str) and obj[k].strip()
                                            for k in ("a_does_better", "b_offers")):
        raise critics.InvalidAnswer("both lines are needed")
    return obj["a_does_better"].strip()[:CONTRAST_CAP], obj["b_offers"].strip()[:CONTRAST_CAP]


# ---------------------------------------------------------------------------
# The usual use, and the field exercise
# ---------------------------------------------------------------------------

_PHOTO_EXT = (".jpg", ".jpeg", ".tif", ".tiff", ".png", ".heic", ".webp")
_DESTINATIONS = (("social", "processed/social"), ("stock", "a stock folder"), ("large_print", "a print folder"))


def _word(pattern, text):
    """``pattern`` as a word of ``text`` (only letters around it count: "adobe_stock", "prints" yes; "blueprints",
    "sprint" no)."""
    import re
    return re.search(r"(?<![a-z])%s(?![a-z])" % pattern, text) is not None


def _copies(processed):
    """{destination: the photo names (lowercase stems) under it} in one walk of a shoot's processed folder."""
    out = {u: set() for u, _ in _DESTINATIONS}
    for root, dirs, files in os.walk(processed):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        rel = os.path.relpath(root, processed).replace(os.sep, "/").lower()
        stems = {os.path.splitext(f)[0].lower() for f in files if f.lower().endswith(_PHOTO_EXT)}
        if rel == "social" or rel.startswith("social/"):
            out["social"] |= stems
        if _word("(?:shutter|i|adobe[ _-]?)?stock(?:photo)?", rel):      # (the agencies' names too)
            out["stock"] |= stems
        if _word("prints?", rel):
            out["large_print"] |= stems
    return out


def export_counts(shoot):
    """(full exports, {destination: how many of them have a copy there}) for one shoot."""
    counts = {u: 0 for u, _ in _DESTINATIONS}
    full = os.path.join(shoot, "processed", "photos", "exports", "full")
    try:
        exports = {os.path.splitext(f)[0].lower() for f in os.listdir(full) if f.lower().endswith(_PHOTO_EXT)}
    except OSError:
        return 0, counts
    for use, names in _copies(os.path.join(shoot, "processed")).items():
        counts[use] += len(exports & names)
    return len(exports), counts


def usual_use(shoots, counted=None):
    """Where the exports went, as a use: most full exports with a copy (the same name) under processed/social → the
    social feed; under a stock folder → commercial stock; under a print folder → large print; else fine art.
    {"use", "why"}. ``counted``: export_counts per shoot, if already known."""
    total, counts = 0, {u: 0 for u, _ in _DESTINATIONS}
    for shoot, (n, per) in zip(shoots, counted or [export_counts(s) for s in shoots]):
        total += n
        for use in counts:
            counts[use] += per[use]
    best = max(_DESTINATIONS, key=lambda d: counts[d[0]])
    if not total:
        return {"use": "fine_art", "why": "nothing exported yet"}
    if not counts[best[0]]:
        return {"use": "fine_art", "why": "no export has a copy for social, stock or print"}
    return {"use": best[0], "why": "%d of %d exports have a copy under %s" % (counts[best[0]], total, best[1])}


LEADS = {
    ("horizon", "none"): "Frames without a horizon",
    ("horizon", "upper_third"): "Frames with the horizon in the upper third",
    ("horizon", "middle"): "Frames with the horizon across the middle",
    ("horizon", "lower_third"): "Wide views with the horizon in the lower third",
    ("subject_scale", "no_clear_subject"): "Frames without a clear subject",
    ("subject_scale", "small"): "Frames with a small subject",
    ("subject_scale", "medium"): "Frames with a medium-sized subject",
    ("subject_scale", "large"): "Frames with a large subject",
    ("subject_scale", "fills_frame"): "Frames the subject fills",
    ("foreground_anchor", True): "Frames anchored by a foreground",
    ("foreground_anchor", False): "Frames without a foreground",
    ("weather", "clear"): "Clear-sky frames",
    ("weather", "partly_cloudy"): "Frames under a partly cloudy sky",
    ("weather", "overcast"): "Overcast frames",
    ("weather", "fog_mist"): "Frames in fog or mist",
    ("weather", "rain_snow"): "Frames in rain or snow",
    ("weather", "storm"): "Stormy frames",
    ("weather", "night"): "Night frames",
    ("weather", "indoors"): "Indoor frames",
    ("people", "none"): "Frames without people",
    ("people", "incidental"): "Frames with people in passing",
    ("people", "prominent"): "Frames where people are prominent",
    ("negative_space", "little"): "Frames with little empty space",
    ("negative_space", "some"): "Frames with some empty space",
    ("negative_space", "much"): "Frames with much empty space",
    ("symmetry", "symmetric"): "Symmetric frames",
    ("symmetry", "balanced"): "Balanced frames",
    ("symmetry", "asymmetric"): "Asymmetric frames",
    ("saturation", "low"): "Muted frames",
    ("saturation", "medium"): "Moderately coloured frames",
    ("saturation", "high"): "Strongly coloured frames",
    ("tonal_range", "narrow"): "Low-contrast frames",
    ("tonal_range", "wide"): "Frames with a full tonal range",
    ("shadows", "crushed"): "Frames with deep black shadows",
    ("shadows", "open"): "Frames with open shadows",
    ("sharpness_where", "center"): "Frames sharp at the centre",
    ("sharpness_where", "edge"): "Frames sharp away from the centre",
    ("sharpness_where", "even"): "Frames sharp from edge to edge",
}
_WITHOUT_HORIZON = "Revisit {shoot} and make a second composition of the same subject without the horizon."
ACTIONS = {
    ("horizon", "none"): "Revisit {shoot} and make a second composition that includes the horizon.",
    ("horizon", "upper_third"): _WITHOUT_HORIZON,
    ("horizon", "middle"): _WITHOUT_HORIZON,
    ("horizon", "lower_third"): _WITHOUT_HORIZON,
    ("subject_scale", "small"): "Revisit {shoot} and fill the frame with one element of the scene.",
    ("subject_scale", "large"): "Revisit {shoot} and step back to show where the subject is.",
    ("subject_scale", "fills_frame"): "Revisit {shoot} and step back to show where the subject is.",
    ("foreground_anchor", True): "Revisit {shoot} and make one frame with no foreground: let the distance carry it.",
    ("saturation", "high"): "Revisit {shoot} and make a version that keeps its colour quiet.",
    ("saturation", "low"): "Revisit {shoot} and make a version where one colour is strong.",
    ("weather", "clear"): "Go back to {shoot} when it's overcast or misty.",
    ("weather", "overcast"): "Go back to {shoot} in clear, hard light.",
    ("weather", "fog_mist"): "Go back to {shoot} in clear, hard light.",
    ("weather", "night"): "Go back to {shoot} in daylight.",
    ("people", "none"): "Revisit {shoot} and include a person for scale or story.",
    ("people", "prominent"): "Revisit {shoot} and make a frame of the place without anyone in it.",
    ("negative_space", "little"): "Revisit {shoot} and leave half the frame empty.",
    ("negative_space", "much"): "Revisit {shoot} and fill the frame: leave no empty space.",
    ("symmetry", "symmetric"): "Revisit {shoot} and put the subject off-centre.",
    ("symmetry", "asymmetric"): "Revisit {shoot} and find a symmetric composition of the same subject.",
    ("tonal_range", "wide"): "Revisit {shoot} and make a soft, low-contrast version.",
    ("tonal_range", "narrow"): "Revisit {shoot} and find light with deep shadows and bright highlights.",
    ("shadows", "crushed"): "Revisit {shoot} in soft light and keep detail in the shadows.",
    ("shadows", "open"): "Revisit {shoot} and let the shadows go black.",
    ("sharpness_where", "even"): "Revisit {shoot} and let one plane be sharp and the rest fall away.",
    ("sharpness_where", "center"): "Revisit {shoot} and put the sharpest point away from the centre.",
}
_ANY_ACTION = "Revisit {shoot} and make a second composition of the same subject that changes this one thing."
EXERCISE_CLOSE = "Keep the first version for comparison."


def exercise(rows, bursts, traits):
    """One field exercise from the most disproportionately kept value (the highest ratio among the rows flagged
    "kept"), naming the shoot with the most kept bursts showing it. {"trait", "value", "ratio", "shoot", "text"}, or
    None without such a row."""
    flagged = [r for r in rows if r.get("flag") == "kept" and r.get("ratio") is not None]
    if not flagged:
        return None
    best = max(flagged, key=lambda r: r["ratio"])
    trait, value = best["trait"], best["value"]
    counts = {}
    for b in bursts:
        if b["kept"] and _value(traits, b["rep"], trait) == value:
            counts[b["shoot"]] = counts.get(b["shoot"], 0) + 1
    shoot = max(counts, key=lambda s: counts[s]) if counts else None
    name = os.path.basename(shoot) if shoot else "the shoot"
    lead = "%s are kept %.1f\u00d7 as often as they're shot." % (LEADS.get((trait, value), "%s %s" % (trait, value)),
                                                               best["ratio"])
    action = ACTIONS.get((trait, value), _ANY_ACTION).format(shoot=name)
    return {"trait": trait, "value": value, "ratio": best["ratio"], "shoot": shoot,
            "text": " ".join([lead, action, EXERCISE_CLOSE])}
