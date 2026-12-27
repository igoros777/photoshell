"""The portfolio review: running one — measuring bursts (locally and with one inexpensive look), the pattern, the
exceptions with the three critics and a contrast line, the field exercise, the review kept. See portfolio.py."""

import io
from datetime import datetime, timezone

import ai_keys
import critics
import critics_run
import critics_shots
import nearly_run
import portfolio
import portfolio_store


def _small(jpeg, edge):
    """The rendition (sRGB, no metadata) at ``edge`` px on its long side, as JPEG bytes."""
    from PIL import Image
    img = Image.open(io.BytesIO(jpeg))
    img.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    img.info = {}
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85, optimize=True)
    return out.getvalue()


def measure(path, folder, settings, budget, local=True, cache=None, keep=True):
    """One burst's (or portfolio frame's) measurement: its camera preview's local traits (``local``) and one blind look
    by the inexpensive model (Settings' chooser, else the fast model of the first provider with a key), kept in
    ``folder``'s traits.json by the picture's hash (``cache``: that file already read; ``keep`` False: the caller keeps
    it). {"hash", "local", "seen", "error", "model", "cost", "cached"}. A look that fails, is invalid or is stopped by the
    cap leaves "seen" None (asked again next time)."""
    lib = ai_keys.cloud_lib()
    try:
        shot, = critics_shots.shots_for([path])
        rendition = critics_shots.rendition(shot, "camera_preview", False)
    except critics_shots.NoRendition as exc:
        return {"hash": None, "local": None, "seen": None, "error": str(exc), "model": None, "cost": 0.0,
                "cached": False}
    h = rendition["hash"]
    found = cache.get(h) if cache is not None else portfolio_store.traits_cached(folder, h)
    if found and found.get("seen") and (found.get("local") or not local):
        return dict(found, cost=0.0, cached=True)
    small = _small(rendition["jpeg"], portfolio.SEEN_EDGE)
    record = {"local": portfolio.local_traits(small) if local else None, "seen": None, "error": None, "model": None,
              "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    cost = 0.0
    model = nearly_run.chooser_model(settings)
    if model is None:
        record["error"] = "no key for the look"
    else:
        record["model"] = model
        each = nearly_run._chooser_estimate(model, 1)
        refused = budget.start(each)
        if refused:
            record["error"] = refused
        else:
            key = ai_keys.get(lib.parse_id(model)[0])
            try:
                out = lib.ask(model, key, [small], portfolio.seen_prompt(), schema=portfolio.seen_schema(),
                              max_tokens=1024, purpose="annotate")
                cost = critics_run.actual_cost(model, out["usage"])
                record["seen"] = portfolio.validate_seen(out["json"])
            except lib.CloudError as exc:
                record["error"] = lib.scrub(str(exc), key)
            except critics.InvalidAnswer as exc:
                record["error"] = "invalid answer: %s" % exc
            finally:
                budget.end(each, cost)
    if keep:
        portfolio_store.keep_traits(folder, {h: record})
    if cache is not None:
        cache[h] = dict(record, hash=h)
    return dict(record, hash=h, cost=cost, cached=False)


def _contrast_estimate(model):
    lib = ai_keys.cloud_lib()
    image = (lib.MODELS.get(model) or {}).get("image_tokens", 1600)
    price_in, price_out = lib.price_on(model)
    return ((2 * image + 600) * price_in + 600 * price_out) / 1e6


def contrast(kept_path, other_path, use_texts, settings, budget, rng=None):
    """What the usual pick does better and what the exception offers instead: one request to the first critic with a
    key, both camera previews blind (labelled Picture A and B at random, no names), the answer mapped back.
    {"better", "offers", "model", "cost"}, or {"fallback": why}."""
    import random
    lib = ai_keys.cloud_lib()
    critic = next((c for c in critics_run.critics_for(settings) if c["key"]), None)
    if critic is None:
        return {"fallback": "no key for a critic"}
    try:
        pictures = [critics_shots.rendition(s, "camera_preview", False)["jpeg"]
                    for s in critics_shots.shots_for([kept_path, other_path])]
    except (critics_shots.NoRendition, ValueError) as exc:
        return {"fallback": str(exc)}
    if len(pictures) != 2:
        return {"fallback": "the two frames are one shot"}
    kept_first = (rng or random.SystemRandom()).random() < 0.5
    a, b = (pictures[0], pictures[1]) if kept_first else (pictures[1], pictures[0])
    model, each, cost = critic["model"], _contrast_estimate(critic["model"]), 0.0
    refused = budget.start(each)
    if refused:
        return {"fallback": refused}
    key = ai_keys.get(critic["provider"])
    try:
        out = lib.ask(model, key, [("Picture A:", a), ("Picture B:", b)], portfolio.contrast_prompt(use_texts),
                      schema=portfolio.contrast_schema(), max_tokens=1024, purpose="annotate")
        cost = critics_run.actual_cost(model, out["usage"])
        a_better, b_offers = portfolio.validate_contrast(out["json"])
    except lib.CloudError as exc:
        return {"fallback": lib.scrub(str(exc), key), "model": model}
    except critics.InvalidAnswer as exc:
        return {"fallback": "invalid answer: %s" % exc, "model": model, "cost": cost}
    finally:
        budget.end(each, cost)
    better, offers = (a_better, b_offers) if kept_first else (b_offers, a_better)
    return {"better": better, "offers": offers, "model": model, "cost": cost}
