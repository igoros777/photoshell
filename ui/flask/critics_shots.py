"""The critics' shots, and the one picture of each that is judged.

A shot is the Cull's: a RAW and its JPG of the same name (in one folder, or in
sibling raw/ and jpg/ folders) are one shot, shown from its JPG. Its **camera
preview** is what the Cull shows (the JPG, or the RAW's largest embedded
preview); its **finished edit** is its export in the shoot's ``processed/``
tree, matched by capture identity (DateTimeOriginal + SubSecTimeOriginal +
Model: Sync copies the original's EXIF into the export, so it survives
renames), else by Sync's name rule (the export's name without editor suffixes
and date prefix is the original's). A shot opened from ``processed/`` is its
own finished edit, and its camera preview is its original, found the same
way in reverse. The shoot is Protect RAW originals' (raw_protect.shoot_of).

rendition() prepares the picture as cloud_ai sends it (upright, whole frame,
at most 1568 px, sRGB, no metadata) and its SHA-256: what was judged.
"""

import hashlib
import io
import os
import re
import threading
import time

import ai_keys
import copies
import cull
import raw_policy
from functions.constants import PHOTO_EXTENSIONS, skip_folder

FEED_EDGE = 400
CAPTURE_TAGS = ["-DateTimeOriginal", "-SubSecTimeOriginal", "-Model", "-ImageSize"]
_NOISE = re.compile(r"(.*)[_-](edit|enhanced|nr|luminarai|luminarneo|hdr|cloud|redefine|realistic|gigapixel|pano|"
                    r"panorama)$")
_UPSCALE = re.compile(r"(.*)[_-][0-9]+x$")
_COUNTER = re.compile(r"(.*)[_-][0-9]{1,2}$")
_DATE_PREFIX = re.compile(r"^[0-9]{4}[-_][0-9]{2}[-_][0-9]{2}([-_][0-9]{2}[-_][0-9]{2}[-_][0-9]{2})?[-_]+(.+)$")


class NoRendition(Exception):
    """No picture of this kind for the shot (the reason says why)."""


def capture_key(record):
    """"DateTimeOriginal|SubSecTimeOriginal|Model", or None for a photo without a capture date."""
    when = str((record or {}).get("DateTimeOriginal") or "").strip()
    if not when:
        return None
    return "%s|%s|%s" % (when, str(record.get("SubSecTimeOriginal") or "").strip(),
                         str(record.get("Model") or "").strip())


BATCH = 200                 # files per exiftool call: a big shoot never hits its timeout
_RECORDS = {}               # path -> ((mtime, ctime, size), record): read again once the file changes (the
                            # ctime too: a tool that keeps the file's time, exiftool -P, still changes it)
_RECORDS_MAX = 50000
_records_lock = threading.Lock()


def _records(paths):
    """{path: {DateTimeOriginal, SubSecTimeOriginal, Model, ImageSize}}: exiftool reads them in batches,
    and a file already read is read again only once it changes (a shoot's originals on a Windows drive
    take 30 s to read)."""
    from exiftool_service import ExifToolError, get_service
    out, todo = {}, []
    for path in dict.fromkeys(os.path.normpath(p) for p in paths):
        try:
            st = os.stat(path)
        except OSError:
            continue
        stamp = (st.st_mtime_ns, st.st_ctime_ns, st.st_size)
        with _records_lock:
            hit = _RECORDS.get(path)
        if hit and hit[0] == stamp:
            if hit[1] is not None:
                out[path] = hit[1]
        else:
            todo.append((path, stamp))
    for start in range(0, len(todo), BATCH):
        part = todo[start:start + BATCH]
        try:
            rows = get_service().json([p for p, _ in part], ["-n"] + CAPTURE_TAGS, timeout=120, exact=True)
        except (ExifToolError, OSError):
            continue                        # (not remembered: read again next time)
        got = {os.path.normpath(str(r.get("SourceFile"))): r for r in rows if r.get("SourceFile")}
        out.update(got)
        with _records_lock:
            for path, stamp in part:
                _RECORDS.pop(path, None)
                _RECORDS[path] = (stamp, got.get(path))
            while len(_RECORDS) > _RECORDS_MAX:
                _RECORDS.pop(next(iter(_RECORDS)))
    return out


def _size(record):
    """(width, height) from exiftool's ImageSize ("8256 5504" with -n, or "8256x5504"), or (0, 0)."""
    parts = re.split(r"[x ]", str((record or {}).get("ImageSize") or "").strip())
    try:
        return int(float(parts[0])), int(float(parts[1]))
    except (IndexError, ValueError):
        return 0, 0


