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
"""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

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


def plan(args):
    """Each card file's entry, and the summary."""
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
    summary = {"shoot": shoot, "date": date, "card": root, "new": not os.path.isdir(shoot), "cameras": {},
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
    machine("ingest-summary", {k: summary[k] for k in ("shoot", "date", "cameras", "copy", "skip", "other",
                                                         "bytes", "free")})
    say("Card: %s (%d files)" % (summary["card"], len(entries)))
    say("Shoot: %s%s" % (summary["shoot"], " (new)" if summary["new"] else ""))
    for model, cam in sorted(summary["cameras"].items()):
        counts = ", ".join("%d %s" % (cam[k], label) for k, label in (("raw", "RAW"), ("jpg", "JPG"),
                                                                      ("video", "video")) if cam[k])
        note = " (a camera the config doesn't list)" if cam["unknown"] else ""
        say("  %s -> %s%s: %s%s" % (model, cam["equipment"], note, counts or "nothing new",
                                    " (%d already there)" % cam["skip"] if cam["skip"] else ""))
    others = [os.path.basename(e["src"]) for e in entries if e["action"] == "other"]
    if others:
        say("  Not photos or videos (left on the card): %s" % ", ".join(others))
    say("To copy: %d file(s), %s; free at the destination: %s" % (summary["copy"], human_size(summary["bytes"]),
                                                                  human_size(summary["free"])))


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


def main(argv):
    try:
        args = parse_args(argv)
        entries, summary = plan(args)
    except UsageError as exc:
        print("Error: %s" % exc, file=sys.stderr)
        return 1
    report_plan(entries, summary)
    if args.dry_run:
        say("Dry run: nothing copied")
        return 0
    print("Error: copying isn't available yet; use -n", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
