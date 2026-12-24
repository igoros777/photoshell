"""Photo folders for the workspace: listing (optionally below the folder),
per-photo badges, folder summaries, and the folders that hold photos.

What is never listed as photos: hidden folders (``.photoshell`` and the
like) and Blur's output: ``analyzed/`` and ``scenes/`` inside a folder,
and ``selected/`` next to an ``analyzed/``. Symlinked folders are not
followed when walking below a folder (no loops).
"""

import collections
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

import picks as picks_store
from exiftool_service import ExifToolError, get_service
from functions.constants import PHOTO_EXTENSIONS, RAW_EXTENSIONS, VIDEO_EXTENSIONS, is_reference_originals, skip_folder

_BATCH = 400
_DATE = re.compile(r"^(\d{4}):(\d{2}):(\d{2})")


def _scan(folder, exts):
    """(files, subfolders) directly in ``folder``; files as (name, ext)."""
    files, dirs = [], []
    try:
        with os.scandir(folder) as it:
            for entry in it:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        dirs.append(entry.name)
                        continue
                    if not entry.is_file():
                        continue
                except OSError:
                    continue
                ext = os.path.splitext(entry.name)[1].lower()
                if ext in exts:
                    files.append((entry.name, ext))
    except OSError:
        pass
    files.sort(key=lambda f: f[0].casefold())
    dirs.sort(key=str.casefold)
    return files, dirs


def _walk(root, recursive, exts, include_originals=False, hidden=None):
    """Yield (folder, relative, files) depth-first, top level first.

    A shoot's reference originals below ``root`` are left out unless
    ``include_originals``; ``hidden``, if given, collects the folders left out
    that way."""
    stack = [(root, "")]
    while stack:
        folder, rel = stack.pop()
        files, dirs = _scan(folder, exts)
        yield folder, rel, files
        if recursive:
            names = set(dirs)
            for d in reversed(dirs):
                if skip_folder(d, names, folder, include_originals):
                    if hidden is not None and not include_originals and is_reference_originals(d, names, folder):
                        hidden.append(os.path.join(folder, d))
                    continue
                stack.append((os.path.join(folder, d), rel + "/" + d if rel else d))


def list_media(root, recursive=False, media="photos", include_originals=False, hidden=None):
    """Every photo (and video with ``media="all"``) at, or with ``recursive`` below, ``root``.
    ``hidden``, if given, collects the reference originals folders left out."""
    exts = PHOTO_EXTENSIONS | (VIDEO_EXTENSIONS if media == "all" else set())
    out = []
    for folder, rel, files in _walk(root, recursive, exts, include_originals, hidden):
        for name, ext in files:
            item = {"name": name, "path": os.path.normpath(os.path.join(folder, name)),
                    "ext": ext, "folder": rel}
            if ext in VIDEO_EXTENSIONS:
                item["video"] = True
            out.append(item)
    return out


def photo_folders(root, include_originals=False):
    """Every folder at or below ``root`` that directly holds photos."""
    return [{"path": os.path.normpath(folder), "relative": rel, "photos": len(files)}
            for folder, rel, files in _walk(root, True, PHOTO_EXTENSIONS, include_originals) if files]


def folders(root, recursive=False, include_originals=False):
    """``root`` and (with ``recursive``) every folder below it that a listing
    walks (hidden, Blur output and, unless included, reference originals left
    out), photos or not."""
    return [os.path.normpath(folder) for folder, _rel, _files in
            _walk(root, recursive, PHOTO_EXTENSIONS, include_originals)]


def originals_count(root, hidden=None):
    """How many photos the reference originals below ``root`` hold (what
    "Show originals" would add). ``hidden``: those folders, if a listing of
    ``root`` already collected them."""
    if hidden is None:
        hidden = []
        for _walked in _walk(root, True, PHOTO_EXTENSIONS, hidden=hidden):
            pass
    return sum(len(files) for folder in hidden
               for _f, _r, files in _walk(folder, True, PHOTO_EXTENSIONS, include_originals=True))


class ListingCache:
    """Page 1 takes a fresh listing; later pages of the same listing reuse it,
    so paging through a big tree is quick and pages never shift under you."""

    def __init__(self, size=8, max_age=600):
        self._entries = collections.OrderedDict()
        self._lock = threading.Lock()
        self._size, self._max_age = size, max_age

    def get(self, key, page, build):
        with self._lock:
            hit = self._entries.get(key)
            if page > 1 and hit and time.time() - hit[0] < self._max_age:
                self._entries.move_to_end(key)
                return hit[1]
        items = build()
        with self._lock:
            self._entries[key] = (time.time(), items)
            self._entries.move_to_end(key)
            while len(self._entries) > self._size:
                self._entries.popitem(last=False)
        return items


