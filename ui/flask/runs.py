"""Run records: one folder per pipeline run, kept next to the photos.

``<photo_dir>/.photoshell/runs/<run-id>/`` holds:

- ``run.json``         what ran, when, its status and counts
- ``log.txt``          the run's log, appended as it arrives
- ``before.json.gz``   metadata snapshot taken before the first writing step
                       (deleted once the changes are worked out)
- ``changes.json.gz``  per file: the tags the run changed (before/after) and renames
- ``renames.jsonl``    renames reported by the scripts while the run was going
- ``files.txt``        the photos a run was limited to (Apply to N photos)
- ``replaced/``        exports Sync replaced, kept so its undo is complete

Records stay at most RETENTION_DAYS and MAX_RUNS per folder; runs younger
than KEEP_RECENT_DAYS are never pruned for count. Sync's kept exports go
after KEPT_FILES_DAYS.
"""

import collections
import copy
import json
import math
import os
import re
import secrets
import shutil
import tempfile
import threading
import time

RUNS_SUBDIR = os.path.join(".photoshell", "runs")
RETENTION_DAYS = 90
MAX_RUNS = 50
MAX_EDIT_RUNS = 1000      # the viewer's and the grid's edits (every star press is one) count apart
KEEP_RECENT_DAYS = 7
KEPT_FILES_DAYS = 14
_DAY = 86400
_RUN_ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}$")


class RunsNotWritable(Exception):
    """The photo folder can't hold run records (read-only, or .photoshell isn't a folder)."""


class RunIdTaken(RunsNotWritable):
    """A run with the requested id already exists (pick another id)."""


def valid_run_id(run_id):
    return bool(run_id) and isinstance(run_id, str) and bool(_RUN_ID_RE.match(run_id))


def new_run_id(now=None):
    now = time.time() if now is None else now
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-" + secrets.token_hex(2)


def runs_root(photo_dir):
    return os.path.join(photo_dir, RUNS_SUBDIR)


def run_dir(run):
    return os.path.join(runs_root(run["photo_dir"]), run["id"])


def can_record(photo_dir):
    """True if ``photo_dir`` can hold run records (creates .photoshell/runs if needed)."""
    root = runs_root(photo_dir)
    try:
        os.makedirs(root, exist_ok=True)
    except OSError:
        return False
    return os.access(root, os.W_OK)


def create_run(photo_dir, kind, steps, argv, project_id=None, undo_of=None, run_id=None):
    """Create a run folder and its run.json (status "running"); raise RunsNotWritable.

    Pass ``run_id`` when the caller registered the id (with its job) first,
    so that no listing ever sees the record without a live owner; a taken id
    raises RunIdTaken.
    """
    root = runs_root(photo_dir)
    try:
        os.makedirs(root, exist_ok=True)
        if run_id is not None:
            if not valid_run_id(run_id):
                raise ValueError("invalid run id")
            try:
                os.mkdir(os.path.join(root, run_id))
            except FileExistsError:
                raise RunIdTaken(run_id)
        else:
            for _ in range(100):
                run_id = new_run_id()
                try:
                    os.mkdir(os.path.join(root, run_id))
                    break
                except FileExistsError:
                    continue
            else:
                raise RunsNotWritable("could not allocate a run id in %s" % root)
    except RunIdTaken:
        raise
    except OSError as exc:
        raise RunsNotWritable(str(exc))
    run = {
        "id": run_id,
        "kind": kind,
        "photo_dir": photo_dir,
        "steps": list(steps),
        "argv": [list(a) for a in argv],
        "status": "running",
        "created_at": time.time(),
        "finished_at": None,
        "counts": {"changed": 0, "renamed": 0, "skipped": 0},
        "warnings": 0,
        "project_id": project_id,
        "children": [],
        "undo_of": undo_of,
        "undone_by": None,
        "has_changes": False,
        "sync_kept": False,
    }
    try:
        save_run(run)
    except OSError as exc:
        raise RunsNotWritable(str(exc))
    return run


def save_run(run):
    """Write run.json atomically."""
    d = run_dir(run)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".run-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(run, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, os.path.join(d, "run.json"))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_run(photo_dir, run_id):
    if not valid_run_id(run_id):
        return None
    path = os.path.join(runs_root(photo_dir), run_id, "run.json")
    try:
        with open(path, encoding="utf-8") as fh:
            run = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(run, dict) or run.get("id") != run_id:
        return None
    _coerce(run)
    run["photo_dir"] = photo_dir      # the folder may have moved since
    return run


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0
    return number if math.isfinite(number) else 0


