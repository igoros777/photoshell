#!/usr/bin/env python3
"""The engine of ingest_card.sh: plan a card's import into a shoot, then copy it.

The plan reads the card's EXIF once (one exiftool call) and decides for each
file where it goes: originals/<category>/<equipment>/<photos/raw|photos/jpg|
photos/dng|videos/original> by camera (EXIF Make/Model matched to the Create
Project Folders config's equipment names) and type. Nothing is written for a
plan, and the card is never written at all.

Machine lines (PHOTOSHELL_PROGRESS=1):
  @@ingest {"src","dest","action","camera","equipment","kind","size","id"}
  @@ingest-summary {"shoot","date","cameras","copy","skip","other","bytes","free"}

``id`` is a shot's identity as run records keep it (capture time, sub-seconds,
camera model and image size: snapshots.fingerprint); files without one (most
videos) are known by name and size instead ("~NAME|SIZE").

Already there (action "skip"): the shoot's ingest records
(``.photoshell/ingested.jsonl``) name the shot (id and kind), so a shot since
renamed or moved away isn't copied back; or a file of the same name (or one of
our "name (N)" names) in its destination folder, or in ``_rejects/`` at the
same place, is the same shot. A new shot whose name is taken by another one
gets "name (N).ext" (action "clash"), and every file of its pair (same name
in the same card folder) gets the same N.

A real run copies each file to ``.<name>.ps-ingest`` beside its destination,
hashing the card's bytes as it reads them (the card is read once), syncs the
copy to disk, compares sha256sum's hash of the copy with the card's (one retry),
gives the copy the card file's modification time and only then its name,
never replacing a file. Each verified file is printed
(``@@ingested {"src","dest","sha256","id","kind","size"}``) and added to the
ingest records. A cancelled run leaves no temporary file behind.
"""

import argparse
import datetime
import errno
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

RAW = {"nef", "nrw", "cr2", "cr3", "arw", "orf", "raf", "rw2", "pef", "srw", "x3f"}
DNG = {"dng"}
STILL = {"jpg", "jpeg", "heic", "heif", "hif", "tif", "tiff"}
VIDEO = {"mov", "mp4", "m4v", "nev", "mts", "m2ts", "avi", "insv"}
# Folders a card or its computer keeps for itself
SYSTEM_DIRS = {"system volume information", "$recycle.bin", ".trashes", ".spotlight-v100", ".fseventsd"}
_BAD_SEGMENT = re.compile(r"[\\/:*?<>|\x00-\x1f]")
READ_ARGS = ["-j", "-n", "-G1", "-a", "-fast2", "-q", "-q", "-ExifIFD:DateTimeOriginal", "-XMP-exif:DateTimeOriginal",
             "-ExifIFD:SubSecTimeOriginal", "-Model", "-Make", "-File:ImageWidth", "-File:ImageHeight"]


class UsageError(Exception):
    pass


class CopyFailed(Exception):
    pass


class Cancelled(BaseException):
    pass


MANIFEST = os.path.join(".photoshell", "ingested.jsonl")


def machine(kind, obj):
    if os.environ.get("PHOTOSHELL_PROGRESS") == "1":
        print("@@%s %s" % (kind, json.dumps(obj, ensure_ascii=False)), flush=True)


def say(text):
    print(text, flush=True)


# ---------------------------------------------------------------------------
# Identity (the same as ui/flask/snapshots.fingerprint, from the same tags)
# ---------------------------------------------------------------------------

def _first(record, names):
    for name in names:
        value = record.get(name)
        if value not in (None, ""):
            return str(value)
    return ""


def fingerprint(record):
    """DateTimeOriginal|SubSecTimeOriginal|Model|WxH of an exiftool -G1 record, or None."""
    parts = [_first(record, ["ExifIFD:DateTimeOriginal", "XMP-exif:DateTimeOriginal"]),
             _first(record, ["ExifIFD:SubSecTimeOriginal"]),
             _first(record, ["IFD0:Model"]).strip(),
             "%sx%s" % (_first(record, ["File:ImageWidth"]), _first(record, ["File:ImageHeight"]))]
    if not any(parts[:3]) and parts[3] == "x":
        return None
    return "|".join(parts)


