"""Rank with AI: 2–10 photos of one scene, ranked by a cloud model.

One request with every photo, labelled "Photo A (name):"… in order (each
resized and without its metadata, as for Annotate), each photo's context
(focal length, shutter, aperture, ISO, time) and, when the Cull has scored
it, its measured sharpness at the focus point — the model sees a downsized
copy, the local measurement is better. The model scores each photo 1–10 on
composition, light, subject and moment, and technical quality, gives an
overall score, a rank order, a reason per photo and a summary.

A Cull scene of more than 10 shots ranks its 10 sharpest that aren't
rejected (pick_for_cull); the result names the shots left out. Results are
kept in ``<the photos' common folder>/.photoshell/rankings.json``, the
latest per set of photos (lookup()). Ranking writes nothing to the photos.
"""

import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone

import ai_keys

CRITERIA = ("composition", "light", "moment", "technical")
LABELS = "ABCDEFGHIJ"
MAX_PHOTOS = 10
_lock = threading.Lock()


class RankError(Exception):
    """The ranking couldn't be made (the reason says why)."""


def pick_for_cull(shots, limit=MAX_PHOTOS):
    """(chosen, left_out): the shown files of the ``limit`` sharpest shots that aren't
    rejected (rating -1), sharpest first, unscored last; the rest not rejected, in that order."""
    keep = [s for s in shots if s.get("rating") != -1 and s.get("show")]
    scored = sorted(range(len(keep)), key=lambda i: (keep[i].get("sharpness") is None,
                                                     -(keep[i].get("sharpness") or 0), i))
    ordered = [keep[i]["show"] for i in scored]
    return ordered[:limit], ordered[limit:]