def _coerce(run):
    """A damaged or hand-edited run.json must never break the listing: fix the field types."""
    run["created_at"] = _number(run.get("created_at"))
    if run.get("finished_at") is not None:
        run["finished_at"] = _number(run.get("finished_at"))
    if not isinstance(run.get("steps"), list):
        run["steps"] = []
    if not isinstance(run.get("counts"), dict):
        run["counts"] = {}
    if not isinstance(run.get("kind"), str):
        run["kind"] = "run"
    for key in ("undone_by", "redone_by", "undo_of", "project_id"):
        if run.get(key) is not None and not isinstance(run[key], str):
            run[key] = None
    if "children" in run and not (isinstance(run["children"], list) and
                                  all(isinstance(c, list) and len(c) == 2 for c in run["children"])):
        run["children"] = []


def append_log(run, text):
    with open(os.path.join(run_dir(run), "log.txt"), "a", encoding="utf-8", errors="surrogateescape") as fh:
        fh.write(text)


def read_log_tail(run, max_lines=2000):
    try:
        with open(os.path.join(run_dir(run), "log.txt"), encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return []
    return lines[-max_lines:]


# runs root -> (signature, parsed runs): polling an unchanged folder reads no run.json
_LIST_CACHE = collections.OrderedDict()
_LIST_CACHE_LOCK = threading.Lock()
_LIST_CACHE_SIZE = 256


def _signature(root, names):
    """Each record's identity: run.json is replaced on every save (a new inode)."""
    sig = []
    for name in sorted(names):
        try:
            st = os.stat(os.path.join(root, name, "run.json"))
        except OSError:
            sig.append((name, None))
            continue
        sig.append((name, st.st_ino, st.st_mtime_ns, st.st_size))
    return tuple(sig)


def _folder_runs(folder):
    root = runs_root(folder)
    try:
        names = os.listdir(root)
    except OSError:
        return []
    sig = _signature(root, names)
    with _LIST_CACHE_LOCK:
        hit = _LIST_CACHE.get((root, folder))
        if hit is not None and hit[0] == sig:
            _LIST_CACHE.move_to_end((root, folder))
            return copy.deepcopy(hit[1])
    out = []
    for name in names:
        run = load_run(folder, name)
        if run is not None:
            out.append(run)
    with _LIST_CACHE_LOCK:
        _LIST_CACHE[(root, folder)] = (sig, copy.deepcopy(out))
        _LIST_CACHE.move_to_end((root, folder))
        while len(_LIST_CACHE) > _LIST_CACHE_SIZE:
            _LIST_CACHE.popitem(last=False)
    return out


def list_runs(photo_dir, subfolders=(), is_live=lambda run_id: False):
    """Runs of ``photo_dir`` and of each subfolder, newest first, each tagged with ``folder``.

    A record still marked "running" that no live job owns is saved and
    returned as "interrupted" (the app stopped while it ran).
    """
    found = []
    for folder in [photo_dir] + [f for f in subfolders if f != photo_dir]:
        for run in _folder_runs(folder):
            if run.get("status") == "running" and not is_live(run["id"]):
                # A run's thread saves its final status before its job ends, so
                # once no live job owns it the record on disk is final: read it
                # again (the copy above may predate a run that just finished).
                run = load_run(folder, run["id"]) or run
                if run.get("status") == "running":
                    run["status"] = "interrupted"
                    try:
                        save_run(run)
                    except OSError:
                        pass
            run["folder"] = folder
            found.append(run)
    found.sort(key=lambda r: (r.get("created_at") or 0, r["id"]), reverse=True)
    return found


def delete_run(run):
    if run.get("status") == "running":
        raise ValueError("a running run can't be deleted")
    shutil.rmtree(run_dir(run), ignore_errors=True)


def prune_runs(photo_dir, now=None):
    """Apply retention to ``photo_dir``'s runs; return the ids removed."""
    now = time.time() if now is None else now
    removed = []
    ordered = sorted(_folder_runs(photo_dir), key=lambda r: (r.get("created_at") or 0, r["id"]), reverse=True)
    ranks = {"edit": 0, "run": 0}
    for run in ordered:
        if run.get("status") == "running":
            continue
        # edits are ranked among edits, so many star presses never push a
        # pipeline run (and Sync's kept originals) out of undo's reach
        group = "edit" if run.get("kind") == "edit" else "run"
        rank = ranks[group]
        ranks[group] += 1
        age = now - (run.get("created_at") or now)
        too_old = age > RETENTION_DAYS * _DAY
        over_count = rank >= (MAX_EDIT_RUNS if group == "edit" else MAX_RUNS) and age >= KEEP_RECENT_DAYS * _DAY
        if too_old or over_count:
            delete_run(run)
            removed.append(run["id"])
            continue
        kept_dir = os.path.join(run_dir(run), "replaced")
        if age > KEPT_FILES_DAYS * _DAY and (run.get("sync_kept") or os.path.isdir(kept_dir)):
            shutil.rmtree(kept_dir, ignore_errors=True)
            run["sync_kept"] = False
            try:
                save_run(run)
            except OSError:
                pass
    return removed
