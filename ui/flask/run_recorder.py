"""Record what a pipeline run changes, so that it can be shown and undone.

A RunRecorder belongs to one run record (runs.py) and one photo folder:

- ``start()`` snapshots the target photos' metadata before the first step
  (only when the run has a writing step);
- ``on_rename()`` collects the @@rename lines the scripts print;
- ``finish()`` snapshots again, works out the changes (snapshots.diff),
  marks Sync's kept exports, and saves the record with its final status.

Paths are made canonical (real directory + file name) so the snapshot, the
scripts' rename reports and the later undo all name a file the same way.
"""

import json
import os
import threading
import time

import raw_policy
import runs
import sidecars
import snapshots

def canonical(path):
    """``realpath(dirname)/basename``: stable even when the file itself has gone."""
    path = os.path.abspath(path)
    return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))


def target_files(photo_dir, recursive=False, files=None, skip_originals=False):
    """The files a run may touch: ``files`` if given, else every non-hidden file in the folder.

    Not just known photo types: steps take user-typed types (e.g. "jfif") and
    rename videos, and a file outside the snapshot can't be undone. Hidden
    files and folders (``.photoshell`` with its run records) are skipped, and
    with ``skip_originals`` a shoot's reference originals below the folder
    (the scripts leave them out of such a run too). Rejects folders below it
    are always skipped, as the scripts do when the page runs them.
    """
    if files is not None:
        return [canonical(f) for f in files]
    from functions.constants import is_reference_originals, is_rejects
    root = os.path.realpath(photo_dir)
    found = []
    if recursive:
        for dirpath, dirnames, filenames in os.walk(root):
            names = set(dirnames)
            dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and not is_rejects(d, dirpath) and not (
                skip_originals and is_reference_originals(d, names, dirpath)))
            found.extend(os.path.join(dirpath, f) for f in filenames)
    else:
        try:
            found = [e.path for e in os.scandir(root) if e.is_file()]
        except OSError:
            found = []
    return sorted(f for f in found if not os.path.basename(f).startswith("."))


def _read_renames(run):
    path = os.path.join(runs.run_dir(run), "renames.jsonl")
    out = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    item = json.loads(line)
                    out.append((item["from"], item["to"]))
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        pass
    return out


def compute_changes(run, progress=None):
    """Turn a run's before-snapshot and renames into changes.json.gz; update counts. Saves the run."""
    d = runs.run_dir(run)
    before_path = os.path.join(d, "before.json.gz")
    before = snapshots.read_snapshot(before_path)
    renames = _read_renames(run)
    final = snapshots.final_paths(renames)
    # sidecars that weren't there when the run started may have been made by it
    created_ok = [p for p in run.get("created_ok") or [] if p not in before and os.path.exists(p)]
    after, _ = snapshots.snapshot([final.get(p, p) for p in before] + created_ok, progress=progress)
    changes = snapshots.diff(before, after, renames, created_ok=set(created_ok))
    kept_root = os.path.join(d, "replaced")
    photo_root = os.path.realpath(run["photo_dir"])
    for entry in changes:
        rel = os.path.relpath(entry["path"], photo_root)
        if not rel.startswith("..") and os.path.exists(os.path.join(kept_root, rel)):
            entry["kept"] = True
            entry["kept_rel"] = rel
    snapshots.write_changes(os.path.join(d, "changes.json.gz"), changes)
    os.unlink(before_path)
    markers = _marker_changes(run, final)
    changed_paths = {c.get("new_path") or c["path"] for c in changes if c["tags"] or c.get("kept")}
    marked = {os.path.join(m["folder"], m["name"]) for m in markers}
    marked = {p for p in marked if p not in changed_paths and sidecars.sidecar_path(p) not in changed_paths}
    run["counts"] = {
        "changed": sum(1 for c in changes if c["tags"] or c.get("kept")) + len(marked),
        "renamed": sum(1 for c in changes if c.get("new_path")),
        "skipped": run.get("counts", {}).get("skipped", 0),
    }
    run["has_changes"] = bool(changes) or bool(markers)
    run["sync_kept"] = os.path.isdir(kept_root)
    runs.save_run(run)
    return changes


