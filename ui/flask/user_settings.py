"""The user's own settings, kept in PhotoShell's data folder.

``<data folder>/settings.json`` holds what the user chose once for every
folder: where PhotoShell's edits of a proprietary RAW go (``raw_edits``),
where place names come from (``places``), and which equipment folder an
unknown camera goes to on ingest (``cameras``, model -> "category/equipment"),
and the cloud models AI search and Rank with AI use (``ai_search_model``:
"" for the local model; ``ai_rank_model``: "" for the best model with a key).

The data folder is ``$PHOTOSHELL_DATA_DIR``, else ``~/.local/share/photoshell``
(the offline places live there too). Every pipeline step gets the settings
as environment variables (script_env()).
"""

import json
import os
import re
import tempfile
import threading

DEFAULTS = {"raw_edits": "sidecar", "places": "auto", "cameras": {}, "ai_search_model": "", "ai_rank_model": ""}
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


def _clean(data):
    """``data``'s valid settings over the defaults (anything else is ignored)."""
    out = {"raw_edits": DEFAULTS["raw_edits"], "places": DEFAULTS["places"], "cameras": {},
           "ai_search_model": "", "ai_rank_model": ""}
    if not isinstance(data, dict):
        return out
    if data.get("raw_edits") in RAW_EDITS:
        out["raw_edits"] = data["raw_edits"]
    if data.get("places") in PLACES:
        out["places"] = data["places"]
    for key in AI_MODELS:
        if isinstance(data.get(key), str) and (not data[key] or _CLOUD_MODEL.match(data[key])):
            out[key] = data[key]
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
    for key in AI_MODELS:
        if key in patch and not (isinstance(patch[key], str) and (not patch[key] or _CLOUD_MODEL.match(patch[key]))):
            raise ValueError("%s is a cloud model (cloud:<provider>/<model>) or empty" % key)
    if "cameras" in patch:
        if not isinstance(patch["cameras"], dict):
            raise ValueError("cameras maps a camera model to category/equipment")
        for model, target in patch["cameras"].items():
            problem = _camera_error(model, target)
            if problem:
                raise ValueError(problem)
    with _lock:
        current = load()
        for key in ("raw_edits", "places") + AI_MODELS:
            if key in patch:
                current[key] = patch[key]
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
    return {"PHOTOSHELL_RAW_EDITS": settings["raw_edits"], "PHOTOSHELL_PLACES": settings["places"],
            "PHOTOSHELL_DATA_DIR": data_dir()}
