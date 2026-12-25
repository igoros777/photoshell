#!/usr/bin/env python3
"""Score photos for the Cull: sharpness, a similarity hash, capture time and a focus point.

    cull_index.py FOLDER [--files-from LIST] [--workers N] [--retry-errors]

Each listed file (default: every photo below FOLDER, leaving out hidden
folders and _rejects) whose entry isn't valid is scored and kept in
FOLDER/.photoshell/cull.json:

    {"version": 1, "entries": {"<path relative to FOLDER>": {
        "dto", "model", "size", "mtime_ns",       the photo's identity
        "time",                                   capture time, epoch seconds (with sub-seconds) or null
        "sharpness",                              0-1: the variance of the Laplacian, v / (v + 1000)
        "hash",                                   64-bit difference hash, 16 hex digits
        "focus": [fx, fy]                         0-1, upright: the AF point, else the sharpest cell
      } or {"dto", "model", "size", "mtime_ns", "error"}}}

An entry stays valid while the file is the same photo: the same size and
mtime, or the same DateTimeOriginal and Model (so writing a star or a
caption into the file keeps its scores). Nothing else is written, and the
photos are only read.

Prints "@@progress {"i", "n", "file"}" per scored file. Exit 0; 3 when some
files couldn't be scored (they get an "error" entry); 1 on a usage error;
143 when stopped (SIGTERM), keeping what was done.
"""

import argparse
import calendar
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from PIL import Image, ImageFilter, ImageOps, ImageStat

VERSION = 1
MAX_EDGE = 2048
SAVE_EVERY = 20
PARTIAL_FAILURE = 3
PHOTO_EXTENSIONS = frozenset([
    ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic", ".heif", ".webp", ".bmp", ".gif",
    ".dng", ".nef", ".cr2", ".cr3", ".arw", ".orf", ".rw2", ".srw", ".raf", ".pef", ".x3f",
])
RAW_EXTENSIONS = frozenset([
    ".dng", ".nef", ".nrw", ".cr2", ".cr3", ".arw", ".orf", ".rw2", ".srw", ".raf", ".pef", ".x3f",
    ".iiq", ".3fr", ".rwl", ".raw", ".crw", ".mrw", ".dcr", ".mos",
])
LAPLACIAN = ImageFilter.Kernel((3, 3), [0, 1, 0, 1, -4, 1, 0, 1, 0], 1, 128)
TAGS = ["-DateTimeOriginal", "-SubSecTimeOriginal", "-Model", "-Orientation#", "-AFAreaXPosition#",
        "-AFAreaYPosition#", "-AFImageWidth#", "-AFImageHeight#"]
INDEX = os.path.join(".photoshell", "cull.json")


class UsageError(Exception):
    pass


class Stopped(Exception):
    pass


# ---- scoring -------------------------------------------------------------