def _marker_changes(run, final):
    """The run's changes of "Hidden in PhotoShell" markers (Protect RAW originals), saved as markers.json:
    its folders' markers when it started against now (and the folders its renames moved photos to)."""
    d = runs.run_dir(run)
    path = os.path.join(d, "markers_before.json")
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as fh:
            before = json.load(fh)
    except (OSError, ValueError):
        return []
    rp = raw_policy.lib()
    extra = {os.path.dirname(p) for p in final.values()} - set(before)
    after = rp.folders_state(sorted(set(before) | extra))
    for folder in extra:
        # a folder the run only renamed photos into: its other photos' markers aren't the run's doing
        arrived = {os.path.basename(p) for p in final.values() if os.path.dirname(p) == folder}
        before[folder] = {n: f for n, f in after[folder].items() if n not in arrived}
    changes = rp.marker_diff(before, after)
    with open(os.path.join(d, "markers.json"), "w", encoding="utf-8", errors="surrogateescape") as fh:
        json.dump(changes, fh, ensure_ascii=False)
    os.unlink(path)
    return changes


def read_marker_changes(run):
    try:
        with open(os.path.join(runs.run_dir(run), "markers.json"), encoding="utf-8", errors="surrogateescape") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


class SnapshotCancelled(Exception):
    pass


class RunRecorder:
    def __init__(self, run, files, writes=True, marker_folders=()):
        self.run = run
        self.files = files
        self.writes = writes
        self.marker_folders = set(marker_folders)
        self.dir = runs.run_dir(run)
        self._lock = threading.Lock()

    @property
    def env(self):
        return {"PHOTOSHELL_RUN_DIR": self.dir}

    def log(self, text):
        try:
            runs.append_log(self.run, text)
        except OSError:
            pass

    def start(self, progress=None):
        """Snapshot the target photos (writing runs only). ``progress(i, n)`` may raise SnapshotCancelled."""
        if not self.writes:
            return
        data, skipped = snapshots.snapshot(self.files, progress=progress)
        snapshots.write_snapshot(os.path.join(self.dir, "before.json.gz"), data)
        # the folders' "Hidden in PhotoShell" markers too (Protect RAW originals): undone with the files
        folders = sorted({os.path.dirname(f) for f in self.files} | self.marker_folders)
        with open(os.path.join(self.dir, "markers_before.json"), "w", encoding="utf-8",
                  errors="surrogateescape") as fh:
            json.dump(raw_policy.lib().folders_state(folders), fh, ensure_ascii=False)
        self.run["counts"]["skipped"] = len(skipped)
        self.run["unrecorded"] = skipped
        # XMP sidecars the run may create (an edit of an ingested RAW, a protected RAW's first step on an
        # allowed shoot): undo removes them
        made = [f for f in self.files if f.lower().endswith(".xmp") and not os.path.exists(f)]
        made += [sidecars.sidecar_path(f) for f in self.files
                 if sidecars.is_raw(f) and not os.path.exists(sidecars.sidecar_path(f))]
        self.run["created_ok"] = sorted(set(made))
        runs.save_run(self.run)

    def on_rename(self, frm, to):
        item = {"from": canonical(frm), "to": canonical(to)}
        with self._lock:
            with open(os.path.join(self.dir, "renames.jsonl"), "a", encoding="utf-8") as fh:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")

    def finish(self, status, warnings=0, progress=None):
        """Work out what changed (if a snapshot was taken) and save the final status."""
        error = None
        if os.path.exists(os.path.join(self.dir, "before.json.gz")):
            try:
                compute_changes(self.run, progress=progress)
            except Exception as exc:  # noqa: BLE001 - the run's status must still be saved
                error = str(exc)
        self.run["status"] = status
        self.run["warnings"] = warnings
        self.run["finished_at"] = time.time()
        if error:
            self.run["error"] = "could not work out the changes: %s" % error
        runs.save_run(self.run)
        return error


def recover(run):
    """For a run interrupted by an app restart: work out what it changed before it stopped."""
    if os.path.exists(os.path.join(runs.run_dir(run), "before.json.gz")):
        compute_changes(run)