def shot_id(record, name, size):
    return fingerprint(record) or "~%s|%d" % (name, size)


def read_exif(paths):
    """{path: exiftool -G1 record} for ``paths`` (one exiftool call; numbers kept as text)."""
    out = {}
    usable = [p for p in paths if "\n" not in p and "\r" not in p]
    if not usable:
        return out
    fd, listing = tempfile.mkstemp(prefix="photoshell-ingest-", suffix=".args")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as fh:
            fh.write("".join(p + "\n" for p in usable))
        proc = subprocess.run(["exiftool"] + READ_ARGS + ["-charset", "filename=utf8", "-@", listing],
                              capture_output=True, text=True, errors="surrogateescape")
    finally:
        os.unlink(listing)
    try:
        records = json.loads(proc.stdout or "[]", parse_float=str, parse_int=str)
    except ValueError:
        records = []
    for record in records:
        if record.get("SourceFile"):
            out[record["SourceFile"]] = record
    return out


# ---------------------------------------------------------------------------
# Cameras and the config
# ---------------------------------------------------------------------------

def _squash(text):
    return re.sub(r"[\s_-]+", "", text.casefold())


def _brand(make):
    words = (make or "").split()
    return words[0].casefold() if words else ""


def _model_keys(model, make):
    """The model's names to match equipment names with: as it is and without the brand."""
    plain = _squash(model)
    brand = _brand(make)
    keys = [plain]
    if brand and plain.startswith(brand) and len(plain) > len(brand):
        keys.append(plain[len(brand):])
    return keys


def _without_brand(model, make):
    brand = _brand(make)
    words = model.split()
    if brand and words and words[0].casefold() == brand and len(words) > 1:
        words = words[1:]
    name = _BAD_SEGMENT.sub("_", "".join(words)).strip(" .")
    return name or "Unknown"


def check_segment(value, what):
    if not value or value in (".", "..") or _BAD_SEGMENT.search(value) or value != value.strip():
        raise UsageError("invalid %s: %r" % (what, value))
    return value


def read_categories(fh):
    """[{id, path, equipment: [...], subfolders: [...]}] from the bash side's lines."""
    out = []
    for line in fh:
        parts = line.rstrip("\n").split("\t")
        if len(parts) != 4:
            continue
        cid, path, equipment, subfolders = parts
        out.append({"id": cid, "path": path, "equipment": [e for e in equipment.split(";") if e],
                    "subfolders": [s for s in subfolders.split(";") if s]})
    return out


def parse_mapping(text):
    """'MODEL=category/equipment' -> (model, category, equipment)."""
    model, sep, target = text.partition("=")
    parts = target.split("/")
    if not sep or not model.strip() or len(parts) != 2:
        raise UsageError("--camera takes \"MODEL=category/equipment\", not %r" % text)
    return model.strip(), check_segment(parts[0], "category"), check_segment(parts[1], "equipment")


class Cameras:
    """Where each camera's files go."""

    def __init__(self, categories, mappings):
        self.categories = categories
        self.mappings = {model.casefold(): (cat, equip) for model, cat, equip in mappings}
        self.known = {}
        for cat in categories:
            for equip in cat["equipment"]:
                self.known.setdefault(_squash(equip), (cat["path"], equip))

    def subfolders(self, category_path):
        for cat in self.categories:
            if cat["path"] == category_path:
                return set(cat["subfolders"])
        return {"photos/raw", "photos/jpg", "videos/original"}

    def route(self, model, make):
        """(category path, equipment, unknown) for a camera model."""
        mapped = self.mappings.get(model.strip().casefold())
        if mapped:
            return mapped[0], mapped[1], False
        for key in _model_keys(model, make):
            if key in self.known:
                return self.known[key][0], self.known[key][1], False
        return "photo_cameras", _without_brand(model, make), True


# ---------------------------------------------------------------------------
# The card
# ---------------------------------------------------------------------------

