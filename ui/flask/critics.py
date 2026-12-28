"""Three critics and fitness for use: the pure core.

Claude, GPT and Gemini judge one rendition of a shot, blind and independently,
for the uses the photographer chose (fine art and commercial stock by
default). This module holds what is the same whatever the provider: the uses
and their rubric (the brief's table, editable per use in Settings), the blind
prompt, the answer contract and its validation, and the deterministic
comparison within each use. Nothing here talks to a provider or touches a file:
critics_shots.py finds the picture, critics_run.py asks, critics_store.py keeps.
"""

import hashlib
import json
import math

PROMPT_VERSION = "critics-1"
# The request settings the answers kept under PROMPT_VERSION were given with: a change to them is a new version.
REQUEST_BASELINE = {"purpose": "critics", "reasoning": "medium", "image_detail": "high", "max_tokens": 16000}
THINKING_BASELINE = {"cloud:google/gemini-3.8-flash": "medium", "cloud:google/gemini-3.1-pro-preview": "medium"}


def prompt_version(model, request, thinking):
    """The version an answer is kept under: PROMPT_VERSION with today's request settings and the model's thinking
    level, else PROMPT_VERSION plus a short hash of them (a changed setting asks afresh; kept answers stay valid)."""
    if request == REQUEST_BASELINE and thinking == THINKING_BASELINE.get(model):
        return PROMPT_VERSION
    canonical = json.dumps({"request": request, "thinking": thinking}, sort_keys=True, separators=(",", ":"))
    return "%s+%s" % (PROMPT_VERSION, hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:8])

# The brief's table ("Rate fitness for the intended use"), verbatim
USES = {
    "fine_art": {"name": "Fine art or exhibition",
                 "examine": "Visual hierarchy, tension, mystery, emotional specificity, deliberate omissions and "
                            "reward on a second look",
                 "decision": "Identify what remains after the initial spectacle wears off. Defend or challenge the "
                             "dominant choice."},
    "stock": {"name": "Commercial stock",
              "examine": "Immediately readable concept, versatility, clean copy space, distracting marks, crop "
                         "flexibility and whether the image feels interchangeable",
              "decision": "Name a plausible buyer use and point to usable text space. Flag questions for human "
                          "review."},
    "advertising": {"name": "Advertising, cover or web hero",
                    "examine": "Brand mood, headline contrast, subject placement, gutter, bleed and survival across "
                               "required layouts",
                    "decision": "Show which requested layout survives and which important element gets cut."},
    "editorial": {"name": "Editorial or documentary",
                  "examine": "Human gesture, relationships, specificity, context and ambiguity that might mislead",
                  "decision": "Describe what the frame actually supports and which facts need a caption or "
                              "verification."},
    "travel": {"name": "Travel and destination",
               "examine": "Distinctive geography, scale, access, atmosphere and sense of being there",
               "decision": "Decide whether the picture sells a particular place or evokes a more universal mood."},
    "large_print": {"name": "Large print or wall decor",
                    "examine": "Balance at room distance, tonal separation, palette, edge distractions, close-view "
                               "detail and intended dimensions",
                    "decision": "Distinguish distance impact from close inspection. Request a full-resolution crop or "
                                "proof where needed."},
    "wildlife": {"name": "Wildlife or natural history",
                 "examine": "Behavior, gesture, eye or subject emphasis, subject\u2013habitat relationship, timing "
                            "and distracting overlaps",
                 "decision": "Explain whether a tighter view or more habitat tells the stronger story. Qualify "
                             "uncertain species or behavior."},
    "social": {"name": "Social feed or thumbnail",
               "examine": "Small-size legibility, silhouette, focal separation and portrait or square crop losses",
               "decision": "Test the actual reduced rendition. Name the first element to disappear."},
    "wallpaper": {"name": "Wallpaper or ambient display",
                  "examine": "Quiet areas for icons, edge balance, sustained comfort and monitor aspect ratio",
                  "decision": "Identify usable screen regions. An unobtrusive frame can excel here."},
    "portfolio": {"name": "Portfolio, book or sequence",
                  "examine": "Repetition, pacing, motifs, transitions and contrast with neighboring pictures",
                  "decision": "Suggest an opener, pause, transition, closer or omission. Abstain without neighboring "
                              "frames."},
}
for _id, _use in USES.items():
    _use["enabled"] = _id != "portfolio"       # (needs neighbouring frames: not yet available)
