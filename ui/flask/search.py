"""Run a workspace search: the library catalog when it covers the scope,
exiftool (into a temporary table with the catalog's columns) otherwise.
The SQL comes from functions/query.py, so both engines match alike."""

import concurrent.futures
import os
import sqlite3
import threading
from pathlib import Path

import listing
import sidecars
import picks as picks_store
from exiftool_service import get_service
from functions import query as Q
from functions.constants import RAW_EXTENSIONS, VIDEO_EXTENSIONS, exiftool_tag_arg, skip_folder

MAX_PATHS = 20000
_ROW_COLUMNS = "file_path, file_name, gps_latitude, caption, keywords, rating"


def _catalog(library):
    """A read-only catalog connection with the query functions, or None."""
    db = listing.catalog_path(library)
    if not os.path.isfile(db):
        return None
    conn = sqlite3.connect(Path(db).as_uri() + "?mode=ro", uri=True, timeout=5)
    Q.register_functions(conn)
    return conn


def _covers(conn, folder):
    prefix = folder.rstrip("/") + "/"
    row = conn.execute("SELECT 1 FROM photos WHERE substr(file_path, 1, ?) = ? LIMIT 1",
                       (len(prefix), prefix)).fetchone()
    return row is not None


# ---------------------------------------------------------------------------
# exiftool fallback
# ---------------------------------------------------------------------------

_cache = {}               # path -> (mtime_ns, size, record): unchanged files aren't re-read
_cache_lock = threading.Lock()
_CACHE_MAX = 100000
_SPLIT_MIN = 50           # fewer files than this aren't worth a second exiftool
_BASE_TAGS = [tag for tag, _kind in Q.COLUMNS.values() if tag]


