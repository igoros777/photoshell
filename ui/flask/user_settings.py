"""The user's own settings, kept in PhotoShell's data folder.

``<data folder>/settings.json`` holds what the user chose once for every
folder: where PhotoShell's edits of a proprietary RAW go (``raw_edits``),
where place names come from (``places``), and which equipment folder an
unknown camera goes to on ingest (``cameras``, model -> "category/equipment"),
and the cloud models AI search and Rank with AI use (``ai_search_model``:
"" for the local model; ``ai_rank_model``: "" for the best model with a key).
The critics (Settings › AI › Critics): ``critics_models`` (one per provider,
"" for its default), ``critics_threshold`` (the spread that flags a split),
``critics_cap`` (USD per run), ``critics_consent`` (pictures may be sent),
``critics_uses`` (ticked last time), ``critics_briefs`` (saved custom briefs)
``critics_rubric`` (the photographer's own texts for a use) and ``critics_chooser`` (the inexpensive critic that
chooses a challenger in "One frame I nearly missed"; "" for the fast model of the first provider with a key).

The data folder is ``$PHOTOSHELL_DATA_DIR``, else ``~/.local/share/photoshell``
(the offline places live there too). Every pipeline step gets the settings
as environment variables (script_env()).
"""

import json
import os
import re
import tempfile
import threading

PROVIDERS = ("anthropic", "openai", "google")
CRITICS_DEFAULTS = {"critics_models": {p: "" for p in PROVIDERS}, "critics_threshold": 3, "critics_cap": 5.0,
                    "critics_consent": False, "critics_uses": ["fine_art", "stock"], "critics_briefs": [],
                    "critics_rubric": {}, "critics_chooser": "", "portfolio_cap": 15.0}
DEFAULTS = {"raw_edits": "sidecar", "places": "auto", "cameras": {}, "ai_search_model": "", "ai_rank_model": "",
            "raw_protect": None, "raw_protect_notice": False, "raw_shoots": [], **CRITICS_DEFAULTS}
BOOLS = ("raw_protect", "raw_protect_notice", "critics_consent")
MAX_BRIEFS = 20
BRIEF_TEXT = 400
RUBRIC_TEXT = 1000
RAW_EDITS = ("sidecar", "inside")
PLACES = ("auto", "offline")
_SEGMENT = re.compile(r"^[A-Za-z0-9 ._-]+$")
_CLOUD_MODEL = re.compile(r"^cloud:(anthropic|openai|google)/[A-Za-z0-9._-]+$")
AI_MODELS = ("ai_search_model", "ai_rank_model")
_lock = threading.Lock()


def data_dir():
    return os.environ.get("PHOTOSHELL_DATA_DIR") or os.path.join(os.path.expanduser("~"), ".local", "share",
                                                                 "photoshell")


def _path():
    return os.path.join(data_dir(), "settings.json")


def _camera_error(model, target):
    if (not isinstance(model, str) or not model.strip() or len(model) > 100 or "=" in model
            or any(ord(c) < 32 for c in model)):
        return "a camera model must be a name"
    if target is None:
        return None
    parts = target.split("/") if isinstance(target, str) else []
    if len(parts) != 2 or not all(_SEGMENT.match(p) and p.strip(" .") for p in parts):
        return "%s: a camera goes to category/equipment (letters, digits, space . _ -)" % model
    return None


