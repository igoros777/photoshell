"""Copies of a full export.

Create Project Folders' layout keeps several versions of each export under a
shoot's ``processed/`` (``photos/exports/full``, ``social/instagram``,
``social/instagram/posted``…), each with the same file names. Within a shoot
(a folder holding both ``originals/`` and ``processed/``), a photo in a folder
named ``full`` under ``processed/`` is a *full export*; photo files elsewhere
under the same ``processed/`` with the same base name (case-insensitive, any
photo extension) are its *copies*. The AI inbox and the map's placements act
on full exports and write the same values to their copies; everything else
treats every file on its own.
"""

import os

from functions.constants import PHOTO_EXTENSIONS, skip_folder


def shoot_root(path, memo=None):
    """The nearest folder at or above ``path``'s folder that holds both
    ``originals/`` and ``processed/``, or None. ``memo`` (a dict kept for one
    batch of lookups) remembers each folder's answer."""
    folder = os.path.dirname(os.path.normpath(path)) if not os.path.isdir(path) else os.path.normpath(path)
    seen = []
    found = None
    while True:
        if memo is not None and folder in memo:
            found = memo[folder]
            break
        seen.append(folder)
        if os.path.isdir(os.path.join(folder, "originals")) and os.path.isdir(os.path.join(folder, "processed")):
            found = folder
            break
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    if memo is not None:
        for f in seen:
            memo[f] = found
    return found


# The key under which a batch's ``indexes`` keeps its shoot_root memo (never a path)
_ROOTS = ("shoot roots",)


def _stem(name):
    base, ext = os.path.splitext(name)
    return base.casefold() if ext.lower() in PHOTO_EXTENSIONS else None


def _processed_of(path, indexes=None):
    """(shoot's processed/ folder, path's parts below it), or (None, None)."""
    shoot = shoot_root(path, None if indexes is None else indexes.setdefault(_ROOTS, {}))
    if shoot is None:
        return None, None
    processed = os.path.join(shoot, "processed")
    rel = os.path.relpath(os.path.normpath(path), processed)
    if rel.startswith(".."):
        return None, None
    return processed, rel.split(os.sep)


class Index:
    """The photo files under one shoot's ``processed/``, by base name."""

    def __init__(self, processed):
        self.processed = processed
        self.full = {}       # stem -> [full export paths]
        self.others = {}     # stem -> [other paths]
        for folder, dirs, files in os.walk(processed):
            # as listings do: no hidden folders (.photoshell), no Blur output (analyzed/, selected/, scenes/)
            names = set(dirs)
            dirs[:] = sorted(d for d in dirs if not skip_folder(d, names, folder))
            is_full = os.path.basename(folder) == "full"
            for name in sorted(files):
                stem = _stem(name)
                if stem is None:
                    continue
                (self.full if is_full else self.others).setdefault(stem, []).append(os.path.join(folder, name))


def _index_for(path, indexes):
    processed, parts = _processed_of(path, indexes)
    if processed is None:
        return None
    if processed not in indexes:
        indexes[processed] = Index(processed)
    return indexes[processed]


def is_full_export(path, indexes=None):
    """Whether ``path`` is a photo directly in a folder named ``full`` under its shoot's processed/."""
    processed, parts = _processed_of(path, indexes)
    return processed is not None and len(parts) >= 2 and parts[-2] == "full" and _stem(parts[-1]) is not None


def full_export_of(path, indexes=None):
    """The full export ``path`` is (itself) or is a copy of; None if it has none."""
    indexes = {} if indexes is None else indexes
    if is_full_export(path, indexes):
        return os.path.normpath(path)
    index = _index_for(path, indexes)
    if index is None:
        return None
    found = index.full.get(_stem(os.path.basename(path)) or "")
    return found[0] if found else None


def copies_of(path, indexes=None):
    """A full export's copies (sorted); [] for any other photo."""
    indexes = {} if indexes is None else indexes
    if not is_full_export(path, indexes):
        return []
    index = _index_for(path, indexes)
    stem = _stem(os.path.basename(path))
    me = os.path.normpath(path)
    same = index.others.get(stem, []) + [p for p in index.full.get(stem, []) if p != me]
    return sorted(same)


def collapse(paths):
    """``paths`` without the copies whose full export is also in ``paths`` (order kept)."""
    indexes = {}
    given = {os.path.normpath(p) for p in paths}
    out = []
    for p in paths:
        full = full_export_of(p, indexes)
        if full is not None and full != os.path.normpath(p) and full in given:
            continue
        out.append(p)
    return out


def with_copies(paths):
    """{path: [its copies]} for each of ``paths`` (an empty list for most)."""
    indexes = {}
    return {p: copies_of(p, indexes) for p in paths}