def _stat_key(path):
    """What makes a cached record stale: the file's time and size (and, for a RAW, its sidecar's)."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (st.st_mtime_ns, st.st_size)
    return key + sidecars.stat_key(path) if sidecars.is_raw(path) else key


def _read(paths, tags, cached):
    """exiftool records by path for ``tags`` (base tags come from the cache when the file is unchanged)."""
    out, todo = {}, []
    for p in paths:
        key = _stat_key(p)
        hit = _cache.get(p) if cached else None
        if hit and key and hit[0] == key:
            out[p] = hit[1]
        else:
            todo.append((p, key))
    args = ["-fast2", "-n"] + [exiftool_tag_arg(t) for t in tags]
    service = get_service()
    # one batch per pooled exiftool (at most 400 files each), read in parallel
    workers = max(1, int(getattr(service, "pool_size", 1) or 1))
    size = min(400, max(_SPLIT_MIN, -(-len(todo) // workers)))
    batches = [todo[i:i + size] for i in range(0, len(todo), size)]

    def read(batch):
        return batch, {r.get("SourceFile", ""): r
                       for r in service.json([p for p, _k in batch], args, timeout=120)}

    if len(batches) > 1 and workers > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(read, batches))
    else:
        results = [read(b) for b in batches]
    # a RAW's sidecar values win over its own
    found = sidecars.read([p for b, _r in results for p, _k in b if sidecars.is_raw(p)])
    for batch, recs in results:
        for p, key in batch:
            rec = recs.get(p, {})
            if rec and p in found:
                rec = sidecars.overlay(rec, found[p])
            out[p] = rec
            if cached and key:
                with _cache_lock:
                    if len(_cache) >= _CACHE_MAX:
                        _cache.clear()
                    _cache[p] = (key, rec)
    return sidecars.resolve(out)            # (fields hidden in PhotoShell: not cached, a marker may change)


def _value(rec, tag):
    v = rec.get(tag.split(":")[-1])
    if isinstance(v, list):
        v = ", ".join(str(x) for x in v)
    return v


def _utf8(path):
    try:
        path.encode("utf-8")
        return True
    except UnicodeEncodeError:          # a name that isn't valid UTF-8 (kept as surrogates)
        return False


def _exif_table(folder, this_level, q, library=None, include_originals=False):
    """In-memory ``photos`` table for the files in ``folder``; (conn, tag_columns, notes)."""
    files = [i["path"] for i in listing.list_media(folder, not this_level, media="all",
                                                   include_originals=include_originals)]
    notes = []
    usable = [p for p in files if "\n" not in p and "\r" not in p and _utf8(p)]
    if len(usable) < len(files):
        notes.append("%d file(s) with a line break or an unreadable name can't be searched"
                     % (len(files) - len(usable)))
    tag_columns = dict(Q.TAG_COLUMNS)
    extra = []
    for t in q["tags"]:
        if Q.tag_column(t["tag"], tag_columns) is None and Q.valid_tag(t["tag"]):
            col = "t%d" % len(extra)
            tag_columns[t["tag"]] = col
            extra.append((col, t["tag"]))
    recs = _read(usable, _BASE_TAGS, cached=True)
    extra_recs = _read(usable, [tag for _c, tag in extra], cached=False) if extra else {}

    conn = sqlite3.connect(":memory:")
    Q.register_functions(conn)
    Q.create_table(conn, [c for c, _t in extra])
    names = [c for c in Q.COLUMNS if c != "file_path"]
    cols = ["file_path"] + names + [c for c, _t in extra]
    rows = []
    for p in usable:
        rec = recs.get(p, {})
        row = [p] + [_value(rec, Q.COLUMNS[c][0]) for c in names]
        row[1 + names.index("file_name")] = os.path.basename(p)
        row += [_value(extra_recs.get(p, {}), tag) for _c, tag in extra]
        rows.append(row)
    conn.executemany("INSERT INTO photos (%s) VALUES (%s)" % (", ".join(cols), ",".join("?" * len(cols))), rows)
    if "pick" in q.get("is", []):
        if library and picks_store.available(library):
            conn.executemany("INSERT OR IGNORE INTO picks (file_path, pick) VALUES (?, 1)",
                             [(p,) for p in picks_store.picked_under(library, folder)])
        else:
            notes.append("is:pick needs the library catalog")
    return conn, tag_columns, notes


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

def _keywords(value):
    return len([k for k in str(value or "").split(",") if k.strip()])


def _item(row, root, picked=None):
    path, name, gps, caption, keywords, rating = row
    ext = os.path.splitext(name or path)[1].lower()
    rel = os.path.relpath(os.path.dirname(path), root)
    return {
        "path": path, "name": name or os.path.basename(path), "ext": ext,
        "folder": "" if rel == "." else rel,
        "missing": not os.path.exists(path),
        "badges": {"gps": gps is not None, "caption": bool(str(caption or "").strip()),
                   "keywords": _keywords(keywords), "raw": ext in RAW_EXTENSIONS,
                   "video": ext in VIDEO_EXTENSIONS, "rating": listing._rating(rating),
                   "pick": None if picked is None else picked.get(path)},
    }


def run(q, scope, folder=None, library=None, this_level=False, page=1, per_page=120, paths_only=False,
        include_originals=False):
    """Search; returns the response body (see POST /api/query)."""
    notes = []
    conn = None
    if scope == "library":
        conn = _catalog(library)
        if conn is None:
            return {"items": [], "total": 0, "page": page, "per_page": per_page, "has_more": False,
                    "engine": "none", "notes": ["library catalog not built"]}
        engine, scope_dir, in_root, tag_columns = "catalog", library, library, Q.TAG_COLUMNS
    else:
        if library and listing_inside(folder, library):
            conn = _catalog(library)
            if conn is not None and not _covers(conn, folder):
                conn.close()
                conn = None
        if conn is not None:
            engine, scope_dir, in_root, tag_columns = "catalog", folder, library, Q.TAG_COLUMNS
        else:
            conn, tag_columns, notes = _exif_table(folder, this_level, q, library, include_originals)
            engine, scope_dir = "exiftool", folder
            in_root = library if library and listing_inside(folder, library) else folder
    try:
        where, params, more = Q.compile_query(q, in_root=in_root, scope_dir=scope_dir,
                                              this_level=this_level and scope != "library",
                                              tag_columns=tag_columns, include_originals=include_originals)
        notes += more
        total = conn.execute("SELECT count(*) FROM photos WHERE %s" % where, params).fetchone()[0]
        base = {"total": total, "engine": engine, "notes": notes}
        if paths_only:
            paths = [r[0] for r in conn.execute("SELECT file_path FROM photos WHERE %s ORDER BY %s LIMIT ?"
                                                % (where, Q.ORDER_BY), params + [MAX_PATHS])]
            base.update(paths=paths, missing=[p for p in paths if not os.path.exists(p)],
                        truncated=total > len(paths))
            return base
        rows = conn.execute("SELECT %s FROM photos WHERE %s ORDER BY %s LIMIT ? OFFSET ?"
                            % (_ROW_COLUMNS, where, Q.ORDER_BY),
                            params + [per_page, (page - 1) * per_page]).fetchall()
    except sqlite3.OperationalError as exc:
        return {"items": [], "total": 0, "page": page, "per_page": per_page, "has_more": False,
                "engine": "none", "notes": ["library catalog can't be searched (%s); update it" % exc]}
    finally:
        conn.close()
    picked = picks_store.get(library, [r[0] for r in rows]) if library else None
    base.update(items=[_item(r, scope_dir, picked) for r in rows], page=page, per_page=per_page,
                has_more=page * per_page < total)
    return base


def listing_inside(path, folder):
    real, root = os.path.realpath(path), os.path.realpath(folder)
    return real == root or real.startswith(root + os.sep)


def folder_suggestions(library, prefix, limit=50, include_originals=False):
    """Folder names below the library containing ``prefix`` (from the catalog, else the disk)."""
    conn = _catalog(library)
    if conn is not None:
        try:
            p = library.rstrip("/") + "/"
            dirs = [r[0] for r in conn.execute(
                "SELECT DISTINCT ps_dirname(file_path) FROM photos WHERE substr(file_path, 1, ?) = ?", (len(p), p))]
        except sqlite3.Error:
            dirs = None
        finally:
            conn.close()
        if dirs is not None:
            return Q.folder_names(dirs, library, prefix, limit, include_originals), "catalog"
    dirs = []
    for root, subdirs, _files in os.walk(library):
        names = set(subdirs)
        subdirs[:] = [d for d in subdirs if not skip_folder(d, names, root, include_originals)]
        dirs.append(root)
        if len(dirs) >= 5000:
            break
    return Q.folder_names(dirs, library, prefix, limit, include_originals), "scan"


AI_TEXT_COLUMNS = ["image_description", "user_comment", "caption", "headline", "keywords",
                   "city", "state", "country"]


def ai_search(keywords, scope, folder=None, library=None, in_terms=(), this_level=False, limit=200,
              include_originals=False):
    """Catalog photos ranked by how many of ``keywords`` their text mentions,
    within the scope and folder limits (the same clauses as ``run``)."""
    empty = {"items": [], "total": 0, "keywords": keywords, "engine": "none",
             "notes": ["library catalog not built"]}
    if scope == "library":
        conn, scope_dir, in_root = _catalog(library), library, library
    elif library and listing_inside(folder, library) and os.path.isfile(listing.catalog_path(library)):
        conn, scope_dir, in_root = _catalog(library), folder, library
    else:                                  # a catalog of the folder itself (the old panel's kind)
        conn, scope_dir, in_root = _catalog(folder), folder, folder
    if conn is None:
        return empty
    q = Q.normalize({"in": list(in_terms)})
    where, params, notes = Q.compile_query(q, in_root=in_root, scope_dir=scope_dir,
                                           this_level=this_level and scope != "library", include_originals=include_originals)
    text = Q._concat(AI_TEXT_COLUMNS)
    score = " + ".join("(instr(%s, ?) > 0)" % text for _k in keywords) or "0"
    score_params = [Q.fold(k) for k in keywords]
    sql = ("SELECT %s, (%s) AS score FROM photos WHERE %s AND (%s) > 0 "
           "ORDER BY score DESC, date_time_original DESC LIMIT ?" % (_ROW_COLUMNS, score, where, score))
    try:
        rows = conn.execute(sql, score_params + params + score_params + [limit]).fetchall()
    except sqlite3.OperationalError as exc:
        return dict(empty, notes=["library catalog can't be searched (%s); update it" % exc])
    finally:
        conn.close()
    picked = picks_store.get(library, [r[0] for r in rows]) if library else None
    items = []
    for row in rows:
        item = _item(row[:6], scope_dir, picked)
        item["matched_keywords"] = row[6]
        item["relevance"] = max(1, min(10, round(row[6] / max(1, len(keywords)) * 10)))
        items.append(item)
    return {"items": items, "total": len(items), "keywords": keywords, "engine": "catalog", "notes": notes}
