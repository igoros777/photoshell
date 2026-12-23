"""The workspace search: a parsed query (static/js/modules/query.js) -> SQL.

The same SQL runs on the library catalog (``<library>/.photoshell/catalog.db``)
and, for a folder the catalog doesn't cover, on a temporary in-memory table
filled from exiftool with the same columns, so both engines match alike.

SQL is built only from the whitelisted maps below; every value is a bound
parameter. Text matching uses ``instr`` on case-folded text: literal by
construction (``%`` and ``_`` are never wildcards). The connection needs
``register_functions``.
"""

import math
import os
import re
import unicodedata

from functions.constants import PHOTO_EXTENSIONS, VIDEO_EXTENSIONS, skip_folder


class QueryError(ValueError):
    """A request that isn't a valid query (HTTP 400)."""


FIELDS = {
    "camera": ["model"], "lens": ["lens_model"], "iso": ["iso"], "f": ["f_number"],
    "focal": ["focal_length"], "date": ["date_time_original"], "kw": ["keywords"],
    "caption": ["caption"], "headline": ["headline"], "description": ["image_description"],
    "place": ["city", "state", "country"], "file": ["file_name"], "rating": ["rating"],
}
NUMBER_FIELDS = {"iso", "f", "focal", "rating"}
TEXT_OPS = {"contains"}
NUMBER_OPS = {"=", ">", ">=", "<", "<=", "range"}
DATE_OPS = {"prefix", "range", ">", ">=", "<", "<="}
HAS = {"gps": "gps_latitude", "caption": "caption", "keywords": "keywords",
       "headline": "headline", "description": "image_description", "rating": "rating"}
HAS_UNSUPPORTED = set()
IS_FLAGS = {"reject", "pick"}

TEXT_COLUMNS = ["file_name", "make", "model", "lens_model", "image_description", "user_comment",
                "headline", "caption", "keywords", "city", "state", "country"]
GROUP_COLUMNS = {
    "exif": ["make", "model", "lens_model", "image_description", "user_comment"],
    "iptc": ["headline", "caption", "keywords", "copyright", "credit", "source", "city", "state", "country"],
}

# Every column the catalog has that searches use, with its exiftool tag (for
# the fallback) and its SQL type.
COLUMNS = {
    "file_path": (None, "TEXT"), "file_name": ("FileName", "TEXT"),
    "make": ("Make", "TEXT"), "model": ("Model", "TEXT"), "lens_model": ("LensModel", "TEXT"),
    "date_time_original": ("DateTimeOriginal", "TEXT"), "f_number": ("FNumber", "REAL"),
    "focal_length": ("FocalLength", "REAL"), "iso": ("ISO", "INTEGER"),
    "gps_latitude": ("GPSLatitude", "REAL"), "gps_longitude": ("GPSLongitude", "REAL"),
    "image_description": ("ImageDescription", "TEXT"),
    "user_comment": ("UserComment", "TEXT"), "headline": ("IPTC:Headline", "TEXT"),
    "caption": ("IPTC:Caption-Abstract", "TEXT"), "keywords": ("IPTC:Keywords", "TEXT"),
    "copyright": ("IPTC:CopyrightNotice", "TEXT"), "credit": ("IPTC:Credit", "TEXT"),
    "source": ("IPTC:Source", "TEXT"), "city": ("IPTC:City", "TEXT"),
    "state": ("IPTC:Province-State", "TEXT"), "country": ("IPTC:Country-PrimaryLocationName", "TEXT"),
    "rating": ("XMP-xmp:Rating", "INTEGER"),
}

# tag: tokens the catalog can answer (the tag name, with or without a group).
TAG_COLUMNS = {
    "filename": "file_name", "make": "make", "model": "model", "lensmodel": "lens_model",
    "datetimeoriginal": "date_time_original", "fnumber": "f_number", "focallength": "focal_length",
    "iso": "iso", "gpslatitude": "gps_latitude", "imagedescription": "image_description",
    "usercomment": "user_comment", "headline": "headline", "caption-abstract": "caption",
    "keywords": "keywords", "copyrightnotice": "copyright", "credit": "credit", "source": "source",
    "city": "city", "province-state": "state", "country-primarylocationname": "country",
    "rating": "rating",
}
_TAG_GROUPS_IGNORED = {"exif", "iptc", "file", "ifd0", "exififd", "composite", ""}
_TAG_NAME = re.compile(r"^(?:([A-Za-z][A-Za-z0-9_-]*):)?([A-Za-z][A-Za-z0-9_-]*)$")


