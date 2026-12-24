"""XMP sidecars of proprietary RAW files (DSC_0001.xmp beside DSC_0001.NEF).

PhotoShell's own edits of a proprietary RAW go to its sidecar when it has one,
or to a new one when PhotoShell ingested the RAW (scripts/lib/common.sh,
ps_edit_target); everything that reads a RAW's fields lets the sidecar's
values win. The rule for the name is Lightroom's and Bridge's: the RAW's name
with ``.xmp`` in its folder (on a case-insensitive volume, any spelling).
"""

import os

RAW_EXTENSIONS = frozenset([".nef", ".nrw", ".cr2", ".cr3", ".arw", ".orf", ".raf", ".rw2", ".pef", ".srw", ".x3f"])


def is_raw(path):
    return os.path.splitext(path)[1].lower() in RAW_EXTENSIONS


def sidecar_path(path):
    """Where a RAW's sidecar is or would be."""
    return os.path.splitext(path)[0] + ".xmp"


def sidecar_of(path):
    """A RAW's existing sidecar, or None (also None for anything that isn't a proprietary RAW)."""
    if not is_raw(path):
        return None
    side = sidecar_path(path)
    return side if os.path.isfile(side) else None