def card_files(source):
    """The card's files: everything below its DCIM folder (or the folder itself)
    and, beside a DCIM folder, the files directly in the card's own folder."""
    root = source
    try:
        for entry in os.scandir(source):
            if entry.name.upper() == "DCIM" and entry.is_dir():
                root = entry.path
                break
    except OSError as exc:
        raise UsageError("can't read %s: %s" % (source, exc.strerror))
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.casefold() not in SYSTEM_DIRS)
        found += [os.path.join(folder, f) for f in sorted(files) if not f.startswith(".")]
    if root != source:
        found += sorted(e.path for e in os.scandir(source) if e.is_file() and not e.name.startswith("."))
    return root, found


def kind_of(name):
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext in RAW:
        return "raw"
    if ext in DNG:
        return "dng"
    if ext in STILL:
        return "jpg"
    if ext in VIDEO:
        return "video"
    return "other"


def _stem(path):
    return os.path.join(os.path.dirname(path), os.path.splitext(os.path.basename(path))[0].casefold())


def _model(record):
    for key in ["IFD0:Model"] + sorted(k for k in record if k.endswith(":Model")):
        value = record.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


def _make(record):
    for key in ["IFD0:Make"] + sorted(k for k in record if k.endswith(":Make")):
        value = record.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


def _capture_date(record):
    value = _first(record, ["ExifIFD:DateTimeOriginal", "XMP-exif:DateTimeOriginal"])
    found = re.match(r"^(\d{4}):(\d\d):(\d\d)", value)
    return "%s-%s-%s" % found.groups() if found else None


def _within(path, folder):
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def check_apart(source, destination):
    """The shoot (or library) must not be on the card, nor the card's folder inside the shoot."""
    if _within(destination, source):
        raise UsageError("the shoot can't be on the card: %s is inside %s (nothing is written to the card)"
                         % (destination, source))
    if _within(source, destination):
        raise UsageError("the card's folder %s is inside the shoot %s" % (source, destination))


def plan(args):
    """Each card file's entry, and the summary."""
    if args.shoot:
        check_apart(args.source, args.shoot)
    elif _within(args.library, args.source):
        raise UsageError("the library can't be on the card: %s is inside %s (nothing is written to the card)"
                         % (args.library, args.source))
    cameras = Cameras(read_categories(args.categories_fh), [parse_mapping(m) for m in args.camera or []])
    root, files = card_files(args.source)
    records = read_exif(files)
    entries = []
    for path in files:
        record = records.get(path, {})
        size = os.path.getsize(path)
        entries.append({"src": path, "kind": kind_of(os.path.basename(path)), "size": size,
                        "id": shot_id(record, os.path.basename(path), size),
                        "model": _model(record), "make": _make(record), "date": _capture_date(record)})
    # A video's own sidecar files (same name) go along with it
    videos = {_stem(e["src"]) for e in entries if e["kind"] == "video"}
    for e in entries:
        if e["kind"] == "other" and _stem(e["src"]) in videos:
            e["kind"] = "video"
    # Files without a camera model (most videos) take their folder's camera, else the card's
    def common(items):
        counts = {}
        for e in items:
            if e["model"]:
                counts[(e["model"], e["make"])] = counts.get((e["model"], e["make"]), 0) + 1
        return max(sorted(counts), key=lambda k: counts[k]) if counts else None
    media = [e for e in entries if e["kind"] != "other"]
    card_camera = common(media)
    by_folder = {}
    for e in media:
        by_folder.setdefault(os.path.dirname(e["src"]), []).append(e)
    for folder, items in by_folder.items():
        camera = common(items) or card_camera or ("", "")
        for e in items:
            if not e["model"]:
                e["model"], e["make"] = camera
    # The shoot
    if args.shoot:
        shoot = os.path.abspath(args.shoot)
        date = None
    else:
        name = check_segment(args.name, "shoot name")
        if args.date:
            try:
                date = datetime.date.fromisoformat(args.date).isoformat()
            except ValueError:
                raise UsageError("--date takes YYYY-MM-DD, not %r" % args.date)
            if date != args.date:
                raise UsageError("--date takes YYYY-MM-DD, not %r" % args.date)
        else:
            dates = sorted(e["date"] for e in entries if e["date"])
            if dates:
                date = dates[0]
            else:
                stamps = [os.path.getmtime(e["src"]) for e in media] or [datetime.datetime.now().timestamp()]
                date = datetime.date.fromtimestamp(min(stamps)).isoformat()
        shoot = os.path.join(os.path.abspath(args.library), "%s %s" % (date, name))
    check_apart(args.source, shoot)
    # Where each file goes
    for e in entries:
        e["dest"] = None
        if e["kind"] == "other":
            e.update(action="other", camera=None, equipment=None)
            continue
        model = e["model"] or "Unknown camera"
        category, equip, unknown = cameras.route(model, e["make"])
        sub = {"raw": "photos/raw", "jpg": "photos/jpg", "video": "videos/original"}.get(e["kind"])
        if e["kind"] == "dng":
            sub = "photos/dng" if "photos/dng" in cameras.subfolders(category) else "photos/raw"
        e.update(action="copy", camera=model, equipment="%s/%s" % (category, equip), unknown=unknown,
                 dest=os.path.join(shoot, "originals", category, equip, sub, os.path.basename(e["src"])))
    _already_there(entries, shoot)
    # (a new shoot's folder may exist already: the web UI makes it to lock it)
    laid_out = os.path.isdir(os.path.join(shoot, "originals")) and os.path.isdir(os.path.join(shoot, "processed"))
    summary = {"shoot": shoot, "date": date, "card": root, "new": not args.shoot and not laid_out, "cameras": {},
               "copy": 0, "skip": 0, "other": 0, "bytes": 0, "free": _free(shoot)}
    for e in entries:
        summary[e["action"] if e["action"] in ("skip", "other") else "copy"] += 1
        if e["action"] == "other":
            continue
        cam = summary["cameras"].setdefault(e["camera"], {"equipment": e["equipment"], "unknown": e["unknown"],
                                                          "raw": 0, "jpg": 0, "video": 0, "skip": 0, "bytes": 0})
        if e["action"] == "skip":
            cam["skip"] += 1
            continue
        cam["raw" if e["kind"] in ("raw", "dng") else e["kind"]] += 1
        cam["bytes"] += e["size"]
        summary["bytes"] += e["size"]
    return entries, summary