def _critics_error(key, value):
    """What's wrong with a critics setting, or None."""
    import critics
    if key == "critics_models":
        if not isinstance(value, dict) or set(value) - set(PROVIDERS):
            return "critics_models maps anthropic, openai and google to a model"
        import ai_keys
        known = ai_keys.cloud_lib().MODELS
        for provider, model in value.items():
            if not (isinstance(model, str) and (not model or (_CLOUD_MODEL.match(model) and model in known
                                                              and model.startswith("cloud:%s/" % provider)))):
                return "critics_models: %s takes one of its own models, or \"\" for the default" % provider
    elif key == "critics_chooser":
        import ai_keys
        if not isinstance(value, str) or (value and value not in ai_keys.cloud_lib().MODELS):
            return "critics_chooser is one of the cloud models, or \"\" for the fast model of a provider with a key"
    elif key == "critics_threshold":
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 9:
            return "critics_threshold is a whole number from 1 to 9"
    elif key in ("critics_cap", "portfolio_cap"):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.01 <= value <= 100:
            return "%s is an amount from 0.01 to 100 (USD)" % key
    elif key == "critics_uses":
        if (not isinstance(value, list) or not all(isinstance(u, str) for u in value)
                or len(set(value)) != len(value)):
            return "critics_uses is a list of uses"
        for use in value:
            if use not in critics.USES or not critics.USES[use]["enabled"]:
                return "critics_uses: %s isn't a use the critics can judge" % use
    elif key == "critics_briefs":
        if not isinstance(value, list) or len(value) > MAX_BRIEFS:
            return "critics_briefs is a list of at most %d briefs" % MAX_BRIEFS
        names = set()
        for brief in value:
            if not isinstance(brief, dict) or set(brief) - set(critics.BRIEF_FIELDS):
                return "a brief has a name, audience, placement, aspect and must-haves"
            name = brief.get("name")
            if not isinstance(name, str) or not name.strip() or len(name) > 60:
                return "a brief's name is 1 to 60 characters"
            if name.strip().casefold() in names:
                return "two briefs are called %s" % name.strip()
            names.add(name.strip().casefold())
            if not isinstance(brief.get("aspect", "free"), str) or brief.get("aspect", "free") not in critics.ASPECTS:
                return "a brief's aspect ratio is one of %s" % ", ".join(critics.ASPECTS)
            for field in ("audience", "placement", "must"):
                text = brief.get(field, "")
                if not isinstance(text, str) or len(text) > BRIEF_TEXT:
                    return "a brief's %s is text of at most %d characters" % (field, BRIEF_TEXT)
    elif key == "critics_rubric":
        if not isinstance(value, dict):
            return "critics_rubric maps a use to its own texts"
        for use, texts in value.items():
            if use not in critics.USES:
                return "critics_rubric: unknown use %s" % use
            if not isinstance(texts, dict) or set(texts) - {"examine", "decision"}:
                return "critics_rubric: a use has examine and decision texts"
            for text in texts.values():
                if not isinstance(text, str) or len(text) > RUBRIC_TEXT:
                    return "critics_rubric: a text of at most %d characters" % RUBRIC_TEXT
    return None


def _critics_value(key, value):
    """A valid critics setting as kept (briefs and models completed with their defaults)."""
    if key == "critics_models":
        return dict({p: "" for p in PROVIDERS}, **value)
    if key in ("critics_cap", "portfolio_cap"):
        return float(value)
    if key == "critics_briefs":
        return [{"name": b["name"].strip(), "audience": b.get("audience", ""), "placement": b.get("placement", ""),
                 "aspect": b.get("aspect", "free"), "must": b.get("must", "")} for b in value]
    if key == "critics_rubric":
        return {use: {k: v for k, v in texts.items() if v.strip()} for use, texts in value.items()
                if any(v.strip() for v in texts.values())}
    return value


def _clean_critics(data, out):
    """A hand-edited file's critics settings: each valid one kept, the bad parts of a list dropped."""
    for key in CRITICS_DEFAULTS:
        if key == "critics_consent" or key not in data:
            continue
        value = data[key]
        if key == "critics_uses" and isinstance(value, list):
            value = [u for u in dict.fromkeys(value) if _critics_error(key, [u]) is None]
        elif key == "critics_briefs" and isinstance(value, list):
            kept = []
            for brief in value[:MAX_BRIEFS]:
                if _critics_error(key, kept + [brief]) is None:
                    kept.append(brief)
            value = kept
        elif key == "critics_rubric" and isinstance(value, dict):
            value = {u: t for u, t in value.items() if _critics_error(key, {u: t}) is None}
        elif key == "critics_models" and isinstance(value, dict):
            value = {p: m for p, m in value.items() if _critics_error(key, {p: m}) is None}
        if _critics_error(key, value) is None:
            out[key] = _critics_value(key, value)