def tag_column(tag, tag_columns):
    """The column for a ``tag:`` token's tag, or None."""
    m = _TAG_NAME.match(tag or "")
    if not m:
        return None
    group = (m.group(1) or "").lower()
    if tag in tag_columns:
        return tag_columns[tag]
    if group in _TAG_GROUPS_IGNORED:
        return tag_columns.get(m.group(2).lower())
    return None


def valid_tag(tag):
    return bool(_TAG_NAME.match(tag or ""))


# ---------------------------------------------------------------------------
# Request validation
# ---------------------------------------------------------------------------

def _strings(value, name):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise QueryError("%s must be a list of text" % name)
    return [v for v in value if v.strip()]


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise QueryError("%s must be a number" % name)
    return value


_DATE_VALUE = re.compile(r"^\d{4}(?:-\d{2}){0,2}$")


def _date(value, name):
    if not isinstance(value, str) or not _DATE_VALUE.match(value):
        raise QueryError("%s must be a date like 2025-06-01" % name)
    return value


def _filter(f):
    if not isinstance(f, dict):
        raise QueryError("each filter must be an object")
    field, op = f.get("field"), f.get("op")
    if field not in FIELDS:
        raise QueryError("unknown field: %s" % field)
    out = {"field": field, "op": op}
    if field in NUMBER_FIELDS:
        if op not in NUMBER_OPS:
            raise QueryError("%s can't use %s" % (field, op))
        if op == "range":
            out["min"], out["max"] = _number(f.get("min"), field), _number(f.get("max"), field)
        else:
            out["value"] = _number(f.get("value"), field)
    elif field == "date":
        if op not in DATE_OPS:
            raise QueryError("date can't use %s" % op)
        if op == "range":
            out["min"], out["max"] = _date(f.get("min"), "date"), _date(f.get("max"), "date")
        else:
            out["value"] = _date(f.get("value"), "date")
    else:
        if op not in TEXT_OPS or not isinstance(f.get("value"), str):
            raise QueryError("%s needs text to look for" % field)
        out["value"] = f["value"]
    return out


def normalize(body):
    """The query parts of a request body, validated (raises QueryError)."""
    groups = body.get("groups") or {}
    if not isinstance(groups, dict):
        raise QueryError("groups must be an object")
    filters = body.get("filters") or []
    tags = body.get("tags") or []
    if not isinstance(filters, list) or not isinstance(tags, list):
        raise QueryError("filters and tags must be lists")
    kind = body.get("type")
    if kind not in (None, "", "photo", "video"):
        raise QueryError("type must be photo or video")
    q = {
        "in": _strings(body.get("in"), "in"),
        "text": _strings(body.get("text"), "text"),
        "regex": _strings(body.get("regex"), "regex"),
        "filters": [_filter(f) for f in filters],
        "has": _strings(body.get("has"), "has"),
        "missing": _strings(body.get("missing"), "missing"),
        "type": kind or None,
        "is": _strings(body.get("is"), "is"),
        "tags": [],
        "groups": {"exif": _strings(groups.get("exif"), "exif"), "iptc": _strings(groups.get("iptc"), "iptc")},
    }
    for t in tags:
        if (not isinstance(t, dict) or not isinstance(t.get("tag"), str) or t.get("op") not in ("eq", "re")
                or not isinstance(t.get("value"), str)):
            raise QueryError("each tag needs tag, op (eq or re) and value")
        q["tags"].append({"tag": t["tag"], "op": t["op"], "value": t["value"]})
    for name in q["has"] + q["missing"]:
        if name not in HAS and name not in HAS_UNSUPPORTED:
            raise QueryError("unknown has: %s" % name)
    for name in q["is"]:
        if name not in IS_FLAGS:
            raise QueryError("unknown is: %s" % name)
    return q


# ---------------------------------------------------------------------------
# SQL
# ---------------------------------------------------------------------------

def fold(value):
    """Case-insensitive, Unicode-normalised text: an NFD "Zoe\u0308" (as a Mac
    writes folder names) matches a typed NFC "zo\u00eb"."""
    return "" if value is None else unicodedata.normalize("NFC", str(value)).casefold()