def _stem(path):
    return os.path.splitext(os.path.basename(path))[0].casefold()


def _is_photo(name):
    return os.path.splitext(name)[1].lower() in PHOTO_EXTENSIONS


def _partners(path):
    """``path`` and the files of the same shot beside it: same name, any photo extension, in its folder
    or in the camera's sibling raw/, dng/ and jpg/ folders."""
    folder = os.path.dirname(path)
    places = [folder]
    if os.path.basename(folder).casefold() in cull.RAW_DIRS | cull.SHOWN_DIRS:
        parent = os.path.dirname(folder)
        try:
            places += sorted(os.path.join(parent, d) for d in os.listdir(parent)
                             if d.casefold() in cull.RAW_DIRS | cull.SHOWN_DIRS and os.path.join(parent, d) != folder)
        except OSError:
            pass
    stem = _stem(path)
    out = [path]
    for place in places:
        try:
            names = sorted(os.listdir(place))
        except OSError:
            continue
        out += [os.path.join(place, n) for n in names
                if _is_photo(n) and os.path.splitext(n)[0].casefold() == stem and os.path.join(place, n) != path]
    return out


def _shoot(path):
    return raw_policy.lib().shoot_of(path)


def _under(path, folder):
    rel = os.path.relpath(os.path.normpath(path), os.path.normpath(folder))
    return not rel.startswith("..") and not os.path.isabs(rel)


def is_export(path):
    """Whether ``path`` lies in its shoot's processed/ tree."""
    shoot = _shoot(path)
    return os.path.isdir(os.path.join(shoot, "processed")) and _under(path, os.path.join(shoot, "processed"))


_FOLDER_KEYS = {}           # folder -> (its mtime, {photo: capture key}): bursts and brackets share a folder
_FOLDER_KEYS_MAX = 64
_folder_lock = threading.Lock()


def _folder_keys(folder):
    try:
        mtime = os.stat(folder).st_mtime_ns
        names = sorted(os.listdir(folder))
    except OSError:
        return {}
    with _folder_lock:
        hit = _FOLDER_KEYS.get(folder)
        if hit and hit[0] == mtime:
            return hit[1]
    files = [os.path.join(folder, n) for n in names if _is_photo(n)]
    records = _records(files)
    keys = {f: capture_key(records.get(f)) for f in files}
    with _folder_lock:
        while len(_FOLDER_KEYS) >= _FOLDER_KEYS_MAX:
            _FOLDER_KEYS.pop(next(iter(_FOLDER_KEYS)))
        _FOLDER_KEYS[folder] = (mtime, keys)
    return keys


def _ambiguous(key, path):
    """Whether a capture identity without sub-seconds is also another shot's in ``path``'s folder (a burst
    or bracket within one second: a camera, drone or scan that writes no SubSecTimeOriginal)."""
    if not key or key.split("|")[1]:
        return False
    stem = _stem(path)
    return any(k == key and _stem(f) != stem for f, k in _folder_keys(os.path.dirname(path)).items())


def shot_key(path, key):
    """The shot's key: its capture identity, told apart by the original's name when another shot in its
    folder has the same one."""
    return "%s|%s" % (key, _stem(path)) if _ambiguous(key, path) else key


def _plain(key):
    """A told-apart key's capture identity, and whether it was told apart."""
    parts = (key or "").split("|")
    return ("|".join(parts[:3]), True) if len(parts) > 3 else (key, False)


def shots_for(paths):
    """[{"show", "files", "shoot", "key", "size"}] for ``paths`` (each path's shot once, in their order):
    the Cull's grouping, with each shot's partner files (a JPG's RAW) found beside it."""
    paths = [os.path.normpath(os.path.abspath(p)) for p in paths]
    every = []
    for path in paths:
        for p in ([path] if is_export(path) else _partners(path)):
            if p not in every:
                every.append(p)
    shots = cull.pair_shots(every)
    records = _records([f for s in shots for f in s["files"]])
    out = []
    for shot in shots:
        key = None
        for f in shot["files"]:
            key = capture_key(records.get(f))
            if key:
                break
        if is_export(shot["show"]):
            original = camera_preview_of(shot["show"])        # (an export shares its original's history)
            if original:
                key = shot_key(original, capture_key(_records([original]).get(os.path.normpath(original))))
        else:
            key = shot_key(shot["show"], key)
        out.append({"show": shot["show"], "files": shot["files"], "shoot": _shoot(shot["show"]), "key": key,
                    "size": _size(records.get(shot["show"])),
                    "unread": not any(records.get(f) for f in shot["files"])})
    return out


