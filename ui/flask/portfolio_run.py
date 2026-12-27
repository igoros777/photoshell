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
