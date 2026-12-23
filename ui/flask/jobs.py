"""Background jobs: status, line-based logs and per-folder locks.

Every long-running thing the UI starts (a pipeline, a backup, a search, a
catalog build) is a job. A job's log is kept as a list of lines so pollers
can ask for "lines since N" instead of re-downloading the whole log, and so
memory stays bounded (the oldest lines are dropped past ``max_lines``).

Jobs that change a folder take a lock on it. Two locks conflict when one
folder is the same as, or inside, the other and at least one of them is
exclusive: a run and a backup of a parent folder can't overlap, two backups
can.
"""

import contextlib
import logging
import os
import threading
import time
import uuid


class FolderBusy(Exception):
    """A job could not start because another job holds a conflicting lock."""

    def __init__(self, job_id, kind, folder, started_at):
        super().__init__("folder busy: %s (%s job %s)" % (folder, kind, job_id))
        self.job_id = job_id
        self.kind = kind
        self.folder = folder
        self.started_at = started_at


# mount point -> whether its filesystem ignores letter case
_CASE_CACHE = {}


def _mount_point(path):
    while not os.path.ismount(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return path


def _probe_case_insensitive(path):
    """Whether ``path`` with the case of its letters (below its mount point)
    swapped is the same file; None when that can't be told."""
    mount = _mount_point(path)
    rest = path[len(mount):]
    if rest.swapcase() == rest:
        return None                              # no letters to swap
    try:
        return os.path.samefile(path, mount + rest.swapcase())
    except OSError:
        return False if os.path.exists(path) else None


def _case_insensitive(path):
    mount = _mount_point(path)
    if mount not in _CASE_CACHE:
        found = _probe_case_insensitive(path)
        if found is None:
            return False                         # undecided: ask again next time
        _CASE_CACHE[mount] = found
    return _CASE_CACHE[mount]


def _norm(folder):
    """A folder's lock key: its real path (letter case is dealt with when keys are compared)."""
    return os.path.realpath(folder).rstrip(os.sep) or os.sep


def _overlaps(a, b):
    """Whether two lock keys are the same folder or one holds the other. On a disk
    that ignores letter case both are compared case-folded: the decision is made
    per volume (either path may tell), so a path whose case can't be probed (no
    letters below the mount point) still conflicts with one spelled differently."""
    if _same_or_nested(a, b):
        return True
    if not _same_or_nested(a.casefold(), b.casefold()):
        return False
    return _same_volume(a, b) and (_case_insensitive(a) or _case_insensitive(b))


def _same_volume(a, b):
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return _mount_point(a).casefold() == _mount_point(b).casefold()


def _same_or_nested(a, b):
    if a == b:
        return True
    return a.startswith(b + os.sep) or b.startswith(a + os.sep) or b == os.sep or a == os.sep


class JobManager:
    def __init__(self, max_lines=20000):
        self.max_lines = max_lines
        self.lock = threading.RLock()
        self._jobs = {}
        self._partial = {}   # job_id -> text after the last newline
        self._locks = {}     # job_id -> (normalized folder, mode)

    # ---- lifecycle -------------------------------------------------------

    def create(self, kind, steps, folder=None, lock=None, log="", job_id=None, log_sink=None,
               lock_scope="folder", **extra):
        """Register a running job and return its id; raise FolderBusy on a lock conflict.

        Locks only conflict within one ``lock_scope``: "folder" for jobs that
        change photos, "catalog" for jobs that write a catalog database
        (``folder`` is then the database path).
        """
        if lock not in (None, "shared", "exclusive"):
            raise ValueError("lock must be None, 'shared' or 'exclusive'")
        job_id = job_id or uuid.uuid4().hex[:8]
        with self.lock:
            if lock and folder:
                self._check_lock(_norm(folder), lock, lock_scope)
            job = {
                "id": job_id,
                "kind": kind,
                "status": "running",
                "current_step": 0,
                "steps": list(steps),
                "pid": None,
                "created_at": time.time(),
                "folder": folder,
                "lock_mode": lock,
                "lines": [],
                "line_base": 0,
                "log_sink": log_sink,
                # True until the job's work has really ended (its thread returned),
                # which can be later than its status says (e.g. cancelled)
                "active": True,
            }
            job.update(extra)
            self._jobs[job_id] = job
            self._partial[job_id] = ""
            if lock and folder:
                self._locks[job_id] = (_norm(folder), lock, lock_scope)
        if log:
            self.append(job_id, log)
        return job_id

    def _check_lock(self, folder, mode, scope="folder"):
        for other_id, (other_folder, other_mode, other_scope) in self._locks.items():
            if other_scope != scope or "exclusive" not in (mode, other_mode):
                continue
            if _overlaps(folder, other_folder):
                other = self._jobs.get(other_id, {})
                raise FolderBusy(other_id, other.get("kind"), other.get("folder"), other.get("created_at"))

    def release(self, job_id):
        """Drop the job's folder lock and flush its last partial line (idempotent)."""
        with self.lock:
            self._locks.pop(job_id, None)
            if job_id in self._jobs:
                self._jobs[job_id]["active"] = False
            partial = self._partial.get(job_id)
            if partial:
                self._partial[job_id] = ""
                self._add_lines(self._jobs[job_id], [partial])

    def finish(self, job_id, status=None):
        with self.lock:
            if status and job_id in self._jobs:
                self._jobs[job_id]["status"] = status
        self.release(job_id)

    def start_thread(self, job_id, target, *args):
        """Run ``target(*args)`` in a daemon thread; release the job's lock when it returns."""
        def _wrapped():
            try:
                target(*args)
            except Exception as exc:  # noqa: BLE001 - a crashed job must not look "running" forever
                logging.getLogger(__name__).exception("Job %s crashed", job_id)
                self.append(job_id, "\n[ERROR] %s\n" % exc)
                with self.lock:
                    job = self._jobs.get(job_id)
                    if job is not None and job.get("status") == "running":
                        job["status"] = "failed"
            finally:
                self.release(job_id)

        t = threading.Thread(target=_wrapped, daemon=True)
        t.start()
        return t

    def cleanup_stale(self, ttl_seconds):
        now = time.time()
        with self.lock:
            stale = [jid for jid, job in self._jobs.items()
                     if job.get("status") in ("done", "failed", "cancelled")
                     and jid not in self._locks
                     and now - job.get("created_at", now) > ttl_seconds]
            for jid in stale:
                del self._jobs[jid]
                self._partial.pop(jid, None)
        return stale

    # ---- state -----------------------------------------------------------

    def get(self, job_id):
        """A copy of the job record (its line list is copied too), or None."""
        with self.lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            copy = dict(job)
            copy["lines"] = list(job["lines"])
            return copy

    def exists(self, job_id):
        with self.lock:
            return job_id in self._jobs

    def hook(self, job_id, name):
        """One field of the live record (e.g. a callback), without copying the job."""
        with self.lock:
            job = self._jobs.get(job_id)
            return job.get(name) if job else None

    @contextlib.contextmanager
    def edit(self, job_id):
        """Hold the manager lock and yield the live job record (or None)."""
        with self.lock:
            yield self._jobs.get(job_id)

    def update(self, job_id, **fields):
        with self.lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job.update(fields)

    def request_cancel(self, job_id):
        """Mark a job cancelled; return its current pid (or None)."""
        with self.lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            job["cancel_requested"] = True
            job["status"] = "cancelled"
            return job.get("pid")

    def cancel_requested(self, job_id):
        with self.lock:
            job = self._jobs.get(job_id)
            return bool(job and (job.get("cancel_requested") or job.get("status") == "cancelled"))

    def active_jobs(self):
        """Jobs whose work hasn't ended yet, whatever their status (copies)."""
        with self.lock:
            return [self.get(jid) for jid, job in self._jobs.items() if job.get("active")]

    def live_jobs(self, folder=None):
        with self.lock:
            out = []
            for job_id, job in self._jobs.items():
                if job.get("status") != "running":
                    continue
                if folder and not (job.get("folder") and _overlaps(_norm(folder), _norm(job["folder"]))):
                    continue
                out.append(self.get(job_id))
            return out

    # ---- logs ------------------------------------------------------------

    def append(self, job_id, text):
        if not text:
            return
        sink = None
        with self.lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            pending = self._partial.get(job_id, "") + text
            parts = pending.split("\n")
            self._partial[job_id] = parts.pop()
            self._add_lines(job, parts)
            sink = job.get("log_sink")
        if sink:
            try:
                sink(text)
            except Exception:  # noqa: BLE001 - a broken sink must not stop the job
                pass

    def _add_lines(self, job, lines):
        job["lines"].extend(lines)
        excess = len(job["lines"]) - self.max_lines
        if excess > 0:
            del job["lines"][:excess]
            job["line_base"] += excess

    def set_log(self, job_id, text):
        """Replace the whole in-memory log (used by jobs that report one summary line)."""
        with self.lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            job["lines"] = []
            job["line_base"] = 0
            self._partial[job_id] = ""
        self.append(job_id, text)

    def line_count(self, job_id):
        with self.lock:
            job = self._jobs.get(job_id)
            return job["line_base"] + len(job["lines"]) if job else 0

    def lines_since(self, job_id, since):
        """Complete lines from absolute line index ``since``, and the next index."""
        with self.lock:
            job = self._jobs.get(job_id)
            if job is None:
                return [], 0
            base = job["line_base"]
            start = max(0, int(since) - base)
            return list(job["lines"][start:]), base + len(job["lines"])

    def tail(self, job_id, n=200):
        """The last ``n`` lines, including a not-yet-terminated last line."""
        with self.lock:
            job = self._jobs.get(job_id)
            if job is None:
                return ""
            lines = list(job["lines"])
            partial = self._partial.get(job_id, "")
        if partial:
            lines.append(partial)
        return "\n".join(lines[-n:])

    def log_text(self, job_id):
        """The whole in-memory log as text (for tests and one-off reads)."""
        with self.lock:
            job = self._jobs.get(job_id)
            if job is None:
                return ""
            text = "\n".join(job["lines"])
            partial = self._partial.get(job_id, "")
        if job["lines"]:
            text += "\n"
        return text + partial
