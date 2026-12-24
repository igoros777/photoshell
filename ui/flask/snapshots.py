"""Metadata snapshots, what a run changed, and undo.

Before a run's first writing step the runner snapshots the target photos'
EXIF, IPTC and XMP; when the run ends it snapshots them again (following any
renames) and keeps only the difference. Undo writes each changed tag back,
but only where the photo still holds the value the run wrote: anything
edited since is left alone and reported as "changed since".

Values are read with ``-n`` (raw numbers) and written back the same way
(exiftool JSON import), so they round-trip exactly. Tags that can't be
written back (offsets, lengths, embedded binaries) are left out.
"""

import gzip
import json
import os
import re
import subprocess
import tempfile
import uuid

from exiftool_service import get_service, parse_json

SNAPSHOT_ARGS = ["-n", "-G1", "-a", "-struct", "-fast2", "-EXIF:all", "-IPTC:all", "-XMP:all",
                 "-File:ImageWidth", "-File:ImageHeight", "-x", "IPTC:CodedCharacterSet"]
_EXCLUDED_GROUPS = {"MakerNotes", "Composite", "File", "System", "ExifTool"}
_EXCLUDED_NAME = re.compile(r"(Offsets?|Length|ByteCounts|ThumbnailImage|PreviewImage)$")
# Where a file keeps its image blocks (a NEF's embedded previews move when
# exiftool rewrites it): positions, not metadata. Never recorded, and ignored
# in records made before they were left out.
LAYOUT_TAGS = frozenset(["JpgFromRawStart", "OtherImageStart", "PreviewImageStart", "MPImageStart",
                         "ThumbnailOffset", "StripOffsets", "TileOffsets"])


def is_layout(tag):
    return tag.split(":", 1)[-1] in LAYOUT_TAGS


# Not restorable, but its loss must be reported: an embedded thumbnail
THUMBNAIL_MARKER = "~thumbnail"
# Which photo this is: capture time, camera and size (a different photo that
# later took the same name has another)
IDENTITY = "~id"


def _keep(tag, value):
    if tag == "SourceFile" or ":" not in tag:
        return False
    group, name = tag.split(":", 1)
    if group in _EXCLUDED_GROUPS or name in LAYOUT_TAGS or _EXCLUDED_NAME.search(name):
        return False
    return not (isinstance(value, str) and value.startswith("(Binary data"))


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


def _record_tags(record):
    tags = {t: v for t, v in record.items() if _keep(t, v)}
    if any(k.startswith("IFD1:Thumbnail") for k in record):
        tags[THUMBNAIL_MARKER] = "present"
    identity = fingerprint(record)
    if identity:
        tags[IDENTITY] = identity
    return tags


def snapshot(files, progress=None, batch=200):
    """Return ``(data, skipped)``: ``data`` maps each readable path to ``{tag: value}``.

    Values are exiftool's raw text (``-n``; numbers stay text, so ``1.50``
    round-trips). Names with line breaks can't go through the pooled
    exiftool's argument file, so they are read one by one on the command
    line. ``skipped`` lists files exiftool could not read at all.
    ``progress(i, n)`` is called after each batch.
    """
    files = [str(f) for f in files]
    pooled = [f for f in files if "\n" not in f and "\r" not in f]
    single = [f for f in files if "\n" in f or "\r" in f]
    data = {}
    total = len(files)
    for start in range(0, len(pooled), batch):
        chunk = pooled[start:start + batch]
        for record in get_service().json(chunk, SNAPSHOT_ARGS, timeout=300, exact=True):
            path = record.get("SourceFile")
            if path:
                data[path] = _record_tags(record)
        if progress:
            progress(min(start + batch, len(pooled)), total)
    for path in single:
        proc = subprocess.run(["exiftool", "-json"] + SNAPSHOT_ARGS + [os.path.abspath(path)],
                              capture_output=True, text=True, errors="surrogateescape")
        try:
            for record in parse_json(proc.stdout or "[]", exact=True):
                data[path] = _record_tags(record)
        except ValueError:
            pass
    if single and progress:
        progress(total, total)
    skipped = [f for f in files if f not in data and os.path.exists(f)]
    return data, skipped