# ---------------------------------------------------------------------------
# Catalog access (read-only)
# ---------------------------------------------------------------------------

def catalog_path(library):
    return os.path.join(library, ".photoshell", "catalog.db")


def _connect(library):
    db = catalog_path(library)
    if not os.path.isfile(db):
        return None
    return sqlite3.connect(Path(db).as_uri() + "?mode=ro", uri=True, timeout=2)


def catalog_rows(library, paths=None, prefix=None):
    """Catalog rows by file path: for ``paths``, or for every row under ``prefix``.
    ``None`` when the catalog is missing or can't be read."""
    try:
        conn = _connect(library)
    except sqlite3.Error:
        return None
    if conn is None:
        return None
    cols = ("file_path, gps_latitude, gps_longitude, caption, keywords, headline, date_time_original, model, "
            "rating, file_mtime")
    rows = {}
    try:
        conn.row_factory = sqlite3.Row
        if paths is not None:
            paths = list(paths)
            for i in range(0, len(paths), 500):
                chunk = paths[i:i + 500]
                q = "SELECT %s FROM photos WHERE file_path IN (%s)" % (cols, ",".join("?" * len(chunk)))
                rows.update((r["file_path"], dict(r)) for r in conn.execute(q, chunk))
        else:
            p = prefix.rstrip("/") + "/"
            q = "SELECT %s FROM photos WHERE substr(file_path, 1, ?) = ?" % cols
            rows.update((r["file_path"], dict(r)) for r in conn.execute(q, (len(p), p)))
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    return rows


def _keyword_count(value):
    if value is None or value == "":
        return 0
    if isinstance(value, list):
        return len([v for v in value if str(v).strip()])
    return len([k for k in str(value).split(",") if k.strip()])


def _present(value):
    return value is not None and str(value).strip() != ""


# ---------------------------------------------------------------------------
# Badges and summaries
# ---------------------------------------------------------------------------

_BADGE_TAGS = ["-fast2", "-n", "-GPSLatitude", "-IPTC:Caption-Abstract", "-IPTC:Keywords", "-XMP-xmp:Rating"]
_SUMMARY_TAGS = _BADGE_TAGS + ["-IPTC:Headline", "-DateTimeOriginal", "-Model"]


def _read_tags(paths, tags):
    """exiftool records by path (a RAW's sidecar values over its own); names with a
    line break can't go through the service."""
    import sidecars
    out = {}
    usable = [p for p in paths if "\n" not in p and "\r" not in p]
    for i in range(0, len(usable), _BATCH):
        for rec in get_service().json(usable[i:i + _BATCH], tags, timeout=120):
            out[rec.get("SourceFile", "")] = rec
    return sidecars.with_sidecars(out)


def _rating(value):
    """XMP:Rating as a whole number (-1 rejected, 0 none, 1-5 stars), or None."""
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _exif_facts(rec):
    return {"gps": "GPSLatitude" in rec, "caption": _present(rec.get("Caption-Abstract")),
            "keywords": _keyword_count(rec.get("Keywords")), "headline": _present(rec.get("Headline")),
            "date": rec.get("DateTimeOriginal"), "model": rec.get("Model"), "rating": _rating(rec.get("Rating"))}


def _row_facts(row):
    return {"gps": row.get("gps_latitude") is not None, "caption": _present(row.get("caption")),
            "keywords": _keyword_count(row.get("keywords")), "headline": _present(row.get("headline")),
            "date": row.get("date_time_original"), "model": row.get("model"), "rating": _rating(row.get("rating"))}


def _fresh(row, path):
    """Whether the catalog row is at least as new as the file, and a RAW's
    sidecar (an edit since indexing makes it stale until the catalog is updated)."""
    import sidecars
    indexed = row.get("file_mtime")
    if indexed is None:
        return True
    try:
        return sidecars.newest_mtime(path) <= float(indexed) + 0.001
    except (OSError, TypeError, ValueError):
        return True