def read_manifest(shoot):
    """The shoot's ingest records (one dict per verified file)."""
    items = []
    try:
        with open(os.path.join(shoot, MANIFEST), encoding="utf-8") as fh:
            for line in fh:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict) and isinstance(item.get("id"), str) and isinstance(item.get("kind"), str):
                    items.append(item)
    except OSError:
        pass
    return items


def _card_key(entry):
    """What makes a record this very card file: the shot (identity and type) and the card file's
    name and size. Shots of a burst can share an identity (same second, no sub-seconds), so the
    identity alone would take a sibling that was never copied for one that was."""
    return (entry["id"], entry["kind"], os.path.basename(str(entry.get("src") or "")).casefold(), entry.get("size"))


def _suffixed(path, n):
    base, ext = os.path.splitext(path)
    return "%s (%d)%s" % (base, n, ext)


def _suffix_of(recorded, plain):
    """The N of "name (N).ext" when ``recorded`` is ``plain``'s name with it (1 for the plain
    name itself), else None (renamed since)."""
    name, want = os.path.basename(str(recorded or "")), os.path.basename(plain)
    if name == want:
        return 1
    stem, ext = os.path.splitext(want)
    m = re.fullmatch(re.escape(stem) + r" \((\d+)\)" + re.escape(ext), name)
    return int(m.group(1)) if m else None


