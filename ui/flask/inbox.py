"""The AI inbox: text Annotate suggested (``--suggest``) that waits for approval.

Suggestions live beside the photos, in each photo's own folder:
``<folder>/.photoshell/inbox.json``, so they are found however the shoot is
opened (the shoot, ``exports/full``, or Library scope). One entry per photo
and field (``caption``, ``keywords``, ``headline``); a newer suggestion
replaces the older. Keywords (the suggestion and the field's value when it
was suggested) are kept as lists.

File format: ``{"version": 1, "photos": {"<file name>": {"<field>":
{"value", "current", "model", "prompt", "created_at"}}}}``.
"""

import json
import os
import tempfile
import threading
import time

FIELDS = ("caption", "keywords", "headline")

_locks = {}
_locks_lock = threading.Lock()


def _store(folder):
    return os.path.join(folder, ".photoshell", "inbox.json")


def _lock(folder):
    key = os.path.realpath(folder)
    with _locks_lock:
        return _locks.setdefault(key, threading.Lock())


def _read(folder):
    try:
        with open(_store(folder), encoding="utf-8", errors="surrogateescape") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    photos = data.get("photos") if isinstance(data, dict) else None
    return photos if isinstance(photos, dict) else {}


def _write(folder, photos):
    path = _store(folder)
    photos = {name: fields for name, fields in photos.items() if fields}
    if not photos:
        try:
            os.remove(path)
        except OSError:
            pass
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".inbox-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as fh:
            json.dump({"version": 1, "photos": photos}, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def keyword_list(value):
    """Keywords as a list of stripped words (from a list or a comma-separated string)."""
    if value is None:
        return []
    words = value if isinstance(value, list) else str(value).split(",")
    return [str(w).strip() for w in words if str(w).strip()]


def _normal(field, value):
    if field == "keywords":
        return value if isinstance(value, list) else keyword_list(value)
    return "" if value is None else str(value)


def add(path, field, value, model="", prompt="", current=""):
    """Keep a suggestion for ``path``'s ``field`` (replacing an older one)."""
    if field not in FIELDS:
        raise ValueError("unknown inbox field: %s" % field)
    folder, name = os.path.split(os.path.abspath(path))
    with _lock(folder):
        photos = _read(folder)
        photos.setdefault(name, {})[field] = {
            "value": _normal(field, value), "current": _normal(field, current),
            "model": str(model or ""), "prompt": str(prompt or ""), "created_at": time.time(),
        }
        _write(folder, photos)


def for_photo(path):
    """{field: entry} for ``path`` (each entry with ``path`` and ``field``)."""
    folder, name = os.path.split(os.path.abspath(path))
    fields = _read(folder).get(name) or {}
    return {f: dict(e, path=os.path.join(folder, name), field=f) for f, e in fields.items() if f in FIELDS}


def entries(folders):
    """Every suggestion kept in ``folders`` (photo by photo, in name order)."""
    out = []
    for folder in folders:
        photos = _read(folder)
        for name in sorted(photos, key=str.casefold):
            for field in FIELDS:
                entry = (photos[name] or {}).get(field)
                if entry:
                    out.append(dict(entry, path=os.path.join(folder, name), field=field))
    return out


def discard(path, fields=None):
    """Drop ``path``'s suggestions (only ``fields``, if given); how many went."""
    folder, name = os.path.split(os.path.abspath(path))
    with _lock(folder):
        photos = _read(folder)
        mine = photos.get(name) or {}
        gone = [f for f in list(mine) if fields is None or f in fields]
        for f in gone:
            del mine[f]
        if gone:
            photos[name] = mine
            _write(folder, photos)
        return len(gone)


def rename(pairs):
    """Suggestions follow photos a run (or an undo) renamed or moved: (old, new) pairs."""
    for old, new in pairs:
        old_folder, old_name = os.path.split(os.path.abspath(old))
        new_folder, new_name = os.path.split(os.path.abspath(new))
        with _lock(old_folder):
            photos = _read(old_folder)
            moved = photos.pop(old_name, None)
            if not moved:
                continue
            _write(old_folder, photos)
        with _lock(new_folder):
            photos = _read(new_folder)
            photos[new_name] = dict(photos.get(new_name) or {}, **moved)
            _write(new_folder, photos)