def _concat(cols):
    return "ps_fold(" + " || char(31) || ".join("coalesce(%s, '')" % c for c in cols) + ")"


def _present(col):
    return "(%s IS NOT NULL AND %s != '')" % (col, col)


_DAY = "replace(substr(date_time_original, 1, 10), ':', '-')"
_HAS_DATE = "(date_time_original IS NOT NULL AND date_time_original != '' AND substr(date_time_original, 1, 4) != '0000')"


def _filter_sql(f):
    cols = FIELDS[f["field"]]
    op = f["op"]
    if f["field"] in NUMBER_FIELDS:
        col = cols[0]
        if f["field"] == "rating":
            col = "coalesce(rating, 0)"         # an unrated photo has 0 stars (rating:0, rating:<=2)
        if op == "range":
            return "%s BETWEEN ? AND ?" % col, [f["min"], f["max"]]
        if op == "=":
            return "abs(%s - ?) < 0.05" % col, [f["value"]]
        return "%s %s ?" % (col, op), [f["value"]]
    if f["field"] == "date":
        if op == "prefix":
            return "%s AND substr(%s, 1, ?) = ?" % (_HAS_DATE, _DAY), [len(f["value"]), f["value"]]
        if op == "range":
            return ("%s AND %s >= ? AND substr(%s, 1, ?) <= ?" % (_HAS_DATE, _DAY, _DAY),
                    [f["min"], len(f["max"]), f["max"]])
        if op in (">=", "<"):
            return "%s AND %s %s ?" % (_HAS_DATE, _DAY, op), [f["value"]]
        return "%s AND substr(%s, 1, ?) %s ?" % (_HAS_DATE, _DAY, op), [len(f["value"]), f["value"]]
    return "instr(%s, ?) > 0" % _concat(cols), [fold(f["value"])]


def compile_query(q, in_root, scope_dir, this_level=False, tag_columns=None, include_originals=False):
    """(where, params, notes) for a normalized query.

    ``scope_dir``: only rows at (``this_level``) or below this folder.
    ``in_root``: ``in:`` terms match the folder path relative to it.
    ``tag_columns``: which ``tag:`` tags have a column (others are noted).
    """
    tag_columns = TAG_COLUMNS if tag_columns is None else tag_columns
    where, params, notes = [], [], []
    if this_level:
        where.append("ps_dirname(file_path) = ?")
        params.append(scope_dir)
    else:
        prefix = scope_dir.rstrip("/") + "/"
        where.append("substr(file_path, 1, ?) = ?")
        params += [len(prefix), prefix]
    where.append("ps_visible(file_path, ?, ?)")
    params += [scope_dir, 1 if include_originals else 0]
    where.append("ps_kind(file_name) = ?")
    params.append(q["type"] or "photo")

    for term in q["in"]:
        where.append("instr(ps_fold(ps_reldir(file_path, ?)), ?) > 0")
        params += [in_root, fold(term)]
    for word in q["text"]:
        where.append("instr(%s, ?) > 0" % _concat(TEXT_COLUMNS))
        params.append(fold(word))
    for pattern in q["regex"]:
        try:
            re.compile(pattern)
        except re.error:
            notes.append("/%s/ isn't a valid pattern; ignored" % pattern)
            continue
        where.append("ps_rx(?, %s)" % ", ".join(TEXT_COLUMNS))      # anchors apply to each field
        params.append(pattern)
    for f in q["filters"]:
        sql, p = _filter_sql(f)
        where.append(sql)
        params += p
    for name in q["has"]:
        if name in HAS_UNSUPPORTED:
            notes.append("has:%s isn't in the library catalog yet; ignored" % name)
            continue
        col = HAS[name]
        if name == "rating":
            where.append("coalesce(rating, 0) >= 1")
            continue
        where.append("%s IS NOT NULL" % col if name == "gps" else _present(col))
    for name in q["missing"]:
        if name in HAS_UNSUPPORTED:
            notes.append("!%s isn't in the library catalog yet; ignored" % name)
            continue
        col = HAS[name]
        if name == "rating":
            where.append("coalesce(rating, 0) = 0")
            continue
        where.append("%s IS NULL" % col if name == "gps" else "NOT %s" % _present(col))
    for name in q["is"]:
        if name == "reject":
            where.append("rating = -1")
        else:
            where.append("file_path IN (SELECT file_path FROM picks WHERE pick = 1)")
    for group, words in q["groups"].items():
        for word in words:
            where.append("instr(%s, ?) > 0" % _concat(GROUP_COLUMNS[group]))
            params.append(fold(word))
    for t in q["tags"]:
        col = tag_column(t["tag"], tag_columns)
        if not col:
            notes.append("tag:%s isn't in the library catalog; ignored" % t["tag"])
            continue
        if t["op"] == "eq":
            where.append("ps_fold(trim(coalesce(%s, ''))) = ?" % col)
            params.append(fold(t["value"]).strip())
        else:
            try:
                re.compile(t["value"])
            except re.error:
                notes.append("tag:%s~%s isn't a valid pattern; ignored" % (t["tag"], t["value"]))
                continue
            where.append("coalesce(%s, '') REGEXP ?" % col)
            params.append(t["value"])
    return " AND ".join(where), params, notes