def file_state(path):
    st = os.stat(path)
    return {"size": st.st_size, "mtime_ns": st.st_mtime_ns}


def final_paths(renames, sequence=None):
    """Map each original path to where a sequence of renames left it.

    ``sequence``, if given, gets each original path's last rename's index."""
    final = {}
    for i, (frm, to) in enumerate(renames):
        moved = [orig for orig, cur in final.items() if cur == frm]
        if not moved:
            moved = [frm]
        for orig in moved:
            final[orig] = to
            if sequence is not None:
                sequence[orig] = i
    return final


def diff(before, after, renames=(), created_ok=()):
    """What changed per original file: tags ``[before, after]``, a rename, the file's state after.

    ``after`` is keyed by each file's path after the renames. Unchanged files
    are omitted unless they were renamed. A path in ``created_ok`` (an XMP
    sidecar the run may make) that is in ``after`` but not ``before`` is
    ``"created": True``; an XMP sidecar in ``before`` that is gone afterwards
    (not renamed) is ``"deleted": True`` (an undo removed it), with its tags.
    """
    sequence = {}
    final = final_paths(renames, sequence)
    entries = []
    for path in sorted(set(created_ok)):
        if path in before or path not in after:
            continue
        tags = {t: [None, v] for t, v in sorted(after[path].items()) if not t.startswith("~")}
        try:
            state = file_state(path)
        except OSError:
            state = None
        entries.append({"path": path, "new_path": None, "tags": tags, "state": state, "kept": False,
                        "created": True})
    # Renamed files that had no snapshot (e.g. videos): the rename is still undoable
    for orig, new_path in final.items():
        if orig not in before and new_path != orig:
            entries.append({"path": orig, "new_path": new_path, "tags": {}, "state": None, "kept": False,
                            "seq": sequence[orig]})
    for path, old_tags in before.items():
        new_path = final.get(path)
        if new_path == path:
            new_path = None
        current = new_path or path
        new_tags = after.get(current)
        if new_tags is None:
            if new_path:
                entries.append({"path": path, "new_path": new_path, "tags": {}, "state": None, "kept": False,
                                "seq": sequence[path]})
            elif path.lower().endswith(".xmp") and not os.path.lexists(path):
                entries.append({"path": path, "new_path": None, "state": None, "kept": False, "deleted": True,
                                "tags": {t: [v, None] for t, v in sorted(old_tags.items())
                                         if not t.startswith("~")}})
            continue
        changed = {}
        for tag in sorted(set(old_tags) | set(new_tags)):
            if tag.startswith("~"):
                continue
            if old_tags.get(tag) != new_tags.get(tag):
                changed[tag] = [old_tags.get(tag), new_tags.get(tag)]
        lost = []
        if THUMBNAIL_MARKER in old_tags and THUMBNAIL_MARKER not in new_tags:
            lost.append("embedded thumbnail")
        if not changed and not new_path and not lost:
            continue
        try:
            state = file_state(current)
        except OSError:
            state = None
        entry = {"path": path, "new_path": new_path, "tags": changed, "state": state, "kept": False}
        if new_path:
            entry["seq"] = sequence[path]
        if new_tags.get(IDENTITY):
            entry["id"] = new_tags[IDENTITY]          # the photo as the run left it
        if lost:
            entry["lost"] = lost
        entries.append(entry)
    return entries


def write_changes(path, changes):
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(changes, fh, ensure_ascii=False)


def read_changes(path):
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def write_snapshot(path, data):
    write_changes(path, data)


def read_snapshot(path):
    return read_changes(path)


def _same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _rename_back(current, old):
    """Rename ``current`` to ``old``; a change of letter case goes through a temporary name."""
    if os.path.lexists(old) and _same_file(old, current):
        tmp = os.path.join(os.path.dirname(old), ".photoshell-undo-%s" % uuid.uuid4().hex[:8])
        os.rename(current, tmp)
        os.rename(tmp, old)
    else:
        os.rename(current, old)


