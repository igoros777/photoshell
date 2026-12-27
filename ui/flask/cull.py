"""The Cull: a folder's photos as shots, with the scores scripts/lib/cull_index.py keeps.

A shot is a RAW (proprietary or DNG) and a JPG/HEIC with the same base name
(any case), in the same folder or in sibling raw/ (or dng/) and jpg/ folders
under one parent, as Create Project Folders lays a camera out. Every other
file is a shot of its own. A shot is shown, and scored, from its JPG, else
from the file itself.
"""

import importlib.util
import os

import copies
from functions.constants import RAW_EXTENSIONS

_ENGINE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "scripts", "lib",
                            "cull_index.py")
ENGINE = os.path.normpath(_ENGINE_FILE)
_spec = importlib.util.spec_from_file_location("photoshell_cull_index", ENGINE)
engine = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(engine)

SHOWN_EXTENSIONS = frozenset([".jpg", ".jpeg", ".heic", ".heif", ".hif"])
RAW_DIRS = frozenset(["raw", "dng"])
SHOWN_DIRS = frozenset(["jpg", "jpeg", "heic", "hif"])


def _key(path):
    """Files with the same key may be one shot: same folder, or sibling raw/jpg folders."""
    folder, name = os.path.split(path)
    stem = os.path.splitext(name)[0].casefold()
    if os.path.basename(folder).casefold() in RAW_DIRS | SHOWN_DIRS:
        return ("siblings", os.path.dirname(folder), stem)
    return ("folder", folder, stem)