def _exiftool_bytes(path, tag):
    try:
        out = subprocess.run(["exiftool", "-b", "-" + tag, "--", path], capture_output=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return b""
    return out if out[:2] == b"\xff\xd8" else b""


def orient(img, orientation):
    """Turn an embedded preview upright by the RAW's Orientation (1-8)."""
    ops = {2: [Image.Transpose.FLIP_LEFT_RIGHT], 3: [Image.Transpose.ROTATE_180],
           4: [Image.Transpose.FLIP_TOP_BOTTOM], 5: [Image.Transpose.TRANSPOSE],
           6: [Image.Transpose.ROTATE_270], 7: [Image.Transpose.TRANSVERSE], 8: [Image.Transpose.ROTATE_90]}
    for op in ops.get(orientation, []):
        img = img.transpose(op)
    return img


def _open(source, reduce, mode):
    img = Image.open(source)
    if reduce and img.format == "JPEG":
        w, h = img.size
        scale = MAX_EDGE / max(w, h)
        if scale < 1:
            img.draft(mode, (max(1, int(w * scale)), max(1, int(h * scale))))   # decode at 1/2, 1/4 or 1/8
    img.load()
    return img


MIN_RAW_EDGE = 1000


def _largest_image(path):
    """A RAW without an embedded JPEG, read by Pillow: its largest image (the first is often a
    thumbnail). ValueError when that is a thumbnail too (shorter than MIN_RAW_EDGE)."""
    try:
        img = Image.open(path)
    except Exception as exc:              # noqa: BLE001 - Pillow raises many kinds
        raise ValueError("can't read the image (%s)" % exc.__class__.__name__) from exc
    best, best_area = None, -1
    for i in range(getattr(img, "n_frames", 1)):
        try:
            img.seek(i)
            area = img.size[0] * img.size[1]
            if area > best_area:
                frame = img.copy()           # decodes this page
                best, best_area = frame, area
        except Exception:                 # noqa: BLE001 - a page Pillow can't decode: the next
            continue
    if best is None:
        raise ValueError("can't read the image")
    if max(best.size) < MIN_RAW_EDGE:
        raise ValueError("no usable preview (only a %dx%d thumbnail)" % best.size)
    return best


def open_upright(path, orientation=None, reduce=False, mode="RGB"):
    """The photo, turned upright; ``reduce``: decoded at the smallest JPEG scale still
    at least MAX_EDGE pixels on its long side.

    A camera RAW is read from its embedded JPEG (JpgFromRaw, else PreviewImage),
    turned by ``orientation`` (the RAW's) when the JPEG carries none, else by Pillow.
    Raises ValueError when nothing decodes."""
    img = None
    oriented = False
    if os.path.splitext(path)[1].lower() in RAW_EXTENSIONS:
        for tag in ("JpgFromRaw", "PreviewImage"):
            data = _exiftool_bytes(path, tag)
            if data:
                try:
                    img = _open(io.BytesIO(data), reduce, mode)
                except Exception:          # noqa: BLE001 - a broken preview: try the next
                    img = None
                    continue
                if img.getexif().get(0x0112) in (None, 1) and orientation not in (None, 1):
                    img = orient(img, orientation)
                    oriented = True
                break
    if img is None and os.path.splitext(path)[1].lower() in RAW_EXTENSIONS:
        img = _largest_image(path)
    if img is None:
        try:
            img = _open(path, reduce, mode)
        except Exception as exc:           # noqa: BLE001 - Pillow raises many kinds
            raise ValueError("can't read the image (%s)" % (exc.__class__.__name__)) from exc
    if not oriented:
        img = ImageOps.exif_transpose(img)
    return img


def decode(path, orientation=None):
    """The photo as an upright grayscale image at most MAX_EDGE pixels on its long side
    (see open_upright). Raises ValueError when nothing decodes."""
    img = open_upright(path, orientation, reduce=True, mode="L").convert("L")
    if max(img.size) > MAX_EDGE:
        img.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.BILINEAR)
    return img


def _laplacian_var(img):
    return ImageStat.Stat(img.filter(LAPLACIAN)).var[0]


def sharpness(img):
    """0-1: the variance of the 3x3 Laplacian, v / (v + 1000)."""
    v = _laplacian_var(img)
    return v / (v + 1000.0)


def dhash(img):
    """64-bit difference hash: 9x8 grayscale, bit = left brighter than right, row by row."""
    small = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    px = small.load()
    bits = 0
    for y in range(8):
        for x in range(8):
            bits = (bits << 1) | (1 if px[x, y] > px[x + 1, y] else 0)
    return "%016x" % bits


def focus_from_af(x, y, w, h, orientation):
    """The camera's AF point (in AFImageWidth x AFImageHeight, sensor orientation) as
    (fx, fy) 0-1 in the upright photo; None when a value is missing or the size is zero."""
    try:
        x, y, w, h = float(x), float(y), float(w), float(h)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    u, v = min(max(x / w, 0.0), 1.0), min(max(y / h, 0.0), 1.0)
    if orientation == 3:
        return (1 - u, 1 - v)
    if orientation == 6:
        return (1 - v, u)
    if orientation == 8:
        return (v, 1 - u)
    return (u, v)


