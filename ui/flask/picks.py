"""Picks: PhotoShell's pick flag, kept in the library catalog's ``picks`` table.

XMP has no standard pick flag (Lightroom keeps picks in its own catalog), so
a pick is a catalog row keyed by the photo's path. Every change is recorded
in a run record by the caller, so it can be undone; these helpers only read
and write the table.
"""

import os
import sqlite3
from pathlib import Path

SCHEMA = ("CREATE TABLE IF NOT EXISTS picks (file_path TEXT PRIMARY KEY, pick INTEGER NOT NULL, "
          "updated_at TEXT)")


def db_path(library):
    return os.path.join(library, ".photoshell", "catalog.db")


def available(library):
    return bool(library) and os.path.isfile(db_path(library))


def _read(library):
    return sqlite3.connect(Path(db_path(library)).as_uri() + "?mode=ro", uri=True, timeout=5)


def _write(library):
    conn = sqlite3.connect(db_path(library), timeout=15)
    conn.execute(SCHEMA)
    return conn


def _inside(path, library):
    return path.startswith(library.rstrip("/") + "/")


def get(library, paths):
    """{path: picked} for ``paths`` (None for a photo outside the library);
    None when the library has no catalog."""
    if not available(library):
        return None
    paths = list(paths)
    out = {p: (False if _inside(p, library) else None) for p in paths}
    try:
        conn = _read(library)
    except sqlite3.Error:
        return out
    try:
        for i in range(0, len(paths), 500):
            chunk = paths[i:i + 500]
            q = "SELECT file_path FROM picks WHERE pick = 1 AND file_path IN (%s)" % ",".join("?" * len(chunk))
            for (path,) in conn.execute(q, chunk):
                out[path] = True
    except sqlite3.Error:            # an old catalog without the table: nothing picked
        pass
    finally:
        conn.close()
    return out


def picked_under(library, folder):
    """Paths picked at or below ``folder`` (for searches outside the catalog)."""
    if not available(library):
        return []
    prefix = folder.rstrip("/") + "/"
    try:
        conn = _read(library)
    except sqlite3.Error:
        return []
    try:
        return [r[0] for r in conn.execute(
            "SELECT file_path FROM picks WHERE pick = 1 AND substr(file_path, 1, ?) = ?", (len(prefix), prefix))]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def _set(conn, path, picked):
    if picked:
        conn.execute("INSERT OR REPLACE INTO picks (file_path, pick, updated_at) VALUES (?, 1, datetime('now'))",
                     (path,))
    else:
        conn.execute("DELETE FROM picks WHERE file_path = ?", (path,))


def set_many(library, paths, picked):
    """Pick (or unpick) ``paths``; the changes made, as [{path, before, after}]."""
    before = get(library, paths) or {}
    changes = [{"path": p, "before": bool(before.get(p)), "after": bool(picked)}
               for p in dict.fromkeys(paths) if bool(before.get(p)) != bool(picked)]
    if changes:
        conn = _write(library)
        try:
            for c in changes:
                _set(conn, c["path"], c["after"])
            conn.commit()
        finally:
            conn.close()
    return changes


def revert(library, changes):
    """Undo recorded ``changes``; (the reverse changes made, the ones skipped).

    A pick changed again since the run (its value isn't the run's ``after``)
    is left alone, as undo does for metadata."""
    now = get(library, [c["path"] for c in changes]) or {}
    done, skipped = [], []
    for c in changes:
        if bool(now.get(c["path"])) != c["after"]:
            skipped.append(c["path"])
        else:
            done.append({"path": c["path"], "before": c["after"], "after": c["before"]})
    if done:
        conn = _write(library)
        try:
            for c in done:
                _set(conn, c["path"], c["after"])
            conn.commit()
        finally:
            conn.close()
    return done, skipped


def rename(library, pairs):
    """Carry picks along when photos are renamed: ``pairs`` of (old path, new path)."""
    pairs = [(old, new) for old, new in pairs if old != new]
    if not pairs or not available(library):
        return
    conn = _write(library)
    try:
        for old, new in pairs:
            conn.execute("UPDATE OR REPLACE picks SET file_path = ? WHERE file_path = ?", (new, old))
        conn.commit()
    finally:
        conn.close()