def _schema():
    item = {"type": "object", "properties": {
        "label": {"type": "string"},
        **{c: {"type": "integer"} for c in CRITERIA},
        "overall": {"type": "integer"},
        "reason": {"type": "string"}},
        "required": ["label", *CRITERIA, "overall", "reason"], "additionalProperties": False}
    return {"type": "object", "properties": {
        "photos": {"type": "array", "items": item},
        "ranking": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"}},
        "required": ["photos", "ranking", "summary"], "additionalProperties": False}


def _request_text(paths, records, sharpness):
    lib = ai_keys.cloud_lib()
    lines = []
    known = {p: sharpness.get(p) for p in paths if isinstance(sharpness.get(p), (int, float))}
    for label, path in zip(LABELS, paths):
        context = lib.photo_context(path, records.get(path) or {}, None)
        parts = [l for l in context.split("\n") if l.startswith(("Taken:", "Settings:"))]
        if path in known:
            parts.append("Measured sharpness at the focus point: %.2f (0-1; the set's range %.2f-%.2f)"
                         % (known[path], min(known.values()), max(known.values())))
        lines.append("Photo %s (%s): %s" % (label, os.path.basename(path), "; ".join(parts) or "no details"))
    if not known:
        lines.append("No measured sharpness is available for these photos: judge sharpness from the photos "
                     "themselves, and don't refer to a measurement.")
    return (
        "You are an experienced photo editor helping a photographer choose the best of several shots of the "
        "same scene.\n\nThe photos, as labelled above:\n%s\n\n"
        "Score each photo from 1 (poor) to 10 (excellent) on:\n"
        "- composition: balance, framing, subject placement, lines and horizon, clean edges and background;\n"
        "- light: quality, direction and colour of the light, exposure for the subject;\n"
        "- moment: the subject at its best (expression, gesture, timing, peak of action);\n"
        "- technical: exposure, noise, motion blur, focus where it matters (a measured sharpness, when given, "
        "is more reliable than what you see in these downsized copies).\n"
        "Give each an overall score (1-10) and a reason in one or two sentences that says what sets it apart "
        "from the others. Then rank all the photos, best first, by their letter alone (A, B, C...; also in "
        "each photo's label field), and sum up in two or three sentences "
        "why the first one wins. Judge the photographs, not the people in them; never identify anyone."
        % "\n".join(lines))


_LABEL = re.compile(r"^\s*(?:photo\s+)?([A-J])\b", re.IGNORECASE)


def _label(value):
    """The letter of a label as the model wrote it ("B", "Photo B", "Photo B (DSC_0002.jpg)")."""
    match = _LABEL.match(str(value or ""))
    return match.group(1).upper() if match else str(value or "").strip()


def _score(value):
    try:
        return max(1, min(10, int(round(float(value)))))
    except (TypeError, ValueError):
        return 1


def rank_set(paths, model_id, key, sharpness=None, left_out=()):
    """Ask ``model_id`` to rank ``paths`` (2–10); the result (see the module's text). RankError on failure."""
    lib = ai_keys.cloud_lib()
    if not 2 <= len(paths) <= MAX_PHOTOS:
        raise RankError("Rank 2 to %d photos" % MAX_PHOTOS)
    records = lib.read_records(paths)
    try:
        images = [("Photo %s (%s):" % (label, os.path.basename(path)), lib.prepare_image(path))
                  for label, path in zip(LABELS, paths)]
    except lib.ImageUnavailable as exc:
        raise RankError(str(exc)) from None
    try:
        out = lib.ask(model_id, key, images, _request_text(paths, records, sharpness or {}), schema=_schema(),
                      max_tokens=8000, purpose="rank")
    except lib.CloudError as exc:
        raise RankError(lib.scrub(str(exc), key)) from None
    answer = out["json"] or {}
    by_label = dict(zip(LABELS, paths))
    ranking = [_label(x) for x in answer.get("ranking") or []]
    unknown = [x for x in ranking if x not in by_label]
    if unknown or sorted(ranking) != sorted(by_label):
        raise RankError("The model's ranking named photos that weren't sent or left some out (%s)"
                        % ", ".join(unknown or ranking))
    photos = {}
    for item in answer.get("photos") or []:
        label = _label(item.get("label"))
        if label not in by_label:
            raise RankError("The model scored a photo that wasn't sent (%s)" % label)
        photos[by_label[label]] = {"label": label, "scores": {c: _score(item.get(c)) for c in CRITERIA},
                                   "overall": _score(item.get("overall")), "reason": str(item.get("reason") or "")}
    missing = [p for p in paths if p not in photos]
    if missing:
        raise RankError("The model didn't score %s" % ", ".join(os.path.basename(p) for p in missing))
    return {"order": [by_label[x] for x in ranking], "photos": photos, "summary": str(answer.get("summary") or ""),
            "model": model_id, "model_label": (lib.MODELS.get(model_id) or {}).get("label", model_id),
            "usage": out["usage"], "left_out": list(left_out),
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def _store(paths):
    folder = os.path.commonpath([os.path.dirname(os.path.abspath(p)) for p in paths])
    return os.path.join(folder, ".photoshell", "rankings.json")


def _key(paths):
    return "\n".join(sorted(os.path.abspath(p) for p in paths))


def _read(store):
    try:
        with open(store, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) and isinstance(data.get("sets"), dict) else {"version": 1, "sets": {}}
    except (OSError, ValueError):
        return {"version": 1, "sets": {}}


def keep(result):
    """Keep ``result`` as the latest ranking of its photos."""
    paths = result["order"]
    store = _store(paths)
    with _lock:
        data = _read(store)
        data["sets"][_key(paths)] = result
        os.makedirs(os.path.dirname(store), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(store), prefix=".rankings-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False)
            os.replace(tmp, store)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def lookup(paths):
    """The latest ranking of exactly these photos, or None."""
    if len(paths) < 2:
        return None
    return _read(_store(paths))["sets"].get(_key(paths))


def cull_sharpness(paths):
    """{path: the Cull's measured sharpness} for photos it has scored (best effort)."""
    import cull
    out = {}
    indexes = {}
    for path in paths:
        folder = cull.cull_folder(os.path.dirname(os.path.abspath(path)))
        if folder not in indexes:
            indexes[folder] = cull.load_index(folder)
        entry = indexes[folder].get(os.path.relpath(os.path.realpath(path), os.path.realpath(folder))) or {}
        if isinstance(entry.get("sharpness"), (int, float)):
            out[path] = entry["sharpness"]
    return out
