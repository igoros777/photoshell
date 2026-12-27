"""One frame I nearly missed: running sessions — the chooser, the session's start (scores, shortlists, order), its
rounds (blind pictures, the vote, the reveal with the critics' reviews), outcomes and the tally. See nearly.py."""

import ai_keys
import critics
import critics_run
import nearly


def chooser_model(settings):
    """The chooser's model: Settings › AI › Critics' when its provider has a key, else the fast model of the first
    provider with one (Claude Haiku, GPT mini, Gemini Flash); None without any key."""
    lib = ai_keys.cloud_lib()
    chosen = (settings or {}).get("critics_chooser") or ""
    for model in ([chosen] if chosen else []) + nearly.CHOOSER_DEFAULTS:
        try:
            if ai_keys.get(lib.parse_id(model)[0]):
                return model
        except ValueError:
            continue
    return None


def _chooser_estimate(model, n):
    lib = ai_keys.cloud_lib()
    image = (lib.MODELS.get(model) or {}).get("image_tokens", 1600) // 4      # (768 px: a quarter of 1568 px's)
    price_in, price_out = lib.price_on(model)
    return ((image * n + 400) * price_in + 300 * price_out) / 1e6


def choose(candidates, texts, settings, budget):
    """The challenger among ``candidates`` (shown files, the shortlist in order) for the use ``texts``: one request to
    the chooser with the pictures alone (768 px, no names, no metadata), never the pick. {"index", "model", "reason",
    "cost"}, or {"index": 0, "fallback": why} (one candidate, no key, the cap, a failure, an invalid answer)."""
    if len(candidates) <= 1:
        return {"index": 0, "fallback": "only one candidate"}
    model = chooser_model(settings)
    if model is None:
        return {"index": 0, "fallback": "no key for a chooser"}
    lib = ai_keys.cloud_lib()
    sent = []
    for i, path in enumerate(candidates):
        try:
            sent.append((i, lib.prepare_image(path, max_edge=nearly.CHOOSER_EDGE)))
        except (lib.ImageUnavailable, OSError, ValueError):
            continue
    if len(sent) < 2:
        return {"index": sent[0][0] if sent else 0, "fallback": "only one candidate could be prepared"}
    each = _chooser_estimate(model, len(sent))
    refused = budget.start(each)
    if refused:
        return {"index": 0, "fallback": refused}
    key = ai_keys.get(lib.parse_id(model)[0])
    images = [("Picture %d:" % (n + 1), data) for n, (_, data) in enumerate(sent)]
    cost = 0.0
    try:
        out = lib.ask(model, key, images, nearly.chooser_prompt(texts, len(sent)), schema=nearly.chooser_schema(len(sent)),
                      max_tokens=2048, purpose="annotate")
        cost = critics_run.actual_cost(model, out["usage"])
        index, reason = nearly.validate_choice(out["json"], len(sent))
    except lib.CloudError as exc:
        return {"index": 0, "fallback": lib.scrub(str(exc), key), "model": model}
    except critics.InvalidAnswer as exc:
        return {"index": 0, "fallback": "invalid answer: %s" % exc, "model": model, "cost": cost}
    finally:
        budget.end(each, cost)
    return {"index": sent[index][0], "model": model, "reason": reason, "cost": cost}