def sync_stems(path):
    """The original's names an export's name may stand for (casefolded), by Sync's rule: editor and
    upscale suffixes and duplicate counters peeled off, then with and without a date prefix, and
    each with "_" as "-"."""
    stem = os.path.splitext(os.path.basename(path))[0]
    while True:
        lower = stem.casefold()
        for pattern in (_NOISE, _UPSCALE, _COUNTER):
            match = pattern.match(lower)
            if match:
                stem = stem[:len(match.group(1))]
                break
        else:
            break
    stem = os.path.splitext(stem)[0].casefold()           # ("foo.JPG-Edit.jpg")
    match = _DATE_PREFIX.match(stem)
    found = [match.group(2), stem] if match else [stem]
    return found + [s.replace("_", "-") for s in found if "_" in s]


def _tree_of(cache, folder):
    """_tree(folder), walked once per ``cache`` (an estimate's or a shoot's picks)."""
    if cache is None:
        return _tree(folder)
    key = ("tree", folder)
    if key not in cache:
        cache[key] = _tree(folder)
    return cache[key]


def _tree(folder, walked=None):
    """The photo files under ``folder`` (no hidden folders, _rejects/ or Blur output), sorted. ``walked``: a list
    that collects every folder looked into."""
    out = []
    for parent, dirs, files in os.walk(folder):
        if walked is not None:
            walked.append(parent)
        names = set(dirs)
        dirs[:] = sorted(d for d in dirs if not skip_folder(d, names, parent, include_originals=True))
        out += [os.path.join(parent, n) for n in sorted(files) if _is_photo(n)]
    return out


class _Index:
    """One shoot's processed/ or originals/ tree with each file's capture key and size."""

    def __init__(self, folder):
        self.dirs = []
        self.files = _tree(folder, self.dirs) if os.path.isdir(folder) else []
        records = _records(self.files)
        self.key = {f: capture_key(records.get(f)) for f in self.files}
        self.size = {f: _size(records.get(f)) for f in self.files}


_INDEXES = {}               # folder -> (its folders' times, when, _Index): an estimate after an estimate re-walks nothing
_INDEX_TTL = 600
_INDEX_MAX = 64
_index_locks = {}
_indexes_lock = threading.Lock()


def _stamp(dirs):
    out = []
    for d in dirs:
        try:
            out.append(os.stat(d).st_mtime_ns)
        except OSError:
            out.append(None)
    return tuple(out)


def _index(cache, folder):
    """The folder's index: remembered while none of its folders has changed (a file added, removed or renamed
    changes its folder's time), at most _INDEX_TTL seconds; built once at a time per folder."""
    if cache is not None and folder in cache:
        return cache[folder]
    with _indexes_lock:
        lock = _index_locks.setdefault(folder, threading.Lock())
    with lock:
        hit = _INDEXES.get(folder)
        if hit and time.time() - hit[1] < _INDEX_TTL and hit[0] == _stamp([folder] + hit[2].dirs):
            index = hit[2]
        else:                           # (the folder itself is in the stamp: one created since is noticed)
            index = _Index(folder)
            with _indexes_lock:
                _INDEXES.pop(folder, None)
                _INDEXES[folder] = (_stamp([folder] + index.dirs), time.time(), index)
                while len(_INDEXES) > _INDEX_MAX:
                    _INDEXES.pop(next(iter(_INDEXES)))
    if cache is not None:
        cache[folder] = index
    return index


def _best_export(found, index):
    """The full export among several matches (copies.full_export_of), else the largest."""
    def rank(path):
        width, height = index.size.get(path, (0, 0))
        return (not copies.is_full_export(path), -(width * height), path)
    return min(found, key=rank) if found else None


def finished_edit(shot, cache=None):
    """The shot's export in its shoot's processed/: by capture identity, else by Sync's name rule; the
    full export when there are several; the shot itself when it is an export; None if there is none."""
    if is_export(shot["show"]):
        return shot["show"]
    index = _index(cache, os.path.join(shot["shoot"], "processed"))
    key, told_apart = _plain(shot.get("key"))
    if key and not told_apart:                  # (a told-apart key isn't the export's: by name only)
        found = [f for f in index.files if index.key.get(f) == key]
        if found:
            return _best_export(found, index)
    stems = {_stem(f) for f in shot["files"]}
    found = [f for f in index.files if stems & set(sync_stems(f))]
    return _best_export(found, index)


