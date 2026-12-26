"""Which of a RAW's fields its XMP sidecar holds, and how they read.

Shared by catalog_build.sh (which imports it from here) and the web app
(ui/flask/sidecars.py loads this file). A sidecar is read with READ_ARGS
(exiftool, no group names); overlay() puts its values over the RAW's record
(exiftool names as PhotoShell reads them: Caption-Abstract, Keywords...). A
field the sidecar doesn't have keeps the RAW's value. A field hidden in
PhotoShell (raw_protect.py's markers) is gone from the result: resolve().
"""

import importlib.util
import json
import os
import subprocess

_raw_protect = None


def raw_protect():
    """scripts/lib/raw_protect.py (the markers), loaded once."""
    global _raw_protect
    if _raw_protect is None:
        spec = importlib.util.spec_from_file_location(
            "photoshell_raw_protect", os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw_protect.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _raw_protect = mod
    return _raw_protect


def resolve(records, sides=None):
    """{path: record} with the photos' hidden fields gone (the read rule: marker → sidecar → the file)."""
    return raw_protect().resolve_all(records, sides)

RAW_EXTENSIONS = frozenset([".nef", ".nrw", ".cr2", ".cr3", ".arw", ".orf", ".raf", ".rw2", ".pef", ".srw", ".x3f"])

READ_ARGS = ["-n", "-XMP-xmp:Rating", "-XMP-dc:Description", "-XMP-photoshop:Headline", "-XMP-dc:Subject",
             "-XMP-exif:GPSLatitude", "-XMP-exif:GPSLongitude", "-XMP-photoshop:City", "-XMP-photoshop:State",
             "-XMP-photoshop:Country", "-XMP-dc:Rights", "-XMP-dc:Creator"]

# sidecar tag (as READ_ARGS reads it) -> the record's tags it stands for
MAPPING = {"Rating": ["Rating"], "Description": ["Caption-Abstract"], "Headline": ["Headline"],
           "Subject": ["Keywords"], "GPSLatitude": ["GPSLatitude"], "GPSLongitude": ["GPSLongitude"],
           "City": ["City"], "State": ["Province-State"], "Country": ["Country-PrimaryLocationName"],
           "Rights": ["CopyrightNotice"], "Creator": ["Artist", "By-line"]}


def is_raw(path):
    return os.path.splitext(path)[1].lower() in RAW_EXTENSIONS


def sidecar_path(path):
    return os.path.splitext(path)[0] + ".xmp"


def sidecar_of(path):
    """A proprietary RAW's existing sidecar, or None."""
    if not is_raw(path):
        return None
    side = sidecar_path(path)
    return side if os.path.isfile(side) else None


def newest_mtime(path):
    """The photo's modification time, or its sidecar's or its markers' when newer (a change there changes
    the fields PhotoShell shows)."""
    mtime = os.path.getmtime(path)
    side = sidecar_of(path)
    if side:
        try:
            mtime = max(mtime, os.path.getmtime(side))
        except OSError:
            pass
    marked = raw_protect().marker_mtime(path)
    return max(mtime, marked) if marked else mtime


def overlay(record, side):
    """``record`` with the sidecar's values over it."""
    out = dict(record)
    for tag, targets in MAPPING.items():
        value = side.get(tag)
        if value in (None, "", []):
            continue
        for target in targets:
            out[target] = ", ".join(str(v) for v in value) if target == "Artist" and isinstance(value, list) \
                else value
    return out


def read(raws):
    """{raw: sidecar record} for the RAWs among ``raws`` that have a sidecar (one exiftool run)."""
    sides = {}
    for raw in raws:
        side = sidecar_of(raw)
        if side and "\n" not in side and "\r" not in side:
            sides[side] = raw
    if not sides:
        return {}
    proc = subprocess.run(["exiftool", "-json"] + READ_ARGS + list(sides), capture_output=True, text=True,
                          errors="surrogateescape")
    try:
        records = json.loads(proc.stdout or "[]")
    except ValueError:
        return {}
    return {sides[r["SourceFile"]]: r for r in records if r.get("SourceFile") in sides}