ORDER_BY = "ps_fold(ps_dirname(file_path)), ps_fold(file_name)"


# ---------------------------------------------------------------------------
# Connection functions
# ---------------------------------------------------------------------------

def _regexp(pattern, value):
    try:
        return re.search(pattern, "" if value is None else str(value), re.IGNORECASE) is not None
    except re.error:
        return False


def _reldir(path, root):
    rel = os.path.relpath(os.path.dirname(path), root)
    return "" if rel == "." else rel


def _kind(name):
    ext = os.path.splitext(name or "")[1].lower()
    if ext in VIDEO_EXTENSIONS:
        return "video"
    return "photo" if ext in PHOTO_EXTENSIONS else ""


def register_functions(conn):
    """Install the SQL functions the queries use on ``conn``."""
    seen = {}

    def visible(path, root, include_originals=0):
        rel = os.path.relpath(os.path.dirname(path), root)
        if rel == ".":
            return True
        if rel.startswith(".."):
            return False
        parent = root
        for part in rel.split(os.sep):
            key = (parent, part, bool(include_originals))
            if key not in seen:
                seen[key] = not skip_folder(part, _siblings(parent, part), parent, bool(include_originals))
            if not seen[key]:
                return False
            parent = os.path.join(parent, part)
        return True

    conn.create_function("ps_fold", 1, fold, deterministic=True)
    conn.create_function("regexp", 2, _regexp, deterministic=True)
    conn.create_function("ps_rx", -1, lambda pattern, *values: any(_regexp(pattern, v) for v in values if v),
                         deterministic=True)
    conn.create_function("ps_dirname", 1, lambda p: os.path.dirname(p or ""), deterministic=True)
    conn.create_function("ps_reldir", 2, _reldir, deterministic=True)
    conn.create_function("ps_kind", 1, _kind, deterministic=True)
    conn.create_function("ps_visible", 3, visible)


def create_table(conn, extra_columns=()):
    """An empty ``photos`` table with the searched columns (exiftool fallback)."""
    cols = ["%s %s" % (name, kind) for name, (_tag, kind) in COLUMNS.items()]
    cols += ["%s TEXT" % c for c in extra_columns]
    conn.execute("CREATE TABLE photos (%s)" % ", ".join(cols))
    conn.execute("CREATE TABLE picks (file_path TEXT PRIMARY KEY, pick INTEGER NOT NULL, updated_at TEXT)")


def _siblings(parent, part):
    """The sibling names skip_folder's rules look at, as far as they matter for ``part``."""
    if part == "selected" and os.path.isdir(os.path.join(parent, "analyzed")):
        return {"analyzed"}
    if part.casefold() == "originals":
        try:
            with os.scandir(parent) as it:
                return {e.name for e in it if e.is_dir() and e.name.casefold() == "processed"}
        except OSError:
            return set()
    return set()


def folder_names(dirs, root, prefix, limit=50, include_originals=False):
    """Distinct folder names below ``root`` (from ``dirs``) containing ``prefix``, case-insensitively."""
    want = fold(prefix)
    names = set()
    for d in dirs:
        rel = os.path.relpath(d, root)
        if rel == "." or rel.startswith(".."):
            continue
        parts = rel.split(os.sep)
        if any(skip_folder(p, _siblings(os.path.join(root, *parts[:i]), p) - {"analyzed"},
                           os.path.join(root, *parts[:i]), include_originals) and p != "selected"
               for i, p in enumerate(parts)):
            continue
        names.update(p for p in parts if want in fold(p))
    return sorted(names, key=fold)[:limit]