def _already_there(entries, shoot):
    """Mark what the shoot already has as "skip" and pick "name (N)" for new
    shots whose name is taken (the same N for every file of a pair)."""
    known = {_card_key(item): item.get("dest") for item in read_manifest(shoot)}
    wanted = [e for e in entries if e["action"] == "copy"]
    rejects = os.path.join(shoot, "_rejects")

    def candidates(e):
        """Existing files that may be this shot: its name and our (N) names, here and in _rejects/."""
        rel = os.path.relpath(e["dest"], shoot)
        out = []
        for base in (e["dest"], os.path.join(rejects, rel)):
            if os.path.lexists(base):
                out.append((base, 1))
            n = 2
            while os.path.lexists(_suffixed(base, n)):
                out.append((_suffixed(base, n), n))
                n += 1
        return out

    found = {id(e): candidates(e) for e in wanted if _card_key(e) not in known}
    records = read_exif(sorted({p for c in found.values() for p, _ in c}))
    for e in wanted:
        if _card_key(e) in known:
            recorded = known[_card_key(e)] or e["dest"]
            # the record's "name (N)" is the pair's number: a partner copied now takes it too
            e.update(action="skip", dest=recorded, suffix=_suffix_of(recorded, e["dest"]))
            continue
        e["suffix"] = None
        name = os.path.basename(e["src"])
        for path, n in found[id(e)]:
            size = os.path.getsize(path) if os.path.isfile(path) else -1
            if shot_id(records.get(path, {}), name, size) == e["id"] and (size == e["size"] or e["id"][0] != "~"):
                e.update(action="skip", dest=path, suffix=n)
                break
        else:
            if os.path.lexists(e["dest"]):
                e["action"] = "clash"
    # Pairs: the files of one shot (same name, same card folder) share a suffix
    planned = set()
    groups = {}
    for e in entries:
        if e["action"] in ("copy", "clash", "skip") and e.get("dest"):
            groups.setdefault(_stem(e["src"]), []).append(e)
    for members in groups.values():
        new = [m for m in members if m["action"] in ("copy", "clash")]
        if not new:
            continue
        taken = [m.get("suffix") for m in members if m["action"] == "skip" and (m.get("suffix") or 1) > 1]
        if not any(m["action"] == "clash" for m in new) and not taken:
            for m in new:
                planned.add(m["dest"].casefold())
            continue
        n = taken[0] if taken else 2
        while any(os.path.lexists(_suffixed(m["dest"], n)) or _suffixed(m["dest"], n).casefold() in planned
                  for m in new):
            n += 1
        for m in new:
            m.update(action="clash", dest=_suffixed(m["dest"], n))
            planned.add(m["dest"].casefold())
    # Two card files for the same new name (e.g. two cameras' DSC_0001.JPG): the later one moves on
    seen = set()
    for e in entries:
        if e["action"] not in ("copy", "clash"):
            continue
        key = e["dest"].casefold()
        if key in seen:
            plain = e["dest"]
            n = 2
            while os.path.lexists(_suffixed(plain, n)) or _suffixed(plain, n).casefold() in seen:
                n += 1
            e.update(action="clash", dest=_suffixed(plain, n))
            key = e["dest"].casefold()
        seen.add(key)