DEFAULT_USES = ["fine_art", "stock"]
BRIEF_FIELDS = ("name", "audience", "placement", "aspect", "must")
ASPECTS = ("free", "3:2", "2:3", "4:5", "5:4", "1:1", "16:9", "9:16")

SHARED_PROMPT = (
    "Judge the supplied rendition for each requested use. Identify where your eye lands, where it goes next and "
    "what competes for attention. Ground every major judgment in a visible detail and its location. Explain what "
    "the composition gains and loses. Consider visual tension, narrative potential, hierarchy, memorability and "
    "restraint. Treat conventional composition rules as hypotheses. Defend one unconventional choice when the "
    "evidence supports it. Give one reversible experiment, its expected gain and its cost. Say what the preview "
    "cannot establish. Do not invent the photographer's intention, events outside the frame, sales prospects or "
    "release status.")
VISTA_LINES = ("Make a persuasive case for keeping a beautiful vista when it earns its place. Never award "
               "originality points merely for murky shadows, crooked horizons or gratuitous blur.")
BANDS_LINE = ("1\u20133 a poor fit, 4\u20136 a conditional fit, 7\u20138 a strong fit, 9\u201310 an exceptional fit "
              "supported by specifics; null with a reason when necessary evidence is missing.")
FEED_LINE = "The second picture is the same frame at feed size (400 px)."

WHERE = ("top_left", "top", "top_right", "left", "center", "right", "bottom_left", "bottom", "bottom_right", "whole")
ROLES = ("asset", "problem")
FRAMING = ("tighter", "as_is", "wider", "other")
TEXT_CAP = 800
LIST_CAP = 6
EYE_PATH_CAP = 4
FEATURES_CAP = 3


class InvalidAnswer(ValueError):
    """A critic's answer that doesn't follow the contract (the reason says how): counts as missing."""


# ---------------------------------------------------------------------------
# The uses as sent
# ---------------------------------------------------------------------------

def _text(value):
    return value.strip() if isinstance(value, str) else ""


def rubric(uses, edits, brief):
    """The uses' texts as sent, in ``uses``' order: [{"id", "name", "examine", "decision"}], the
    photographer's edited text (``edits``: {id: {"examine"?, "decision"?}}) over the brief's table,
    then the custom ``brief`` (if any) as {"id": "brief", "name", "audience", "placement", "aspect",
    "must"}. ValueError for an unknown or disabled use."""
    out, seen = [], set()
    for use_id in uses:
        if use_id == "brief" or use_id in seen:
            continue
        use = USES.get(use_id)
        if use is None:
            raise ValueError("Unknown use: %s" % use_id)
        if not use["enabled"]:
            raise ValueError("%s needs neighbouring frames (not yet available)" % use["name"])
        seen.add(use_id)
        edit = (edits or {}).get(use_id) or {}
        out.append({"id": use_id, "name": use["name"],
                    "examine": _text(edit.get("examine")) or use["examine"],
                    "decision": _text(edit.get("decision")) or use["decision"]})
    if brief:
        out.append({"id": "brief", **{f: _text(brief.get(f)) for f in BRIEF_FIELDS}})
    return out