def warm(exports, cache=None):
    """Read the capture identities of ``exports``, and of the originals named like them, in one batch each: matching
    a shoot's exports one by one would ask exiftool once per file (seconds each on a Windows drive)."""
    if not exports:
        return
    _records(exports)
    by_shoot = {}
    for export in exports:
        by_shoot.setdefault(_shoot(export), []).append(export)
    for shoot, theirs in by_shoot.items():
        originals = os.path.join(shoot, "originals")
        if os.path.isdir(originals):
            stems = set()
            for export in theirs:
                stems.update(sync_stems(export))
            _records([f for f in _tree_of(cache, originals) if _stem(f) in stems])


def camera_preview_of(export_path, cache=None):
    """The original an export was made from (its shown file: the JPG, else the RAW), in its shoot's
    originals/: by capture identity, else by Sync's name rule; None if not found."""
    shoot = _shoot(export_path)
    originals = os.path.join(shoot, "originals")
    key = capture_key(_records([export_path]).get(os.path.normpath(export_path)))
    stems = set(sync_stems(export_path))
    # by its name first, confirmed by capture identity: only those originals are read (Sync names an
    # export after its original); the whole shoot is read only for a renamed export
    named = [f for f in _tree_of(cache, originals) if _stem(f) in stems] if os.path.isdir(originals) else []
    if named:
        records = _records(named)
        agree = [f for f in named if not key or capture_key(records.get(f)) == key]
        if agree:
            return min(agree, key=lambda f: (cull._rank(f), f))
    index = _index(cache, originals)
    found = [f for f in index.files if key and index.key.get(f) == key]
    if len({_stem(f) for f in found}) > 1:      # (several originals share it: the name decides)
        found = [f for f in found if _stem(f) in stems]
    if not found:
        found = [f for f in index.files if _stem(f) in stems]
    if not found:
        return None
    return min(found, key=lambda f: (cull._rank(f), f))


_PREPARED = {}            # (source, mtime_ns, size) -> JPEG bytes: an estimate and its run prepare once
_PREPARED_MAX = 48
_prepared_lock = threading.Lock()


def _prepare(lib, source):
    try:
        st = os.stat(source)
        key = (source, st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    with _prepared_lock:
        if key in _PREPARED:
            return _PREPARED[key]
    data = lib.prepare_image(source)
    if key is not None:
        with _prepared_lock:
            while len(_PREPARED) >= _PREPARED_MAX:
                _PREPARED.pop(next(iter(_PREPARED)))
            _PREPARED[key] = data
    return data


def _jpeg(img, quality):
    out = io.BytesIO()
    img.save(out, "JPEG", quality=quality, optimize=True)
    return out.getvalue()


def feed_of(data):
    """The picture at feed size (FEED_EDGE px), as the social use is also shown."""
    from PIL import Image
    img = Image.open(io.BytesIO(data))
    img.thumbnail((FEED_EDGE, FEED_EDGE), Image.Resampling.LANCZOS)
    img.info = {}
    return _jpeg(img, ai_keys.cloud_lib().JPEG_QUALITY)


def rendition(shot, kind, social, cache=None):
    """The picture judged: {"kind", "source", "hash", "width", "height", "jpeg", "feed"} (``feed`` the same
    frame at 400 px for the social use, else None; width/height the source's pixel size). NoRendition
    when there is no picture of this kind ("no finished edit", "camera preview not found", "no usable
    preview…")."""
    if kind == "finished_edit":
        source = finished_edit(shot, cache)
        if source is None:
            raise NoRendition("no finished edit")
    elif kind == "camera_preview":
        source = camera_preview_of(shot["show"], cache) if is_export(shot["show"]) else shot["show"]
        if source is None:
            raise NoRendition("camera preview not found")
    else:
        raise ValueError("unknown rendition: %s" % kind)
    lib = ai_keys.cloud_lib()
    try:
        data = _prepare(lib, source)
    except lib.ImageUnavailable as exc:
        raise NoRendition(str(exc)) from None
    feed = feed_of(data) if social else None
    width, height = _size(_records([source]).get(os.path.normpath(source)))
    if not width:
        from PIL import Image
        width, height = Image.open(io.BytesIO(data)).size
    return {"kind": kind, "source": source, "hash": hashlib.sha256(data).hexdigest(), "width": width,
            "height": height, "jpeg": data, "feed": feed}