def _write_tags(path, values, deletions, explicit=None):
    """Write ``values`` (tag -> raw value) and delete ``deletions`` in one exiftool call.

    ``values`` go through exiftool's JSON import, which round-trips raw
    values exactly. ``explicit`` values are written as ``-TAG=value``
    assignments, which exiftool applies in order with the deletions.
    """
    args = ["exiftool", "-q", "-q", "-overwrite_original", "-n"]
    args += ["-%s=" % tag for tag in deletions]
    args += ["-%s=%s" % (tag, value) for tag, value in (explicit or {}).items()]
    tmp = None
    try:
        if values:
            fd, tmp = tempfile.mkstemp(suffix=".json", prefix="photoshell-undo-")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump([dict({"SourceFile": path}, **values)], fh, ensure_ascii=False)
            args.append("-json=" + tmp)
        args.append(path)
        proc = subprocess.run(args, capture_output=True, text=True, errors="replace")
        if proc.returncode != 0:
            return (proc.stderr.strip() or "exiftool exit %d" % proc.returncode).splitlines()[0]
        return None
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _inside(path, folder):
    real = os.path.realpath(os.path.dirname(path))
    return real == folder or real.startswith(folder + os.sep)


def undo_changes(changes, kept_dir=None, keep_dir=None, keep_base=None, folder=None,
                 progress=None, cancelled=None):
    """Undo a run's recorded ``changes``; return counts, the renames made and the skipped items.

    Entries are undone newest first: renames in the reverse of the order the
    run made them (a->b after b->c is undone first), the rest after. A file
    whose identity differs from the photo the run left (another photo took
    its name) is left alone. For each file: reverse its rename; put back a
    kept copy (Sync) if the file is exactly as the run left it; otherwise
    write back each tag that still holds the run's value.

    ``keep_dir``/``keep_base``: before a kept copy is put back, the file it
    replaces is moved to ``keep_dir/<its path relative to keep_base when the
    undo started>``, so undoing this undo can restore it in turn.

    ``folder``: files outside it are never touched (a run record copied with
    its folder still names the original folder's files).

    ``progress(i, n)`` is called after each file; ``cancelled()`` is asked
    before each one, and a True stops the undo there (``result["cancelled"]``).
    """
    real_folder = os.path.realpath(folder) if folder else None
    result = {"restored_tags": 0, "renamed_back": 0, "restored_files": 0, "skipped": [], "renames": []}

    def skip(path, what, reason):
        result["skipped"].append({"path": path, "what": what, "reason": reason})

    # stable: records without rename order (older ones) keep their order
    ordered = sorted(changes, key=lambda e: e.get("seq", -1) if isinstance(e.get("seq"), int) else -1)
    total = len(ordered)
    for index, entry in enumerate(reversed(ordered), 1):
        if cancelled and cancelled():
            result["cancelled"] = True
            break
        try:
            old = entry["path"]
            current = entry.get("new_path") or old
            start = current
            if real_folder and not (_inside(old, real_folder) and _inside(current, real_folder)):
                skip(current, "file", "outside this folder")
                continue
            if entry.get("created"):
                # a sidecar the run made: removed if it holds just what the run
                # left (a later run's undo may have rewritten it, unchanged);
                # else what the run wrote is taken back, tag by tag
                if not os.path.lexists(current):
                    continue
                now = snapshot([current])[0].get(current, {})
                wrote = {t: a for t, (_b, a) in entry["tags"].items() if not is_layout(t)}
                have = {t: v for t, v in now.items() if not t.startswith("~") and not is_layout(t)}
                if have == wrote:
                    os.unlink(current)
                    result["restored_files"] += 1
                    continue
                deletions = []
                for tag, after in wrote.items():
                    if tag == "XMP-x:XMPToolkit":
                        continue            # (exiftool writes it on every change)
                    if have.get(tag) != after:
                        if tag in have:
                            skip(current, tag, "changed since")
                    else:
                        deletions.append(tag)
                if deletions:
                    error = _write_tags(current, {}, deletions)
                    if error:
                        skip(current, "tags", "write failed: %s" % error)
                    else:
                        result["restored_tags"] += len(deletions)
                continue
            if entry.get("deleted"):
                # a sidecar an undo removed (undoing that undo): made again with its tags
                if os.path.lexists(current):
                    skip(current, "sidecar", "there again")
                    continue
                values = {t: b for t, (b, _a) in entry["tags"].items() if b is not None and not is_layout(t)}
                error = _write_tags(current, values, [])
                if error:
                    skip(current, "sidecar", "could not make it again: %s" % error)
                else:
                    result["restored_files"] += 1
                continue
            if not os.path.lexists(current):
                skip(current, "file", "missing")
                continue
            now = None
            if entry.get("id"):
                now = snapshot([current])[0].get(current, {})
                if now.get(IDENTITY) and now[IDENTITY] != entry["id"]:
                    skip(current, "file", "a different photo now has this name")
                    continue
            if entry.get("new_path"):
                if os.path.lexists(old) and not _same_file(old, current):
                    skip(current, "rename", "name taken: %s" % os.path.basename(old))
                else:
                    try:
                        _rename_back(current, old)
                        result["renamed_back"] += 1
                        result["renames"].append((current, old))
                        current = old
                    except OSError as exc:
                        skip(current, "rename", "failed: %s" % exc.strerror)

            if entry.get("kept") and kept_dir and entry.get("kept_rel"):
                kept = os.path.join(kept_dir, entry["kept_rel"])
                if os.path.exists(kept):
                    if entry.get("state") and file_state(current) == entry["state"]:
                        if keep_dir and keep_base:
                            aside = os.path.join(keep_dir, os.path.relpath(start, keep_base))
                            os.makedirs(os.path.dirname(aside), exist_ok=True)
                            os.replace(current, aside)
                        os.replace(kept, current)
                        result["restored_files"] += 1
                    else:
                        skip(current, "file", "changed since")
                    continue

            thumbnail_lost = "embedded thumbnail" in entry.get("lost", [])
            if thumbnail_lost:
                skip(current, "embedded thumbnail", "can't be restored")
            tags = {t: v for t, v in entry["tags"].items() if not is_layout(t)}
            if not tags:
                continue
            if now is None:                 # (a rename back doesn't change the content read above)
                now = snapshot([current])[0].get(current, {})
            values, deletions = {}, []
            for tag, (before, after) in tags.items():
                if thumbnail_lost and tag.startswith("IFD1:"):
                    continue        # IFD1 describes the thumbnail; without it, leave IFD1 out
                if now.get(tag) != after:
                    skip(current, tag, "changed since")
                elif before is None:
                    deletions.append(tag)
                else:
                    values[tag] = before
            restoring = len(values) + len(deletions)
            keep = {}
            version = "IPTC:ApplicationRecordVersion"
            if any(t.startswith("IPTC:") for t in deletions) and version in now and version not in entry["tags"]:
                # Deleting the last field of the IPTC application record makes
                # exiftool drop the record, version included; restoring the
                # version afterwards would also add an envelope record the photo
                # never had. Re-assert it in the same call instead.
                keep[version] = now[version]
            if values or deletions:
                error = _write_tags(current, values, deletions, keep)
                if error:
                    skip(current, "tags", "write failed: %s" % error)
                    continue
                result["restored_tags"] += restoring
                if deletions:
                    # Deleting a record's last field makes exiftool drop the whole
                    # record, bookkeeping fields included (e.g. an IPTC record that
                    # held only ApplicationRecordVersion). Put back any field the
                    # run never touched that this write removed.
                    after_write = snapshot([current])[0].get(current, {})
                    lost = {t: v for t, v in now.items()
                            if t not in entry["tags"] and t not in after_write and not t.startswith("~")}
                    if lost:
                        error = _write_tags(current, lost, [])
                        if error:
                            skip(current, "tags", "could not restore %s: %s" % (", ".join(sorted(lost)), error))
        finally:
            if progress:
                progress(index, total)
    return result