def _free(path):
    while path and not os.path.isdir(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return 0


def public(entry):
    out = {k: entry[k] for k in ("src", "dest", "action", "camera", "equipment", "kind", "size", "id")}
    if entry.get("unknown"):
        out["camera_unknown"] = True
    return out


def human_size(n):
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return ("%d %s" if unit == "bytes" else "%.1f %s") % (n, unit)
        n /= 1000.0


def report_plan(entries, summary):
    for e in entries:
        machine("ingest", public(e))
    machine("ingest-summary", {k: summary[k] for k in ("shoot", "date", "new", "cameras", "copy", "skip", "other",
                                                         "bytes", "free")})
    say("Card: %s (%d files)" % (summary["card"], len(entries)))
    say("Shoot: %s%s" % (summary["shoot"], " (new)" if summary["new"] else ""))
    for model, cam in sorted(summary["cameras"].items()):
        counts = ", ".join("%d %s" % (cam[k], label) for k, label in (("raw", "RAW"), ("jpg", "JPG"),
                                                                      ("video", "video")) if cam[k])
        note = " (a camera the config doesn't list)" if cam["unknown"] else ""
        say("  %s -> %s%s: %s%s" % (model, cam["equipment"], note, counts or "nothing new",
                                    " (%d already there)" % cam["skip"] if cam["skip"] else ""))
    for e in entries:
        if e["action"] == "clash":
            say("  NEW NAME  %s -> %s (the name is taken by another shot)" % (os.path.basename(e["src"]),
                                                                             os.path.basename(e["dest"])))
    others = [os.path.basename(e["src"]) for e in entries if e["action"] == "other"]
    if others:
        say("  Not photos or videos (left on the card): %s" % ", ".join(others))
    say("To copy: %d file(s), %s; free at the destination: %s" % (summary["copy"], human_size(summary["bytes"]),
                                                                  human_size(summary["free"])))


# ---------------------------------------------------------------------------
# Copying
# ---------------------------------------------------------------------------

def sha256(*paths):
    """sha256sum's hash of each path (None where it gave none)."""
    proc = subprocess.run(["sha256sum", "--"] + list(paths), capture_output=True, text=True,
                          errors="surrogateescape")
    hashes = [line.lstrip("\\")[:64] for line in proc.stdout.splitlines()]
    hashes = [h if re.fullmatch(r"[0-9a-f]{64}", h) else None for h in hashes]
    return (hashes + [None] * len(paths))[:len(paths)] if proc.returncode == 0 else [None] * len(paths)


def _place(tmp, dest):
    """Give ``tmp`` the name ``dest``, never replacing a file that has it."""
    try:
        os.link(tmp, dest)
    except FileExistsError:
        raise CopyFailed("%s appeared while copying; left alone" % os.path.basename(dest))
    except OSError:
        # (no hard links on this volume)
        if os.path.lexists(dest):
            raise CopyFailed("%s appeared while copying; left alone" % os.path.basename(dest))
        os.rename(tmp, dest)
        return
    os.unlink(tmp)


CHUNK = 4 << 20
PROGRESS_EVERY = 16 << 20         # a progress line per 16 MB of a large file


def _copy_hashing(src, tmp, progress=None):
    """Copy ``src`` to ``tmp``, hashing the card's bytes as they're read (the card is read once);
    the copy is synced to disk and dropped from the page cache, so checking it reads the disk."""
    h = hashlib.sha256()
    done = reported = 0
    with open(src, "rb") as fi, open(tmp, "wb") as fo:
        while True:
            block = fi.read(CHUNK)
            if not block:
                break
            h.update(block)
            fo.write(block)
            done += len(block)
            if progress and done - reported >= PROGRESS_EVERY:
                reported = done
                progress(done)
        fo.flush()
        os.fsync(fo.fileno())
        if hasattr(os, "posix_fadvise"):
            try:
                os.posix_fadvise(fo.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            except OSError:
                pass                  # (not every volume takes the hint)
    return h.hexdigest()


def copy_one(e, progress=None):
    """Copy, check and name one file; returns its SHA-256. CopyFailed says why not.
    ``progress(bytes)``: called as a large file is copied."""
    dest = e["dest"]
    folder = os.path.dirname(dest)
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, "." + os.path.basename(dest) + ".ps-ingest")
    st = os.stat(e["src"])
    try:
        digest = None
        for _ in range(2):
            src_hash = _copy_hashing(e["src"], tmp, progress)
            (copy_hash,) = sha256(tmp)
            if src_hash and src_hash == copy_hash:
                digest = src_hash
                break
        if digest is None:
            raise CopyFailed("the copy didn't match the card (checked twice)")
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
        _place(tmp, dest)
        return digest
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)


def _record(shoot, item):
    os.makedirs(os.path.join(shoot, ".photoshell"), exist_ok=True)
    with open(os.path.join(shoot, MANIFEST), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(item, ensure_ascii=False) + "\n")


def _create_shoot(args, summary):
    """A new shoot gets Create Project Folders' layout."""
    proc = subprocess.run(["bash", args.photofolders, "--project", os.path.basename(summary["shoot"]),
                           "--root", os.path.dirname(summary["shoot"]), "--config", args.config],
                          capture_output=True, text=True)
    if proc.returncode != 0 or not os.path.isdir(summary["shoot"]):
        detail = (proc.stdout + proc.stderr).strip().splitlines()
        raise UsageError("couldn't create the shoot %s: %s" % (summary["shoot"], detail[-1] if detail else "?"))
    say("Created the shoot %s (Create Project Folders' layout)" % summary["shoot"])


def _cancel(signum, frame):
    raise Cancelled()


def sweep_temps(entries):
    """Remove temporary copies a run killed mid-copy left in the destination folders."""
    folders = {os.path.dirname(e["dest"]) for e in entries if e.get("dest")}
    for folder in sorted(folders):
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            if name.startswith(".") and name.endswith(".ps-ingest"):
                try:
                    os.unlink(os.path.join(folder, name))
                except OSError:
                    pass