def _kind(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in SHOWN_EXTENSIONS:
        return "shown"
    if ext in RAW_EXTENSIONS:
        return "raw"
    return None


def _rank(path):
    """Which file of a shot is shown: a JPG/HEIC, else another non-RAW (a TIFF), else the RAW."""
    kind = _kind(path)
    return 0 if kind == "shown" else (2 if kind == "raw" else 1)


def pair_shots(paths):
    """[{"show", "files"}] for ``paths``, in their order; files[0] is the shown file.

    Every file with a shot's name in its folder (or in the camera's sibling raw/, dng/ and
    jpg/ folders) belongs to it, so the shot moves whole: a NEF, its JPG, a DNG made from it."""
    shots, by_key = [], {}
    for path in paths:
        key = _key(path)
        shot = by_key.get(key)
        if shot is None:
            shot = by_key[key] = {"show": path, "files": []}
            shots.append(shot)
        shot["files"].append(path)
    for shot in shots:
        best = min(range(len(shot["files"])), key=lambda i: (_rank(shot["files"][i]), i))
        shot["files"].insert(0, shot["files"].pop(best))
        shot["show"] = shot["files"][0]
    return shots


def cull_folder(folder):
    """The folder to cull for an open ``folder``: a camera's raw/ (or dng/) or jpg/ folder
    with a partner folder beside it is culled as their parent, so its shots keep both
    files (culling jpg/ alone would move a reject's JPG and leave its NEF)."""
    name = os.path.basename(os.path.normpath(folder)).casefold()
    layout = RAW_DIRS | SHOWN_DIRS
    if name not in layout:
        return folder
    parent = os.path.dirname(os.path.normpath(folder))
    partners = RAW_DIRS if name in SHOWN_DIRS else SHOWN_DIRS
    try:
        siblings = [d for d in os.listdir(parent) if os.path.isdir(os.path.join(parent, d))]
    except OSError:
        return folder
    return parent if any(d.casefold() in partners for d in siblings) else folder


def rejects_root(folder):
    """Where rejected shots go under: the shoot (_rejects/ beside originals/), else the folder itself."""
    return copies.shoot_root(folder) or folder


def load_index(folder):
    return engine.load(folder)


def crop(path, fx, fy, size=800):
    """A ``size`` x ``size`` crop (at most the photo's size) of the upright photo at full
    resolution, centred on (fx, fy) (0-1) and kept inside it, as JPEG bytes.
    A RAW is read from its embedded JPEG. Raises ValueError when nothing decodes."""
    import io
    orientation = None
    if os.path.splitext(path)[1].lower() in RAW_EXTENSIONS:
        orientation = (engine.read_tags([path], 1).get(os.path.realpath(path)) or {}).get("Orientation")
    img = engine.open_upright(path, orientation if isinstance(orientation, int) else None)
    w, h = img.size
    cw, ch = min(size, w), min(size, h)
    left = int(round(min(max(fx * w - cw / 2, 0), w - cw)))
    top = int(round(min(max(fy * h - ch / 2, 0), h - ch)))
    out = img.crop((left, top, left + cw, top + ch)).convert("RGB")
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def _shown_candidates(path):
    """Where a photo's scores may be: the file itself, else (a RAW) its JPG/HEIC partner's."""
    out = [path]
    if _kind(path) != "raw":
        return out
    folder, name = os.path.split(path)
    stem = os.path.splitext(name)[0].casefold()
    places = [folder]
    if os.path.basename(folder).casefold() in RAW_DIRS:
        parent = os.path.dirname(folder)
        try:
            places += [os.path.join(parent, d) for d in os.listdir(parent) if d.casefold() in SHOWN_DIRS]
        except OSError:
            pass
    for place in places:
        try:
            names = os.listdir(place)
        except OSError:
            continue
        out += [os.path.join(place, n) for n in sorted(names)
                if os.path.splitext(n)[0].casefold() == stem and _kind(n) == "shown"]
    return out


def similar(path, bits=10, limit=50):
    """A photo's near-duplicates (hashes at most ``bits`` apart), from the cull index of its
    folder or the nearest folder above it that scored it (or its JPG, for a RAW).

    {"prepared": bool, "items": [{"path", "name", "distance"}]}: shown files that are still
    there, nearest first, the photo (and its pair) left out."""
    real = os.path.realpath(path)
    candidates = [os.path.realpath(p) for p in _shown_candidates(real)]
    folder = os.path.dirname(real)
    for _level in range(12):
        entries = load_index(folder)
        if entries:
            root = os.path.realpath(folder)
            mine = None
            for cand in candidates:
                entry = entries.get(os.path.relpath(cand, root))
                if entry is not None:
                    mine = (cand, entry)
                    break
            if mine is not None:
                own, entry = mine
                if not entry.get("hash"):
                    return {"prepared": True, "items": []}
                found = []
                for rel, other in entries.items():
                    other_path = os.path.join(root, rel)
                    if other_path in candidates or not other.get("hash"):
                        continue
                    distance = hamming(entry["hash"], other["hash"])
                    if distance <= bits and os.path.isfile(other_path):
                        found.append({"path": other_path, "name": os.path.basename(rel), "distance": distance})
                found.sort(key=lambda i: (i["distance"], i["name"].casefold(), i["path"]))
                return {"prepared": True, "items": found[:limit]}
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    return {"prepared": False, "items": []}


def hamming(a, b):
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def _model(value):
    return str(value) if value is not None else None


def valid_entry(entry, path, rec):
    """The index entry for ``path`` when it still describes the file (``rec``: its exiftool record)."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    dto = rec.get("DateTimeOriginal") if rec else None
    if engine.entry_valid(entry, dto if isinstance(dto, str) else None, _model(rec.get("Model") if rec else None),
                          st.st_size, st.st_mtime_ns):
        return entry
    return None


def _records(paths):
    """exiftool records (cached) for the capture time and camera of ``paths``."""
    import search
    usable = [p for p in paths if "\n" not in p and "\r" not in p and search._utf8(p)]
    return search._read(usable, search._BASE_TAGS, cached=True)


def _entries(folder, shown, recs):
    """{shown path: its valid index entry or None}."""
    entries = load_index(folder)
    root = os.path.realpath(folder)
    return {path: valid_entry(entries.get(os.path.relpath(os.path.realpath(path), root)), path, recs.get(path))
            for path in shown}


def unprepared(folder, items, retry_errors=False):
    """The shown files of ``items`` (list_media's, below ``folder``) without valid scores
    (``retry_errors``: and those that couldn't be read)."""
    shown = [s["show"] for s in pair_shots([i["path"] for i in items])]
    if not load_index(folder):          # (nothing scored here yet: no need to read every frame's EXIF to say so)
        return shown
    valid = _entries(folder, shown, _records(shown))
    return [p for p in shown if not valid[p] or (retry_errors and valid[p].get("error"))]


def shots(folder, items, library=None):
    """The Cull's shots of ``folder`` from its listed photos (``items``: list_media's, below it).

    Each: {"id", "files", "show", "name", "folder", "time", "sharpness", "hash", "focus",
    "error", "rating", "pick"}, ordered by capture time, then name (no time: last, by name);
    and how many have valid scores."""
    import listing
    by_path = {i["path"]: i for i in items}
    paired = pair_shots([i["path"] for i in items])
    shown = [dict(by_path[s["show"]]) for s in paired]
    listing.add_badges(shown, library)
    recs = _records([s["show"] for s in paired])
    valid = _entries(folder, [s["show"] for s in paired], recs)
    out, prepared = [], 0
    for shot, item in zip(paired, shown):
        path = shot["show"]
        rec = recs.get(path) or {}
        entry = valid[path] or {}
        prepared += 1 if valid[path] else 0
        time_ = entry.get("time")
        if time_ is None:
            time_ = engine.capture_time(rec.get("DateTimeOriginal"))
        badges = item.get("badges") or {}
        where = os.path.relpath(os.path.dirname(path), folder)
        out.append({"id": path, "files": shot["files"], "show": path, "name": os.path.basename(path),
                    "folder": "" if where == "." else where.replace(os.sep, "/"),
                    "time": time_, "sharpness": entry.get("sharpness"), "hash": entry.get("hash"),
                    "focus": entry.get("focus"), "error": entry.get("error"),
                    "rating": badges.get("rating"), "pick": badges.get("pick")})
    timed = sorted((s for s in out if s["time"] is not None), key=lambda s: (s["time"], s["name"].casefold()))
    untimed = sorted((s for s in out if s["time"] is None), key=lambda s: s["name"].casefold())
    return timed + untimed, prepared
