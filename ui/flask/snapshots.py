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

from exiftool_service import get_service

SNAPSHOT_ARGS = ["-n", "-G1", "-a", "-struct", "-fast2", "-EXIF:all", "-IPTC:all", "-XMP:all",
                 "-x", "IPTC:CodedCharacterSet"]
_EXCLUDED_GROUPS = {"MakerNotes", "Composite", "File", "System", "ExifTool"}
_EXCLUDED_NAME = re.compile(r"(Offsets?|Length|ByteCounts|ThumbnailImage|PreviewImage)$")


def _keep(tag, value):
    if tag == "SourceFile" or ":" not in tag:
        return False
    group, name = tag.split(":", 1)
    if group in _EXCLUDED_GROUPS or _EXCLUDED_NAME.search(name):
        return False
    return not (isinstance(value, str) and value.startswith("(Binary data"))


def snapshot(files, progress=None, batch=200):
    """Return ``(data, skipped)``: ``data`` maps each readable path to ``{tag: value}``.

    Paths containing a line break can't be passed to exiftool's argfile and go
    to ``skipped``. ``progress(i, n)`` is called after each batch.
    """
    files = [str(f) for f in files]
    readable = [f for f in files if "\n" not in f and "\r" not in f]
    skipped = [f for f in files if f not in set(readable)]
    data = {}
    total = len(readable)
    for start in range(0, total, batch):
        chunk = readable[start:start + batch]
        for record in get_service().json(chunk, SNAPSHOT_ARGS, timeout=300):
            path = record.get("SourceFile")
            if path:
                data[path] = {t: v for t, v in record.items() if _keep(t, v)}
        if progress:
            progress(min(start + batch, total), total)
    return data, skipped


def file_state(path):
    st = os.stat(path)
    return {"size": st.st_size, "mtime_ns": st.st_mtime_ns}


def final_paths(renames):
    """Map each original path to where a sequence of renames left it."""
    final = {}
    for frm, to in renames:
        moved = [orig for orig, cur in final.items() if cur == frm]
        if moved:
            for orig in moved:
                final[orig] = to
        else:
            final[frm] = to
    return final


def diff(before, after, renames=()):
    """What changed per original file: tags ``[before, after]``, a rename, the file's state after.

    ``after`` is keyed by each file's path after the renames. Unchanged files
    are omitted unless they were renamed.
    """
    final = final_paths(renames)
    entries = []
    for path, old_tags in before.items():
        new_path = final.get(path)
        if new_path == path:
            new_path = None
        current = new_path or path
        new_tags = after.get(current)
        if new_tags is None:
            if new_path:
                entries.append({"path": path, "new_path": new_path, "tags": {}, "state": None, "kept": False})
            continue
        changed = {}
        for tag in sorted(set(old_tags) | set(new_tags)):
            if old_tags.get(tag) != new_tags.get(tag):
                changed[tag] = [old_tags.get(tag), new_tags.get(tag)]
        if not changed and not new_path:
            continue
        try:
            state = file_state(current)
        except OSError:
            state = None
        entries.append({"path": path, "new_path": new_path, "tags": changed, "state": state, "kept": False})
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


def undo_changes(changes, kept_dir=None, keep_dir=None, keep_base=None):
    """Undo a run's recorded ``changes``; return counts, the renames made and the skipped items.

    Entries are undone newest first. For each file: reverse its rename; put
    back a kept copy (Sync) if the file is exactly as the run left it;
    otherwise write back each tag that still holds the run's value.

    ``keep_dir``/``keep_base``: before a kept copy is put back, the file it
    replaces is moved to ``keep_dir/<its path relative to keep_base when the
    undo started>``, so undoing this undo can restore it in turn.
    """
    result = {"restored_tags": 0, "renamed_back": 0, "restored_files": 0, "skipped": [], "renames": []}

    def skip(path, what, reason):
        result["skipped"].append({"path": path, "what": what, "reason": reason})

    for entry in reversed(changes):
        old = entry["path"]
        current = entry.get("new_path") or old
        start = current
        if not os.path.lexists(current):
            skip(current, "file", "missing")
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

        if not entry["tags"]:
            continue
        now = snapshot([current])[0].get(current, {})
        values, deletions = {}, []
        for tag, (before, after) in entry["tags"].items():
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
                lost = {t: v for t, v in now.items() if t not in entry["tags"] and t not in after_write}
                if lost:
                    error = _write_tags(current, lost, [])
                    if error:
                        skip(current, "tags", "could not restore %s: %s" % (", ".join(sorted(lost)), error))
    return result