def add_badges(items, library=None):
    """Give each item ``badges``; from the catalog where it has the file (and
    the file hasn't changed since), exiftool otherwise.
    Raises ExifToolError when exiftool fails."""
    facts = {}
    if library:
        for path, row in (catalog_rows(library, paths=[i["path"] for i in items]) or {}).items():
            if _fresh(row, path):
                facts[path] = _row_facts(row)
    rest = [i["path"] for i in items if i["path"] not in facts and not i.get("video")]
    # the search engine's per-file cache: unchanged files aren't read again
    import search                         # (search imports this module)
    usable = [p for p in rest if "\n" not in p and "\r" not in p and search._utf8(p)]
    for path, rec in search._read(usable, search._BASE_TAGS, cached=True).items():
        if rec:
            facts[path] = _exif_facts(rec)
    picked = picks_store.get(library, [i["path"] for i in items]) if library else None
    for item in items:
        f = facts.get(item["path"], {})
        item["badges"] = {"gps": bool(f.get("gps")), "caption": bool(f.get("caption")),
                          "keywords": f.get("keywords", 0), "raw": item["ext"] in RAW_EXTENSIONS,
                          "video": bool(item.get("video")), "rating": f.get("rating"),
                          "pick": None if picked is None else picked.get(item["path"], False)}
    return items


def map_facts(paths, library=None):
    """{path: {lat, lon, model, date}} for the map, ``lat``/``lon`` None
    without GPS: from the catalog where it has the file (and the file hasn't
    changed since), from the search's per-file cache otherwise (signed
    decimal degrees either way). Raises ExifToolError when exiftool fails."""
    out = {}
    if library:
        for path, row in (catalog_rows(library, paths=paths) or {}).items():
            if _fresh(row, path):
                out[path] = {"lat": row.get("gps_latitude"), "lon": row.get("gps_longitude"),
                             "model": row.get("model"), "date": row.get("date_time_original")}
    import search                         # (search imports this module)
    rest = [p for p in paths if p not in out and "\n" not in p and "\r" not in p and search._utf8(p)]
    for path, rec in search._read(rest, search._BASE_TAGS, cached=True).items():
        out[path] = {"lat": rec.get("GPSLatitude"), "lon": rec.get("GPSLongitude"),
                     "model": rec.get("Model"), "date": rec.get("DateTimeOriginal")}
    for facts in out.values():
        try:
            facts["lat"], facts["lon"] = float(facts["lat"]), float(facts["lon"])
        except (TypeError, ValueError):
            facts["lat"] = facts["lon"] = None
    return out


def _day(value):
    m = _DATE.match(str(value or ""))
    if not m or m.group(1) == "0000":
        return None
    return "%s-%s-%s" % m.groups()


def summarize(items, library=None, folder=None):
    """Counts for a folder's photos: from the catalog when ``library`` is given
    (for the files it has indexed), otherwise by reading every file."""
    paths = [i["path"] for i in items if not i.get("video")]
    rows = catalog_rows(library, prefix=folder) if library and folder else None
    if rows is not None:
        indexed = [p for p in paths if p in rows]
        stale = [p for p in indexed if not _fresh(rows[p], p)]
        recs = _read_tags(stale, _SUMMARY_TAGS) if stale else {}
        facts = [_exif_facts(recs[p]) if p in recs else _row_facts(rows[p]) for p in indexed
                 if p in recs or p not in stale]
        source = "catalog"
    else:
        # the search engine's per-file cache: unchanged files aren't read again
        import search                     # (search imports this module)
        usable = [p for p in paths if "\n" not in p and "\r" not in p and search._utf8(p)]
        recs = search._read(usable, search._BASE_TAGS, cached=True)
        facts = [_exif_facts(recs[p]) for p in usable if recs.get(p)]
        source = "scan"
    days = [d for d in (_day(f["date"]) for f in facts) if d]
    cameras = collections.Counter(str(f["model"]).strip() for f in facts if _present(f["model"]))
    out = {
        "total": len(paths),
        "gps": sum(1 for f in facts if f["gps"]),
        "caption": sum(1 for f in facts if f["caption"]),
        "keywords": sum(1 for f in facts if f["keywords"]),
        "headline": sum(1 for f in facts if f["headline"]),
        "rated": sum(1 for f in facts if (f["rating"] or 0) >= 1),
        "rejected": sum(1 for f in facts if f["rating"] == -1),
        "date_min": min(days) if days else None,
        "date_max": max(days) if days else None,
        "cameras": dict(cameras.most_common()),
        "source": source,
    }
    if source == "catalog":
        out["indexed"] = len(indexed)
    return out


__all__ = ["ExifToolError", "ListingCache", "add_badges", "catalog_path", "catalog_rows",
           "list_media", "photo_folders", "skip_folder", "summarize"]
