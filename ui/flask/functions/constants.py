"""Shared constants for the PhotoShell Flask UI."""

import functools
import os
import re

# Photo file extensions recognized by the application.
PHOTO_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic", ".heif",
    ".webp", ".bmp", ".gif", ".dng", ".nef", ".cr2", ".cr3",
    ".arw", ".orf", ".rw2", ".srw", ".raf", ".pef", ".x3f",
}

VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v"}

RAW_EXTENSIONS = {
    ".dng", ".nef", ".cr2", ".cr3", ".arw", ".orf", ".rw2", ".srw", ".raf",
    ".pef", ".x3f", ".iiq", ".3fr", ".rwl", ".raw", ".crw", ".mrw", ".dcr", ".mos",
}


_BLUR_ANALYZED_FILE = re.compile(r"^\d{4}_.")
_BLUR_SCENE_DIR = re.compile(r"^scene_\d{10}$")


@functools.lru_cache(maxsize=4096)
def _blur_output_cached(path, name, _mtime):
    try:
        with os.scandir(path) as it:
            entries = [e for e in it if not e.name.startswith(".")][:200]
    except OSError:
        return True
    if name == "analyzed":
        # only photos count: Windows' Thumbs.db / desktop.ini and the like don't
        photos = [e for e in entries if e.is_file() and os.path.splitext(e.name)[1].lower() in PHOTO_EXTENSIONS]
        return all(_BLUR_ANALYZED_FILE.match(e.name) for e in photos)
    return any(e.is_dir() and _BLUR_SCENE_DIR.match(e.name) for e in entries)


def blur_output(path, name):
    """Whether the folder ``path`` (named analyzed or scenes) is Blur's output:
    analyzed/ holds NNNN_<name> files; scenes/ holds scene_NNNNNNNNNN folders."""
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return True
    return _blur_output_cached(path, name, mtime)


def case_insensitive(folder):
    """Whether ``folder``'s volume folds letter case (as Windows drives under WSL do)."""
    try:
        from jobs import _case_insensitive          # (the lock logic's probe, cached per volume)
    except ImportError:
        return False
    try:
        return bool(_case_insensitive(folder))
    except OSError:
        return False


REJECTS = "_rejects"


def is_rejects(name, parent=None):
    """Whether ``name`` is a rejects folder (where the Cull moves rejected shots):
    exactly ``_rejects``, or any spelling when ``parent`` is on a case-insensitive volume."""
    if name == REJECTS:
        return True
    return parent is not None and name.casefold() == REJECTS and case_insensitive(parent)


def is_reference_originals(name, siblings, parent=None):
    """A shoot's reference originals: a folder named ``originals`` beside a
    folder named ``processed`` (Create Project Folders' layout). The camera
    files there are what Sync reads EXIF and names from; PhotoShell leaves
    them out of listings and whole-folder runs unless the user shows them.
    Exact names; on a case-insensitive volume (``parent`` given) either spelling."""
    if name == "originals" and "processed" in siblings:
        return True
    if parent is None or name.casefold() != "originals":
        return False
    return any(s.casefold() == "processed" for s in siblings) and case_insensitive(parent)


def _originals_at(parent, name):
    """Whether the folder ``name`` in ``parent`` is a shoot's reference originals."""
    if name.casefold() != "originals":
        return False
    try:
        with os.scandir(parent) as it:
            siblings = {e.name for e in it if e.is_dir()}
    except OSError:
        return False
    return is_reference_originals(name, siblings, parent)


def in_reference_originals(path, root):
    """Whether ``path`` lies in a shoot's reference originals below ``root``."""
    rel = os.path.relpath(path, root)
    if rel == "." or rel.startswith(".."):
        return False
    parent = root
    for part in rel.split(os.sep):
        if _originals_at(parent, part):
            return True
        parent = os.path.join(parent, part)
    return False


def inside_reference_originals(path):
    """Whether ``path`` is (in) a shoot's reference originals folder itself."""
    path = os.path.normpath(path)
    while True:
        parent, name = os.path.split(path)
        if name and _originals_at(parent, name):
            return True
        if not name or parent == path:
            return False
        path = parent


