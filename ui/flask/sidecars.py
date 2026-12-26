"""XMP sidecars of proprietary RAW files (DSC_0001.xmp beside DSC_0001.NEF).

PhotoShell's own edits of a proprietary RAW go to its sidecar when it has one,
or to a new one when PhotoShell ingested the RAW (scripts/lib/common.sh,
ps_edit_target); everything that reads a RAW's fields lets the sidecar's
values win, and a field the sidecar lacks keeps the RAW's value. The name is
Lightroom's and Bridge's: the RAW's name with ``.xmp``, in its folder.

Which fields a sidecar holds and how they map is scripts/lib/sidecar_fields.py
(the catalog's script uses it too); this module adds reading through the
app's pooled exiftool.
"""

import importlib.util
import os

_FIELDS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "scripts", "lib",
                            "sidecar_fields.py")
_spec = importlib.util.spec_from_file_location("photoshell_sidecar_fields", _FIELDS_FILE)
_fields = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fields)

RAW_EXTENSIONS = _fields.RAW_EXTENSIONS
READ_ARGS = _fields.READ_ARGS
MAPPING = _fields.MAPPING
is_raw = _fields.is_raw
sidecar_path = _fields.sidecar_path
sidecar_of = _fields.sidecar_of
newest_mtime = _fields.newest_mtime
overlay = _fields.overlay
resolve = _fields.resolve          # (a field hidden in PhotoShell is gone: raw_protect.py's markers)


def stat_key(path):
    """(mtime_ns, size) of a sidecar (None, None without one): part of a RAW's cache key."""
    try:
        st = os.stat(sidecar_path(path))
    except OSError:
        return (None, None)
    return (st.st_mtime_ns, st.st_size)


def read(raws):
    """{raw: sidecar record} for the RAWs among ``raws`` that have a sidecar (the pooled exiftool)."""
    from exiftool_service import get_service
    sides = {}
    for raw in raws:
        side = sidecar_of(raw)
        if side and "\n" not in side and "\r" not in side:
            sides[side] = raw
    if not sides:
        return {}
    records = get_service().json(list(sides), READ_ARGS, timeout=120)
    return {sides[r["SourceFile"]]: r for r in records if r.get("SourceFile") in sides}


def with_sidecars(records):
    """{path: record} with each RAW's sidecar values over its own, and the fields hidden in PhotoShell gone
    (``_hidden``/``_conflicts`` on the photos that have any)."""
    found = read([p for p in records if is_raw(p)])
    return resolve({p: overlay(rec, found[p]) if p in found else rec for p, rec in records.items()}, found)