def copy_all(entries, summary, args):
    """Copy the plan's new files; returns the exit code."""
    todo = [e for e in entries if e["action"] in ("copy", "clash")]
    if not todo:
        say("Nothing to copy: the shoot has every photo and video on the card")
        return 0
    if summary["bytes"] > summary["free"]:
        raise UsageError("not enough space: %s to copy, %s free" % (human_size(summary["bytes"]),
                                                                     human_size(summary["free"])))
    copied = failed = done_bytes = 0
    start = time.time()
    try:
        if summary["new"]:
            _create_shoot(args, summary)
        for i, e in enumerate(todo, 1):
            name = os.path.basename(e["src"])
            machine("progress", {"i": i, "n": len(todo), "file": name})
            try:
                digest = copy_one(e, lambda b, i=i, name=name, base=done_bytes: machine(
                    "progress", {"i": i, "n": len(todo), "file": name, "bytes": base + b}))
            except (CopyFailed, OSError) as exc:
                failed += 1
                reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
                say("  FAIL  %s: %s" % (os.path.basename(e["src"]), reason))
                if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
                    failed += len(todo) - i
                    say("Stopped: the destination is full (%d file(s) not copied)" % (len(todo) - i))
                    break
                continue
            item = {"src": e["src"], "dest": e["dest"], "sha256": digest, "id": e["id"], "kind": e["kind"],
                    "size": e["size"]}
            _record(summary["shoot"], item)
            machine("ingested", item)
            copied += 1
            done_bytes += e["size"]
            say("  COPY  %s -> %s" % (os.path.basename(e["src"]), os.path.relpath(e["dest"], summary["shoot"])))
    except Cancelled:
        say("Cancelled: %d file(s) copied and checked so far (they stay; the rest weren't copied)" % copied)
        return 143
    seconds = max(time.time() - start, 0.001)
    say("Copied and checked %d file(s), %s in %.1f s (%s/s); already there: %d; failed: %d" % (
        copied, human_size(done_bytes), seconds, human_size(done_bytes / seconds), summary["skip"], failed))
    return 3 if failed else 0


def parse_args(argv):
    ap = argparse.ArgumentParser(prog="ingest_card.sh", add_help=False)
    ap.add_argument("--source", required=True)
    ap.add_argument("--shoot")
    ap.add_argument("--library")
    ap.add_argument("--name")
    ap.add_argument("--date")
    ap.add_argument("--camera", action="append")
    ap.add_argument("--categories", required=True)
    ap.add_argument("--config")
    ap.add_argument("--photofolders")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    args.categories_fh = sys.stdin if args.categories == "-" else open(args.categories, encoding="utf-8")
    return args


def find_manifest(path):
    """The nearest ingest records at or above ``path``'s folder, or None."""
    folder = os.path.dirname(os.path.abspath(path))
    while True:
        candidate = os.path.join(folder, MANIFEST)
        if os.path.isfile(candidate):
            return candidate
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent


def was_ingested(path):
    """Whether PhotoShell's ingest brought this shot (and type) into the shoot whose records are nearest."""
    manifest = find_manifest(path)
    if manifest is None:
        return False
    path = os.path.abspath(path)
    identity = fingerprint(read_exif([path]).get(path, {}))
    if not identity:
        return False
    shoot = os.path.dirname(os.path.dirname(manifest))
    return (identity, kind_of(os.path.basename(path))) in {(i["id"], i["kind"]) for i in read_manifest(shoot)}


def main(argv):
    if argv[:1] == ["ingested"]:
        # ingest.py ingested FILE: exit 0 if the shot came in through ingest_card.sh
        return 0 if len(argv) == 2 and was_ingested(argv[1]) else 1
    # A cancel (SIGTERM, as the web UI sends) unwinds, so nothing temporary is left behind
    signal.signal(signal.SIGTERM, _cancel)
    try:
        args = parse_args(argv)
        entries, summary = plan(args)
    except UsageError as exc:
        print("Error: %s" % exc, file=sys.stderr)
        return 1
    except Cancelled:
        say("Cancelled before anything was copied")
        return 143
    report_plan(entries, summary)
    if args.dry_run:
        say("Dry run: nothing copied")
        return 0
    try:
        sweep_temps(entries)
        return copy_all(entries, summary, args)
    except UsageError as exc:
        print("Error: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