def skip_folder(name, siblings, parent=None, include_originals=False):
    """True for a subfolder that never holds the user's photos: hidden
    folders (.photoshell and the like), the Cull's _rejects/ and Blur's output
    (analyzed/ and scenes/ inside a folder, selected/ next to an analyzed/).

    With ``parent`` (the folder holding ``name``), analyzed/ and scenes/
    count as Blur's only when they look like it, so a user's own folder of
    that name is listed; without it the names alone decide."""
    if name.startswith(".") or is_rejects(name, parent):
        return True
    if not include_originals and is_reference_originals(name, siblings, parent):
        return True
    if name in ("analyzed", "scenes"):
        return parent is None or blur_output(os.path.join(parent, name), name)
    if name == "selected" and "analyzed" in siblings:
        return parent is None or blur_output(os.path.join(parent, "analyzed"), "analyzed")
    return False


def exiftool_tag_arg(name):
    """``-NAME`` for reading a tag, never an exiftool option.

    A bare ``-tagsFromFile`` or ``-restore_original`` would turn a read into
    a write, so a tag name without a group gets the ``All:`` group (an
    argument with a colon is always a tag)."""
    return "-" + name if ":" in name else "-All:" + name


# Human-readable labels used in preflight messages.
STEP_PREFLIGHT_LABELS = {
    "enable_photofolders":    "Create Project Folders",
    "enable_sync_exif":       "Sync EXIF & Rename",
    "enable_gps_gap_fill":    "GPS Gap Fill",
    "enable_gps_set_loc":     "Set GPS Location",
    "enable_extract_summary": "Extract Photo Summary",
    "enable_annotate_desc":   "Annotate (Description)",
    "enable_annotate_kw":     "Annotate (Keywords)",
    "enable_annotate_hl":     "Annotate (Headline)",
    "enable_blur":            "Detect Blurry Photos",
    "enable_geo_rename":      "Geo Rename Photos",
    "enable_gopro":           "GoPro Geo Rename",
    "enable_metadata_replace":   "Metadata Replace",
    "enable_metadata_copyright": "Copyright / Creator",
    "enable_metadata_consistency": "Consistency Audit",
    "enable_catalog_update":  "Update Catalog",
    "enable_contact_sheet":   "Contact Sheet",
    "enable_stock_compliance": "Stock Compliance",
    "enable_scrub":           "Scrub Metadata",
    "enable_edit_metadata":   "Edit metadata",
    "enable_move_rejects":    "Move rejects",
}

# Maps each step key to the external tools it requires.
STEP_TOOL_DEPS = {
    "enable_photofolders":    [],
    "enable_sync_exif":       ["exiftool"],
    "enable_gps_gap_fill":    ["exiftool"],
    "enable_gps_set_loc":     ["exiftool", "curl"],
    "enable_extract_summary": ["exiftool", "curl", "jq"],
    "enable_annotate_desc":   ["exiftool", "ollama"],
    "enable_annotate_kw":     ["exiftool", "ollama"],
    "enable_annotate_hl":     ["exiftool", "ollama"],
    "enable_blur":            ["exiftool", "imagemagick"],
    "enable_geo_rename":      ["exiftool", "curl", "jq"],
    "enable_gopro":           ["exiftool", "curl", "jq"],
    "enable_metadata_replace":   ["exiftool"],
    "enable_metadata_copyright": ["exiftool"],
    "enable_metadata_consistency": ["exiftool", "ollama"],
    "enable_catalog_update":  ["exiftool"],
    "enable_contact_sheet":   ["exiftool", "imagemagick"],
    "enable_stock_compliance": ["exiftool"],
    "enable_scrub":           ["exiftool"],
    "enable_edit_metadata":   ["exiftool"],
    "enable_move_rejects":    [],
}

# Human-readable labels for tools (used in preflight messages).
TOOL_LABELS = {
    "exiftool":    "ExifTool",
    "curl":        "curl",
    "jq":          "jq",
    "ollama":      "Ollama",
    "imagemagick": "ImageMagick (magick or convert/identify/montage)",
}

# Default step order (used when client doesn't send step_order).
DEFAULT_STEP_ORDER = [
    "enable_photofolders",
    "enable_sync_exif", "enable_gps_gap_fill", "enable_gps_set_loc", "enable_extract_summary",
    "enable_annotate_desc", "enable_annotate_kw", "enable_annotate_hl",
    "enable_metadata_consistency",
    "enable_blur", "enable_geo_rename", "enable_gopro",
    "enable_metadata_replace", "enable_metadata_copyright",
    "enable_catalog_update",
    "enable_contact_sheet", "enable_stock_compliance", "enable_scrub",
    # Hidden: the viewer's in-place edits and the Cull's move of rejects (never in the pipeline column)
    "enable_edit_metadata",
    "enable_move_rejects",
]