def brief_hash(texts):
    """SHA-256 of the uses' texts as sent (canonical JSON): editing a use's rubric asks afresh."""
    canonical = json.dumps(texts, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


_RATIOS = [(1, 1), (5, 4), (4, 3), (3, 2), (16, 10), (16, 9), (2, 1), (3, 1), (65, 24)]


def aspect_text(width, height):
    """"3:2", "2:3", "16:9"…, else "1.84:1" (the long side to the short)."""
    if not width or not height:
        return "unknown"
    ratio = max(width, height) / min(width, height)
    for a, b in _RATIOS:
        if abs(ratio - a / b) / (a / b) < 0.01:
            return "%d:%d" % ((a, b) if width >= height else (b, a))
    return "%.2f:1" % ratio if width >= height else "1:%.2f" % ratio


def _use_line(text):
    if text["id"] == "brief":
        aspect = text["aspect"] if text["aspect"] and text["aspect"] != "free" else "free"
        return ("- brief \u2014 a custom brief: %s. Audience: %s. Placement: %s. Aspect ratio: %s. Must-haves: %s. "
                "Examine: how well the frame serves this placement and audience at this aspect ratio. Return: "
                "whether it meets the brief, what a crop to the aspect ratio keeps and cuts, and which must-have "
                "it fails, if any."
                % (text["name"], text["audience"] or "not given", text["placement"] or "not given", aspect,
                   text["must"] or "none"))
    return "- %s \u2014 %s. Examine: %s. Return: %s." % (text["id"], text["name"], text["examine"], text["decision"])


def round1_prompt(texts, width, height, social):
    """The blind first pass: the shared prompt, the uses, the picture's size, the score bands and the
    contract. Nothing about the photo but its pixel size (no name, rating, caption, place or camera)."""
    lines = [
        "You are an independent photography critic.",
        "",
        SHARED_PROMPT,
        VISTA_LINES,
        "",
        "The picture is shown whole and upright. The picture's size in pixels: %d \u00d7 %d (%s)."
        % (width or 0, height or 0, aspect_text(width, height)),
    ]
    if social:
        lines.append(FEED_LINE)
    lines += ["", "Judge it for each of these uses, on its own terms:"]
    lines += [_use_line(t) for t in texts]
    lines += [
        "",
        "Score each use from 1 to 10: " + BANDS_LINE,
        "",
        "Answer with one object per use in \"uses\", each with:",
        "- purpose: the use's id as given above;",
        "- score: 1\u201310, or null with abstain_reason saying what evidence is missing (else abstain_reason null);",
        "- eye_path: 1\u20134 short steps: where the eye lands, where it goes next, what competes;",
        "- evidence: a visible detail and where it is in the frame;",
        "- gain and cost: what the composition gains, and what it loses, for this use;",
        "- unconventional: one unconventional choice you defend, or null;",
        "- framing: tighter, as_is, wider or other: your call on the frame for this use;",
        "- features: 1\u20133 visible details your judgement turns on, each with feature (a short name), where "
        "(top_left, top, top_right, left, center, right, bottom_left, bottom, bottom_right, or whole) and role "
        "(asset or problem);",
        "- experiment: one reversible experiment, its expected gain and its cost;",
        "- crop: when the experiment is a crop, the box kept as fractions of the frame "
        "{left, top, right, bottom} (0\u20131, left < right, top < bottom), else null;",
        "- tradeoff: what the experiment trades;",
        "- unknowns: what the preview cannot establish.",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# The contract
# ---------------------------------------------------------------------------

def _string():
    return {"type": "string"}


def _nullable_string():
    return {"type": ["string", "null"]}


def _strings():
    return {"type": "array", "items": {"type": "string"}}


def round1_schema(ids):
    """The answer's JSON schema: {"uses": [one object per use]}, every key required, none extra.
    (No numeric or array-length limits: not every provider accepts them; validate_round1 checks.)"""
    feature = {"type": "object", "properties": {"feature": _string(), "where": {"type": "string", "enum": list(WHERE)},
                                                "role": {"type": "string", "enum": list(ROLES)}},
               "required": ["feature", "where", "role"], "additionalProperties": False}
    box = {"type": "object", "properties": {side: {"type": "number"} for side in ("left", "top", "right", "bottom")},
           "required": ["left", "top", "right", "bottom"], "additionalProperties": False}
    props = {
        "purpose": {"type": "string", "enum": list(ids)},
        "score": {"type": ["integer", "null"]},
        "abstain_reason": _nullable_string(),
        "eye_path": _strings(),
        "evidence": _string(),
        "gain": _string(),
        "cost": _string(),
        "unconventional": _nullable_string(),
        "framing": {"type": "string", "enum": list(FRAMING)},
        "features": {"type": "array", "items": feature},
        "experiment": _string(),
        "crop": {"anyOf": [box, {"type": "null"}]},
        "tradeoff": _string(),
        "unknowns": _strings(),
    }
    item = {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
    return {"type": "object", "properties": {"uses": {"type": "array", "items": item}}, "required": ["uses"],
            "additionalProperties": False}


def _capped(value, field):
    if not isinstance(value, str):
        raise InvalidAnswer("%s isn't text" % field)
    return value.strip()[:TEXT_CAP]


def _nullable(value, field):
    if value is None:
        return None
    text = _capped(value, field)
    return text or None


def _string_list(value, field, cap):
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise InvalidAnswer("%s isn't a list of text" % field)
    return [v.strip()[:TEXT_CAP] for v in value if v.strip()][:cap]


def _score(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidAnswer("the score isn't a number")
    if isinstance(value, float):
        if not value.is_integer():
            raise InvalidAnswer("the score isn't a whole number")
        value = int(value)
    if not 1 <= value <= 10:
        raise InvalidAnswer("the score %d is outside 1\u201310" % value)
    return value


def _features(value):
    if not isinstance(value, list):
        raise InvalidAnswer("features isn't a list")
    out = []
    for item in value:
        if not isinstance(item, dict) or item.get("where") not in WHERE or item.get("role") not in ROLES:
            raise InvalidAnswer("a feature without a known place or role")
        out.append({"feature": _capped(item.get("feature"), "a feature's name"), "where": item["where"],
                    "role": item["role"]})
    return out[:FEATURES_CAP]


def _crop(value):
    """A crop box within 0–1 and ordered, else None (dropped: the rest of the answer stands)."""
    if not isinstance(value, dict):
        return None
    try:
        box = {side: float(value[side]) for side in ("left", "top", "right", "bottom")}
    except (KeyError, TypeError, ValueError):
        return None
    if not all(math.isfinite(v) and 0 <= v <= 1 for v in box.values()):
        return None
    if not (box["left"] < box["right"] and box["top"] < box["bottom"]):
        return None
    return {k: (int(v) if v.is_integer() else v) for k, v in box.items()}


def _clean_use(item):
    if not isinstance(item, dict):
        raise InvalidAnswer("a use's answer isn't an object")
    score = _score(item.get("score"))
    reason = _nullable(item.get("abstain_reason"), "abstain_reason")
    if score is None and not reason:
        raise InvalidAnswer("no score and no reason for %s" % item.get("purpose"))
    if item.get("framing") not in FRAMING:
        raise InvalidAnswer("an unknown framing call")
    return {
        "purpose": item["purpose"], "score": score, "abstain_reason": reason,
        "eye_path": _string_list(item.get("eye_path"), "eye_path", EYE_PATH_CAP),
        "evidence": _capped(item.get("evidence"), "evidence"),
        "gain": _capped(item.get("gain"), "gain"),
        "cost": _capped(item.get("cost"), "cost"),
        "unconventional": _nullable(item.get("unconventional"), "unconventional"),
        "framing": item["framing"],
        "features": _features(item.get("features")),
        "experiment": _capped(item.get("experiment"), "experiment"),
        "crop": _crop(item.get("crop")),
        "tradeoff": _capped(item.get("tradeoff"), "tradeoff"),
        "unknowns": _string_list(item.get("unknowns"), "unknowns", LIST_CAP),
    }


def validate_round1(obj, ids):
    """The answer's uses, cleaned (trimmed, capped, a bad crop dropped), in ``ids``' order.
    InvalidAnswer when a requested use is missing or twice, an unrequested one is named, or a
    field breaks the contract."""
    if not isinstance(obj, dict) or not isinstance(obj.get("uses"), list):
        raise InvalidAnswer("the answer has no list of uses")
    by_id = {}
    for item in obj["uses"]:
        purpose = item.get("purpose") if isinstance(item, dict) else None
        if purpose not in ids:
            raise InvalidAnswer("the answer names a use that wasn't asked for (%s)" % str(purpose)[:40])
        if purpose in by_id:
            raise InvalidAnswer("the answer judges %s twice" % purpose)
        by_id[purpose] = _clean_use(item)
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise InvalidAnswer("the answer leaves out %s" % ", ".join(missing))
    return [by_id[i] for i in ids]


# ---------------------------------------------------------------------------
# Comparison within each use (deterministic: no model writes the summary)
# ---------------------------------------------------------------------------

PROVIDER_ORDER = ("anthropic", "openai", "google")
BANDS = (("poor", 1, 3), ("conditional", 4, 6), ("strong", 7, 8), ("exceptional", 9, 10))
_COUNT_WORDS = {1: "one", 2: "two", 3: "three"}
_OPINIONS = {0: "no opinions", 1: "single opinion", 2: "two opinions", 3: "three opinions"}


def band(score):
    for name, low, high in BANDS:
        if low <= score <= high:
            return name
    return None


def _median(values):
    values = sorted(values)
    if not values:
        return None
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


def _order(provider):
    return PROVIDER_ORDER.index(provider) if provider in PROVIDER_ORDER else len(PROVIDER_ORDER)


def agreement(scores):
    """"all three strong", "two strong, one conditional", "one poor, one strong, one exceptional"…:
    the bands of the present scores, the most common first (ties in band order)."""
    if not scores:
        return "no scores"
    counts = {}
    for s in scores:
        counts[band(s)] = counts.get(band(s), 0) + 1
    names = [b[0] for b in BANDS]
    if len(counts) == 1:
        (name, n), = counts.items()
        return {1: name, 2: "both " + name}.get(n, "all %s %s" % (_COUNT_WORDS.get(n, str(n)), name))
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], names.index(kv[0])))
    return ", ".join("%s %s" % (_COUNT_WORDS.get(n, str(n)), name) for name, n in ordered)


def _dissent(scored):
    """The critic furthest from the median of the others (ties: the lower score, then provider
    order); None with fewer than two scores or when all agree."""
    if len(scored) < 2:
        return None
    best = None
    for critic, answer in scored:
        others = [a["score"] for c, a in scored if c is not critic]
        gap = abs(answer["score"] - _median(others))
        rank = (-gap, answer["score"], _order(critic["provider"]))
        if best is None or rank < best[0]:
            best = (rank, critic, answer)
    if best[0][0] == 0:
        return None
    return best[1], best[2]


def _opposite(answered):
    """Two critics naming a feature in the same place, one as an asset and one as a problem."""
    out, seen = [], set()
    for where in WHERE:
        for critic_a, answer_a in answered:
            for fa in answer_a["features"]:
                if fa["where"] != where or fa["role"] != "asset":
                    continue
                for critic_b, answer_b in answered:
                    if critic_b["provider"] == critic_a["provider"]:
                        continue
                    for fb in answer_b["features"]:
                        key = (where, critic_a["provider"], critic_b["provider"])
                        if fb["where"] == where and fb["role"] == "problem" and key not in seen:
                            seen.add(key)
                            out.append({"where": where,
                                        "asset": {"provider": critic_a["provider"], "feature": fa["feature"]},
                                        "problem": {"provider": critic_b["provider"], "feature": fb["feature"]}})
    return out


def _compare_use(purpose, answered, threshold):
    scored = [(c, a) for c, a in answered if a["score"] is not None]
    values = [a["score"] for _, a in scored]
    spread = (max(values) - min(values)) if values else None
    flags = []
    if spread is not None and len(values) >= 2 and spread >= threshold:
        flags.append("split")
    if len({a["framing"] for _, a in answered if a["framing"] in ("tighter", "as_is", "wider")}) >= 2:
        flags.append("framing")
    opposite = _opposite(answered)
    if opposite:
        flags.append("opposite")
    dissent = _dissent(scored)
    median = _median(values)
    if flags and dissent:
        chosen = dissent
    elif scored:
        chosen = min(scored, key=lambda ca: (abs(ca[1]["score"] - median), _order(ca[0]["provider"])))
    else:
        chosen = None
    return {
        "purpose": purpose,
        "scores": [{"provider": c["provider"], "score": a["score"]} for c, a in answered],
        "median": median, "range": spread, "flags": flags, "opposite": opposite,
        "agreement": agreement(values),
        "dissent": ({"provider": dissent[0]["provider"], "score": dissent[1]["score"],
                     "evidence": dissent[1]["evidence"], "cost": dissent[1]["cost"]} if dissent else None),
        "experiment": ({"provider": chosen[0]["provider"], "text": chosen[1]["experiment"],
                        "crop": chosen[1].get("crop")} if chosen else None),
    }


def compare(critic_answers, threshold):
    """The comparison of one review: per use (ordered by median score, highest first; uses are never
    combined, scores never averaged) the scores, range, flags (split, framing, opposite), agreement,
    strongest dissent and one experiment; the use(s) it works best for; which critics are missing."""
    critics_ok = sorted((c for c in critic_answers if c.get("status") == "ok"), key=lambda c: _order(c["provider"]))
    missing = [{"provider": c["provider"], "error": c.get("error")}
               for c in sorted(critic_answers, key=lambda c: _order(c["provider"])) if c.get("status") != "ok"]
    purposes = []
    for critic in critics_ok:
        for answer in critic.get("answers") or []:
            if answer["purpose"] not in purposes:
                purposes.append(answer["purpose"])
    uses = []
    for purpose in purposes:
        answered = [(c, a) for c in critics_ok for a in c.get("answers") or [] if a["purpose"] == purpose]
        uses.append(_compare_use(purpose, answered, threshold))
    uses.sort(key=lambda u: (u["median"] is None, -(u["median"] or 0)))      # (stable: ties keep their order)
    top = max((u["median"] for u in uses if u["median"] is not None), default=None)
    return {"opinions": _OPINIONS.get(len(critics_ok), "%d opinions" % len(critics_ok)), "uses": uses,
            "works_best": [u["purpose"] for u in uses if top is not None and u["median"] == top],
            "missing": missing}


# ---------------------------------------------------------------------------
# Round 2: argue out a flagged use (anonymised peers, shuffled)
# ---------------------------------------------------------------------------

ROUND2_TASK = ("Make the strongest case for the opposing interpretation. Name one observation that would change "
               "your judgement. Say whether your score would change (revised_score, or null).")
_IDENTITY = ("provider", "model", "model_label", "label")


def peer_view(peers, rng):
    """The other critics' answers as sent: without provider or model, in a shuffled order."""
    out = [{k: v for k, v in p.items() if k not in _IDENTITY} for p in peers]
    rng.shuffle(out)
    return out


def peer_hash(peers):
    """SHA-256 of the peer answers sent (their order doesn't matter: they are shuffled each time)."""
    canonical = sorted(json.dumps({k: v for k, v in p.items() if k not in _IDENTITY}, sort_keys=True,
                                  ensure_ascii=False, separators=(",", ":")) for p in peers)
    return hashlib.sha256("\n".join(canonical).encode("utf-8")).hexdigest()


def round2_prompt(texts_for_use, own, peers):
    """The challenge for one use: its texts, the critic's own first answer, the others' answers as
    "Reviewer 1", "Reviewer 2" (``peers`` already anonymised and shuffled: peer_view), and the task."""
    lines = ["You are an independent photography critic, asked to look again at the same picture.", "",
             SHARED_PROMPT, VISTA_LINES, "", "The use:", _use_line(texts_for_use), "",
             "Your first answer:", json.dumps(own, ensure_ascii=False, indent=1), "", "Other reviewers' answers:"]
    for n, peer in enumerate(peers, 1):
        lines += ["Reviewer %d:" % n, json.dumps(peer, ensure_ascii=False, indent=1)]
    lines += ["", ROUND2_TASK,
              "Answer with purpose (the use's id), opposing_case, would_change_if and revised_score (1\u201310, "
              "or null if your score stands)."]
    return "\n".join(lines)


def round2_schema(purpose):
    props = {"purpose": {"type": "string", "enum": [purpose]}, "opposing_case": {"type": "string"},
             "would_change_if": {"type": "string"}, "revised_score": {"type": ["integer", "null"]}}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def validate_round2(obj, purpose):
    """The round-2 answer, cleaned; InvalidAnswer when it's for another use or breaks the contract."""
    if not isinstance(obj, dict):
        raise InvalidAnswer("the answer isn't an object")
    if obj.get("purpose") != purpose:
        raise InvalidAnswer("the answer is about another use (%s)" % str(obj.get("purpose"))[:40])
    return {"purpose": purpose, "opposing_case": _capped(obj.get("opposing_case"), "opposing_case"),
            "would_change_if": _capped(obj.get("would_change_if"), "would_change_if"),
            "revised_score": _score(obj.get("revised_score"))}