def _clean(data):
    """``data``'s valid settings over the defaults (anything else is ignored)."""
    out = {"raw_edits": DEFAULTS["raw_edits"], "places": DEFAULTS["places"], "cameras": {},
           "ai_search_model": "", "ai_rank_model": "", "raw_protect": None, "raw_protect_notice": False,
           "raw_shoots": [], **json.loads(json.dumps(CRITICS_DEFAULTS))}
    if not isinstance(data, dict):
        return out
    _clean_critics(data, out)
    if data.get("raw_edits") in RAW_EDITS:
        out["raw_edits"] = data["raw_edits"]
    if data.get("places") in PLACES:
        out["places"] = data["places"]
    for key in AI_MODELS:
        if isinstance(data.get(key), str) and (not data[key] or _CLOUD_MODEL.match(data[key])):
            out[key] = data[key]
    for key in BOOLS:
        if isinstance(data.get(key), bool):
            out[key] = data[key]
    if isinstance(data.get("raw_shoots"), list):
        out["raw_shoots"] = [p for p in data["raw_shoots"] if isinstance(p, str) and p]
    cameras = data.get("cameras")
    if isinstance(cameras, dict):
        out["cameras"] = {m: t for m, t in cameras.items() if t is not None and _camera_error(m, t) is None}
    return out


def load():
    try:
        with open(_path(), encoding="utf-8") as fh:
            return _clean(json.load(fh))
    except (OSError, ValueError):
        return _clean(None)


def save(patch):
    """Apply ``patch`` (camera mappings add up; a null mapping removes one) and
    return the settings saved. ValueError names what's wrong."""
    if not isinstance(patch, dict):
        raise ValueError("Send the settings to change as an object")
    unknown = set(patch) - set(DEFAULTS)
    if unknown:
        raise ValueError("Unknown setting: %s" % ", ".join(sorted(unknown)))
    if "raw_edits" in patch and patch["raw_edits"] not in RAW_EDITS:
        raise ValueError("raw_edits is sidecar or inside")
    if "places" in patch and patch["places"] not in PLACES:
        raise ValueError("places is auto or offline")
    for key in BOOLS:
        if key in patch and not isinstance(patch[key], bool):
            raise ValueError("%s is true or false" % key)
    if "raw_shoots" in patch and not (isinstance(patch["raw_shoots"], list)
                                      and all(isinstance(p, str) and p for p in patch["raw_shoots"])):
        raise ValueError("raw_shoots is a list of folders")
    for key in AI_MODELS:
        if key in patch and not (isinstance(patch[key], str) and (not patch[key] or _CLOUD_MODEL.match(patch[key]))):
            raise ValueError("%s is a cloud model (cloud:<provider>/<model>) or empty" % key)
    for key in CRITICS_DEFAULTS:
        if key in patch and key != "critics_consent":
            problem = _critics_error(key, patch[key])
            if problem:
                raise ValueError(problem)
    if "cameras" in patch:
        if not isinstance(patch["cameras"], dict):
            raise ValueError("cameras maps a camera model to category/equipment")
        for model, target in patch["cameras"].items():
            problem = _camera_error(model, target)
            if problem:
                raise ValueError(problem)
    with _lock:
        current = load()
        for key in ("raw_edits", "places", "raw_shoots") + AI_MODELS + BOOLS:
            if key in patch:
                current[key] = patch[key]
        for key in CRITICS_DEFAULTS:
            if key in patch and key != "critics_consent":
                current[key] = _critics_value(key, patch[key])
        for model, target in (patch.get("cameras") or {}).items():
            if target is None:
                current["cameras"].pop(model, None)
            else:
                current["cameras"][model] = target
        folder = data_dir()
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".settings-", suffix=".json", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(current, fh, ensure_ascii=False, indent=1, sort_keys=True)
            os.replace(tmp, _path())
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    return current


def script_env():
    """The settings as the scripts read them."""
    settings = load()
    env = {"PHOTOSHELL_RAW_EDITS": settings["raw_edits"], "PHOTOSHELL_PLACES": settings["places"],
           "PHOTOSHELL_DATA_DIR": data_dir()}
    if isinstance(settings["raw_protect"], bool):
        env["PHOTOSHELL_RAW_PROTECT"] = "1" if settings["raw_protect"] else "0"
    return env


def first_start():
    """At the server's start: write Protect RAW originals down once (2.6). A data folder that already
    holds something is an existing installation: off, with a one-time notice; none yet: a new one, on.
    Written down, the scripts run from a shell agree with the web UI."""
    if isinstance(load()["raw_protect"], bool):
        return
    folder = data_dir()
    existing = os.path.isdir(folder) and any(True for _ in os.scandir(folder))
    save({"raw_protect": not existing, "raw_protect_notice": existing})