def sharpest_cell(img, grid=8):
    """The centre (fx, fy) of the grid cell with the most detail (Laplacian variance)."""
    lap = img.filter(LAPLACIAN)
    w, h = lap.size
    best, where = -1.0, (0.5, 0.5)
    for gy in range(grid):
        for gx in range(grid):
            box = (gx * w // grid, gy * h // grid, (gx + 1) * w // grid, (gy + 1) * h // grid)
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            var = ImageStat.Stat(lap.crop(box)).var[0]
            if var > best:
                best, where = var, ((gx + 0.5) / grid, (gy + 0.5) / grid)
    return where


def capture_time(dto, subsec=None):
    """DateTimeOriginal ("YYYY:MM:DD HH:MM:SS") as epoch seconds (read as UTC), with sub-seconds."""
    if not isinstance(dto, str) or len(dto) < 19:
        return None
    try:
        t = time.strptime(dto[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    seconds = float(calendar.timegm(t))
    digits = str(subsec).strip() if subsec is not None else ""
    if digits.isdigit():
        seconds += float("0." + digits)
    return seconds


def entry_valid(entry, dto, model, size, mtime_ns):
    """Whether ``entry`` still describes the file: the same size and mtime, or (scores only)
    the same DateTimeOriginal and Model. An error entry is retried once the file changes."""
    if not isinstance(entry, dict):
        return False
    if entry.get("size") == size and entry.get("mtime_ns") == mtime_ns:
        return True
    if entry.get("error"):
        return False
    return bool(dto) and entry.get("dto") == dto and entry.get("model") == model


def score(path, tags):
    """The scores of one file: {"time", "sharpness", "hash", "focus"}; raises ValueError."""
    orientation = tags.get("Orientation")
    img = decode(path, orientation if isinstance(orientation, int) else None)
    focus = focus_from_af(tags.get("AFAreaXPosition"), tags.get("AFAreaYPosition"),
                          tags.get("AFImageWidth"), tags.get("AFImageHeight"), orientation)
    if focus is None:
        focus = sharpest_cell(img)
    return {"time": capture_time(tags.get("DateTimeOriginal"), tags.get("SubSecTimeOriginal")),
            "sharpness": round(sharpness(img), 4), "hash": dhash(img),
            "focus": [round(focus[0], 4), round(focus[1], 4)]}


# ---- the index -----------------------------------------------------------

def load(folder):
    try:
        with open(os.path.join(folder, INDEX), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    entries = data.get("entries") if isinstance(data, dict) and data.get("version") == VERSION else None
    return entries if isinstance(entries, dict) else {}


def save(folder, entries, prune=False):
    """Write the index whole: a temporary file in .photoshell/, then a rename.
    ``prune``: drop the entries of files that are gone (a stat each: the last save only)."""
    side = os.path.join(folder, ".photoshell")
    os.makedirs(side, exist_ok=True)
    kept = ({rel: e for rel, e in entries.items() if os.path.isfile(os.path.join(folder, rel))}
            if prune else entries)
    fd, tmp = tempfile.mkstemp(dir=side, prefix=".cull-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"version": VERSION, "entries": kept}, fh, separators=(",", ":"), sort_keys=True)
        os.replace(tmp, os.path.join(side, "cull.json"))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _walk(folder):
    found = []
    for path, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.casefold() != "_rejects")
        found.extend(os.path.join(path, f) for f in sorted(files)
                     if not f.startswith(".") and os.path.splitext(f)[1].lower() in PHOTO_EXTENSIONS)
    return found


def _listed(folder, list_file):
    root = os.path.realpath(folder)
    found = []
    try:
        with open(list_file, encoding="utf-8") as fh:
            lines = [line.rstrip("\n") for line in fh]
    except OSError as exc:
        raise UsageError("can't read %s: %s" % (list_file, exc.strerror or exc)) from exc
    for line in lines:
        if not line:
            continue
        path = os.path.realpath(line if os.path.isabs(line) else os.path.join(folder, line))
        if path != root and path.startswith(root + os.sep) and os.path.isfile(path):
            found.append(path)
        else:
            print("[WARN] not a file below %s: %s" % (folder, line), file=sys.stderr)
    return found


def read_tags(paths, workers):
    """{path: exiftool tags} for ``paths``, in batches of 100 run side by side."""
    out = {}

    def batch(chunk):
        with tempfile.NamedTemporaryFile("w", suffix=".args", delete=False, encoding="utf-8") as fh:
            fh.write("\n".join(chunk) + "\n")
            args = fh.name
        try:
            proc = subprocess.run(["exiftool", "-j", "-q", "-q", "-charset", "filename=UTF8", *TAGS, "-@", args],
                                  capture_output=True, text=True, timeout=600)
            return json.loads(proc.stdout or "[]")
        except (OSError, subprocess.SubprocessError, ValueError):
            return []
        finally:
            os.unlink(args)

    plain = [p for p in paths if "\n" not in p and "\r" not in p]
    chunks = [plain[i:i + 100] for i in range(0, len(plain), 100)]
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(chunks) or 1))) as pool:
        for recs in pool.map(batch, chunks):
            for rec in recs:
                src = rec.get("SourceFile")
                if src:
                    out[os.path.realpath(src)] = rec
    return out


def _identity(tags, st):
    dto = tags.get("DateTimeOriginal")
    model = tags.get("Model")
    return {"dto": dto if isinstance(dto, str) else None, "model": str(model) if model is not None else None,
            "size": st.st_size, "mtime_ns": st.st_mtime_ns}


def run(folder, files, workers, retry_errors=False):
    entries = load(folder)
    root = os.path.realpath(folder)
    stats = {}
    for path in files:
        try:
            stats[path] = os.stat(path)
        except OSError:
            continue
    rel = {p: os.path.relpath(p, root) for p in stats}
    failed_before = {p for p in stats if retry_errors and (entries.get(rel[p]) or {}).get("error")}
    changed = [p for p in stats if p in failed_before or not entry_valid(entries.get(rel[p]), None, None,
                                                                          stats[p].st_size, stats[p].st_mtime_ns)]
    tags = read_tags(changed, workers) if changed else {}
    todo = []
    for path in changed:
        t = tags.get(path, {})
        ident = _identity(t, stats[path])
        entry = entries.get(rel[path])
        if path not in failed_before and entry_valid(entry, ident["dto"], ident["model"], ident["size"],
                                                      ident["mtime_ns"]):
            entry.update(size=ident["size"], mtime_ns=ident["mtime_ns"])     # same photo, new bytes: keep the scores
        else:
            todo.append((path, t, ident))
    n, done, failed = len(todo), 0, 0
    lock = threading.Lock()

    def work(item):
        path, t, ident = item
        try:
            return path, dict(ident, **score(path, t))
        except Exception as exc:           # noqa: BLE001 - recorded on the entry, the rest go on
            return path, dict(ident, error=str(exc) or exc.__class__.__name__)

    def stop(signum, frame):
        raise Stopped()

    previous = signal.signal(signal.SIGTERM, stop)
    pool = ThreadPoolExecutor(max_workers=max(1, workers))
    futures = []
    try:
        futures = [pool.submit(work, item) for item in todo]
        for future in as_completed(futures):
            path, entry = future.result()
            with lock:
                entries[rel[path]] = entry
                done += 1
                failed += 1 if entry.get("error") else 0
            print("@@progress " + json.dumps({"i": done, "n": n, "file": rel[path]}), flush=True)
            if entry.get("error"):
                print("[FAIL] %s: %s" % (rel[path], entry["error"]), flush=True)
            if done % SAVE_EVERY == 0:
                save(folder, entries)
        pool.shutdown(wait=True)
        save(folder, entries, prune=True)     # (a stop here too: save removes its temporary file)
    except Stopped:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        for future in futures:
            future.cancel()
        save(folder, entries)
        print("Stopped: %d of %d scored" % (done, n), flush=True)
        sys.stdout.flush()
        os._exit(143)                        # running decodes are dropped, their files scored next time
    finally:
        signal.signal(signal.SIGTERM, previous)
    print("Cull index: %d scored, %d failed, %d up to date" % (done - failed, failed, len(stats) - n), flush=True)
    return PARTIAL_FAILURE if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="cull_index.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("folder")
    parser.add_argument("--files-from", dest="files_from")
    parser.add_argument("--workers", default=str(min(8, os.cpu_count() or 1)))
    parser.add_argument("--retry-errors", dest="retry_errors", action="store_true",
                        help="read again the files that couldn't be read before")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 1 if exc.code else 0
    try:
        workers = int(args.workers)
        if workers < 1:
            raise ValueError
    except ValueError:
        print("cull_index.py: --workers takes a number from 1", file=sys.stderr)
        return 1
    folder = args.folder
    if not os.path.isdir(folder):
        print("cull_index.py: not a folder: %s" % folder, file=sys.stderr)
        return 1
    try:
        files = _listed(folder, args.files_from) if args.files_from else _walk(folder)
        files = [os.path.realpath(f) for f in files]
        return run(folder, files, workers, args.retry_errors)
    except UsageError as exc:
        print("cull_index.py: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
