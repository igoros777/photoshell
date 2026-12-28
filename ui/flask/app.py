#!/usr/bin/env python3
"""PhotoShell Flask UI - run photo-processing scripts as a workflow."""

import argparse
import glob
import io
import hashlib
import json
import logging
import math
import os
import platform
import re
import shlex
import shutil
import signal
import socket
import stat
import string
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, Response, jsonify, render_template, request, send_file, send_from_directory

from functions.advisory_checks import run_advisory_checks, scan_folder_metadata
from functions.constants import (
    DEFAULT_STEP_ORDER,
    in_reference_originals,
    inside_reference_originals,
    PHOTO_EXTENSIONS,
    STEP_PREFLIGHT_LABELS,
    VIDEO_EXTENSIONS,
    exiftool_tag_arg,
    STEP_TOOL_DEPS,
    TOOL_LABELS,
)
from functions.catalog import catalog_exists, catalog_stats, catalog_discover, catalog_remove, catalog_lookup_files, get_catalog_path
from functions.structured_search import count_photo_files, discover_fields
from exiftool_service import ExifToolError, get_service
from jobs import FolderBusy, JobManager
import run_recorder
import listing
import picks
import ai_keys
import raw_policy
import runs
import user_settings
import mounts
import search
from functions.query import QueryError, normalize as normalize_query
import thumbs

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("photoshell")

app = Flask(__name__)

# ---------------------------------------------------------------------------
# Host allowlist (blocks DNS-rebinding requests from other web pages)
# ---------------------------------------------------------------------------

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
ALLOWED_HOSTS = set(_LOOPBACK_HOSTS)


def configure_allowed_hosts(bind_host, extra=""):
    """Set ALLOWED_HOSTS for the address the server binds to.

    Loopback names are always allowed. A specific bind address is added as
    is; a wildcard bind (0.0.0.0 / ::) also allows this machine's primary IP
    and host names. ``extra`` is a comma-separated list (from
    PHOTOSHELL_ALLOWED_HOSTS) for any other name used to reach the server.
    """
    global ALLOWED_HOSTS
    hosts = set(_LOOPBACK_HOSTS)
    if bind_host in ("0.0.0.0", "::", ""):
        hosts.update({get_primary_ip(), socket.gethostname(), socket.getfqdn()})
    else:
        hosts.add(bind_host)
    hosts.update(h.strip() for h in extra.split(",") if h.strip())
    ALLOWED_HOSTS = {h.lower() for h in hosts}
    return ALLOWED_HOSTS


def _request_hostname(host_header):
    """Strip the port (and IPv6 brackets) from a Host header value."""
    host = host_header.strip().lower()
    if host.startswith("["):
        return host[1:host.find("]")] if "]" in host else host
    if host.count(":") == 1:
        return host.split(":", 1)[0]
    return host


@app.before_request
def _host_check():
    if _request_hostname(request.host or "") not in ALLOWED_HOSTS:
        return jsonify({"error": "Host not allowed"}), 403


# ---------------------------------------------------------------------------
# CSRF protection
# ---------------------------------------------------------------------------


@app.before_request
def _csrf_check():
    """Validate Origin/Referer on state-changing requests."""
    if request.method not in ("POST", "PUT", "DELETE"):
        return
    origin = request.headers.get("Origin", "")
    referer = request.headers.get("Referer", "")
    host = request.host
    if origin:
        if urlparse(origin).netloc != host:
            return jsonify({"error": "CSRF validation failed"}), 403
    elif referer:
        if urlparse(referer).netloc != host:
            return jsonify({"error": "CSRF validation failed"}), 403

@app.after_request
def _no_cache_html(response):
    """Prevent browser caching of HTML pages so UI updates are always fresh."""
    if response.content_type and "text/html" in response.content_type:
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response

# Resolve directories relative to this file
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPTS_DIR = str(REPO_ROOT / "scripts")
DOCS_DIR = str(REPO_ROOT / "docs")
PRESETS_DIR = str(REPO_ROOT / ".photoshell" / "presets")
PHOTOSHELL_DIR = str(REPO_ROOT / ".photoshell")

_PRESET_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]+$")

# Background jobs (pipelines, backups, searches, catalog builds): status,
# line-based logs and per-folder locks. See jobs.py.
job_manager = JobManager()

# Exit code shared with the scripts: the step finished, but some files failed.
PARTIAL_FAILURE_EXIT = 3
# Kill a step when it has printed nothing for this long (seconds). Long but
# progressing runs (e.g. Ollama annotation of thousands of photos) are fine.
STEP_IDLE_TIMEOUT_SECONDS = int(os.environ.get("PHOTOSHELL_STEP_IDLE_TIMEOUT", "1800"))
_KILL_GRACE_SECONDS = 2
# After a step's process exits, how long to keep reading output still in the pipe
_PIPE_DRAIN_SECONDS = 2
_JOB_TTL_SECONDS = 3600  # 1 hour


def _cleanup_stale_jobs():
    stale = job_manager.cleanup_stale(_JOB_TTL_SECONDS)
    if stale:
        logger.info("Cleaned up %d stale jobs", len(stale))


def _setup_failed(job_id, exc):
    """A job could not be set up: free its folder and say so (HTTP 500)."""
    logger.error("Setting up job %s failed: %s", job_id, exc, exc_info=True)
    job_manager.append(job_id, "\n[ERROR] %s\n" % exc)
    job_manager.finish(job_id, "failed")
    return jsonify({"error": "Could not start: %s" % exc}), 500


def _needs_confirm_response(folders=None):
    """HTTP 409: the folder (or these project folders) can't hold run records;
    the UI asks before running without undo."""
    body = {"error": "This folder can't store undo information", "needs_confirm": True}
    if folders:
        body["folders"] = list(folders)
        if len(folders) > 1:
            body["error"] = "These folders can't store undo information"
    return jsonify(body), 409


def _busy_response(busy):
    """HTTP 409 for a job that couldn't take its folder lock."""
    if busy.kind == "backup":
        message = "A backup of this folder is running"
    else:
        message = "A run is already working on this folder"
    return jsonify({"error": message, "busy": {
        "job_id": busy.job_id, "kind": busy.kind, "folder": busy.folder,
        "started_at": busy.started_at}}), 409


def _kill_group(pid, sig):
    """Signal a step's whole process group (it runs in its own session)."""
    try:
        os.killpg(pid, sig)
    except OSError:
        pass


_PROGRESS_PREFIX = "@@progress "


def _parse_progress(line):
    """Return {"i", "n", "file"} for a script's '@@progress {json}' line, else None.

    Scripts print these when PHOTOSHELL_PROGRESS=1 (scripts/lib/common.sh).
    Anything malformed is treated as ordinary log text.
    """
    if not line.startswith(_PROGRESS_PREFIX):
        return None
    try:
        data = json.loads(line[len(_PROGRESS_PREFIX):])
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    i, n = data.get("i"), data.get("n")
    if not isinstance(i, int) or not isinstance(n, int) or isinstance(i, bool) or isinstance(n, bool):
        return None
    out = {"i": i, "n": n, "file": str(data.get("file", ""))}
    done = data.get("bytes")
    if isinstance(done, int) and not isinstance(done, bool) and done >= 0:
        out["bytes"] = done                 # (ingest: how far into the run's bytes, within a large file)
    return out


def _parse_at_line(line, kind):
    """The JSON object of a script's '@@<kind> {...}' line (rename, plan), or None."""
    prefix = "@@%s " % kind
    if not line.startswith(prefix):
        return None
    try:
        data = json.loads(line[len(prefix):])
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _handle_machine_line(job_id, step_index, line):
    """Route @@rename / @@plan lines to the job's hooks; False if ``line`` is ordinary log text."""
    rename = _parse_at_line(line, "rename")
    if rename is not None and isinstance(rename.get("from"), str) and isinstance(rename.get("to"), str):
        _note_rename(job_id, rename["from"], rename["to"])
        hook = job_manager.hook(job_id, "on_rename")
        if hook:
            try:
                hook(rename["from"], rename["to"])
            except Exception as exc:  # noqa: BLE001
                job_manager.append(job_id, "[WARN] could not record a rename for undo: %s\n" % exc)
        return True
    plan = _parse_at_line(line, "plan")
    if plan is not None and isinstance(plan.get("file"), str) and isinstance(plan.get("tag"), str):
        hook = job_manager.hook(job_id, "on_plan")
        if hook:
            hook(step_index, plan)
        return True
    suggest = _parse_at_line(line, "suggest")
    if suggest is not None:
        _keep_suggestion(job_id, suggest)
        return True
    refused = _parse_at_line(line, "refused")
    if refused is not None and isinstance(refused.get("file"), str):
        hook = job_manager.hook(job_id, "on_refused")
        if hook:
            hook(refused)
        return True
    for kind in ("ingest", "ingest-summary", "ingested"):
        item = _parse_at_line(line, kind)
        if item is not None:
            hook = job_manager.hook(job_id, "on_ingest")
            if hook:
                hook(kind, item)
            return True
    return False


def _keep_suggestion(job_id, line):
    """An @@suggest line (Annotate --suggest): into the photo's inbox."""
    import inbox
    if not all(isinstance(line.get(k), str) for k in ("file", "field", "value")) or line["field"] not in inbox.FIELDS:
        return
    if not os.path.isfile(line["file"]):
        return
    try:
        inbox.add(line["file"], line["field"], line["value"], line.get("model") or "", line.get("prompt") or "",
                  line.get("current") or "")
    except (OSError, ValueError) as exc:
        job_manager.append(job_id, "[WARN] could not keep the suggestion for %s: %s\n"
                           % (os.path.basename(line["file"]), exc))
        return
    with job_manager.edit(job_id) as job:
        if job is not None:
            job["suggested"] = job.get("suggested", 0) + 1


RENAMES_SHOWN = 1000


def _note_rename(job_id, frm, to):
    """Remember a job's renames (the page's selection follows them); the first 1,000."""
    with job_manager.edit(job_id) as job:
        if job is None:
            return
        renamed = job.setdefault("renamed", [])
        if len(renamed) < RENAMES_SHOWN:
            renamed.append([run_recorder.canonical(frm), run_recorder.canonical(to)])


def _cancel_requested(job_id):
    return job_manager.cancel_requested(job_id)


# ---------------------------------------------------------------------------
# Helper: stream a subprocess and append to the job log
# ---------------------------------------------------------------------------

def _step_env(env_extra=None):
    """A step's environment: the server's, the user's settings (user_settings.script_env), progress lines on."""
    env = dict(os.environ)
    env.update(user_settings.script_env())
    env["PHOTOSHELL_PROGRESS"] = "1"
    env.update(env_extra or {})
    return env


def _run_step(job_id, step_index, cmd, cwd, env_extra=None):
    """Run one pipeline step, streaming output into the job log.

    A watchdog stops the step's whole process group when the job is
    cancelled or when the step prints nothing for STEP_IDLE_TIMEOUT_SECONDS
    (SIGTERM, then SIGKILL after a grace period).
    """
    with job_manager.edit(job_id) as job:
        job["current_step"] = step_index
        job["progress"] = None
        label = job["steps"][step_index]
    job_manager.append(job_id, "\n" + "=" * 60 + "\n" + "[Step %d] %s\n" % (step_index + 1, label)
                       + "=" * 60 + "\n" + "$ %s\n\n" % " ".join(cmd))

    start_time = time.time()
    state = {"last_output": start_time, "stopped": None, "stopped_at": 0.0, "closed": False}
    try:
        # Wrap command with stdbuf for line-buffered output on pipes
        run_cmd = (["stdbuf", "-oL"] + cmd) if shutil.which("stdbuf") else cmd
        proc = subprocess.Popen(
            run_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=cwd,
            bufsize=1,
            encoding="utf-8",
            errors="replace",
            # Scripts report per-file progress as @@progress lines (and
            # @@rename / @@plan lines for undo and preview)
            env=_step_env(env_extra),
            # Own process group, so cancel and timeout stop every descendant
            # (exiftool, curl, tar workers), not just the bash shim.
            start_new_session=True,
        )
        job_manager.update(job_id, pid=proc.pid)

        finished = threading.Event()

        def _watchdog():
            while not finished.wait(0.5):
                now = time.time()
                if state["stopped"] is None:
                    if _cancel_requested(job_id):
                        state["stopped"] = "cancel"
                    elif now - state["last_output"] > STEP_IDLE_TIMEOUT_SECONDS:
                        state["stopped"] = "timeout"
                    if state["stopped"]:
                        state["stopped_at"] = now
                        _kill_group(proc.pid, signal.SIGTERM)
                elif now - state["stopped_at"] > _KILL_GRACE_SECONDS:
                    _kill_group(proc.pid, signal.SIGKILL)
                    return

        def _reader():
            # Ends at EOF, i.e. when every process holding the pipe has exited.
            for line in proc.stdout:
                if state["closed"]:
                    break
                state["last_output"] = time.time()
                progress = _parse_progress(line)
                if progress is not None:
                    progress["step"] = step_index
                    job_manager.update(job_id, progress=progress)
                elif not _handle_machine_line(job_id, step_index, line):
                    job_manager.append(job_id, line)

        watchdog = threading.Thread(target=_watchdog, daemon=True)
        reader = threading.Thread(target=_reader, daemon=True)
        watchdog.start()
        reader.start()
        try:
            # The step is over when its own process exits (or is killed).
            # Waiting for pipe EOF instead would hang on any process that
            # left the group (setsid, daemons) but kept the pipe open.
            rc = proc.wait()
            reader.join(timeout=_PIPE_DRAIN_SECONDS)
        finally:
            state["closed"] = True
            finished.set()

        if state["stopped"] == "timeout":
            job_manager.append(job_id, "\n[TIMEOUT] Step printed nothing for %d seconds and was stopped\n"
                               % STEP_IDLE_TIMEOUT_SECONDS)
            if rc == 0:
                rc = -signal.SIGTERM
    except Exception as exc:
        rc = -1
        job_manager.append(job_id, "\n[ERROR] %s\n" % str(exc))
        logger.error("Step %d failed: %s", step_index, exc)

    elapsed = time.time() - start_time
    job_manager.append(job_id, "\n[Exit code: %d] (%.1fs)\n" % (rc, elapsed))
    job_manager.update(job_id, pid=None)

    return rc


def _note_partial_failure(job_id, label, step_index):
    with job_manager.edit(job_id) as job:
        job["warnings"] = job.get("warnings", 0) + 1
        steps = job.setdefault("warning_steps", [])
        if step_index not in steps:
            steps.append(step_index)
    job_manager.append(job_id, "\n[WARN] %s finished with per-file failures (see above)\n" % label)


def _finish_job(job_id, ok_message):
    """Mark a job done unless it was cancelled; mention warnings if any."""
    with job_manager.edit(job_id) as job:
        if job["status"] == "cancelled":
            return
        job["status"] = "done"
        warnings = job.get("warnings", 0)
        if warnings:
            job_manager.append(job_id, "\n*** Completed with warnings in %d step(s) ***\n" % warnings)
        else:
            job_manager.append(job_id, "\n*** %s ***\n" % ok_message)


def _record_before(job_id, recorder):
    """Snapshot the photos a writing run may change; False if cancelled or impossible."""
    if not recorder.writes:
        return True
    job_manager.append(job_id, "Recording metadata of %d photo(s) for undo...\n" % len(recorder.files))

    def progress(i, n):
        job_manager.update(job_id, progress={"step": -1, "i": i, "n": n, "file": ""})
        if _cancel_requested(job_id):
            raise run_recorder.SnapshotCancelled()

    try:
        recorder.start(progress)
    except run_recorder.SnapshotCancelled:
        return False
    except Exception as exc:  # noqa: BLE001 - never write without the undo record
        job_manager.append(job_id, "\n[ERROR] Could not record metadata for undo: %s\n" % exc)
        return False
    finally:
        job_manager.update(job_id, progress=None)
    for path in recorder.run.get("unrecorded", []):
        job_manager.append(job_id, "SKIP %s: can't record (line break in name)\n" % path)
    return True


def _record_after(job_id, recorder, outcome):
    """Work out what the run changed and save its record (whatever the outcome)."""
    if recorder.writes:
        job_manager.append(job_id, "\nWorking out what changed (for undo)...\n")
    warnings = job_manager.hook(job_id, "warnings") or 0
    error = recorder.finish(outcome, warnings)
    if error:
        job_manager.append(job_id, "[WARN] %s\n" % error)
    counts = recorder.run.get("counts") or {}
    library = job_manager.hook(job_id, "library")
    if counts.get("renamed"):
        import inbox
        pairs = _renamed_pairs(recorder.run)
        try:
            inbox.rename(pairs)
        except OSError as exc:
            job_manager.append(job_id, "[WARN] the AI inbox couldn't follow the renames: %s\n" % exc)
        import critics_store
        try:
            critics_store.follow_renames(pairs)
        except OSError as exc:
            job_manager.append(job_id, "[WARN] the critics' reviews couldn't follow the renames: %s\n" % exc)
        if library:
            lock = _hold_catalog(job_id, picks.db_path(library))
            if lock is not None:
                try:
                    picks.rename(library, pairs)
                finally:
                    job_manager.finish(lock, "done")
    if library and (counts.get("changed") or counts.get("renamed")):
        target = _changed_folder(recorder.run)
        if _queue_catalog_update(library, target):
            job_manager.append(job_id, "Updating the library catalog for %s\n" % target)


def _renamed_pairs(run):
    """(old path, new path) for each file ``run`` renamed."""
    import snapshots
    try:
        changes = snapshots.read_changes(os.path.join(runs.run_dir(run), "changes.json.gz"))
    except (OSError, ValueError):
        return []
    return [(c["path"], c["new_path"]) for c in changes if c.get("new_path")]


def _changed_folder(run):
    """The folder holding every file ``run`` changed, where it was and where it went
    (a move to _rejects/ and its undo): its photo_dir if unknown."""
    import snapshots
    try:
        changes = snapshots.read_changes(os.path.join(runs.run_dir(run), "changes.json.gz"))
    except (OSError, ValueError):
        changes = []
    folders = sorted({os.path.dirname(p) for c in changes for p in (c["path"], c.get("new_path")) if p})
    if not folders:
        return run["photo_dir"]
    try:
        return os.path.commonpath(folders)
    except ValueError:
        return run["photo_dir"]


def _execute_steps(job_id, steps, cwd, recorder=None, folder_name=None, file_list=None):
    """Run ``steps`` in order; return (outcome, failed step index).

    The outcome is "done", "failed" (a step exited non-zero, other than the
    partial-failure code 3) or "cancelled".
    """
    env = dict(recorder.env if recorder is not None else {}, **_originals_env(job_id, cwd))
    for i, step in enumerate(steps):
        if _cancel_requested(job_id):
            return "cancelled", None
        job_manager.update(job_id, current_step=i)
        catalog_lock = None
        if step.get("catalog_db"):
            catalog_lock = _hold_catalog(job_id, step["catalog_db"])
            if catalog_lock is None:
                return "cancelled", None
        try:
            rc = _run_step(job_id, i, step["cmd"], cwd, dict(env, **(step.get("env") or {})))
        finally:
            if catalog_lock:
                job_manager.finish(catalog_lock, "done")
        if _cancel_requested(job_id):
            return "cancelled", None
        if file_list is not None:
            file_list.refresh()
        if rc == PARTIAL_FAILURE_EXIT:
            label = step["label"] if folder_name is None else "%s (%s)" % (step["label"], folder_name)
            _note_partial_failure(job_id, label, i)
            continue
        if rc != 0:
            return "failed", i
    return "done", None


def _hold_catalog(job_id, db):
    """Take ``db``'s catalog lock for a step that writes it, waiting while a
    background update holds it; the lock's job id, or None if cancelled."""
    told = False
    while True:
        try:
            return job_manager.create("catalog", ["Update Catalog (pipeline step)"], folder=db,
                                      lock="exclusive", lock_scope="catalog")
        except FolderBusy:
            if not told:
                job_manager.append(job_id, "Waiting for the catalog update already running on %s\u2026\n"
                                   % os.path.dirname(os.path.dirname(db)))
                told = True
        if _cancel_requested(job_id):
            return None
        time.sleep(0.5)


def _run_recorded(job_id, steps, cwd, recorder=None, folder_name=None, file_list=None):
    """``_execute_steps`` wrapped in the undo record (snapshot before, changes after)."""
    outcome, failed_at = "done", None
    if any(s.get("writes") for s in steps):
        _recover_folder(job_id, cwd)
    try:
        if recorder is not None and not _record_before(job_id, recorder):
            outcome = "cancelled" if _cancel_requested(job_id) else "failed"
        else:
            outcome, failed_at = _execute_steps(job_id, steps, cwd, recorder, folder_name, file_list)
    finally:
        if recorder is not None:
            _record_after(job_id, recorder, outcome)
    return outcome, failed_at


def _run_pipeline(job_id, steps, cwd, recorder=None, file_list=None):
    """Execute a sequence of steps; stop on the first hard failure or cancel."""
    outcome, failed_at = _run_recorded(job_id, steps, cwd, recorder, file_list=file_list)
    if outcome == "failed":
        job_manager.update(job_id, status="failed")
        job_manager.append(job_id, "\n*** Pipeline stopped due to error ***\n")
        logger.info("Job %s failed at step %s", job_id, failed_at)
    elif outcome == "done":
        _finish_job(job_id, "All steps completed successfully")
        logger.info("Job %s completed", job_id)


def _run_log_sink(*records):
    """A job log sink that appends to each run record's log.txt."""
    def sink(text):
        for record in records:
            try:
                runs.append_log(record, text)
            except OSError:
                pass
    return sink


class _FileList:
    """An Apply file list (--files-from) kept in step with renames between steps.

    A renaming step (Sync, Geo Rename, GoPro) moves listed photos; the next
    steps must find them under their new names.
    """

    def __init__(self, path, files):
        self.path = path
        self.files = list(files)
        self._renames = []

    def on_rename(self, frm, to):
        self._renames.append((run_recorder.canonical(frm), run_recorder.canonical(to)))

    def refresh(self):
        if not self._renames:
            return
        import snapshots
        final = snapshots.final_paths(self._renames)
        self.files = [final.get(f, f) for f in self.files]
        self._renames = []
        with open(self.path, "w", encoding="utf-8", errors="surrogateescape") as fh:
            fh.write("".join(f + "\n" for f in self.files))


def _rename_hook(recorder=None, file_list=None):
    def hook(frm, to):
        if recorder is not None:
            recorder.on_rename(frm, to)
        if file_list is not None:
            file_list.on_rename(frm, to)
    return hook


def _create_run_registered(job_id, folder, kind, labels, argv, **kw):
    """Create a run record whose id the job owns first (no listing sees it ownerless)."""
    for _ in range(3):
        run_id = runs.new_run_id()
        with job_manager.edit(job_id) as job:
            job.setdefault("run_ids", []).append(run_id)
        try:
            return runs.create_run(folder, kind, labels, argv, run_id=run_id, **kw)
        except runs.RunIdTaken:
            continue
    raise runs.RunsNotWritable("could not allocate a run id")


def _new_recorder(job_id, run, folder, steps, files=None, file_list=None):
    """A RunRecorder for ``run`` covering the files ``steps`` may change."""
    import sidecars
    writes = any(s.get("writes") for s in steps)
    recursive = any(s.get("recursive") for s in steps if s.get("writes"))
    if files is not None and any(s.get("writes") and not s.get("takes_files") for s in steps):
        files = None        # e.g. Consistency: it works on the whole folder, so record all of it
    if files is not None:
        # a RAW's sidecar may change (or be made) with it: record it too, there or not
        listed = set(files)
        files = list(files) + [sidecars.sidecar_path(f) for f in files
                               if sidecars.is_raw(f) and sidecars.sidecar_path(f) not in listed]
    # the scripts leave reference originals out of a recursive run unless it includes them: so does the snapshot
    skip = not job_manager.hook(job_id, "include_originals")
    recorder = run_recorder.RunRecorder(run, run_recorder.target_files(folder, recursive, files, skip_originals=skip),
                                        writes=writes)
    with job_manager.edit(job_id) as job:
        if run["id"] not in job.setdefault("run_ids", []):
            job["run_ids"].append(run["id"])
        job["on_rename"] = _rename_hook(recorder, file_list)
    return recorder


def _recover_folder(job_id, folder):
    """Work out what any interrupted run in ``folder`` changed, before anything else changes it."""
    for run in runs.list_runs(folder, is_live=lambda rid: _live_job_for_run(rid) is not None):
        if run.get("status") != "interrupted" or not os.path.exists(
                os.path.join(runs.run_dir(run), "before.json.gz")):
            continue
        job_manager.append(job_id, "Working out what interrupted run %s changed...\n" % run["id"])
        with _recovering_lock:
            _recovering[run["id"]] = folder
        try:
            run_recorder.recover(run)
        except Exception as exc:  # noqa: BLE001
            job_manager.append(job_id, "[WARN] could not work out run %s: %s\n" % (run["id"], exc))
        finally:
            with _recovering_lock:
                _recovering.pop(run["id"], None)


def _child_recorder(job_id, project_run, folder, steps, files=None, file_list=None):
    """Create a subfolder's run record inside a project run; None if the folder can't hold one."""
    try:
        child = _create_run_registered(job_id, folder, "run", [s["label"] for s in steps],
                                       [s["cmd"] for s in steps], project_id=project_run["id"])
    except runs.RunsNotWritable:
        job_manager.append(job_id, "[WARN] %s can't store undo information; running without undo\n" % folder)
        return None
    runs.prune_runs(folder)
    project_run["children"].append([folder, child["id"]])
    runs.save_run(project_run)
    job_manager.update(job_id, log_sink=_run_log_sink(project_run, child))
    job_manager.append(job_id, "Run %s\n" % child["id"])
    return _new_recorder(job_id, child, folder, steps, files, file_list)


# Steps about a folder as a whole: in a project run they run once, on the
# project folder itself (Create Project Folders before the photo folders, the
# others after them), never once per photo folder. None of them changes photos.
ROOT_ONLY_STEPS = {"enable_photofolders": "before", "enable_contact_sheet": "after",
                   "enable_catalog_update": "after"}


def _split_root_steps(data):
    """(data for each photo folder, data for the project folder) of a project run."""
    folder_data, root_data = dict(data), dict(data)
    for key in DEFAULT_STEP_ORDER:
        if key in ROOT_ONLY_STEPS:
            folder_data[key] = False
        else:
            root_data[key] = False
    root_data["cs_recursive"] = True        # one contact sheet of the whole project
    return folder_data, root_data


def _root_steps(data, when):
    """The project folder's steps that run ``when`` ("before"/"after") the photo folders."""
    photo_dir = data.get("photo_dir")
    if not photo_dir:
        return []
    _, root_data = _split_root_steps(data)
    return [s for s in build_pipeline(root_data) if ROOT_ONLY_STEPS.get(s["key"]) == when]


def _run_root_steps(job_id, data, when):
    """Run the project folder's own steps; their outcome ("done" when there are none)."""
    steps = _root_steps(data, when)
    if not steps:
        return "done"
    photo_dir = data["photo_dir"]
    job_manager.append(job_id, "\n" + "#" * 60 + "\n# Project folder: %s\n" % os.path.basename(photo_dir)
                       + "#" * 60 + "\n")
    outcome, failed_at = _run_recorded(job_id, steps, photo_dir, None, os.path.basename(photo_dir), None)
    if outcome == "failed":
        job_manager.append(job_id, "\n*** %s failed on the project folder ***\n" % failed_at)
    return outcome


def _run_project_pipeline(job_id, data, folders, project_run=None, files_by_folder=None):
    """Run the full pipeline for each folder in sequence.

    Skips failed folders and continues with the next; stops entirely on
    cancel. Updates job["folders"] with per-folder status. With a project
    run record, each folder gets its own run record (undoable on its own).
    Steps about the project folder as a whole (ROOT_ONLY_STEPS) run once on it.
    """
    total = len(folders)
    failed_folders = []
    cancelled = False
    folder_base, _ = _split_root_steps(data)
    has_folder_steps = bool(build_pipeline(dict(folder_base, photo_dir=folders[0]))) if folders else False
    before = _run_root_steps(job_id, data, "before")
    if before == "cancelled":
        cancelled = True
    elif before == "failed":
        failed_folders.append(os.path.basename(data.get("photo_dir") or ""))
    for fi, folder in enumerate(folders if has_folder_steps and not cancelled else []):
        if _cancel_requested(job_id):
            cancelled = True
            break
        folder_name = os.path.basename(folder)
        with job_manager.edit(job_id) as job:
            job["current_folder"] = fi
            job["folders"][fi]["status"] = "running"
        job_manager.append(job_id, "\n" + "#" * 60 + "\n" + "# Folder %d/%d: %s\n" % (fi + 1, total, folder_name)
                           + "#" * 60 + "\n")

        # Build pipeline for this folder
        folder_data = dict(folder_base)
        folder_data["photo_dir"] = folder
        steps = _reattach_cloud(build_pipeline(folder_data), data)
        if not steps:
            job_manager.append(job_id, "\n*** No steps to run for %s ***\n" % folder_name)
            with job_manager.edit(job_id) as job:
                job["folders"][fi]["status"] = "skipped"
            continue

        folder_files = None
        if files_by_folder is not None:
            folder_files = files_by_folder.get(os.path.realpath(folder))
            if not folder_files:
                job_manager.append(job_id, "\n*** No ticked photos in %s ***\n" % folder_name)
                with job_manager.edit(job_id) as job:
                    job["folders"][fi]["status"] = "skipped"
                continue
        recorder = None
        file_list = None
        if project_run is not None:
            recorder = _child_recorder(job_id, project_run, folder, steps, folder_files)
        if folder_files is not None:
            file_list = _FileList(_write_file_list(folder_files, recorder.run if recorder else None), folder_files)
            steps = _with_file_list(steps, file_list.path)
            job_manager.update(job_id, on_rename=_rename_hook(recorder, file_list))
        outcome, failed_at = _run_recorded(job_id, steps, folder, recorder, folder_name, file_list)
        if project_run is not None:
            job_manager.update(job_id, log_sink=_run_log_sink(project_run))
        if outcome == "cancelled":
            with job_manager.edit(job_id) as job:
                job["folders"][fi]["status"] = "cancelled"
            cancelled = True
            break
        if outcome == "failed":
            job_manager.append(job_id, "\n*** Folder %s failed at step %s — skipping ***\n" % (folder_name, failed_at))
            with job_manager.edit(job_id) as job:
                job["folders"][fi]["status"] = "failed"
            failed_folders.append(folder_name)
        else:
            with job_manager.edit(job_id) as job:
                job["folders"][fi]["status"] = "done"

    if not has_folder_steps:
        with job_manager.edit(job_id) as job:
            for info in job["folders"]:
                info["status"] = "done"
    if not cancelled and _run_root_steps(job_id, data, "after") == "cancelled":
        cancelled = True
    if project_run is not None:
        _finish_project_run(project_run, "cancelled" if cancelled else "done", failed_folders)
    if cancelled:
        return
    if failed_folders:
        job_manager.append(job_id, "\n*** Project finished with %d failed folder(s): %s ***\n" % (
            len(failed_folders), ", ".join(failed_folders)))
    _finish_job(job_id, "All %d folders completed successfully" % total)
    logger.info("Project job %s completed (%d folders, %d failed)", job_id, total, len(failed_folders))


def _finish_project_run(project_run, status, failed_folders):
    counts = {"changed": 0, "renamed": 0, "skipped": 0}
    for folder, child_id in project_run["children"]:
        child = runs.load_run(folder, child_id) or {}
        for k in counts:
            counts[k] += (child.get("counts") or {}).get(k, 0)
    project_run.update(status=status, counts=counts, finished_at=time.time(),
                       has_changes=counts["changed"] > 0 or counts["renamed"] > 0,
                       failed_folders=failed_folders, warnings=len(failed_folders))
    try:
        runs.save_run(project_run)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Build command lists from form data
# ---------------------------------------------------------------------------

def _script(name):
    return os.path.join(SCRIPTS_DIR, name)


def _originals_error(data, photo_dir):
    """Why a run may not touch these photos: whole folders or files in a shoot's
    reference originals, unless the page showed them (``include_originals``)
    or the open folder is itself inside the originals. None when it's fine."""
    if data.get("include_originals") is True or not photo_dir or inside_reference_originals(photo_dir):
        return None
    targets = [f for f in data.get("project_folders") or [] if isinstance(f, str)]
    files = data.get("files")
    if isinstance(files, dict):
        for paths in files.values():
            if isinstance(paths, list):
                targets += [p for p in paths if isinstance(p, str)]
    root = os.path.realpath(photo_dir)
    for target in targets:
        real = os.path.realpath(_normalize_browser_path(target))
        rel = os.path.relpath(real, root)
        if rel.startswith(".."):
            # outside the open folder (the page never sends that): any reference originals count
            if inside_reference_originals(real):
                return "%s is in a shoot's reference originals; show originals to include it" % real
        elif in_reference_originals(real, root):
            return "%s is in a shoot's reference originals; show originals to include it" % rel
    return None


def _originals_env(job_id, folder):
    """The scripts' own recursion leaves reference originals out unless the run included them,
    and rejects folders out always ("ci": on a case-insensitive volume, any spelling counts)."""
    from functions.constants import case_insensitive
    mode = "ci" if case_insensitive(folder) else "1"
    # (Protect RAW originals: "Leave these out and run" — the steps skip the refused camera files)
    leave_out = {"PHOTOSHELL_RAW_LEAVE_OUT": "1"} if job_manager.hook(job_id, "raw_leave_out") else {}
    if job_manager.hook(job_id, "include_originals"):
        return dict(leave_out, PHOTOSHELL_SKIP_ORIGINALS="0", PHOTOSHELL_SKIP_REJECTS=mode)
    return dict(leave_out, PHOTOSHELL_SKIP_ORIGINALS=mode, PHOTOSHELL_SKIP_REJECTS=mode)


# Steps whose writes follow Protect RAW originals' write rule: a refused camera file stops them (Summary
# skips protected camera files, Geo Rename and Sync change names and exports only)
RAW_GATED_STEPS = frozenset([
    "enable_edit_metadata", "enable_gps_gap_fill", "enable_gps_set_loc", "enable_annotate_desc",
    "enable_annotate_kw", "enable_annotate_hl", "enable_metadata_replace", "enable_metadata_copyright",
    "enable_scrub", "enable_metadata_consistency",
])


def _raw_refusals(steps, data, folders, files_by_folder):
    """The camera files a run would change that Protect RAW originals refuses ([{file, reason, switch,
    shoot}]): the ticked photos, else each folder's files as the writing steps see them."""
    rp = raw_policy.lib()
    if not rp.protected():
        return []
    gated = [s for s in steps if s.get("writes") and s["key"] in RAW_GATED_STEPS
             and "--restore" not in s["cmd"] and "--conflict" not in s["cmd"]]
    if not gated:
        return []
    recursive = any(s.get("recursive") for s in gated)
    if any(not s.get("takes_files") for s in gated):
        files_by_folder = None          # (e.g. Consistency: it works on the whole folder, ticked or not)
    skip = data.get("include_originals") is not True
    candidates, seen = [], set()
    if isinstance(data.get("edit_values"), list):
        named = [_normalize_browser_path(str(v.get("file") or "")) for v in data["edit_values"] if isinstance(v, dict)]
    else:
        named = None
    for folder in folders:
        files = named
        if files is None and files_by_folder is not None:
            files = files_by_folder.get(os.path.realpath(folder)) or []
        for path in run_recorder.target_files(folder, recursive, files, skip_originals=skip):
            if rp.is_camera_file(path) and path not in seen:
                seen.add(path)
                candidates.append(path)
    found = rp.refused(candidates)
    if any(s["key"] == "enable_scrub" for s in gated):
        listed = {f["file"] for f in found}
        found += [f for f in rp.refused(candidates, in_file=True) if f["file"] not in listed]
    return found


def _raw_refused_response(found, data):
    """None when the run may go on (nothing refused, or the user chose to leave exactly these out), else
    the 409 the page answers with its dialog. Sets data["_raw_leave_out"]."""
    if not found:
        return None
    left = data.get("exclude_refused")
    if isinstance(left, list):
        left = {run_recorder.canonical(_normalize_browser_path(str(p))) for p in left}
        if {run_recorder.canonical(f["file"]) for f in found} <= left:
            data["_raw_leave_out"] = True
            return None
    return jsonify({"refused": found,
                    "error": "%d camera file(s) this run would change are protected (Protect RAW originals)"
                             % len(found)}), 409


def _edit_request_error(data):
    """Why an Edit metadata request is invalid, or None.

    ``edit_fields`` gives the photos in ``files`` the same values;
    ``edit_values`` ([{file, fields}]) gives each photo its own, and the
    run's files are then the entries' files (set here)."""
    values = data.get("edit_values")
    if values is not None:
        if data.get("edit_fields") is not None:
            return "An edit has edit_fields or edit_values, not both"
        if not isinstance(values, list) or not values:
            return "edit_values must list each photo with its fields"
        seen = set()
        for entry in values:
            if (not isinstance(entry, dict) or not isinstance(entry.get("file"), str) or not entry["file"]
                    or "\0" in entry["file"] or not isinstance(entry.get("fields"), dict)):
                return "edit_values entries are {file, fields}"
            name = os.path.basename(entry["file"])
            problem = _edit_fields_error(entry["fields"])
            if problem:
                return "%s: %s" % (name, problem)
            problem = _expect_error(entry.get("expect"))
            if problem:
                return "%s: %s" % (name, problem)
            canonical = run_recorder.canonical(_normalize_browser_path(entry["file"]))
            if canonical in seen:
                return "edit_values lists %s twice" % name
            seen.add(canonical)
        data["files"] = {data.get("photo_dir") or "": [e["file"] for e in values]}
        return None
    if data.get("files") is None:
        return "An edit names its photos (files)"
    return _edit_fields_error(data.get("edit_fields"))


def _expect_error(expect):
    """Why an edit_values entry's ``expect`` (what the page saw: {field: value}) is invalid, or None."""
    if expect is None:
        return None
    if not isinstance(expect, dict) or set(expect) - {"caption", "headline", "keywords"}:
        return "expect maps caption, headline or keywords to the value the page saw"
    for field, value in expect.items():
        ok = (isinstance(value, list) and all(isinstance(w, str) for w in value)) if field == "keywords" \
            else isinstance(value, str)
        if not ok:
            return "expect.%s must be %s" % (field, "a list of words" if field == "keywords" else "text")
    return None


def _drop_changed_since(data):
    """Leave out of an edit_values request the fields whose value changed since
    the page looked (``expect``): an outside edit made after the page loaded is
    never overwritten. Returns [{file, fields}] of what was left out."""
    values = data.get("edit_values")
    if not values:
        return []
    wanted = [os.path.normpath(_normalize_browser_path(e["file"])) for e in values if e.get("expect")]
    now = _inbox_now(wanted) if wanted else {}
    changed, kept = [], []
    for entry in values:
        expect = entry.pop("expect", None) or {}
        here = now.get(os.path.normpath(_normalize_browser_path(entry["file"])))
        stale = [f for f in ("caption", "headline", "keywords")
                 if f in expect and f in entry["fields"] and here is not None
                 and not _inbox_same(f, here.get(f), expect[f])]
        if stale:
            changed.append({"file": entry["file"], "fields": stale})
            entry["fields"] = {f: v for f, v in entry["fields"].items() if f not in stale}
        if entry["fields"]:
            kept.append(entry)
    data["edit_values"] = kept
    data["files"] = {data.get("photo_dir") or "": [e["file"] for e in kept]}
    return changed


def _add_copies(data):
    """An edit's full exports take their copies along (``with_copies``): each
    copy gets its full export's fields, in the same run. A copy outside the
    run's folder roots the run at the shoot. Returns the run's folder."""
    import copies
    photo_dir = data["photo_dir"]
    root = os.path.realpath(photo_dir)
    values = data.get("edit_values")
    if values is not None:
        entries = [(e["file"], e["fields"]) for e in values]
    else:
        fields = data.get("edit_fields")
        entries = [(p, fields) for paths in (data.get("files") or {}).values() if isinstance(paths, list)
                   for p in paths if isinstance(p, str)]
    given = {run_recorder.canonical(_normalize_browser_path(p)) for p, _ in entries}
    found = copies.with_copies([_normalize_browser_path(p) for p, _ in entries])
    added = []
    for path, fields in entries:
        for copy in found.get(_normalize_browser_path(path), []):
            canonical = run_recorder.canonical(copy)
            if canonical not in given:          # a copy named on its own keeps its own values
                given.add(canonical)
                added.append((copy, fields))
    if not added:
        return photo_dir
    everything = entries + added
    if any(not run_recorder.canonical(p).startswith(root + os.sep) for p, _ in added):
        shoot = copies.shoot_root(_normalize_browser_path(entries[0][0]))
        if shoot and all(run_recorder.canonical(_normalize_browser_path(p)).startswith(os.path.realpath(shoot) + os.sep)
                         for p, _ in everything):
            photo_dir = shoot
        else:
            everything = entries + [(p, f) for p, f in added if run_recorder.canonical(p).startswith(root + os.sep)]
    data["photo_dir"] = photo_dir
    if values is not None:
        data["edit_values"] = [{"file": p, "fields": f} for p, f in everything]
    data["files"] = {photo_dir: [p for p, _ in everything]}
    return photo_dir


def _edit_fields_error(fields):
    """Why one photo's (or every photo's) edit fields are invalid, or None. Protect RAW originals adds two
    that stand alone: {"restore": FIELD} (a field hidden in PhotoShell shows again) and {"conflict":
    {"field", "choice": "keep"|"use"}} (a value set outside PhotoShell after hiding)."""
    if isinstance(fields, dict) and ("restore" in fields or "conflict" in fields):
        known = set(raw_policy.lib().FIELDS)
        if len(fields) != 1:
            return "restore and conflict stand alone in edit_fields"
        if "restore" in fields:
            return None if fields["restore"] in known else "restore names a field: %s" % ", ".join(sorted(known))
        conflict = fields["conflict"]
        if (not isinstance(conflict, dict) or conflict.get("field") not in known
                or conflict.get("choice") not in ("keep", "use")):
            return "conflict is {field, choice: keep or use}"
        return None
    if not isinstance(fields, dict) or not fields:
        return "edit_fields must name at least one of headline, caption, keywords, rating, gps"
    unknown = set(fields) - {"headline", "caption", "keywords", "rating", "gps"}
    if unknown:
        return "Unknown edit field: %s" % ", ".join(sorted(unknown))
    for name in ("headline", "caption"):
        if name in fields and (not isinstance(fields[name], str) or "\0" in fields[name]):
            return "%s must be text" % name
    if "keywords" in fields:
        words = fields["keywords"]
        if not isinstance(words, list) or not all(isinstance(w, str) and "," not in w and "\0" not in w for w in words):
            return "keywords must be a list of words without commas"
    if "rating" in fields:
        rating = fields["rating"]
        if isinstance(rating, bool) or not isinstance(rating, int) or not -1 <= rating <= 5:
            return "rating must be a whole number from -1 to 5"
    if "gps" in fields and fields["gps"] is not None and _gps_pair(fields["gps"]) is None:
        return "gps must be [latitude, longitude] in decimal degrees (latitude -90 to 90, longitude -180 to 180), or null to remove it"
    return None


def _gps_pair(value):
    """(lat, lon) for a valid [latitude, longitude] in decimal degrees, else None."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in value):
        return None
    lat, lon = value
    return (lat, lon) if -90 <= lat <= 90 and -180 <= lon <= 180 else None


ANNOTATE_PREFIXES = {"enable_annotate_desc": "desc", "enable_annotate_kw": "kw", "enable_annotate_hl": "hl"}


def _is_cloud_model(model):
    return isinstance(model, str) and model.startswith("cloud:")


def _cloud_tag(step, data, prefix, field):
    """An Annotate step on a cloud model: which model and field (the job's plan, _attach_cloud)."""
    model = data.get(prefix + "_model")
    if _is_cloud_model(model):
        step["cloud_model"] = model
        step["cloud_field"] = field
        step["cloud_overwrite"] = bool(data.get(prefix + "_overwrite"))
    return step


def _attach_cloud(steps, data, temp):
    """Give the Annotate steps on a cloud model their run's plan, cache and key.

    Every step on the same model shares one plan (each field with the prompt the
    step resolves, Overwrite and Send to the inbox) and one cache, so a photo
    goes up once for all of them. Returns (error, [folders made]); the folders
    go away with the job."""
    lib = ai_keys.cloud_lib()
    made = []
    by_model = {}
    for step in steps:
        if step.get("cloud_model"):
            by_model.setdefault(step["cloud_model"], []).append(step)
    for model_id, group in by_model.items():
        try:
            provider = lib.parse_id(model_id)[0]
        except ValueError:
            return "Unknown cloud model: %s" % model_id, made
        key = ai_keys.get(provider)
        label = (lib.MODELS.get(model_id) or {}).get("label", model_id)
        if not key:
            return ("Add a %s key in Settings \u203a AI to use %s" % (lib.PROVIDER_LABELS[provider], label)), made
        folder = tempfile.mkdtemp(prefix="photoshell-ai-")
        temp.append(folder)
        made.append(folder)
        fields = {}
        for step in group:
            proc = subprocess.run(step["cmd"] + ["--print-prompt"], capture_output=True, text=True, timeout=60,
                                  env=_step_env())
            prompt = proc.stdout.strip()
            if proc.returncode != 0 or not prompt:
                return "Couldn't read the %s prompt: %s" % (step["cloud_field"], proc.stderr.strip()[:200]), made
            fields[step["cloud_field"]] = {"prompt": prompt, "overwrite": step["cloud_overwrite"],
                                           "suggest": bool(step.get("suggest"))}
        plan = {"model": model_id, "fallback": str(data.get("location_override") or "").strip(), "fields": fields}
        plan_path = os.path.join(folder, "plan.json")
        with open(plan_path, "w", encoding="utf-8") as fh:
            json.dump(plan, fh, ensure_ascii=False)
        env = {"PHOTOSHELL_AI_PLAN": plan_path, "PHOTOSHELL_AI_CACHE": os.path.join(folder, "cache"),
               "PHOTOSHELL_AI_KEY": key, "PHOTOSHELL_PYTHON": sys.executable}
        for step in group:
            step["env"] = env
        data.setdefault("_cloud_env", {})[model_id] = env      # (a project run rebuilds each folder's steps)
    return None, made


def _reattach_cloud(steps, data):
    """A project run's folder steps, rebuilt: the Annotate steps on a cloud model get their run's plan again."""
    envs = data.get("_cloud_env") or {}
    for step in steps:
        if step.get("cloud_model") in envs:
            step["env"] = envs[step["cloud_model"]]
    return steps


def _suggest_step(label, cmd, data):
    """An Annotate step whose text goes to the AI inbox (--suggest) instead of the photos."""
    cmd = cmd + ["--suggest"]
    if data.get("_suggest_exclude"):
        cmd += ["--exclude-from", data["_suggest_exclude"]]
    return {"label": label + " \u2192 inbox", "cmd": cmd, "suggest": True}


def _copies_to_skip(photo_dir, project_folders, include_originals):
    """The copies a whole-folder suggest run leaves out: those whose full export
    it asks about anyway (each path also as its real path, as scripts see it)."""
    import copies
    roots = project_folders or [photo_dir]
    paths = []
    for root in roots:
        paths += [i["path"] for i in listing.list_media(root, not project_folders, include_originals=include_originals)]
    kept = set(copies.collapse(paths))
    skipped = [p for p in paths if p not in kept]
    return sorted(set(skipped) | {os.path.realpath(p) for p in skipped})


def _build_step(key, data):
    """Build a single {label, cmd} dict for a given step key, or None."""
    photo_dir = data["photo_dir"]

    if key == "enable_photofolders" and data.get(key):
        project_name = (data.get("pf_project_name") or "").strip()
        if not project_name:
            return None
        root_dir = (data.get("pf_root_dir") or "").strip()
        config_path = (data.get("pf_config_path") or "").strip()
        cmd = ["bash", _script("photofolders.sh"), "--project", project_name]
        if root_dir:
            cmd += ["--root", root_dir]
        if config_path:
            cmd += ["--config", config_path]
        if data.get("pf_dry_run"):
            cmd.append("--dry-run")
        return {"label": "Create Project Folders", "cmd": cmd}

    if key == "enable_sync_exif" and data.get(key):
        cmd = ["bash", _script("sync_exif_and_rename.sh"), photo_dir]
        if data.get("sync_orig_dir"):
            cmd += ["--orig-dir", data["sync_orig_dir"]]
        if data.get("sync_dry_run"):
            cmd.append("--dry-run")
        return {"label": "Sync EXIF & Rename", "cmd": cmd}

    if key == "enable_gps_gap_fill" and data.get(key):
        cmd = ["bash", _script("gps_gap_fill.sh")]
        if data.get("gps_dry_run"):
            cmd.append("--dry-run")
        return {"label": "GPS Gap Fill", "cmd": cmd}

    if key == "enable_gps_set_loc" and data.get(key):
        location = data.get("gps_set_location", "").strip()
        if not location:
            return None
        cmd = ["bash", _script("gps_set_location.sh"), "-l", location]
        spread = data.get("gps_set_spread", "").strip()
        if spread and spread != "0":
            cmd += ["-s", spread]
            unit = data.get("gps_set_unit", "miles").strip()
            if unit:
                cmd += ["-u", unit]
        if data.get("gps_set_recursive"):
            cmd.append("--recursive")
        if data.get("gps_set_types"):
            cmd += ["-t", data["gps_set_types"]]
        if data.get("gps_set_force"):
            cmd.append("--force")
        return {"label": "Set GPS Location", "cmd": cmd}

    if key == "enable_extract_summary" and data.get(key):
        # One call per folder: the script finds the JPEGs, reports progress
        # and exits 3 when some files failed.
        cmd = ["bash", _script("extract_photo_summary.sh")]
        if data.get("location_override"):
            cmd += ["--location", data["location_override"]]
        cmd.append(".")
        return {"label": "Extract Photo Summary", "cmd": cmd}

    if key == "enable_annotate_desc" and data.get(key):
        cmd = ["bash", _script("annotate_photos_with_ollama.sh"), "--description"]
        if data.get("desc_model"):
            cmd += ["-m", data["desc_model"]]
        if data.get("desc_prompt_id"):
            cmd += ["--prompt-id", data["desc_prompt_id"]]
        if data.get("desc_recursive"):
            cmd.append("--recursive")
        if data.get("desc_overwrite"):
            cmd.append("--overwrite")
        if data.get("desc_file"):
            cmd += ["--file", data["desc_file"]]
        if data.get("desc_inbox"):
            return _cloud_tag(_suggest_step("Annotate (Description)", cmd, data), data, "desc", "caption")
        return _cloud_tag({"label": "Annotate (Description)", "cmd": cmd}, data, "desc", "caption")

    if key == "enable_annotate_kw" and data.get(key):
        cmd = ["bash", _script("annotate_photos_with_ollama.sh"), "--keywords"]
        if data.get("kw_model"):
            cmd += ["-m", data["kw_model"]]
        if data.get("kw_prompt_id"):
            cmd += ["--prompt-id", data["kw_prompt_id"]]
        if data.get("kw_recursive"):
            cmd.append("--recursive")
        if data.get("kw_file"):
            cmd += ["--file", data["kw_file"]]
        if data.get("kw_inbox"):
            return _cloud_tag(_suggest_step("Annotate (Keywords)", cmd, data), data, "kw", "keywords")
        return _cloud_tag({"label": "Annotate (Keywords)", "cmd": cmd}, data, "kw", "keywords")

    if key == "enable_annotate_hl" and data.get(key):
        cmd = ["bash", _script("annotate_photos_with_ollama.sh"), "--headline"]
        if data.get("hl_model"):
            cmd += ["-m", data["hl_model"]]
        if data.get("hl_prompt_id"):
            cmd += ["--prompt-id", data["hl_prompt_id"]]
        if data.get("hl_recursive"):
            cmd.append("--recursive")
        if data.get("hl_file"):
            cmd += ["--file", data["hl_file"]]
        if data.get("hl_inbox"):
            return _cloud_tag(_suggest_step("Annotate (Headline)", cmd, data), data, "hl", "headline")
        return _cloud_tag({"label": "Annotate (Headline)", "cmd": cmd}, data, "hl", "headline")

    if key == "enable_blur" and data.get(key):
        cmd = ["bash", _script("detect_blurry_photos.sh")]
        if data.get("blur_mode"):
            cmd += ["--mode", data["blur_mode"]]
        if data.get("blur_time_gap"):
            cmd += ["--time-gap", data["blur_time_gap"]]
        if data.get("blur_no_visual"):
            cmd.append("--no-visual")
        if data.get("blur_visual_threshold"):
            cmd += ["--visual-threshold", data["blur_visual_threshold"]]
        if data.get("blur_thumb_size"):
            cmd += ["--thumb-size", data["blur_thumb_size"]]
        if data.get("blur_window"):
            cmd += ["--window", data["blur_window"]]
        if data.get("blur_clean"):
            cmd.append("--clean")
        if data.get("blur_dry_run"):
            cmd.append("--dry-run")
        return {"label": "Detect Blurry Photos", "cmd": cmd}

    if key == "enable_geo_rename" and data.get(key):
        cmd = ["bash", _script("geo_rename_photos.sh")]
        if data.get("geo_structure"):
            cmd += ["--structure", data["geo_structure"]]
        if data.get("location_override"):
            cmd += ["--location", data["location_override"]]
        if data.get("geo_dry_run"):
            cmd.append("--dry-run")
        return {"label": "Geo Rename Photos", "cmd": cmd}

    if key == "enable_gopro" and data.get(key):
        cmd = ["bash", _script("gopro_geo_rename.sh")]
        if data.get("location_override"):
            cmd += ["--location", data["location_override"]]
        return {"label": "GoPro Geo Rename", "cmd": cmd}

    if key == "enable_contact_sheet" and data.get(key):
        cmd = ["bash", _script("contact_sheet.sh")]
        if data.get("cs_thumb_size"):
            cmd += ["--thumb-size", data["cs_thumb_size"]]
        if data.get("cs_theme"):
            cmd += ["--theme", data["cs_theme"]]
        if data.get("cs_output"):
            cmd += ["--output", data["cs_output"]]
        if data.get("cs_recursive"):
            cmd.append("--recursive")
        if data.get("cs_max_per_sheet"):
            cmd += ["--max-per-sheet", data["cs_max_per_sheet"]]
        return {"label": "Contact Sheet", "cmd": cmd}

    if key == "enable_metadata_replace" and data.get(key):
        search_text = data.get("mr_search", "").strip()
        replace_text = data.get("mr_replace", "")
        if not search_text:
            return None
        cmd = ["bash", _script("metadata_replace.sh"), "-s", search_text, "-R", replace_text]
        if data.get("mr_fields"):
            cmd += ["-F", data["mr_fields"]]
        if data.get("mr_ignore_case"):
            cmd.append("--ignore-case")
        if data.get("mr_whole_word"):
            cmd.append("--whole-word")
        if data.get("mr_regex"):
            cmd.append("--regex")
        if data.get("mr_recursive"):
            cmd.append("--recursive")
        if data.get("mr_types"):
            cmd += ["-t", data["mr_types"]]
        if data.get("mr_dry_run"):
            cmd.append("--dry-run")
        return {"label": "Metadata Replace", "cmd": cmd}

    if key == "enable_metadata_copyright" and data.get(key):
        cmd = ["bash", _script("metadata_copyright.sh")]
        if data.get("mc_author"):
            cmd += ["-a", data["mc_author"]]
        if data.get("mc_copyright"):
            cmd += ["-c", data["mc_copyright"]]
        if data.get("mc_email"):
            cmd += ["-e", data["mc_email"]]
        if data.get("mc_website"):
            cmd += ["-w", data["mc_website"]]
        if data.get("mc_credit"):
            cmd += ["--credit", data["mc_credit"]]
        if data.get("mc_source"):
            cmd += ["--source", data["mc_source"]]
        if data.get("mc_force"):
            cmd.append("--force")
        if data.get("mc_recursive"):
            cmd.append("--recursive")
        if data.get("mc_types"):
            cmd += ["-t", data["mc_types"]]
        return {"label": "Copyright / Creator", "cmd": cmd}

    if key == "enable_metadata_consistency" and data.get(key):
        cmd = ["bash", _script("metadata_consistency.sh")]
        field = data.get("mcon_field", "Caption-Abstract").strip()
        if field:
            cmd += ["-F", field]
        if data.get("mcon_model"):
            cmd += ["-m", data["mcon_model"]]
        if data.get("mcon_prompt_id"):
            cmd += ["--prompt-id", data["mcon_prompt_id"]]
        if data.get("mcon_fix"):
            cmd.append("--fix")
        if data.get("mcon_recursive"):
            cmd.append("--recursive")
        if data.get("mcon_types"):
            cmd += ["-t", data["mcon_types"]]
        return {"label": "Consistency Audit", "cmd": cmd}

    if key == "enable_catalog_update" and data.get(key):
        photo_dir = data["photo_dir"]
        rebuild = data.get("cat_rebuild", False)
        recursive = data.get("cat_recursive", False)

        db_path = os.path.join(photo_dir, ".photoshell", "catalog.db")
        catalog_present = os.path.isfile(db_path)

        if rebuild or not catalog_present:
            # Full build (or first-time creation)
            mode = "build"
        else:
            # Prune + update: run prune first, then update
            # We'll chain two calls via a wrapper script invocation
            mode = "update"

        cmd = ["bash", "-c"]
        script = _script("catalog_build.sh")
        rec_flag = ""
        if not recursive:
            rec_flag = "-D 1"

        if mode == "build":
            cmd.append("bash %s -m build -v %s %s" % (
                shlex.quote(script), rec_flag, shlex.quote(photo_dir)))
        else:
            # Prune dead entries, then update with new files
            cmd.append(
                "bash %s -m prune -v %s && bash %s -m update -v %s %s" % (
                    shlex.quote(script), shlex.quote(photo_dir),
                    shlex.quote(script), rec_flag, shlex.quote(photo_dir)))

        # the step writes this catalog: it takes the catalog's lock while it runs
        return {"label": "Update Catalog", "cmd": cmd, "catalog_db": db_path}

    if key == "enable_stock_compliance" and data.get(key):
        cmd = ["bash", _script("stock_compliance.sh")]
        agencies = (data.get("sc_agencies") or "").strip()
        if agencies:
            cmd += ["-a", agencies]
        if data.get("sc_recursive"):
            cmd.append("--recursive")
        if data.get("sc_json"):
            cmd.append("--json")
        rules_path = (data.get("sc_rules_path") or "").strip()
        if rules_path:
            cmd += ["--rules", rules_path]
        return {"label": "Stock Compliance", "cmd": cmd}

    if key == "enable_edit_metadata" and data.get(key):
        if data.get("edit_values") is not None:
            # each photo's own values: --values-from, added once the run's folder exists
            return {"label": "Edit metadata", "cmd": ["bash", _script("edit_metadata.sh")], "takes_values": True}
        fields = data.get("edit_fields") or {}
        cmd = ["bash", _script("edit_metadata.sh")]
        if "restore" in fields:
            return {"label": "Edit metadata", "cmd": cmd + ["--restore", fields["restore"]]}
        if "conflict" in fields:
            return {"label": "Edit metadata",
                    "cmd": cmd + ["--conflict", fields["conflict"]["field"], fields["conflict"]["choice"]]}
        for name in ("headline", "caption"):
            if name in fields:
                cmd += ["--" + name, fields[name]]
        if "keywords" in fields:
            cmd += ["--keywords", ", ".join(fields["keywords"])]
        if "rating" in fields:
            cmd += ["--rating", str(fields["rating"])]
        if "gps" in fields:
            if fields["gps"] is None:
                cmd.append("--clear-gps")
            else:
                lat, lon = fields["gps"]
                cmd += ["--gps", "%.6f,%.6f" % (lat, lon)]
        return {"label": "Edit metadata", "cmd": cmd}

    if key == "enable_move_rejects" and data.get(key):
        # the shots (--shots-from) are added once the run's folder exists
        return {"label": "Move rejects", "cmd": ["bash", _script("move_rejects.sh"), "--root", data.get("photo_dir") or "."],
                "takes_shots": True}

    if key == "enable_scrub" and data.get(key):
        cmd = ["bash", _script("scrub_selected_metadata.sh")]
        if data.get("scrub_exif_tags"):
            cmd += ["--exif", data["scrub_exif_tags"]]
        if data.get("scrub_iptc_tags"):
            cmd += ["--iptc", data["scrub_iptc_tags"]]
        if data.get("scrub_recursive"):
            cmd += ["-r", data.get("scrub_recursive_depth", "0")]
        if data.get("scrub_dry_run"):
            cmd.append("--dry-run")
        return {"label": "Scrub Metadata", "cmd": cmd}

    return None


# DEFAULT_STEP_ORDER is imported from functions.constants


# Steps that change photos (metadata or names): the runner records them for undo
WRITE_STEP_KEYS = frozenset([
    "enable_edit_metadata", "enable_move_rejects",
    "enable_sync_exif", "enable_gps_gap_fill", "enable_gps_set_loc", "enable_extract_summary",
    "enable_annotate_desc", "enable_annotate_kw", "enable_annotate_hl", "enable_geo_rename",
    "enable_gopro", "enable_metadata_replace", "enable_metadata_copyright", "enable_scrub",
    "enable_metadata_consistency",
])
# The form field that makes a writing step include subfolders
_RECURSIVE_FIELDS = {
    "enable_gps_set_loc": "gps_set_recursive", "enable_annotate_desc": "desc_recursive",
    "enable_annotate_kw": "kw_recursive", "enable_annotate_hl": "hl_recursive",
    "enable_metadata_replace": "mr_recursive", "enable_metadata_copyright": "mc_recursive",
    "enable_metadata_consistency": "mcon_recursive", "enable_scrub": "scrub_recursive",
}


def _describe_step(key, step, data):
    """Add key, writes, takes_files and recursive to a built step."""
    writes = key in WRITE_STEP_KEYS and "--dry-run" not in step["cmd"] and not step.get("suggest")
    if key == "enable_metadata_consistency":
        writes = writes and "--fix" in step["cmd"]
    step.update(
        key=key,
        writes=writes,
        # Consistency compares across the whole folder, so it never gets a file list;
        # a suggest run writes nothing but still runs on just the selected photos
        takes_files=(writes or bool(step.get("suggest"))) and key != "enable_metadata_consistency",
        recursive=bool(data.get(_RECURSIVE_FIELDS.get(key, ""), False)),
    )
    return step


def build_pipeline(data):
    """Return a list of {label, cmd, key, writes, takes_files, recursive} in the user's order."""
    step_order = data.get("step_order", DEFAULT_STEP_ORDER)
    steps = []
    seen = set()
    for key in step_order:
        if key in seen:
            continue
        seen.add(key)
        step = _build_step(key, data)
        if step:
            steps.append(_describe_step(key, step, data))
    # Catch any enabled steps not in step_order (safety fallback)
    for key in DEFAULT_STEP_ORDER:
        if key not in seen:
            step = _build_step(key, data)
            if step:
                steps.append(_describe_step(key, step, data))
    return steps


# ---------------------------------------------------------------------------
# Tool dependency preflight check
# ---------------------------------------------------------------------------

# STEP_TOOL_DEPS, TOOL_LABELS, STEP_PREFLIGHT_LABELS are imported from
# functions.constants


OLLAMA_BASE_URL = os.environ.get("OLLAMA_HOST", "http://localhost:11434")


def _check_tool(name):
    """Check if a tool is available on the system.

    Returns (available: bool, resolved_name: str).
    For 'imagemagick', checks magick first (IM7), then falls back to
    identify+convert (IM6).
    For 'ollama', checks both the binary AND that the server is running.
    """
    if name == "imagemagick":
        if shutil.which("magick"):
            return True, "magick (ImageMagick 7)"
        # IM6 fallback: need at least identify and convert
        im6_tools = ["identify", "convert", "montage"]
        found = [t for t in im6_tools if shutil.which(t)]
        if len(found) == len(im6_tools):
            return True, "identify/convert/montage (ImageMagick 6)"
        missing = [t for t in im6_tools if t not in found]
        return False, "missing: " + ", ".join(missing)
    if name == "ollama":
        if not shutil.which("ollama"):
            return False, "ollama binary not found"
        # Check that ollama serve is actually running
        import urllib.request
        try:
            req = urllib.request.urlopen(OLLAMA_BASE_URL + "/api/version", timeout=3)
            req.read()
            return True, "ollama (server running)"
        except Exception:
            return False, "ollama installed but server not running — run: ollama serve"
    return bool(shutil.which(name)), name


def run_preflight(enabled_steps, cloud_steps=()):
    """Check that all required tools for enabled steps are available.

    Returns a dict with:
      ok       - bool, True if all tools are present
      tools    - dict of tool -> {available, resolved, needed_by}
      missing  - list of {tool, label, needed_by} for unavailable tools
    """
    # Collect all unique tools needed and which steps need them
    tool_steps = {}  # tool -> set of step labels
    for key in enabled_steps:
        deps = STEP_TOOL_DEPS.get(key, [])
        if key in cloud_steps:                      # (an Annotate step on a cloud model: no Ollama)
            deps = [d for d in deps if d != "ollama"]
        for tool in deps:
            if tool not in tool_steps:
                tool_steps[tool] = set()
            tool_steps[tool].add(STEP_PREFLIGHT_LABELS.get(key, key))

    tools_result = {}
    missing = []

    for tool, step_labels in sorted(tool_steps.items()):
        available, resolved = _check_tool(tool)
        tools_result[tool] = {
            "available": available,
            "resolved": resolved,
            "needed_by": sorted(step_labels),
        }
        if not available:
            missing.append({
                "tool": tool,
                "label": TOOL_LABELS.get(tool, tool),
                "needed_by": sorted(step_labels),
            })

    return {
        "ok": len(missing) == 0,
        "tools": tools_result,
        "missing": missing,
    }


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

# PHOTO_EXTENSIONS is imported from functions.constants


DOCS_MAP = {
    "photofolders": "photofolders.md",
    "sync_exif_and_rename": "sync_exif_and_rename.md",
    "gps_gap_fill": "gps_gap_fill.md",
    "gps_set_location": "gps_set_location.md",
    "metadata_replace": "metadata_replace.md",
    "metadata_copyright": "metadata_copyright.md",
    "metadata_consistency": "metadata_consistency.md",
    "extract_photo_summary": "extract_photo_summary.md",
    "annotate_desc": "annotate_photos_with_ollama.md",
    "annotate_kw": "annotate_photos_with_ollama.md",
    "annotate_hl": "annotate_photos_with_ollama.md",
    "detect_blurry": "detect_blurry_photos.md",
    "geo_rename": "geo_rename_photos.md",
    "gopro_geo_rename": "gopro_geo_rename.md",
    "contact_sheet": "contact_sheet.md",
    "scrub_metadata": "scrub_selected_metadata.md",
    "edit_metadata": "edit_metadata.md",
    "move_rejects": "move_rejects.md",
    "cull_index": "cull_index.md",
    "search_exif_iptc": "search_exif_iptc.md",
    "web_ui_help": "web_ui_help.md",
    "design_system": "../DESIGN.md",
}


PROMPTS_FILES = {
    "description": os.path.join(SCRIPTS_DIR, "annotate_photos_with_ollama.prompts.txt"),
    "keywords": os.path.join(SCRIPTS_DIR, "annotate_photos_with_ollama.keywords.prompts.txt"),
    "headline": os.path.join(SCRIPTS_DIR, "annotate_photos_with_ollama.headline.prompts.txt"),
    "consistency": os.path.join(SCRIPTS_DIR, "metadata_consistency.prompts.txt"),
    "ai_search": os.path.join(SCRIPTS_DIR, "ai_search.prompts.txt"),
}

BUILTIN_PROMPTS = {
    "description": "Provide a concise description about the scene and photographic aspects. "
                   "Include some details about the photo's location: LOCATION. "
                   "Do not include any formatting or commentary.",
    "keywords": "Generate 8 to 15 concise, search-friendly keywords for this photo. "
                "Focus on subject, scene type, location, lighting, weather, mood, "
                "and photographic technique. Incorporate the location naturally: LOCATION. "
                "Return keywords only as a comma-separated list. No numbering, quotes, "
                "or commentary.",
    "consistency": "You are a metadata consistency auditor. Identify descriptions that are "
                   "inconsistent with the majority — wrong event names, mismatched locations, "
                   "tone differences, factual contradictions. For each inconsistency, output "
                   "a JSON line with file, issue, current, and suggested fields. If everything "
                   "is consistent, output: []",
    "ai_search": "You are a photo search keyword generator. The user will describe what photos "
                 "they are looking for. Generate 10 to 20 search keywords and short phrases that "
                 "would appear in photo descriptions, captions, headlines, or keyword tags for "
                 "matching photos. Include synonyms and closely related terms. "
                 "Return ONLY a JSON array of lowercase strings, nothing else. "
                 'Example: ["sunset", "golden hour", "beach", "ocean waves", "evening sky"]',
}


def _parse_prompts_file(filepath):
    """Parse a prompts file. Returns list of {id, text}."""
    prompts = []
    if not os.path.isfile(filepath):
        return prompts
    with open(filepath, "r") as f:
        for line in f:
            line = line.strip().rstrip("\r")
            if not line or line.startswith("#"):
                continue
            import re as _re
            m = _re.match(r"^(\d+)\s*\|\s*(.+)$", line)
            if m:
                prompts.append({"id": int(m.group(1)), "text": m.group(2).strip()})
    return prompts


@app.route("/api/prompts/<workflow>")
def api_prompts(workflow):
    """Return all prompts for a workflow (description or keywords).

    Includes the built-in default as ID 0.
    """
    if workflow not in PROMPTS_FILES:
        return jsonify({"error": "Unknown workflow: %s" % workflow}), 404

    builtin = BUILTIN_PROMPTS.get(workflow, "")
    prompts = [{"id": 0, "text": builtin, "source": "built-in"}]

    filepath = PROMPTS_FILES[workflow]
    file_prompts = _parse_prompts_file(filepath)
    for p in file_prompts:
        p["source"] = "file"
        prompts.append(p)

    return jsonify({"workflow": workflow, "prompts": prompts, "file": filepath})


@app.route("/api/prompts/<workflow>/save", methods=["POST"])
def api_prompts_save(workflow):
    """Save a new or updated prompt to the prompts file."""
    if workflow not in PROMPTS_FILES:
        return jsonify({"error": "Unknown workflow: %s" % workflow}), 404

    data = request.get_json(force=True)
    prompt_id = data.get("id")
    prompt_text = (data.get("text") or "").strip()

    if prompt_id is None or not prompt_text:
        return jsonify({"error": "Both 'id' and 'text' are required"}), 400

    try:
        prompt_id = int(prompt_id)
    except (ValueError, TypeError):
        return jsonify({"error": "Prompt ID must be an integer"}), 400

    if prompt_id == 0:
        return jsonify({"error": "Cannot overwrite the built-in prompt (ID 0)"}), 400

    # Clean the text: single line, no pipe chars
    prompt_text = prompt_text.replace("\n", " ").replace("\r", " ").strip()

    filepath = PROMPTS_FILES[workflow]

    # Read existing prompts
    existing = _parse_prompts_file(filepath)
    replaced = False
    for p in existing:
        if p["id"] == prompt_id:
            p["text"] = prompt_text
            replaced = True
            break

    if not replaced:
        existing.append({"id": prompt_id, "text": prompt_text})

    # Write back
    existing.sort(key=lambda p: p["id"])
    with open(filepath, "w") as f:
        f.write("# Format: <integer>|<prompt text>\n")
        for p in existing:
            f.write("%d|%s\n" % (p["id"], p["text"]))

    logger.info("Saved prompt ID %d for %s workflow", prompt_id, workflow)
    return jsonify({"ok": True, "id": prompt_id, "workflow": workflow})


# ---------------------------------------------------------------------------
# Cloud models: keys (Settings › AI) and the models they open
# ---------------------------------------------------------------------------

@app.route("/api/ai/keys")
def api_ai_keys():
    """Which providers have a key, and where it comes from: never a key (its last four characters)."""
    return jsonify(ai_keys.status())


@app.route("/api/ai/keys/<provider>", methods=["PUT", "DELETE"])
def api_ai_key(provider):
    if provider not in ai_keys.PROVIDERS:
        return jsonify({"error": "Unknown provider: %s" % provider}), 400
    if request.method == "DELETE":
        ai_keys.remove(provider)
        return jsonify(ai_keys.status())
    body = request.get_json(silent=True) or {}
    try:
        ai_keys.save(provider, body.get("key") if isinstance(body, dict) else None)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except ai_keys.KeysUnavailable as exc:
        return jsonify({"error": str(exc)}), 503
    return jsonify(ai_keys.status())


@app.route("/api/ai/keys/<provider>/test", methods=["POST"])
def api_ai_key_test(provider):
    """A cheap call with the key (the provider's model list): {ok, models} or {ok: false, error}."""
    if provider not in ai_keys.PROVIDERS:
        return jsonify({"ok": False, "error": "Unknown provider: %s" % provider}), 400
    key = ai_keys.get(provider)
    if not key:
        return jsonify({"ok": False, "error": "No key to test"}), 400
    lib = ai_keys.cloud_lib()
    try:
        names = lib.list_models(provider, key)
    except lib.CloudError as exc:
        return jsonify({"ok": False, "error": lib.scrub(str(exc), key)})
    return jsonify({"ok": True, "models": len(names)})


def _model_has_key(model_id):
    """Whether a cloud model's provider has a key."""
    try:
        return bool(ai_keys.get(ai_keys.cloud_lib().parse_id(model_id)[0]))
    except ValueError:
        return False


def _rank_default(keys):
    """The best model of the first provider with a key (Claude Opus, then GPT-5.5, then Gemini Pro)."""
    lib = ai_keys.cloud_lib()
    for provider in ai_keys.PROVIDERS:
        if keys.get(provider):
            for model_id, model in lib.MODELS.items():
                if model["tier"] == "best" and lib.parse_id(model_id)[0] == provider:
                    return model_id
    return None


@app.route("/api/ai/models")
def api_ai_models():
    """The cloud models of the providers with a key, with today's prices and per-photo image tokens."""
    lib = ai_keys.cloud_lib()
    keys = {p: bool(ai_keys.get(p)) for p in ai_keys.PROVIDERS}
    cloud = []
    for model_id, model in lib.MODELS.items():
        provider = lib.parse_id(model_id)[0]
        if keys[provider]:
            price_in, price_out = lib.price_on(model_id)
            cloud.append({"id": model_id, "label": model["label"], "provider": provider, "tier": model["tier"],
                          "image_tokens": model["image_tokens"], "price": {"in": price_in, "out": price_out}})
    return jsonify({"cloud": cloud, "keys": keys, "rank_default": _rank_default(keys),
                    "providers": {p: lib.PROVIDER_LABELS[p] for p in ai_keys.PROVIDERS}})


@app.route("/api/ai/rank", methods=["POST"])
def api_ai_rank():
    """Rank with AI: {paths: [2–10 photos]} or {shots: a Cull scene's [{show, sharpness, rating}]}
    (its 10 sharpest not rejected), optional model. A job (no folder lock: nothing is written to the
    photos); its result is kept beside them (GET /api/ai/rankings)."""
    import ranking
    body = request.get_json(silent=True) or {}
    left_out, sharp = [], {}
    if isinstance(body.get("shots"), list):
        shots = []
        for shot in body["shots"]:
            if isinstance(shot, dict) and isinstance(shot.get("show"), str):
                value = shot.get("sharpness")
                shots.append({"show": _normalize_browser_path(shot["show"]), "rating": shot.get("rating"),
                              "sharpness": value if isinstance(value, (int, float)) and not isinstance(value, bool)
                              else None})
        paths, left_out = ranking.pick_for_cull(shots)
        sharp = {s["show"]: s["sharpness"] for s in shots if s["sharpness"] is not None}
    else:
        paths = [_normalize_browser_path(p) for p in body.get("paths") or [] if isinstance(p, str)]
        if len(paths) > ranking.MAX_PHOTOS:
            return jsonify({"error": "Pick %d or fewer" % ranking.MAX_PHOTOS}), 400
        given = body.get("sharpness")
        if isinstance(given, dict):              # (the Cull's scores, for the shots it chose)
            sharp = {_normalize_browser_path(k): v for k, v in given.items()
                     if isinstance(k, str) and isinstance(v, (int, float)) and not isinstance(v, bool)}
        else:
            sharp = ranking.cull_sharpness(paths)
        left_out = [_normalize_browser_path(p) for p in body.get("left_out") or [] if isinstance(p, str)][:100]
    if len(paths) < 2:
        return jsonify({"error": "Pick 2 to %d photos to rank" % ranking.MAX_PHOTOS}), 400
    missing = [p for p in paths if not os.path.isfile(p)]
    if missing:
        return jsonify({"error": "Not found: %s" % ", ".join(os.path.basename(p) for p in missing[:3])}), 400
    lib = ai_keys.cloud_lib()
    keys = {p: bool(ai_keys.get(p)) for p in ai_keys.PROVIDERS}
    chosen = user_settings.load().get("ai_rank_model") or ""
    if chosen and not _model_has_key(chosen):
        chosen = ""                              # (its key was removed: the best model of a provider with one)
    model = body.get("model") or chosen or _rank_default(keys)
    if not model:
        return jsonify({"error": "Add a key in Settings \u203a AI to rank with a cloud model"}), 400
    try:
        provider = lib.parse_id(model)[0]
    except ValueError:
        return jsonify({"error": "Unknown cloud model: %s" % model}), 400
    key = ai_keys.get(provider)
    if not key:
        label = (lib.MODELS.get(model) or {}).get("label", model)
        return jsonify({"error": "Add a %s key in Settings \u203a AI to rank with %s"
                        % (lib.PROVIDER_LABELS[provider], label)}), 400
    job_id = job_manager.create("rank", ["Rank with AI"])

    def run():
        try:
            result = ranking.rank_set(paths, model, key, sharp, left_out)
            job_manager.update(job_id, result=result)
            try:
                ranking.keep(result)
            except OSError as exc:
                job_manager.append(job_id, "The ranking couldn't be kept beside the photos (%s): it's shown now, "
                                           "not when you open them again\n" % (exc.strerror or exc))
            job_manager.finish(job_id, "done")
        except ranking.RankError as exc:
            job_manager.append(job_id, "Couldn't rank the photos: %s\n" % exc)
            job_manager.finish(job_id, "failed")
    job_manager.start_thread(job_id, run)
    return jsonify({"job_id": job_id, "paths": paths, "left_out": left_out, "model": model})


@app.route("/api/ai/rankings")
def api_ai_rankings():
    """The latest ranking of exactly these photos (?paths=…&paths=…), or {"result": null}."""
    import ranking
    paths = [_normalize_browser_path(p) for p in request.args.getlist("paths")]
    return jsonify({"result": ranking.lookup(paths)})


# ---------------------------------------------------------------------------
# Three critics and fitness for use (critics*.py): read-only, nothing written to a photo
# ---------------------------------------------------------------------------

@app.route("/api/ai/critics/outcome", methods=["POST"])
def api_ai_critics_outcome():
    """What came of a review (the trial record): {review_id, file, kind, on, note?} turns an outcome on or
    off; {outcomes, tally} (the review's, and the shoot's)."""
    import critics_store
    body = request.get_json(silent=True) or {}
    if not isinstance(body.get("file"), str) or not isinstance(body.get("review_id"), str):
        return jsonify({"error": "Send the review and its photo"}), 400
    if body.get("kind") not in critics_store.OUTCOMES:
        return jsonify({"error": "Unknown outcome: %s" % body.get("kind")}), 400
    if not isinstance(body.get("on"), bool):
        return jsonify({"error": "on is true or false"}), 400
    import critics_run
    shoot = critics_run.shoot_for(_normalize_browser_path(body["file"]))
    try:
        outcomes = critics_store.set_outcome(shoot, body["review_id"], body["kind"], body["on"], body.get("note"))
    except KeyError:
        return jsonify({"error": "No such review in this shoot"}), 404
    except OSError as exc:
        return jsonify({"error": "Couldn't keep it: %s" % (exc.strerror or exc)}), 500
    return jsonify({"outcomes": outcomes, "tally": critics_store.tally(shoot)})


@app.route("/api/ai/critics/uses")
def api_ai_critics_uses():
    """For Settings › AI › Critics: the uses with the brief's default texts, the brief aspect ratios, each
    provider's default critic, and every curated model (with or without a key)."""
    import critics
    import critics_run
    lib = ai_keys.cloud_lib()
    label = lambda m: (lib.MODELS.get(m) or {}).get("label", m)  # noqa: E731
    return jsonify({
        "uses": [{"id": k, "name": u["name"], "examine": u["examine"], "decision": u["decision"],
                  "enabled": u["enabled"]} for k, u in critics.USES.items()],
        "aspects": list(critics.ASPECTS),
        "defaults": {p: {"id": m, "label": label(m)} for p, m in critics_run.DEFAULT_MODELS.items()},
        "models": [{"id": m, "label": v["label"], "provider": lib.parse_id(m)[0], "tier": v["tier"]}
                   for m, v in lib.MODELS.items()],
    })


@app.route("/api/ai/critics/estimate", methods=["POST"])
def api_ai_critics_estimate():
    """What asking the critics would do: {files, uses, brief, rendition, round2} → per shot the picture
    judged (or why none), requests new and already answered, the estimate, the cap and the critics."""
    import critics_run
    try:
        plan = critics_run.make_plan(request.get_json(silent=True), normalize=_normalize_browser_path)
    except critics_run.PlanError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(critics_run.estimate(plan))


@app.route("/api/ai/critics", methods=["GET", "POST"])
def api_ai_critics():
    """GET ?path=: the shot's reviews with their comparison, and the shoot's tally. POST {files, uses,
    brief, rendition, round2}: ask the critics (a job, no folder lock: nothing is written to the photos;
    progress per critic, each shot's review in the result as it completes)."""
    import critics_run
    if request.method == "GET":
        path = _normalize_browser_path(request.args.get("path", ""))
        if not os.path.isfile(path):
            return jsonify({"error": "Not found: %s" % os.path.basename(path)}), 404
        return jsonify(critics_run.reviews_of(path))
    try:
        plan = critics_run.make_plan(request.get_json(silent=True), normalize=_normalize_browser_path)
    except critics_run.PlanError as exc:
        return jsonify({"error": str(exc)}), 400
    if not plan["settings"]["critics_consent"]:
        return jsonify({"error": "Agree to send pictures to the critics first"}), 400
    if not any(c["key"] for c in plan["critics"]):
        return jsonify({"error": "Add a key in Settings \u203a AI to ask the critics"}), 400
    job_id = job_manager.create("critics", ["Ask the critics"])
    hooks = critics_run.JobHooks(job_manager, job_id)

    def work():
        job_manager.finish(job_id, critics_run.run(plan, hooks))
    job_manager.start_thread(job_id, work)
    return jsonify({"job_id": job_id, "shots": len(plan["shots"])})


@app.route("/api/ai/critics/argue", methods=["POST"])
def api_ai_critics_argue():
    """Round 2 of one flagged use: {review_id, file, purpose} → a job; the critics weigh each other's
    answers (anonymised, shuffled); kept beside round 1, within the cap."""
    import critics_run
    body = request.get_json(silent=True) or {}
    if not all(isinstance(body.get(k), str) for k in ("review_id", "file", "purpose")):
        return jsonify({"error": "Send the review, its photo and the use"}), 400
    shoot = critics_run.shoot_for(_normalize_browser_path(body["file"]))
    try:
        critics_run.check_argue(shoot, body["review_id"], body["purpose"])
    except critics_run.ArgueError as exc:
        return jsonify({"error": str(exc)}), exc.status
    if not critics_run.settings()["critics_consent"]:
        return jsonify({"error": "Agree to send pictures to the critics first"}), 400
    job_id = job_manager.create("critics", ["Argue it out"])
    hooks = critics_run.JobHooks(job_manager, job_id)

    def work():
        job_manager.finish(job_id, critics_run.argue(shoot, body["review_id"], body["purpose"], hooks))
    job_manager.start_thread(job_id, work)
    return jsonify({"job_id": job_id})


# ---------------------------------------------------------------------------
# One frame I nearly missed (nearly*.py): blind rounds against a shoot's picks
# ---------------------------------------------------------------------------

@app.route("/api/nearly/estimate", methods=["POST"])
def api_nearly_estimate():
    """What a session would be: {path, selection?, use, brief?, rounds, gap, bits} → picks, rounds, frames to score,
    the estimate, the cap, the chooser and the critics."""
    import critics_run
    import nearly_run
    try:
        plan = nearly_run.plan_session(request.get_json(silent=True), normalize=_normalize_browser_path)
    except critics_run.PlanError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(nearly_run.estimate_session(plan))


@app.route("/api/nearly/start", methods=["POST"])
def api_nearly_start():
    """Start a session (a job: the shoot scored where needed, a shortlist per pick); its result names the session."""
    import critics_run
    import nearly_run
    try:
        plan = nearly_run.plan_session(request.get_json(silent=True), normalize=_normalize_browser_path)
    except critics_run.PlanError as exc:
        return jsonify({"error": str(exc)}), 400
    if not plan["settings"]["critics_consent"]:
        return jsonify({"error": "Agree to send pictures to the critics first"}), 400
    if not any(c["key"] for c in plan["critics"]):
        return jsonify({"error": "Add a key in Settings \u203a AI to ask the critics"}), 400
    try:          # (a shared hold on the shoot: a run that renames or moves its photos waits, as for the Cull)
        job_id = job_manager.create("nearly", ["Score the shoot's frames (the Cull's scores)"], folder=plan["shoot"],
                                    lock="shared")
    except FolderBusy as busy:
        return _busy_response(busy)
    hooks = critics_run.JobHooks(job_manager, job_id)

    def work():
        job_manager.finish(job_id, nearly_run.start_session(plan, hooks, score=_cull_scorer(job_id)))
    job_manager.start_thread(job_id, work)
    return jsonify({"job_id": job_id})


def _cull_scorer(job_id):
    """A job's scoring of one camera folder (a nearly-missed session's, a portfolio review's): after the Cull's own
    scoring of it, if one runs; the Cull's engine through _run_step (its progress in the job, stopped by its cancel)."""
    import cull
    import nearly_run

    def score(folder, hooks):
        waited = False
        while True:
            running = _cull_job(folder)
            if not running or running["id"] == job_id:
                break
            if not waited:
                hooks.log("Waiting for the Cull's own scoring of %s\n" % os.path.basename(folder))
                waited = True
            if _cancel_requested(job_id):
                return
            time.sleep(0.5)
        todo = nearly_run.unscored(folder)
        if not todo or _cancel_requested(job_id):
            return
        fd, list_path = tempfile.mkstemp(prefix="photoshell-nearly-", suffix=".txt")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write("".join(p + "\n" for p in todo if "\n" not in p and "\r" not in p))
            _run_step(job_id, 0, [sys.executable, cull.ENGINE, folder, "--files-from", list_path],
                      tempfile.gettempdir())
        finally:
            try:
                os.unlink(list_path)
            except OSError:
                pass
    return score


# ---------------------------------------------------------------------------
# The portfolio review (portfolio*.py): what's kept against what's shot, across shoots
# ---------------------------------------------------------------------------

def _portfolio_plan():
    import portfolio_run
    return portfolio_run.plan_review(request.get_json(silent=True), normalize=_normalize_browser_path)


def _portfolio_running(path):
    """The portfolio job (scoring or a review) running on ``path`` or a folder overlapping it, or None."""
    return next((job for job in job_manager.live_jobs(path) if job.get("kind") == "portfolio"), None)


def _portfolio_failed(exc):
    """An unexpected failure as JSON (the page shows the message, not an HTML error page)."""
    app.logger.exception("portfolio review")
    return jsonify({"error": "Couldn't look through the shoots (%s: %s)" % (exc.__class__.__name__, exc)}), 500


@app.route("/api/portfolio/estimate", methods=["POST"])
def api_portfolio_estimate():
    """What a review would be: {path, shoots?, include_rejects?, uses?, usual_use?, gap?, bits?} → the shoots (frames,
    exports, unscored), then (once scored) the bursts, what measuring and the exceptions cost, the cap."""
    import critics_run
    import portfolio_run
    try:
        plan = _portfolio_plan()
        est = portfolio_run.estimate_review(plan)
        if est.get("to_count"):      # (a large library: its bursts are counted by a job the dialog follows)
            running = _portfolio_running(plan["path"])
            if running:
                est["counting"] = running["id"]
            else:
                job_id, refused = _portfolio_launch(plan, ["Count the bursts"],
                                                    lambda job_id, hooks: portfolio_run.count_review(plan, hooks))
                if refused:
                    return refused
                est["counting"] = job_id
        return jsonify(est)
    except critics_run.PlanError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:              # noqa: BLE001
        return _portfolio_failed(exc)


def _portfolio_launch(plan, steps, work):
    """(job id, None), or (None, the refusal): a portfolio job (scoring, counting or a review) on the opened folder."""
    running = _portfolio_running(plan["path"])
    if running:   # (one at a time: a second would ask and pay again for what the first hasn't kept yet)
        return None, (jsonify({"error": "A portfolio review is already running for this folder",
                               "job_id": running["id"]}), 409)
    try:          # (a shared hold: a run that renames or moves the shoots' photos waits, as for the Cull)
        job_id = job_manager.create("portfolio", steps, folder=os.path.commonpath(plan["shoots"]), lock="shared")
    except FolderBusy as busy:
        return None, _busy_response(busy)
    import critics_run
    hooks = critics_run.JobHooks(job_manager, job_id)

    def run():
        status = "failed"
        try:
            status = work(job_id, hooks)
        finally:
            job_manager.finish(job_id, status)
    job_manager.start_thread(job_id, run)
    return job_id, None


def _portfolio_job(plan, steps, work):
    job_id, refused = _portfolio_launch(plan, steps, work)
    return refused if refused else jsonify({"job_id": job_id})


@app.route("/api/portfolio/prepare", methods=["POST"])
def api_portfolio_prepare():
    """Score the chosen shoots' frames (a job; free: it writes only the Cull's scores)."""
    import critics_run
    import portfolio_run
    try:
        plan = _portfolio_plan()
    except critics_run.PlanError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:              # noqa: BLE001
        return _portfolio_failed(exc)
    return _portfolio_job(plan, ["Score the frames (the Cull's scores)"],
                          lambda job_id, hooks: portfolio_run.prepare_review(plan, hooks, score=_cull_scorer(job_id)))


@app.route("/api/portfolio/start", methods=["POST"])
def api_portfolio_start():
    """Start a review (a job); its result names the review."""
    import critics_run
    import portfolio_run
    try:
        plan = _portfolio_plan()
        if not plan["settings"]["critics_consent"]:
            return jsonify({"error": "Agree to send pictures to the critics first"}), 400
        if not any(c["key"] for c in plan["critics"]):
            return jsonify({"error": "Add a key in Settings \u203a AI to ask the critics"}), 400
        if any(portfolio_run._unprepared(folder, items) for _, folder, items, _ in portfolio_run._camera_folders(plan)):
            return jsonify({"error": "Score the frames first"}), 400
    except critics_run.PlanError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:              # noqa: BLE001
        return _portfolio_failed(exc)
    return _portfolio_job(plan, ["Measure the bursts and ask the critics"],
                          lambda job_id, hooks: portfolio_run.run_review(plan, hooks))


@app.route("/api/portfolio/review")
def api_portfolio_review():
    """A kept review of the opened folder (?path&id)."""
    import portfolio_run
    path = _normalize_browser_path(request.args.get("path") or "")
    found = portfolio_run.review_view(path, request.args.get("id") or "") if os.path.isdir(path) else None
    if not found:
        return jsonify({"error": "No such review"}), 404
    return jsonify(found)


@app.route("/api/portfolio/reviews")
def api_portfolio_reviews():
    """The opened folder's reviews, newest first, how many shoots it holds, and the portfolio job running on it
    (?path)."""
    import portfolio_run
    path = _normalize_browser_path(request.args.get("path") or "")
    if not os.path.isdir(path):
        return jsonify({"reviews": [], "shoots": 0, "running": None})
    import portfolio
    running = _portfolio_running(path)
    return jsonify({"reviews": portfolio_run.reviews_view(path), "shoots": len(portfolio.shoots_under(path)),
                    "running": running["id"] if running else None})


def _nearly_shoot(value):
    import nearly_run
    import raw_policy as _rp
    if not isinstance(value, str) or not value:
        raise nearly_run.RoundError("Open a shoot first", 400)
    return _rp.lib().shoot_of(_normalize_browser_path(value))


def _nearly_body():
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def _nearly_error(exc):
    return jsonify({"error": str(exc)}), exc.status


def _nearly_critics_job(plan, on_done):
    """A round's critics as a job (critics_run.run); ``on_done(result)`` when it ends."""
    import critics_run
    job_id = job_manager.create("critics", ["Ask the critics"])
    hooks = critics_run.JobHooks(job_manager, job_id)

    def work():
        status, result = "failed", None
        try:
            status = critics_run.run(plan, hooks)
            result = (job_manager.get(job_id) or {}).get("result") or {}
        finally:            # (always: a run that fails mustn't leave the round "still answering")
            try:
                on_done(result)
            finally:
                job_manager.finish(job_id, status)
    job_manager.start_thread(job_id, work)
    return job_id


@app.route("/api/nearly/round", methods=["POST"])
def api_nearly_round():
    """Show round n: {path, session, round} → {round, total, use, critics_job, skipped} (nothing naming a file)."""
    import nearly_run
    body = _nearly_body()
    try:
        return jsonify(nearly_run.show_round(_nearly_shoot(body.get("path")), body.get("session"), body.get("round"),
                                             _nearly_critics_job))
    except nearly_run.RoundError as exc:
        return _nearly_error(exc)


@app.route("/api/nearly/picture")
def api_nearly_picture():
    """A shown round's picture (?path&session&round&side=a|b): its camera preview, no metadata."""
    import nearly_run
    try:
        n = int(request.args.get("round", ""))
    except ValueError:
        return jsonify({"error": "round is a number"}), 400
    try:
        data = nearly_run.picture(_nearly_shoot(request.args.get("path")), request.args.get("session"), n,
                                  request.args.get("side"))
    except nearly_run.RoundError as exc:
        return _nearly_error(exc)
    response = Response(data, mimetype="image/jpeg")
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/api/nearly/vote", methods=["POST"])
def api_nearly_vote():
    """{path, session, round, vote: a|b|same, why} → the reveal (409 before the round is shown or after a vote)."""
    import nearly_run
    body = _nearly_body()
    try:
        return jsonify(nearly_run.vote(_nearly_shoot(body.get("path")), body.get("session"), body.get("round"),
                                       body.get("vote"), body.get("why")))
    except nearly_run.RoundError as exc:
        return _nearly_error(exc)


@app.route("/api/nearly/reveal")
def api_nearly_reveal():
    """A voted round's reveal (?path&session&round); 409 before the vote."""
    import nearly_run
    try:
        n = int(request.args.get("round", ""))
    except ValueError:
        return jsonify({"error": "round is a number"}), 400
    try:
        return jsonify(nearly_run.reveal(_nearly_shoot(request.args.get("path")), request.args.get("session"), n))
    except nearly_run.RoundError as exc:
        return _nearly_error(exc)


@app.route("/api/nearly/outcome", methods=["POST"])
def api_nearly_outcome():
    """{path, session, round, kind, on, note?} → the round's outcomes."""
    import nearly_run
    body = _nearly_body()
    if not isinstance(body.get("on"), bool):
        return jsonify({"error": "on is true or false"}), 400
    try:
        return jsonify({"outcomes": nearly_run.set_round_outcome(
            _nearly_shoot(body.get("path")), body.get("session"), body.get("round"), body.get("kind"), body["on"],
            body.get("note"))})
    except nearly_run.RoundError as exc:
        return _nearly_error(exc)


@app.route("/api/nearly/session")
def api_nearly_session():
    """A session's rounds and tallies (?path&session)."""
    import nearly_run
    try:
        return jsonify(nearly_run.session_view(_nearly_shoot(request.args.get("path")), request.args.get("session")))
    except nearly_run.RoundError as exc:
        return _nearly_error(exc)


@app.route("/api/raw/shoots", methods=["GET", "POST"])
def api_raw_shoots():
    """Protect RAW originals' per-shoot switches: GET lists the shoots with one on; POST {path, sidecars?,
    dng_inside?} sets a shoot's (the shoot holding ``path``)."""
    rp = raw_policy.lib()
    if request.method == "GET":
        out = []
        for shoot in user_settings.load()["raw_shoots"]:
            policy = rp.shoot_policy(shoot) if os.path.isdir(shoot) else {}
            if any(policy.values()):
                out.append({"shoot": shoot, **policy})
        return jsonify({"shoots": out})
    body = request.get_json(silent=True) or {}
    path = _normalize_browser_path(str(body.get("path") or ""))
    switches = {k: v for k, v in body.items() if k != "path"}
    if not path or not os.path.exists(path):
        return jsonify({"error": "No such photo or folder"}), 400
    if set(switches) - {"sidecars", "dng_inside"} or not all(isinstance(v, bool) for v in switches.values()):
        return jsonify({"error": "The switches are sidecars and dng_inside (true or false)"}), 400
    policy = rp.set_shoot_policy(path, **switches)
    shoot = rp.shoot_of(path)
    shoots = [s for s in user_settings.load()["raw_shoots"] if s != shoot]
    if any(policy.values()):
        shoots.append(shoot)
    user_settings.save({"raw_shoots": shoots})
    return jsonify({"shoot": shoot, **policy})


@app.route("/api/user_settings", methods=["GET", "POST"])
def api_user_settings():
    """The user's settings (RAW edits, places, cameras); POST changes some of them."""
    if request.method == "GET":
        return jsonify(user_settings.load())
    try:
        return jsonify(user_settings.save(request.get_json(force=True, silent=True)))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except OSError as exc:
        return jsonify({"error": "Couldn't save the settings: %s" % (exc.strerror or exc)}), 500


def offline_places_installed():
    return os.path.isfile(os.path.join(user_settings.data_dir(), "geonames", "index.json"))


def places_source():
    """Where the geo steps get place names: "Geocod.io", "offline places", both, or "" (nowhere)."""
    key = bool(os.environ.get("GEOCODIO_API_KEY", "").strip())
    offline = offline_places_installed()
    if user_settings.load()["places"] == "offline":
        return "offline places" if offline else ""
    if key and offline:
        return "Geocod.io, offline as a fallback"
    return "Geocod.io" if key else ("offline places" if offline else "")


def _places_dir():
    return os.path.join(user_settings.data_dir(), "geonames")


def _places_busy():
    return any(j and j.get("kind") == "places" for j in job_manager.active_jobs())


@app.route("/api/places")
def api_places():
    """The offline places: installed (how many, when, from where), the mode, the key, the source in use."""
    info = {}
    try:
        with open(os.path.join(_places_dir(), "info.json"), encoding="utf-8") as fh:
            info = json.load(fh)
    except (OSError, ValueError):
        info = {}
    installed = offline_places_installed()
    return jsonify({"installed": installed, "count": info.get("count") if installed else None,
                    "date": info.get("date") if installed else None,
                    "source": info.get("source") if installed else None,
                    "mode": user_settings.load()["places"],
                    "key": bool(os.environ.get("GEOCODIO_API_KEY", "").strip()),
                    "places_source": places_source(), "busy": _places_busy()})


def _run_places_download(job_id, cmd):
    rc = _run_step(job_id, 0, cmd, tempfile.gettempdir())
    if _cancel_requested(job_id):
        return
    if rc == 0:
        _finish_job(job_id, "Offline places downloaded")
    else:
        job_manager.update(job_id, status="failed")
        job_manager.append(job_id, "\n*** The download failed; the places you had are kept ***\n")


@app.route("/api/places/download", methods=["POST"])
def api_places_download():
    """Download (or update) the offline places: the only network access PhotoShell makes for them."""
    if _places_busy():
        return jsonify({"error": "The offline places are being downloaded already"}), 409
    cmd = [sys.executable, "-I", os.path.join(SCRIPTS_DIR, "lib", "geonames.py"), "download", _places_dir()]
    job_id = job_manager.create("places", ["Download offline places"])
    job_manager.start_thread(job_id, _run_places_download, job_id, cmd)
    return jsonify({"job_id": job_id})


@app.route("/api/places", methods=["DELETE"])
def api_places_remove():
    if _places_busy():
        return jsonify({"error": "The offline places are being downloaded"}), 409
    try:
        if os.path.isdir(_places_dir()):
            shutil.rmtree(_places_dir())
    except OSError as exc:
        return jsonify({"error": "Couldn't remove the offline places: %s" % (exc.strerror or exc)}), 500
    return jsonify({"installed": False, "places_source": places_source()})


@app.route("/api/env_check")
def api_env_check():
    """Check for required environment variables (and where place names come from)."""
    geocodio = bool(os.environ.get("GEOCODIO_API_KEY", "").strip())
    return jsonify({"geocodio_api_key": geocodio, "offline_places": offline_places_installed(),
                    "places_source": places_source()})


def _asset_version(root=None):
    """Short hash of the app's own JS/CSS (modules included), so browsers re-fetch them only when they change."""
    root = root or app.root_path
    digest = hashlib.sha1()
    rels = ["static/js/app.js", "static/css/style.css", "static/js/main.js"]
    rels += sorted(os.path.relpath(p, root) for p in glob.glob(os.path.join(root, "static", "js", "modules", "*.js")))
    for rel in rels:
        path = os.path.join(root, rel)
        if os.path.isfile(path):
            digest.update(rel.encode())
            with open(path, "rb") as fh:
                digest.update(fh.read())
    return digest.hexdigest()[:10]


ASSET_VERSION = _asset_version()

# Map tiles: OpenStreetMap by default (darkened in CSS); any XYZ template
# can be set with PHOTOSHELL_TILE_URL / PHOTOSHELL_TILE_ATTRIBUTION.
PS_CONFIG = {
    "tileUrl": os.environ.get("PHOTOSHELL_TILE_URL",
                              "https://tile.openstreetmap.org/{z}/{x}/{y}.png"),
    "tileAttribution": os.environ.get(
        "PHOTOSHELL_TILE_ATTRIBUTION",
        '\u00a9 <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'),
    # The default OSM tiles are light: darken them in CSS to match the theme.
    "darkenTiles": "PHOTOSHELL_TILE_URL" not in os.environ,
    # The pipeline builder adds a step at its place in this order
    "stepOrder": list(DEFAULT_STEP_ORDER),
}


@app.route("/images/<path:name>")
def repo_images(name):
    """Images referenced by the docs (rendered in the help modal as ../images/...)."""
    return send_from_directory(str(REPO_ROOT / "images"), name)


@app.route("/")
def index():
    return render_template("index.html", asset_version=ASSET_VERSION, ps_config=PS_CONFIG)


@app.route("/api/ollama_models")
def api_ollama_models():
    """List installed Ollama models, flagging which support vision (images).

    Vision models have 'clip' in their model families (the image encoder).
    Returns: {models: [{name, size, vision, families}, ...], default: str}
    """
    import urllib.request
    try:
        req = urllib.request.urlopen(OLLAMA_BASE_URL + "/api/tags", timeout=5)
        data = json.loads(req.read().decode("utf-8"))
    except Exception as exc:
        logger.warning("Cannot reach Ollama API: %s", exc)
        return jsonify({"error": "Ollama server not reachable", "models": []}), 503

    models = []
    for m in data.get("models", []):
        name = m.get("name", "")
        size_bytes = m.get("size", 0)
        size_gb = round(size_bytes / (1024 ** 3), 1) if size_bytes else 0
        families = []
        details = m.get("details", {})
        if isinstance(details, dict):
            families = details.get("families", []) or []
            if details.get("family"):
                families = families or [details["family"]]
        is_vision = "clip" in families
        models.append({
            "name": name,
            "size_gb": size_gb,
            "vision": is_vision,
            "families": families,
        })

    # Sort: vision models first, then alphabetically
    models.sort(key=lambda x: (not x["vision"], x["name"]))

    # Pick a sensible default: first vision model, or first model overall
    default = ""
    for md in models:
        if md["vision"]:
            default = md["name"]
            break
    if not default and models:
        default = models[0]["name"]

    return jsonify({"models": models, "default": default})


@app.route("/api/docs/<doc_key>")
def api_docs(doc_key):
    """Return raw markdown content for a documentation file."""
    filename = DOCS_MAP.get(doc_key)
    if not filename:
        return jsonify({"error": "Unknown doc key"}), 404
    filepath = os.path.join(DOCS_DIR, filename)
    if not os.path.isfile(filepath):
        return jsonify({"error": "Doc file not found"}), 404
    with open(filepath, "r") as f:
        content = f.read()
    return jsonify({"key": doc_key, "filename": filename, "content": content})


@app.route("/api/mermaid_test/<doc_key>")
def api_mermaid_test(doc_key):
    """Debug page: render just the mermaid diagrams from a doc file."""
    import re
    filename = DOCS_MAP.get(doc_key)
    if not filename:
        return "Unknown doc key", 404
    filepath = os.path.join(DOCS_DIR, filename)
    if not os.path.isfile(filepath):
        return "File not found", 404
    with open(filepath, "r") as f:
        content = f.read()
    blocks = re.findall(r'```mermaid\s*\n([\s\S]*?)```', content)
    html = """<!DOCTYPE html>
<html><head>
<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
<script>mermaid.initialize({startOnLoad:true, theme:'dark'});</script>
</head><body style="background:#1a1a2e;color:#eee;font-family:monospace">
<h2>Mermaid debug: %s</h2>
""" % filename
    for i, block in enumerate(blocks):
        raw = block.strip().replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        html += '<h3>Block %d - raw source:</h3><pre style="background:#0d0d1a;padding:1em;border:1px solid #333">%s</pre>' % (i, raw)
        html += '<h3>Block %d - rendered:</h3><div class="mermaid">\n%s\n</div><hr>' % (i, block.strip())
    html += "</body></html>"
    return html


def _fs_op_with_timeout(fn, timeout=3):
    """Run a filesystem operation in a thread with a timeout.

    Returns (result, error).  On timeout returns (None, 'timeout').
    """
    result = [None]
    error = [None]

    def worker():
        try:
            result[0] = fn()
        except Exception as exc:
            error[0] = exc

    t = threading.Thread(target=worker)
    t.daemon = True
    t.start()
    t.join(timeout)
    if t.is_alive():
        return None, "timeout"
    if error[0]:
        return None, error[0]
    return result[0], None


FS_TIMEOUT_SECONDS = 5


IS_WINDOWS = os.name == "nt"

# Detect WSL (Linux running under Windows Subsystem for Linux).
# WSL exposes Windows drives under /mnt/<letter>/.
_IS_WSL = False
if not IS_WINDOWS:
    try:
        _IS_WSL = "microsoft" in platform.uname().release.lower()
    except Exception:
        pass

# Regex for WSL-style paths: /mnt/c/... and Windows-style: C:\...
_WSL_PATH_RE = re.compile(r"^/mnt/([a-zA-Z])(/.*)?$")
_WIN_PATH_RE = re.compile(r"^([a-zA-Z]):[/\\]")


def _normalize_browser_path(path):
    """Normalize user input into an absolute path.

    Handles cross-platform path styles:
    - On native Windows: ``/mnt/c/...`` -> ``C:\\...``, forward slashes OK
    - On WSL (Linux under Windows): ``C:\\Photos`` -> ``/mnt/c/Photos``
    - On plain Linux: just normalize as usual
    """
    raw = (path or "").strip()
    if not raw:
        raw = os.sep

    if IS_WINDOWS:
        # ---- Native Windows ----

        # Translate /mnt/X/... -> X:\...
        m = _WSL_PATH_RE.match(raw)
        if m:
            drive = m.group(1).upper()
            rest = (m.group(2) or "").replace("/", "\\")
            raw = drive + ":" + (rest if rest else "\\")

        # Accept bare "/" on Windows as drive root
        if raw == "/":
            raw = os.environ.get("SystemDrive", "C:") + "\\"

        # Translate forward slashes
        raw = raw.replace("/", "\\")

        # Accept bare drive letter (e.g. "C:" -> "C:\")
        if len(raw) == 2 and raw[1] == ":":
            raw = raw + "\\"

    elif _IS_WSL:
        # ---- WSL (Linux under Windows) ----

        # Translate C:\... or C:/... -> /mnt/c/...
        m = _WIN_PATH_RE.match(raw)
        if m:
            drive = m.group(1).lower()
            # Strip the "C:" or "C:\" prefix, convert backslashes
            rest = raw[2:].replace("\\", "/")
            if rest and not rest.startswith("/"):
                rest = "/" + rest
            raw = "/mnt/" + drive + rest

        # Also translate any remaining backslashes (e.g. mixed paths)
        raw = raw.replace("\\", "/")

    else:
        # ---- Plain Linux / macOS ----
        # Translate backslashes just in case
        if "\\" in raw and not raw.startswith("/"):
            raw = raw.replace("\\", "/")

    normalized = os.path.normpath(os.path.expanduser(raw))
    if not os.path.isabs(normalized):
        normalized = os.path.abspath(normalized)
    return os.path.normpath(normalized)


def _sanitize_path(path, allow_line_breaks=False):
    """Validate and sanitize a user-supplied path for safe filesystem access.

    - Normalizes via _normalize_browser_path (handles cross-platform styles)
    - Rejects null bytes (path injection vector)
    - Resolves to an absolute, normalized path
    - Returns the sanitized path or raises ValueError if unsafe

    This satisfies CodeQL's "Uncontrolled data used in path expression" rule
    by ensuring user input is validated before any filesystem operation.
    """
    if not path or not path.strip():
        raise ValueError("Empty path")
    if "\x00" in path:
        raise ValueError("Null byte in path")
    if ("\n" in path or "\r" in path) and not allow_line_breaks:
        # Paths are fed to exiftool one per line (-@ -); a newline would
        # smuggle extra arguments such as tag assignments. (Callers that
        # never hand the path to exiftool may allow them.)
        raise ValueError("Line break in path")
    sanitized = _normalize_browser_path(path)
    # Ensure the result is absolute
    if not os.path.isabs(sanitized):
        raise ValueError("Path is not absolute: %s" % sanitized)
    return sanitized


def _sanitize_file_path(path):
    """Sanitize a user-supplied file path and verify it has a photo extension.

    Returns the sanitized absolute path.
    Raises ValueError if the path is unsafe or not a recognized photo file.
    """
    sanitized = _sanitize_path(path)
    ext = os.path.splitext(sanitized)[1].lower()
    if ext not in PHOTO_EXTENSIONS:
        raise ValueError("Not a recognized photo file: %s" % ext)
    return sanitized


def _sanitize_dir_path(path):
    """Sanitize a user-supplied directory path.

    Returns the sanitized absolute path.
    Raises ValueError if the path is unsafe.
    """
    return _sanitize_path(path)


def _list_drives():
    """Return available drive letters.

    On native Windows returns e.g. ``['C:', 'D:']``.
    On WSL returns drives found under ``/mnt/`` (e.g. ``['C:', 'D:']``).
    On plain Linux returns an empty list.
    """
    if IS_WINDOWS:
        drives = []
        for letter in string.ascii_uppercase:
            drive = letter + ":" + os.sep
            try:
                if os.path.isdir(drive):
                    drives.append(letter + ":")
            except OSError:
                pass
        return drives

    if _IS_WSL:
        drives = []
        mnt = "/mnt"
        try:
            for entry in os.scandir(mnt):
                if (len(entry.name) == 1
                        and entry.name.isalpha()
                        and entry.is_dir()):
                    drives.append(entry.name.upper() + ":")
        except OSError:
            pass
        drives.sort()
        return drives

    return []


def _is_filesystem_root(path):
    """Return True when the path is a filesystem root on the current platform."""
    normalized = os.path.normpath(path)
    drive, tail = os.path.splitdrive(normalized)
    if drive:
        return tail in ("", os.sep)
    return normalized == os.sep


def _parent_directory(path):
    """Return the parent directory, or None when already at a root."""
    normalized = os.path.normpath(path)
    if _is_filesystem_root(normalized):
        return None

    parent = os.path.normpath(os.path.dirname(normalized))
    if not parent or parent == normalized:
        return None
    return parent


def _resolve_directory(path, timeout=FS_TIMEOUT_SECONDS, allow_prefix=True):
    """Normalize a path and confirm it is a directory within a bounded time.

    When the exact path does not exist and ``allow_prefix`` is true, the last
    component is treated as a case-insensitive prefix and matched against
    sibling directories: ``/mnt/c/zip/photo`` resolves to
    ``/mnt/c/zip/Photography`` if that is the only directory whose name
    starts with ``photo``.  Endpoints that modify files pass
    ``allow_prefix=False`` so a typo can never act on a different folder.
    """
    target = _normalize_browser_path(path)
    is_dir, error = _fs_op_with_timeout(lambda: os.path.isdir(target), timeout=timeout)
    if error:
        return None, error
    if is_dir:
        return target, None

    if not allow_prefix:
        return None, FileNotFoundError(target)

    # Exact path not found — try partial/prefix match on the last component
    parent = os.path.dirname(target)
    partial = os.path.basename(target)
    if not partial or not parent:
        return None, FileNotFoundError(target)

    is_parent_dir, error = _fs_op_with_timeout(
        lambda: os.path.isdir(parent), timeout=timeout)
    if error or not is_parent_dir:
        return None, FileNotFoundError(target)

    def _find_prefix_match():
        prefix = partial.casefold()
        matches = []
        with os.scandir(parent) as it:
            for entry in it:
                try:
                    if entry.is_dir() and entry.name.casefold().startswith(prefix):
                        matches.append(entry.name)
                except (OSError, PermissionError):
                    continue
        return matches

    matches, error = _fs_op_with_timeout(_find_prefix_match, timeout=timeout)
    if error or not matches:
        return None, FileNotFoundError(target)

    if len(matches) == 1:
        return os.path.normpath(os.path.join(parent, matches[0])), None

    # Multiple matches — pick exact case-insensitive match first, else first
    # alphabetical match
    for m in sorted(matches, key=str.casefold):
        if m.casefold() == partial.casefold():
            return os.path.normpath(os.path.join(parent, m)), None
    return os.path.normpath(os.path.join(parent, sorted(matches, key=str.casefold)[0])), None


def _browse_directory(target, show_hidden):
    """Return the directory payload expected by the folder browser."""
    dirs = []
    skipped_entries = 0

    with os.scandir(target) as it:
        for entry in it:
            if not show_hidden and entry.name.startswith("."):
                continue
            try:
                if entry.is_dir():
                    item = {
                        "name": entry.name,
                        "path": os.path.normpath(os.path.join(target, entry.name)),
                    }
                    if entry.is_symlink():
                        item["symlink"] = True
                    dirs.append(item)
            except (OSError, PermissionError):
                skipped_entries += 1

    dirs.sort(key=lambda item: item["name"].casefold())

    payload = {
        "current": target,
        "parent": _parent_directory(target),
        "dirs": dirs,
    }
    if skipped_entries:
        payload["warning"] = "Some entries could not be inspected."
    return payload


def _count_photos_in_directory(target):
    """Count photo files in the top level of a directory."""
    photo_count = 0
    with os.scandir(target) as it:
        for entry in it:
            try:
                if not entry.is_file():
                    continue
            except (OSError, PermissionError):
                continue
            ext = os.path.splitext(entry.name)[1].lower()
            if ext in PHOTO_EXTENSIONS:
                photo_count += 1
    return photo_count


def _filesystem_error_response(error, *, not_found_message="Directory not found"):
    """Translate filesystem exceptions and timeouts into JSON responses."""
    if error == "timeout":
        return jsonify({
            "error": "Timed out while accessing the directory. "
                     "The mount may be slow, stale, or unavailable."
        }), 504
    if isinstance(error, PermissionError):
        return jsonify({"error": "Permission denied"}), 403
    if isinstance(error, FileNotFoundError):
        path_info = str(error) if str(error) else ""
        msg = not_found_message
        if path_info:
            msg += ": " + path_info
        return jsonify({"error": msg}), 404
    if isinstance(error, OSError):
        logger.error("Filesystem error: %s", error, exc_info=True)
        return jsonify({"error": "An error occurred while processing your request"}), 500
    logger.error("Unexpected error: %s", error, exc_info=True)
    return jsonify({"error": "An error occurred while processing your request"}), 500


@app.route("/api/browse_debug")
def api_browse_debug():
    """Diagnostic: show raw filesystem info for a path."""
    path = request.args.get("path", "/").strip()
    try:
        target = _sanitize_dir_path(path)
    except ValueError:
        return jsonify({"error": "Invalid path"}), 400
    target_real = None
    try:
        target_real = os.path.realpath(target)
    except Exception as exc:
        target_real = "realpath error: %s" % exc

    info = {
        "input": path,
        "normpath": target,
        "realpath": target_real,
        "isdir_normpath": None,
        "isdir_realpath": None,
        "listdir": None,
        "entries": [],
    }

    try:
        info["isdir_normpath"] = os.path.isdir(target)
    except Exception as exc:
        info["isdir_normpath"] = "error: %s" % exc

    if target_real and not str(target_real).startswith("realpath error"):
        try:
            info["isdir_realpath"] = os.path.isdir(target_real)
        except Exception as exc:
            info["isdir_realpath"] = "error: %s" % exc

    # Try listdir on both paths
    listdir_target = target_real if (
        target_real and not str(target_real).startswith("realpath error")
        and info.get("isdir_realpath")
    ) else target

    try:
        raw_entries = sorted(os.listdir(listdir_target))
        info["listdir"] = {"path_used": listdir_target, "count": len(raw_entries)}
        for entry in raw_entries[:50]:  # cap at 50
            full = os.path.join(listdir_target, entry)
            entry_info = {"name": entry}
            try:
                lst = os.lstat(full)
                entry_info["lstat_mode"] = oct(lst.st_mode)
                entry_info["lstat_isdir"] = stat.S_ISDIR(lst.st_mode)
                entry_info["lstat_islink"] = stat.S_ISLNK(lst.st_mode)
                entry_info["lstat_isreg"] = stat.S_ISREG(lst.st_mode)
            except Exception as exc:
                entry_info["lstat_error"] = str(exc)
            try:
                entry_info["isdir"] = os.path.isdir(full)
            except Exception as exc:
                entry_info["isdir_error"] = str(exc)
            info["entries"].append(entry_info)
    except Exception as exc:
        info["listdir"] = {"error": str(exc)}

    return jsonify(info)


def _build_breadcrumb(target):
    """Build a list of path segments for breadcrumb navigation.

    Each entry is {"name": str, "path": str}.  On Windows the first
    entry is the drive (e.g. "C:").
    """
    segments = []
    current = os.path.normpath(target)
    while True:
        parent = os.path.dirname(current)
        name = os.path.basename(current)
        if not name:
            # At root
            if IS_WINDOWS:
                drive, _ = os.path.splitdrive(current)
                name = drive or current
            else:
                name = "/"
            segments.append({"name": name, "path": current})
            break
        segments.append({"name": name, "path": current})
        current = parent
    segments.reverse()
    return segments


@app.route("/api/browse")
def api_browse():
    """Return subdirectories of a given path for the folder browser."""
    path = request.args.get("path", "")
    show_hidden = request.args.get("hidden", "").lower() in ("1", "true", "yes")
    target, error = _resolve_directory(path)
    if error:
        return _filesystem_error_response(error)

    payload, error = _fs_op_with_timeout(
        lambda: _browse_directory(target, show_hidden),
        timeout=FS_TIMEOUT_SECONDS,
    )
    if error:
        return _filesystem_error_response(error)

    # Enrich with platform info
    payload["platform"] = "windows" if IS_WINDOWS else ("wsl" if _IS_WSL else "linux")
    drives = _list_drives()
    if drives:
        payload["drives"] = drives
    payload["breadcrumb"] = _build_breadcrumb(payload["current"])

    return jsonify(payload)


def _flag(name):
    return request.args.get(name, "").lower() in ("1", "true", "yes")


def _listing_target():
    """The ``path`` argument as a resolved folder: (target, None) or (None, error response)."""
    try:
        path = _sanitize_dir_path(request.args.get("path", ""))
    except ValueError as exc:
        return None, (jsonify({"error": str(exc)}), 400)
    target, error = _resolve_directory(path)
    if error:
        return None, _filesystem_error_response(error)
    return target, None


def _library_for(target):
    """The ``library`` argument when it holds ``target`` (else None)."""
    library = _library_arg(request.args.get("library"))
    return library if library and _inside_folder(target, library) else None


_listing_cache = listing.ListingCache()
LISTING_TIMEOUT_SECONDS = 60


@app.route("/api/photos")
def api_photos():
    """List photos in a folder (``recursive=1``: and below it), a page at a time.

    ``media=all`` adds videos; ``badges=1`` adds GPS/caption/keyword/RAW/video
    badges for the returned page (from the library catalog, given
    ``library=``, where it has the file).
    """
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = min(200, max(1, int(request.args.get("per_page", 60))))
    except ValueError:
        return jsonify({"error": "page and per_page must be numbers"}), 400
    target, failure = _listing_target()
    if failure:
        return failure
    recursive = _flag("recursive")
    media = "all" if request.args.get("media") == "all" else "photos"

    include = _flag("originals")
    key = (os.path.normpath(target), recursive, media, include)
    all_photos, error = _fs_op_with_timeout(
        lambda: _listing_cache.get(key, page, lambda: listing.list_media(target, recursive, media,
                                                                          include_originals=include)),
        timeout=LISTING_TIMEOUT_SECONDS if recursive else FS_TIMEOUT_SECONDS)
    if error:
        return _filesystem_error_response(error)

    total = len(all_photos)
    start = (page - 1) * per_page
    page_files = [dict(item) for item in all_photos[start:start + per_page]]
    body = {
        "files": page_files,
        "total": total,
        "page": page,
        "per_page": per_page,
        "has_more": start + per_page < total,
    }
    if _flag("badges") and page_files:
        try:
            listing.add_badges(page_files, _library_for(target))
        except ExifToolError as exc:
            body["badges_error"] = str(exc)
    return jsonify(body)


@app.route("/api/folder_summary")
def api_folder_summary():
    """Counts for the photos in a folder (``recursive=1``: and below it): GPS,
    captions, keywords, headlines, date range, cameras. From the library
    catalog when ``library=`` holds the folder, otherwise read from the files."""
    target, failure = _listing_target()
    if failure:
        return failure
    recursive = _flag("recursive")
    library = _library_for(target)
    if request.args.get("scope") == "library" and not (library and os.path.isfile(listing.catalog_path(library))):
        # reading a whole library file by file is too slow: ask for the catalog instead
        return jsonify({"needs_catalog": True, "path": target})
    include = _flag("originals")
    hidden = []
    items, error = _fs_op_with_timeout(lambda: listing.list_media(target, recursive, include_originals=include,
                                                                  hidden=hidden),
                                       timeout=LISTING_TIMEOUT_SECONDS)
    if error:
        return _filesystem_error_response(error)
    try:
        summary = listing.summarize(items, library, os.path.normpath(target))
        # what "Show originals" would add (a shoot's reference originals below)
        summary["originals"] = 0 if include or not recursive else listing.originals_count(target, hidden)
    except ExifToolError as exc:
        return jsonify({"error": "Could not read the photos: %s" % exc}), 500
    summary["path"] = target
    return jsonify(summary)


@app.route("/api/photo_folders")
def api_photo_folders():
    """Every folder at or below ``path`` that directly holds photos."""
    target, failure = _listing_target()
    if failure:
        return failure
    include = _flag("originals")
    folders, error = _fs_op_with_timeout(lambda: listing.photo_folders(target, include),
                                         timeout=LISTING_TIMEOUT_SECONDS)
    if error:
        return _filesystem_error_response(error)
    return jsonify({"path": target, "folders": folders})


@app.route("/api/validate_folder")
def api_validate_folder():
    """Check if the folder exists and contains photo files."""
    path = request.args.get("path", "").strip()
    if not path:
        return jsonify({"valid": False, "reason": "No path specified"})

    try:
        path = _sanitize_dir_path(path)
    except ValueError as exc:
        return jsonify({"valid": False, "reason": str(exc)})

    target, error = _resolve_directory(path)
    if error == "timeout":
        return jsonify({
            "valid": False,
            "reason": "Timed out while accessing the directory. "
                      "The mount may be slow, stale, or unavailable.",
        })
    if isinstance(error, PermissionError):
        return jsonify({"valid": False, "reason": "Permission denied"})
    if error:
        tried = _normalize_browser_path(path)
        return jsonify({
            "valid": False,
            "reason": "Directory does not exist: %s" % tried,
        })

    # Detect if the path was expanded from a prefix match
    input_normalized = _normalize_browser_path(path)
    was_expanded = (os.path.normpath(target) != os.path.normpath(input_normalized))

    photo_count, error = _fs_op_with_timeout(
        lambda: _count_photos_in_directory(target),
        timeout=FS_TIMEOUT_SECONDS,
    )
    if error == "timeout":
        return jsonify({
            "valid": False,
            "reason": "Timed out while reading the directory. "
                      "The mount may be slow, stale, or unavailable.",
        })
    if isinstance(error, PermissionError):
        return jsonify({"valid": False, "reason": "Permission denied"})
    if error:
        return jsonify({"valid": False, "reason": str(error)})

    warning = None
    if was_expanded:
        warning = "Expanded partial name to: " + os.path.basename(target)
    if photo_count == 0:
        no_photo_msg = "Directory exists but contains no photo files"
        if warning:
            warning = warning + ". " + no_photo_msg
        else:
            warning = no_photo_msg

    # Detect subfolders with photos (for project mode)
    subfolders = []
    try:
        for entry in os.scandir(target):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            sub_count = _count_photos_in_directory(entry.path)
            if sub_count > 0:
                subfolders.append({"name": entry.name, "path": entry.path, "photo_count": sub_count})
    except (OSError, PermissionError):
        pass
    subfolders.sort(key=lambda s: s["name"].casefold())

    result = {
        "valid": True,
        "photo_count": photo_count,
        "path": target,
    }
    if warning:
        result["warning"] = warning
    if subfolders:
        result["subfolders"] = subfolders

    return jsonify(result)


@app.route("/api/folder_meta")
def api_folder_meta():
    """Metadata scan: GPS, IPTC caption, UserComment, Keywords coverage.

    Query params:
      path  - directory to scan (required)
      limit - max files to sample; 0 = scan all (default: 30)
    """
    path = request.args.get("path", "").strip()
    if not path:
        return jsonify({"error": "No path specified"}), 400

    try:
        limit = int(request.args.get("limit", 30))
    except (ValueError, TypeError):
        limit = 30

    try:
        path = _sanitize_dir_path(path)
    except ValueError:
        return jsonify({"error": "Invalid path"}), 400

    target, error = _resolve_directory(path)
    if error:
        return jsonify({"error": "Directory not accessible: %s" % path}), 400

    try:
        result = scan_folder_metadata(target, limit=limit)
    except Exception as exc:
        logger.error("Metadata scan failed: %s", exc, exc_info=True)
        return jsonify({"error": "An error occurred while processing your request"}), 500

    if result is None:
        return jsonify({"error": "No photos found or exiftool not available"}), 400

    return jsonify(result)


# ---------------------------------------------------------------------------
# Workflow Presets
# ---------------------------------------------------------------------------


@app.route("/api/presets")
def api_presets_list():
    """List saved workflow presets."""
    os.makedirs(PRESETS_DIR, exist_ok=True)
    presets = []
    for entry in os.scandir(PRESETS_DIR):
        if entry.is_file() and entry.name.endswith(".json"):
            presets.append(entry.name[:-5])  # strip .json
    presets.sort(key=str.casefold)
    return jsonify({"presets": presets})


@app.route("/api/presets/<name>")
def api_presets_get(name):
    """Load a saved preset by name."""
    if not _PRESET_NAME_RE.match(name):
        return jsonify({"error": "Invalid preset name"}), 400
    filepath = _sanitize_path(os.path.join(PRESETS_DIR, name + ".json"))
    if not os.path.isfile(filepath):
        return jsonify({"error": "Preset not found"}), 404
    try:
        with open(filepath, "r") as f:
            data = json.load(f)
        return jsonify(data)
    except Exception as exc:
        logger.error("Failed to load preset %s: %s", name, exc)
        return jsonify({"error": "Failed to load preset"}), 500


@app.route("/api/presets", methods=["POST"])
def api_presets_save():
    """Save a workflow preset."""
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Preset name is required"}), 400
    if not _PRESET_NAME_RE.match(name):
        return jsonify({"error": "Preset name must contain only letters, numbers, hyphens, and underscores"}), 400
    config = body.get("config", {})
    os.makedirs(PRESETS_DIR, exist_ok=True)
    filepath = _sanitize_path(os.path.join(PRESETS_DIR, name + ".json"))
    try:
        with open(filepath, "w") as f:
            json.dump({"name": name, "config": config}, f, indent=2)
        logger.info("Saved preset: %s", name)
        return jsonify({"ok": True, "name": name})
    except Exception as exc:
        logger.error("Failed to save preset %s: %s", name, exc)
        return jsonify({"error": "Failed to save preset"}), 500


@app.route("/api/presets/<name>", methods=["DELETE"])
def api_presets_delete(name):
    """Delete a saved preset."""
    if not _PRESET_NAME_RE.match(name):
        return jsonify({"error": "Invalid preset name"}), 400
    filepath = _sanitize_path(os.path.join(PRESETS_DIR, name + ".json"))
    if not os.path.isfile(filepath):
        return jsonify({"error": "Preset not found"}), 404
    try:
        os.remove(filepath)
        logger.info("Deleted preset: %s", name)
        return jsonify({"ok": True})
    except Exception as exc:
        logger.error("Failed to delete preset %s: %s", name, exc)
        return jsonify({"error": "Failed to delete preset"}), 500


# ---------------------------------------------------------------------------
# Undo / Revert
# ---------------------------------------------------------------------------


@app.route("/api/blur_results")
def api_blur_results():
    """Return structured blur detection results from the analyzed/scenes/selected dirs."""
    path = request.args.get("path", "").strip()
    if not path:
        return jsonify({"error": "No path specified"}), 400

    try:
        path = _sanitize_dir_path(path)
    except ValueError:
        return jsonify({"error": "Invalid path"}), 400

    target, error = _resolve_directory(path)
    if error:
        return jsonify({"error": "Directory not accessible"}), 400

    analyzed_dir = _sanitize_dir_path(os.path.join(target, "analyzed"))
    scenes_dir = _sanitize_dir_path(os.path.join(target, "scenes"))
    selected_dir = _sanitize_dir_path(os.path.join(target, "selected"))

    if not os.path.isdir(analyzed_dir):
        return jsonify({"has_results": False})

    # Parse analyzed/ directory: files named NNNN_<original>
    analyzed = []
    try:
        for entry in os.scandir(analyzed_dir):
            if not entry.is_file():
                continue
            name = entry.name
            # Pattern: 4-digit score prefix + underscore + original filename
            if len(name) > 5 and name[4] == "_" and name[:4].isdigit():
                score = int(name[:4])
                orig = name[5:]
                ext = os.path.splitext(orig)[1].lower()
                if ext in PHOTO_EXTENSIONS:
                    analyzed.append({
                        "score": score,
                        "filename": orig,
                        "path": os.path.normpath(entry.path),
                    })
    except (OSError, PermissionError):
        pass

    analyzed.sort(key=lambda x: x["score"])

    # Parse scenes/ directory
    scenes = []
    if os.path.isdir(scenes_dir):
        try:
            scene_dirs = sorted(
                [e.name for e in os.scandir(scenes_dir)
                 if e.is_dir() and e.name.startswith("scene_")]
            )
        except (OSError, PermissionError):
            scene_dirs = []

        # Build set of selected filenames
        selected_names = set()
        if os.path.isdir(selected_dir):
            try:
                selected_names = {
                    e.name for e in os.scandir(selected_dir) if e.is_file()
                }
            except (OSError, PermissionError):
                pass

        for scene_name in scene_dirs:
            scene_path = _sanitize_dir_path(os.path.join(scenes_dir, scene_name))
            scene_analyzed_dir = _sanitize_dir_path(os.path.join(scene_path, "analyzed"))

            # Photos in the scene
            scene_photos = []
            try:
                for entry in os.scandir(scene_path):
                    if not entry.is_file():
                        continue
                    ext = os.path.splitext(entry.name)[1].lower()
                    if ext in PHOTO_EXTENSIONS:
                        scene_photos.append({
                            "filename": entry.name,
                            "path": os.path.normpath(entry.path),
                        })
            except (OSError, PermissionError):
                pass
            scene_photos.sort(key=lambda x: x["filename"].casefold())

            # Analyzed photos within the scene
            scene_analyzed = []
            if os.path.isdir(scene_analyzed_dir):
                try:
                    for entry in os.scandir(scene_analyzed_dir):
                        if not entry.is_file():
                            continue
                        name = entry.name
                        if len(name) > 5 and name[4] == "_" and name[:4].isdigit():
                            score = int(name[:4])
                            orig = name[5:]
                            ext = os.path.splitext(orig)[1].lower()
                            if ext in PHOTO_EXTENSIONS:
                                scene_analyzed.append({
                                    "score": score,
                                    "filename": orig,
                                    "path": os.path.normpath(entry.path),
                                })
                except (OSError, PermissionError):
                    pass
                scene_analyzed.sort(key=lambda x: x["score"])

            # Identify selected photo for this scene
            scene_selected = None
            for p in scene_photos:
                if p["filename"] in selected_names:
                    scene_selected = p["filename"]
                    break

            scenes.append({
                "scene_id": scene_name,
                "photos": scene_photos,
                "analyzed": scene_analyzed,
                "selected": scene_selected,
            })

    # Selected photos
    selected = []
    if os.path.isdir(selected_dir):
        try:
            for entry in os.scandir(selected_dir):
                if not entry.is_file():
                    continue
                ext = os.path.splitext(entry.name)[1].lower()
                if ext in PHOTO_EXTENSIONS:
                    selected.append({
                        "filename": entry.name,
                        "path": os.path.normpath(entry.path),
                    })
        except (OSError, PermissionError):
            pass

    return jsonify({
        "has_results": True,
        "analyzed": analyzed,
        "scenes": scenes,
        "selected": selected,
    })


@app.route("/api/thumbnail")
def api_thumbnail():
    """Serve a photo image at the requested size.

    Uses a tiered strategy based on requested size:
    - Small (≤400px): exiftool -b -ThumbnailImage (tiny embedded JPEG)
    - Medium (≤1600px): exiftool -b -PreviewImage (camera's larger preview,
      typically 1200-1600px) or Pillow resize
    - Large (>1600px): Pillow reads the full file and resizes
    JPEGs under 5 MB with no embedded image are sent as they are.

    Query params:
      path - absolute path to the photo file (required)
      size - max dimension in pixels (default: 200, max: 2400)

    Generated thumbnails are cached on disk (thumbs.py); the ETag is the
    cache key, so an unchanged photo answers If-None-Match with 304.
    """
    filepath = request.args.get("path", "").strip()
    if not filepath:
        return jsonify({"error": "path is required"}), 400

    try:
        filepath = _sanitize_file_path(filepath)
    except ValueError:
        return jsonify({"error": "Invalid file path"}), 400
    if not os.path.isfile(filepath):
        return jsonify({"error": "File not found"}), 404

    try:
        size = int(request.args.get("size", 200))
    except (ValueError, TypeError):
        size = 200
    size = max(32, min(size, 2400))

    try:
        st = os.stat(filepath)
    except OSError:
        return jsonify({"error": "File not found"}), 404
    cache = thumbs.default_cache()
    # "u": upright (2.4); "u2": above 1600 px also turned by the JPEG's Orientation (2.9.1): older entries aren't used
    key = cache.key(filepath, st, ("%du2" if size > 1600 else "%du") % size)
    if key in request.if_none_match:
        resp = app.response_class(status=304)
        resp.set_etag(key)
        return resp

    def _send(source, mimetype):
        resp = send_file(source, mimetype=mimetype, max_age=3600, etag=False, conditional=False)
        resp.set_etag(key)
        return resp

    cached = cache.get(key)
    if cached:
        return _send(cached, "image/jpeg")

    data = _thumbnail_bytes(filepath, size)
    if data is not None:
        data = _upright_preview(filepath, data)
    if data is None:
        # JPEGs under 5 MB are served as they are (no copy in the cache; the browser turns them)
        ext = os.path.splitext(filepath)[1].lower()
        if ext in (".jpg", ".jpeg") and st.st_size < 5 * 1024 * 1024:
            return _send(filepath, "image/jpeg")
        data = _pillow_thumbnail(filepath, size)
        if size > 1600 and _long_edge(data) < 1600:
            # (a RAW Pillow can't read, or reads only as its small thumbnail: the camera's own preview is larger)
            preview = _thumbnail_bytes(filepath, 1600)
            if preview is not None and _long_edge(preview) > _long_edge(data):
                data = _upright_preview(filepath, preview)
    if data is not None:
        try:
            cache.put(key, data)
        except OSError:
            pass            # a full or read-only cache only costs speed
        return _send(io.BytesIO(data), "image/jpeg")

    # Last resort: a 1x1 transparent pixel (not cached, so the next view retries)
    return send_file(
        io.BytesIO(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01'
                    b'\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89'
                    b'\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01'
                    b'\r\n\xb4\x00\x00\x00\x00IEND\xaeB`\x82'),
        mimetype="image/png",
    )


def _thumbnail_bytes(filepath, size):
    """The camera's embedded JPEG for this size, through the exiftool service, or None.

    Grid sizes (<= 400 px) use the tiny ThumbnailImage; preview sizes
    (<= 1600 px) the larger PreviewImage most cameras embed.
    """
    tiers = []
    if size <= 400:
        tiers.append(("-ThumbnailImage", 100, 10))
    if size <= 1600:
        tiers.append(("-PreviewImage", 1000, 15))
    for tag, min_bytes, timeout in tiers:
        try:
            data = get_service().run(["-b", tag, filepath], timeout=timeout)
        except ExifToolError:
            continue
        if data and len(data) > min_bytes:
            return data
    return None


def _file_orientation(filepath):
    """A photo's EXIF Orientation (1-8) or None: from its header with Pillow (JPEG, TIFF),
    else through the exiftool service (a camera RAW Pillow can't open)."""
    try:
        from PIL import Image
        with Image.open(filepath) as img:
            value = img.getexif().get(0x0112)
        return int(value) if value is not None else 1
    except Exception:  # noqa: BLE001 - Pillow can't open most RAW files
        pass
    try:
        recs = get_service().json([filepath], ["-n", "-Orientation"], timeout=10) or [{}]
        return int(recs[0].get("Orientation") or 1)
    except (ExifToolError, TypeError, ValueError, IndexError):
        return None


def _upright_preview(filepath, data):
    """A camera's embedded preview turned as its photo is: previews carry no orientation of their
    own, so a portrait frame (Orientation 6 or 8) would show sideways. (Pillow already turns the
    TIFF-based files it decodes itself, so _pillow_thumbnail's output isn't passed here.)"""
    orientation = _file_orientation(filepath)
    if orientation not in range(2, 9):
        return data
    try:
        from PIL import Image, ImageOps
        import cull
        img = Image.open(io.BytesIO(data))
        own = img.getexif().get(0x0112)
        img = ImageOps.exif_transpose(img) if own not in (None, 1) else cull.engine.orient(img, orientation)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return buf.getvalue()
    except Exception:  # noqa: BLE001 - a preview Pillow can't read is served as it is
        return data


def _long_edge(data):
    """The longer side of JPEG bytes in pixels (0 for None or what doesn't decode)."""
    if not data:
        return 0
    try:
        from PIL import Image
        return max(Image.open(io.BytesIO(data)).size)
    except Exception:
        return 0


def _pillow_thumbnail(filepath, size):
    """Resize with Pillow (any format Pillow reads); JPEG bytes or None."""
    try:
        from PIL import Image
        with Image.open(filepath) as img:
            if img.format == "JPEG":        # (a JPEG's orientation is a tag Pillow doesn't apply by itself)
                from PIL import ImageOps
                img = ImageOps.exif_transpose(img)
            img.thumbnail((size, size))
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=85 if size > 400 else 75)
            return buf.getvalue()
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Photo Catalog (SQLite)
# ---------------------------------------------------------------------------


@app.route("/api/catalog/status")
def api_catalog_status():
    """Check if a catalog exists and return stats."""
    path = request.args.get("path", "").strip()
    if not path:
        return jsonify({"exists": False})
    try:
        path = _sanitize_dir_path(path)
    except ValueError:
        return jsonify({"exists": False})
    target, error = _resolve_directory(path)
    if error:
        return jsonify({"exists": False})

    db_path = get_catalog_path(target)
    if not catalog_exists(target):
        return jsonify({"exists": False, "path": target})

    stats = catalog_stats(db_path)
    try:
        modified = os.path.getmtime(db_path)
    except OSError:
        modified = None
    return jsonify({"exists": True, "path": target, "stats": stats, "modified": modified,
                    "paths_elsewhere": _catalog_paths_elsewhere(db_path, target)})


def _catalog_paths_elsewhere(db_path, folder):
    """Where a catalog's photos are when it isn't under ``folder`` (a moved library), else None."""
    import sqlite3
    try:
        conn = sqlite3.connect(Path(db_path).as_uri() + "?mode=ro", uri=True, timeout=2)
        try:
            paths = [r[0] for r in conn.execute("SELECT file_path FROM photos LIMIT 200")]
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    prefix = folder.rstrip("/") + "/"
    if not paths or all(p.startswith(prefix) for p in paths):
        return None
    try:
        return os.path.commonpath(paths) if len(paths) > 1 else os.path.dirname(paths[0])
    except ValueError:
        return paths[0]


@app.route("/api/catalog/subcatalogs")
def api_catalog_subcatalogs():
    """Scan for existing catalog.db files in subdirectories."""
    path = request.args.get("path", "").strip()
    if not path:
        return jsonify({"subcatalogs": []})
    try:
        path = _sanitize_dir_path(path)
    except ValueError:
        return jsonify({"subcatalogs": []})
    target, error = _resolve_directory(path)
    if error:
        return jsonify({"subcatalogs": []})

    found = []
    for root, dirs, files in os.walk(target):
        # Skip the top-level .photoshell dir
        dirs[:] = [d for d in dirs if d != ".photoshell"]
        catalog_path = os.path.join(root, ".photoshell", "catalog.db")
        if os.path.isfile(catalog_path):
            rel = os.path.relpath(root, target)
            stats = catalog_stats(catalog_path)
            found.append({
                "path": root,
                "relative": rel,
                "total_files": stats["total_files"] if stats else 0,
            })
    return jsonify({"subcatalogs": found})


@app.route("/api/catalog/build", methods=["POST"])
def api_catalog_build():
    """Start a catalog build/update job."""
    body = request.get_json(silent=True) or {}
    path = (body.get("path") or "").strip()
    mode = body.get("mode", "build")  # build | update | prune
    if not path:
        return jsonify({"error": "No path specified"}), 400
    if mode not in ("build", "update", "prune"):
        return jsonify({"error": "Invalid mode"}), 400

    try:
        path = _sanitize_dir_path(path)
    except ValueError:
        return jsonify({"error": "Invalid path"}), 400
    target, error = _resolve_directory(path, allow_prefix=False)
    if error:
        return jsonify({"error": "Directory not accessible"}), 400

    # Build options from request
    file_types = body.get("file_types", "")
    depth = body.get("depth", 0)
    file_pattern = body.get("file_pattern", "")
    folder_pattern = body.get("folder_pattern", "")

    # Build command
    cmd = ["bash", _script("catalog_build.sh"), "-m", mode, "-v"]
    if file_types:
        cmd += ["-t", file_types]
    if depth and int(depth) > 0:
        cmd += ["-D", str(depth)]
    if file_pattern:
        cmd += ["-f", file_pattern]
    if folder_pattern:
        cmd += ["-F", folder_pattern]
    exclude_dirs = body.get("exclude_dirs", [])
    if isinstance(exclude_dirs, list):
        for excl in exclude_dirs:
            if excl and isinstance(excl, str):
                cmd += ["--exclude-dir", excl]
    cmd.append(target)

    try:
        job_id = job_manager.create("catalog", ["Catalog " + mode],
                                    folder=os.path.join(target, ".photoshell", "catalog.db"),
                                    lock="exclusive", lock_scope="catalog",
                                    log="Catalog %s: %s\n" % (mode, target))
    except FolderBusy as busy:
        return _busy_response(busy)

    def _run_catalog():
        rc = _run_step(job_id, 0, cmd, target, _rejects_env(target))
        with job_manager.edit(job_id) as job:
            if job and job["status"] == "running":
                if rc in (0, PARTIAL_FAILURE_EXIT):
                    job["status"] = "done"
                    job_manager.append(job_id, "\n*** Catalog %s completed%s ***\n" % (
                        mode, " with warnings" if rc else ""))
                else:
                    job["status"] = "failed"
                    job_manager.append(job_id, "\n*** Catalog %s failed (exit %d) ***\n" % (mode, rc))

    job_manager.start_thread(job_id, _run_catalog)

    return jsonify({"job_id": job_id, "mode": mode})


@app.route("/api/catalog/discover")
def api_catalog_discover():
    """Return field metadata for structured filter UI."""
    path = request.args.get("path", "").strip()
    if not path:
        return jsonify({"error": "No path specified"}), 400
    try:
        path = _sanitize_dir_path(path)
    except ValueError:
        return jsonify({"error": "Invalid path"}), 400
    target, error = _resolve_directory(path)
    if error:
        return jsonify({"error": "Directory not accessible"}), 400

    db_path = get_catalog_path(target)
    if not os.path.isfile(db_path):
        return jsonify({"error": "No catalog found"}), 404

    result = catalog_discover(db_path)
    if result is None:
        return jsonify({"error": "Failed to read catalog"}), 500
    return jsonify(result)


@app.route("/api/catalog/lookup", methods=["POST"])
def api_catalog_lookup():
    """Look up catalog metadata for a list of file paths."""
    body = request.get_json(silent=True) or {}
    path = (body.get("path") or "").strip()
    file_paths = body.get("files", [])
    if not path or not file_paths:
        return jsonify({"results": {}})

    try:
        path = _sanitize_dir_path(path)
    except ValueError:
        return jsonify({"results": {}})
    target, error = _resolve_directory(path)
    if error:
        return jsonify({"results": {}})

    db_path = get_catalog_path(target)
    if not os.path.isfile(db_path):
        return jsonify({"results": {}})

    results = catalog_lookup_files(db_path, file_paths[:500])
    return jsonify({"results": results})


@app.route("/api/catalog/remove", methods=["POST"])
def api_catalog_remove():
    """Delete the catalog database."""
    body = request.get_json(silent=True) or {}
    path = (body.get("path") or "").strip()
    if not path:
        return jsonify({"error": "No path specified"}), 400

    try:
        path = _sanitize_dir_path(path)
    except ValueError:
        return jsonify({"error": "Invalid path"}), 400
    target, error = _resolve_directory(path, allow_prefix=False)
    if error:
        return jsonify({"error": "Directory not accessible"}), 400

    db_path = get_catalog_path(target)
    removed = catalog_remove(db_path)
    return jsonify({"ok": removed})


# ---------------------------------------------------------------------------
# Author profiles (Copyright / Creator step)
# ---------------------------------------------------------------------------

AUTHORS_DIR = os.path.join(PHOTOSHELL_DIR, "authors")


@app.route("/api/author_profiles")
def api_author_profiles():
    """List all saved author profiles."""
    if not os.path.isdir(AUTHORS_DIR):
        return jsonify({"profiles": []})

    profiles = []
    for fname in sorted(os.listdir(AUTHORS_DIR)):
        if not fname.endswith(".json"):
            continue
        filepath = os.path.join(AUTHORS_DIR, fname)
        try:
            with open(filepath, "r") as f:
                data = json.loads(f.read())
            data["_filename"] = fname
            profiles.append(data)
        except Exception:
            continue
    return jsonify({"profiles": profiles})


@app.route("/api/author_profiles/save", methods=["POST"])
def api_author_profiles_save():
    """Save or update an author profile."""
    body = request.get_json(force=True) or {}
    profile_name = (body.get("profile_name") or "").strip()
    if not profile_name:
        return jsonify({"error": "Profile name is required"}), 400

    # Sanitize filename
    safe_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', profile_name)
    if not safe_name:
        return jsonify({"error": "Invalid profile name"}), 400

    os.makedirs(AUTHORS_DIR, exist_ok=True)
    filepath = os.path.join(AUTHORS_DIR, safe_name + ".json")

    profile = {
        "profile_name": profile_name,
        "author": (body.get("author") or "").strip(),
        "copyright": (body.get("copyright") or "").strip(),
        "email": (body.get("email") or "").strip(),
        "website": (body.get("website") or "").strip(),
        "credit": (body.get("credit") or "").strip(),
        "source": (body.get("source") or "").strip(),
    }

    with open(filepath, "w") as f:
        f.write(json.dumps(profile, indent=2))

    return jsonify({"ok": True, "filename": safe_name + ".json"})


@app.route("/api/author_profiles/<name>", methods=["DELETE"])
def api_author_profiles_delete(name):
    """Delete an author profile."""
    safe_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', name)
    filepath = os.path.join(AUTHORS_DIR, safe_name + ".json")
    if not os.path.isfile(filepath):
        return jsonify({"error": "Profile not found"}), 404
    os.remove(filepath)
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Photofolders config API
# ---------------------------------------------------------------------------


def _parse_photofolders_config(config_path):
    """Parse a photofolders.config.sh file into structured JSON."""
    if not os.path.isfile(config_path):
        return None

    result = {"categories": [], "processed_subfolders": ""}
    cat_ids = ""

    with open(config_path, "r") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            # Parse VAR='value', VAR="value" or VAR=value (shell quoting)
            m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)=(.*)$', line)
            if not m:
                continue
            var, rhs = m.group(1), m.group(2).strip()
            try:
                parts = shlex.split(rhs)
                val = parts[0] if parts else ""
            except ValueError:
                val = rhs.strip('"')

            if var == "CFG_CATEGORY_IDS":
                cat_ids = val
            elif var == "CFG_PROCESSED_SUBFOLDERS":
                result["processed_subfolders"] = val
            elif var.startswith("CFG_CATEGORY_PATH_"):
                cid = var[len("CFG_CATEGORY_PATH_"):]
                cat = next((c for c in result["categories"] if c["id"] == cid), None)
                if not cat:
                    cat = {"id": cid, "path": "", "equipment": "", "subfolders": ""}
                    result["categories"].append(cat)
                cat["path"] = val
            elif var.startswith("CFG_CATEGORY_EQUIPMENT_"):
                cid = var[len("CFG_CATEGORY_EQUIPMENT_"):]
                cat = next((c for c in result["categories"] if c["id"] == cid), None)
                if not cat:
                    cat = {"id": cid, "path": "", "equipment": "", "subfolders": ""}
                    result["categories"].append(cat)
                cat["equipment"] = val
            elif var.startswith("CFG_CATEGORY_SUBFOLDERS_"):
                cid = var[len("CFG_CATEGORY_SUBFOLDERS_"):]
                cat = next((c for c in result["categories"] if c["id"] == cid), None)
                if not cat:
                    cat = {"id": cid, "path": "", "equipment": "", "subfolders": ""}
                    result["categories"].append(cat)
                cat["subfolders"] = val

    # Preserve order from CFG_CATEGORY_IDS
    if cat_ids:
        id_order = [x.strip() for x in cat_ids.split(";") if x.strip()]
        ordered = []
        for cid in id_order:
            cat = next((c for c in result["categories"] if c["id"] == cid), None)
            if cat:
                ordered.append(cat)
        # Append any categories not in the id list
        for cat in result["categories"]:
            if cat not in ordered:
                ordered.append(cat)
        result["categories"] = ordered

    return result


_CATEGORY_ID_RE = re.compile(r"^[A-Za-z0-9_]+$")


def _write_photofolders_config(config_path, data):
    """Write structured JSON back to a photofolders.config.sh file."""
    lines = [
        "# shellcheck shell=bash disable=SC2034  # sourced config: photofolders.sh reads these",
        "# PhotoShell folder template configuration (Bash)",
        "# ---------------------------------------------------------------------------",
        "# List delimiter is semicolon (;)",
        "#",
        "# Required variables:",
        "#   CFG_CATEGORY_IDS",
        "#   CFG_CATEGORY_PATH_<id>",
        "#   CFG_CATEGORY_EQUIPMENT_<id>",
        "#   CFG_CATEGORY_SUBFOLDERS_<id>",
        "#   CFG_PROCESSED_SUBFOLDERS",
        "# ---------------------------------------------------------------------------",
        "",
        "# 1) Equipment categories",
    ]

    categories = data.get("categories", [])
    for cat in categories:
        if not _CATEGORY_ID_RE.fullmatch(str(cat.get("id", ""))):
            raise ValueError("Invalid category id: %r" % cat.get("id"))
    q = lambda v: shlex.quote(str(v))  # noqa: E731 - values are sourced by bash
    cat_ids = ";".join(c["id"] for c in categories)
    lines.append("CFG_CATEGORY_IDS=%s" % q(cat_ids))
    lines.append("")

    for i, cat in enumerate(categories):
        lines.append("# %d) %s" % (i + 2, cat["id"]))
        lines.append("CFG_CATEGORY_PATH_%s=%s" % (cat["id"], q(cat.get("path", cat["id"]))))
        lines.append("CFG_CATEGORY_EQUIPMENT_%s=%s" % (cat["id"], q(cat.get("equipment", ""))))
        lines.append("CFG_CATEGORY_SUBFOLDERS_%s=%s" % (cat["id"], q(cat.get("subfolders", ""))))
        lines.append("")

    lines.append("# Standardized processed output folders")
    lines.append("CFG_PROCESSED_SUBFOLDERS=%s" % q(data.get("processed_subfolders", "")))

    os.makedirs(os.path.dirname(config_path), exist_ok=True)
    with open(config_path, "w") as f:
        f.write("\n".join(lines) + "\n")


@app.route("/api/photofolders/config")
def api_photofolders_config():
    """Read the photofolders config file and return structured JSON."""
    config_path = request.args.get("path", "").strip()
    if not config_path:
        config_path = os.path.join(SCRIPTS_DIR, "photofolders.config.sh")

    data = _parse_photofolders_config(config_path)
    if data is None:
        return jsonify({"error": "Config file not found: %s" % config_path}), 404
    data["config_path"] = config_path
    return jsonify(data)


@app.route("/api/photofolders/config/save", methods=["POST"])
def api_photofolders_config_save():
    """Save equipment customization to a config file."""
    body = request.get_json(force=True) or {}
    config_path = (body.get("config_path") or "").strip()
    if not config_path:
        return jsonify({"error": "No config path specified"}), 400

    # Only allow writing inside the scripts directory or .photoshell
    scripts_abs = os.path.realpath(SCRIPTS_DIR)
    config_abs = os.path.realpath(config_path)
    if not (config_abs.startswith(scripts_abs) or "/.photoshell/" in config_abs
            or "\\.photoshell\\" in config_abs):
        return jsonify({"error": "Config path must be inside scripts/ or .photoshell/"}), 400
    if not config_abs.endswith(".config.sh"):
        return jsonify({"error": "Config file name must end with .config.sh"}), 400

    try:
        _write_photofolders_config(config_path, body)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        logger.warning("Failed to write photofolders config: %s", exc)
        return jsonify({"error": "Failed to write config: %s" % str(exc)}), 500

    return jsonify({"ok": True, "config_path": config_path})


# ---------------------------------------------------------------------------
# AI Search — semantic metadata search via Ollama
# ---------------------------------------------------------------------------

@app.route("/api/ai_search", methods=["POST"])
def api_ai_search():
    """AI search over the library catalog's text: the LLM turns the free-form
    query into keywords and synonyms, and the catalog's photos are ranked by
    how many of them their text mentions.

    Accepts: {query, model, prompt_id, prompt_text, scope ("folder" |
    "library"), folder, library, in (folder limits), this_level}.
    Returns /api/query-style items ranked by relevance, with the keywords.
    """
    import urllib.request

    body = request.get_json(force=True) or {}
    query = (body.get("query") or "").strip()
    model = (body.get("model") or "").strip()
    prompt_id = body.get("prompt_id")
    prompt_text = (body.get("prompt_text") or "").strip()

    scope = body.get("scope")
    if not query:
        return jsonify({"error": "No search query"}), 400
    # Settings › AI › "AI search uses": a cloud model there wins (only the query is sent)
    cloud_model = user_settings.load().get("ai_search_model") or ""
    if cloud_model and not _model_has_key(cloud_model):
        cloud_model = ""                         # (its key was removed: the local model, as Settings shows)
    cloud_model = cloud_model or (model if _is_cloud_model(model) else "")
    if cloud_model:
        model = cloud_model
    if not model:
        return jsonify({"error": "No model specified"}), 400

    if scope not in ("folder", "library"):
        return jsonify({"error": "scope must be folder or library"}), 400
    in_terms = body.get("in") or []
    if not isinstance(in_terms, list) or not all(isinstance(t, str) for t in in_terms):
        return jsonify({"error": "in must be a list of folder names"}), 400
    library, error = _folder_param(body.get("library"), "library")
    folder, error2 = _folder_param(body.get("folder"), "folder")
    if error or error2:
        return jsonify({"error": error or error2}), 400
    if (scope == "library" and not library) or (scope == "folder" and not folder):
        return jsonify({"error": "Choose the %s first" % scope}), 400

    # ---- Phase 1: LLM generates search keywords ----

    if not prompt_text:
        prompts_file = PROMPTS_FILES.get("ai_search", "")
        file_prompts = _parse_prompts_file(prompts_file)
        if prompt_id is not None:
            pid = int(prompt_id)
            if pid == 0:
                prompt_text = BUILTIN_PROMPTS.get("ai_search", "")
            else:
                match = [p for p in file_prompts if p["id"] == pid]
                prompt_text = match[0]["text"] if match else BUILTIN_PROMPTS.get("ai_search", "")
        else:
            prompt_text = BUILTIN_PROMPTS.get("ai_search", "")

    full_prompt = "%s\n\nUser is searching for: %s" % (prompt_text, query)

    if cloud_model:
        raw_response, problem = _ai_search_cloud(cloud_model, full_prompt)
        if problem:
            return jsonify({"error": problem[0]}), problem[1]
    else:
        raw_response, problem = _ai_search_local(model, full_prompt)
        if problem:
            return jsonify({"error": problem[0]}), problem[1]
    return _ai_search_finish(raw_response, query, model, scope, library, folder, in_terms, body)


def _ai_search_cloud(model_id, full_prompt):
    """AI search's keywords from a cloud model: (text, None) or (None, (error, status))."""
    lib = ai_keys.cloud_lib()
    try:
        provider = lib.parse_id(model_id)[0]
    except ValueError:
        return None, ("Unknown cloud model: %s" % model_id, 400)
    key = ai_keys.get(provider)
    if not key:
        label = (lib.MODELS.get(model_id) or {}).get("label", model_id)
        return None, ("Add a %s key in Settings \u203a AI to search with %s" % (lib.PROVIDER_LABELS[provider], label),
                      400)
    try:
        return lib.ask(model_id, key, [], full_prompt, max_tokens=600, purpose="text")["text"], None
    except lib.CloudError as exc:
        logger.warning("AI search keyword generation failed: %s", exc)
        return None, ("The cloud model didn't answer: %s" % exc, 502)


def _ai_search_local(model, full_prompt):
    """AI search's keywords from the local Ollama model: (text, None) or (None, (error, status))."""
    import urllib.request
    payload = json.dumps({
        "model": model,
        "prompt": full_prompt,
        "stream": False,
        "options": {"temperature": 0.3},
    }).encode("utf-8")

    try:
        req = urllib.request.Request(
            OLLAMA_BASE_URL + "/api/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        resp = urllib.request.urlopen(req, timeout=60)
        resp_data = json.loads(resp.read().decode("utf-8"))
        return resp_data.get("response", ""), None
    except Exception as exc:
        logger.warning("AI search keyword generation failed: %s", exc)
        return None, ("Ollama request failed: %s" % str(exc), 502)


def _ai_search_finish(raw_response, query, model, scope, library, folder, in_terms, body):
    """AI search's keywords parsed from the model's answer, and the catalog's photos ranked by them."""
    # Parse keywords from LLM response
    text = raw_response.strip()
    # Strip markdown fences
    if text.startswith("```"):
        lines = text.split("\n")
        lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    keywords = []
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            keywords = [str(k).strip().lower() for k in parsed if str(k).strip()]
    except (json.JSONDecodeError, ValueError):
        arr_match = re.search(r'\[.*?\]', text, re.DOTALL)
        if arr_match:
            try:
                parsed = json.loads(arr_match.group())
                if isinstance(parsed, list):
                    keywords = [str(k).strip().lower() for k in parsed if str(k).strip()]
            except (json.JSONDecodeError, ValueError):
                pass

    # Always include the original query terms as keywords too
    for word in query.lower().split():
        w = word.strip(".,!?;:'\"")
        if len(w) >= 2 and w not in keywords:
            keywords.append(w)

    if not keywords:
        return jsonify({"error": "Could not generate search keywords from query",
                        "raw_response": raw_response[:500]}), 400

    logger.info("AI search: query=%r, generated %d keywords: %s",
                query, len(keywords), keywords[:20])

    return jsonify(search.ai_search(keywords, scope, folder=folder, library=library, in_terms=in_terms,
                                    this_level=bool(body.get("this_level")), include_originals=body.get("include_originals") is True))


@app.route("/api/stock_compliance_results")
def api_stock_compliance_results():
    """Return stock compliance check results for a directory."""
    path = request.args.get("path", "").strip()
    if not path:
        return jsonify({"has_results": False})
    try:
        path = _sanitize_dir_path(path)
    except ValueError:
        return jsonify({"has_results": False})
    target, error = _resolve_directory(path)
    if error:
        return jsonify({"has_results": False})

    results_path = os.path.join(target, ".photoshell", "stock_compliance_results.json")
    if not os.path.isfile(results_path):
        return jsonify({"has_results": False})

    try:
        with open(results_path, "r") as f:
            data = json.loads(f.read())
        data["has_results"] = True
        return jsonify(data)
    except Exception:
        return jsonify({"has_results": False})


@app.route("/api/download")
def api_download():
    """Serve the original photo file for download."""
    path = request.args.get("path", "").strip()
    if not path:
        return jsonify({"error": "No path specified"}), 400
    try:
        filepath = _sanitize_file_path(path)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not os.path.isfile(filepath):
        return jsonify({"error": "File not found"}), 404
    return send_file(filepath, as_attachment=True)


@app.route("/api/discover_text_fields")
def api_discover_text_fields():
    """Sample photos and report which text metadata fields have data."""
    path = request.args.get("path", "").strip()
    if not path:
        return jsonify({"error": "No path specified"}), 400
    try:
        path = _sanitize_dir_path(path)
    except ValueError:
        return jsonify({"error": "Invalid path"}), 400
    target, error = _resolve_directory(path)
    if error:
        return jsonify({"error": "Directory not accessible"}), 400

    # Sample up to 30 files
    from functions.advisory_checks import _list_photo_files, _run_exiftool_json
    files = _list_photo_files(target, limit=30)
    if not files:
        return jsonify({"error": "No photo files found"}), 400

    text_tags = [
        "-IPTC:Keywords", "-IPTC:Caption-Abstract", "-IPTC:Headline",
        "-EXIF:ImageDescription", "-EXIF:UserComment",
        "-IPTC:CopyrightNotice", "-IPTC:Credit", "-IPTC:Source",
        "-IPTC:City", "-IPTC:Province-State", "-IPTC:Country-PrimaryLocationName",
        "-XMP-dc:Description", "-XMP-dc:Title", "-XMP-dc:Subject",
        "-XMP-dc:Rights", "-XMP-dc:Creator",
        "-XMP-iptcCore:AltTextAccessibility", "-XMP-iptcCore:Location",
        "-XMP-iptcCore:CreatorWorkEmail", "-XMP-iptcCore:CreatorWorkURL",
    ]
    data = _run_exiftool_json(files, text_tags)
    if not data:
        return jsonify({"fields": [], "sampled": 0})

    # Map: (exiftool JSON key, script field name, display label)
    field_map = [
        ("Keywords", "Keywords", "Keywords"),
        ("Caption-Abstract", "Caption-Abstract", "Caption-Abstract"),
        ("Headline", "Headline", "Headline"),
        ("ImageDescription", "ImageDescription", "ImageDescription"),
        ("UserComment", "UserComment", "UserComment"),
        ("CopyrightNotice", "Copyright", "Copyright"),
        ("Credit", "Credit", "Credit"),
        ("Source", "Source", "Source"),
        ("City", "City", "City"),
        ("Province-State", "Province-State", "Province-State"),
        ("Country-PrimaryLocationName", "Country-PrimaryLocationName", "Country"),
        ("Description", "XMP-dc:Description", "XMP Description"),
        ("Title", "XMP-dc:Title", "XMP Title"),
        ("Subject", "XMP-dc:Subject", "XMP Subject/Keywords"),
        ("Rights", "XMP-dc:Rights", "XMP Rights"),
        ("Creator", "XMP-dc:Creator", "XMP Creator"),
        ("AltTextAccessibility", "XMP-iptcCore:AltTextAccessibility", "Alt Text"),
        ("Location", "XMP-iptcCore:Location", "XMP Location"),
        ("CreatorWorkEmail", "XMP-iptcCore:CreatorWorkEmail", "Creator Email"),
        ("CreatorWorkURL", "XMP-iptcCore:CreatorWorkURL", "Creator URL"),
    ]

    counts = {}
    for json_key, _, _ in field_map:
        counts[json_key] = 0

    for rec in data:
        for json_key, _, _ in field_map:
            val = rec.get(json_key)
            if val:
                if isinstance(val, list) and len(val) > 0:
                    counts[json_key] += 1
                elif isinstance(val, str) and val.strip():
                    counts[json_key] += 1

    sampled = len(data)
    fields = []
    for json_key, tag_name, label in field_map:
        fields.append({
            "name": tag_name,
            "label": label,
            "count": counts[json_key],
            "pct": round(counts[json_key] * 100 / sampled) if sampled > 0 else 0,
        })

    return jsonify({"fields": fields, "sampled": sampled})


def _backup_common_validate(body):
    """Validate + normalize shared backup request fields. Returns
    (target, recursive, compress, jobs_param, force, no_wrap) or raises ValueError."""
    path = (body.get("path") or "").strip()
    if not path:
        raise ValueError("No path specified")
    recursive = bool(body.get("recursive", True))
    compress = (body.get("compress") or "none").strip().lower()
    jobs_param = str(body.get("jobs") or "auto").strip() or "auto"
    force = bool(body.get("force", False))
    no_wrap = bool(body.get("no_wrap", False))

    if compress not in ("none", "gzip", "pigz", "zstd"):
        raise ValueError("compress must be one of: none, gzip, pigz, zstd")
    if jobs_param != "auto" and (not jobs_param.isdigit() or int(jobs_param) < 1):
        raise ValueError("jobs must be a positive integer or 'auto'")

    path = _sanitize_dir_path(path)  # raises ValueError
    target, error = _resolve_directory(path, allow_prefix=False)
    if error:
        raise ValueError("Directory not accessible")
    return target, recursive, compress, jobs_param, force, no_wrap


@app.route("/api/backup/preflight", methods=["POST"])
def api_backup_preflight():
    """Pre-flight check: returns size, available, status (ok/tight/insufficient),
    filesystem info, and a network-mount warning. UI calls this before kicking
    off /api/quick_backup so it can show a confirm modal or refuse outright."""
    body = request.get_json(silent=True) or {}
    try:
        target, recursive, compress, jobs_param, _force, no_wrap = _backup_common_validate(body)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    cmd = ["bash", _script("backup_folder.sh"),
           "--source", target, "--dest", target,
           "--jobs", jobs_param, "--compress", compress,
           "--preflight-json"]
    if recursive:
        cmd.append("--recursive")
    if no_wrap:
        cmd.append("--no-wrap")

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        return jsonify({"error": "Preflight timed out"}), 500
    if result.returncode != 0:
        return jsonify({"error": "Preflight failed", "stderr": result.stderr[-1000:]}), 500
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return jsonify({"error": "Invalid preflight output", "raw": result.stdout[:500]}), 500
    return jsonify(data)


@app.route("/api/quick_backup", methods=["POST"])
def api_quick_backup():
    """Create a backup archive of the photo directory.

    Uses backup_folder.sh with --jobs auto for parallel multi-part backup.
    Multi-part mode produces backup_TIMESTAMP_FOLDER.partNN.<ext> files
    written concurrently, then concatenates them into a single bundle with
    a companion README (unless --no-wrap is passed).

    The bash script's SIGTERM trap ensures that cancelling (via /api/cancel)
    kills every tar worker and removes all partial archives — the Flask
    layer only needs to os.killpg() the process group.

    Request fields:
        path         target folder (required)
        recursive    include subdirectories (default True)
        compress     none|gzip|pigz|zstd (default none)
        jobs         "auto" or positive integer (default auto)
        force        proceed despite "tight" preflight status (default False)
        no_wrap      skip bundle + README, keep loose .partNN files (default False)
    """
    body = request.get_json(silent=True) or {}
    try:
        target, recursive, compress, jobs_param, force, no_wrap = _backup_common_validate(body)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    folder_name = os.path.basename(target)
    timestamp = time.strftime("%Y%m%d-%H%M%S")

    # The script's naming: backup_TIMESTAMP_FOLDER[.partNN].<ext>
    ext = {"none": "tar", "gzip": "tar.gz", "pigz": "tar.gz", "zstd": "tar.zst"}[compress]
    archive_basename = "backup_%s_%s" % (timestamp, folder_name)
    # Prefix used to find every part file for cancel cleanup / final report.
    archive_prefix = os.path.join(target, archive_basename)

    cmd = ["bash", _script("backup_folder.sh"),
           "--source", target, "--dest", target,
           "--jobs", jobs_param, "--compress", compress]
    if recursive:
        cmd.append("--recursive")
    if force:
        cmd.append("--force")
    if no_wrap:
        cmd.append("--no-wrap")

    job_id = str(uuid.uuid4())[:8]
    compress_label = {
        "none": "none (tar only)",
        "gzip": "gzip (single-threaded)",
        "pigz": "pigz -0 (parallel, store)",
        "zstd": "zstd -1 (parallel, light)",
    }[compress]
    try:
        job_manager.create("backup", ["Backup"], folder=target, lock="shared", job_id=job_id,
                           log="Creating backup: %s.[.partNN].%s\nWorkers: %s\nCompression: %s\n"
                               % (archive_basename, ext, jobs_param, compress_label),
                           archive_prefix=archive_prefix, archive_ext=ext)
    except FolderBusy as busy:
        return _busy_response(busy)

    # Multi-part mode produces a subdirectory ${target}/${archive_basename}/
    # containing partNN.<ext> files + README.txt. Single-file mode (jobs=1)
    # still produces a flat ${archive_basename}.<ext> in target.
    output_dir = archive_prefix  # ${target}/${archive_basename}/
    single_file = archive_prefix + "." + ext

    def _run_backup():
        rc = _run_step(job_id, 0, cmd, target)
        with job_manager.edit(job_id) as job:
            if not job:
                return
            if job["status"] == "cancelled":
                # The bash signal trap should have removed partials already.
                # Sweep anything left in case the trap didn't fire cleanly.
                cleaned = False
                if os.path.isdir(output_dir):
                    try:
                        shutil.rmtree(output_dir); cleaned = True
                    except OSError:
                        pass
                if os.path.isfile(single_file):
                    try:
                        os.remove(single_file); cleaned = True
                    except OSError:
                        pass
                job_manager.append(job_id, "\nCancelled — leftover files removed\n" if cleaned
                                   else "\nCancelled — partial files cleaned up by script\n")
            elif rc == 2:
                job["status"] = "failed"
                job_manager.append(job_id, "\nRefused: insufficient disk space at destination\n")
            elif rc == 3:
                job["status"] = "failed"
                job_manager.append(job_id, "\nRefused: destination too tight for safety (pass force=true to override)\n")
            elif job["status"] == "running":
                if os.path.isdir(output_dir):
                    parts = glob.glob(os.path.join(output_dir, "part*." + ext))
                    total = sum(os.path.getsize(p) for p in parts)
                    job_manager.append(job_id, "\nBackup folder: %s (%d parts, %.1f MB)\n"
                                       % (os.path.basename(output_dir), len(parts),
                                          total / (1024 * 1024)))
                    job["status"] = "done"
                elif os.path.isfile(single_file):
                    size_mb = os.path.getsize(single_file) / (1024 * 1024)
                    job_manager.append(job_id, "\nBackup file: %s (%.1f MB)\n"
                                       % (os.path.basename(single_file), size_mb))
                    job["status"] = "done"
                else:
                    job_manager.append(job_id, "\nBackup may have failed — no archive found\n")
                    job["status"] = "failed"

    job_manager.start_thread(job_id, _run_backup)

    # Multi-part mode returns the subdirectory name; single-file mode returns
    # the flat .tar/.tar.gz filename.
    is_multi = jobs_param != "1"
    return jsonify({
        "job_id": job_id,
        "archive": archive_basename + ("/" if is_multi else "." + ext),
        "compression": compress_label,
        "workers": jobs_param,
    })


METADATA_GROUPS = ["Camera", "Exposure", "GPS", "IPTC", "XMP", "File", "Other"]
_BINARY = re.compile(r"^\(Binary data (\d+) bytes")


def _metadata_group(family1):
    """The viewer's group for an exiftool family-1 group name."""
    if family1 in ("IFD0", "IFD1"):
        return "Camera"
    if family1 in ("ExifIFD", "InteropIFD", "SubIFD"):
        return "Exposure"
    if family1 == "GPS":
        return "GPS"
    if family1 == "IPTC":
        return "IPTC"
    if family1.startswith("XMP"):
        return "XMP"
    if family1 in ("File", "System"):
        return "File"
    return "Other"


def _grouped_metadata(record):
    """{groups: [{name, rows: [{tag, label, value}]}], rating} from a -G1 -a record."""
    groups = {name: [] for name in METADATA_GROUPS}
    rating = None
    for tag, value in record.items():
        family1, _, name = tag.rpartition(":")
        if isinstance(value, str):
            m = _BINARY.match(value)
            if m:
                value = "(binary, %s bytes)" % m.group(1)
        groups[_metadata_group(family1)].append({"tag": tag, "label": name, "value": value})
        if tag == "XMP-xmp:Rating":
            rating = listing._rating(value)
    return {"groups": [{"name": n, "rows": rows} for n, rows in groups.items() if rows], "rating": rating}


def _pick_of(filepath):
    """The photo's pick from the ``library`` argument's catalog (None without one)."""
    library, error = _folder_param(request.args.get("library"), "library")
    if error or not library:
        return None
    found = picks.get(library, [filepath])
    return None if found is None else found.get(filepath, False)


@app.route("/api/file_metadata")
def api_file_metadata():
    """Return full EXIF or IPTC metadata for a single file, (group=summary)
    the handful of fields the inspector shows (GPS as signed numbers), or
    (group=all) every tag grouped for the viewer."""
    path = request.args.get("path", "").strip()
    group = request.args.get("group", "exif").lower()  # "exif", "iptc", "summary" or "all"
    if not path:
        return jsonify({"error": "No path specified"}), 400

    try:
        filepath = _sanitize_file_path(path)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    if not os.path.isfile(filepath):
        return jsonify({"error": "File not found"}), 404

    if group == "summary":
        args = ["-Model", "-LensModel", "-FocalLength", "-FNumber", "-ExposureTime", "-ISO",
                "-DateTimeOriginal", "-IPTC:Headline", "-IPTC:Caption-Abstract", "-IPTC:Keywords",
                "-IPTC:City", "-IPTC:Province-State", "-IPTC:Country-PrimaryLocationName",
                "-Composite:GPSLatitude#", "-Composite:GPSLongitude#", "-ImageSize", "-FileSize",
                "-XMP-xmp:Rating#"]
    elif group == "all":
        args = ["-G1", "-a", "--ExifTool:all"]
    elif group == "iptc":
        args = ["-G", "-IPTC:all"]
    else:
        args = ["-G", "-EXIF:all"]

    try:
        import sidecars
        data = get_service().json([filepath], args, timeout=15)
        record = data[0] if data and isinstance(data, list) else {}
        record.pop("SourceFile", None)
        side = sidecars.sidecar_of(filepath)
        if group == "all":
            out = _grouped_metadata(record)
            if side:
                # the sidecar's own tags, and its rating wins
                side_data = get_service().json([side], ["-G1", "-a", "--ExifTool:all", "--System:all", "--File:all"],
                                               timeout=15)
                side_record = side_data[0] if side_data else {}
                side_record.pop("SourceFile", None)
                rows = [{"tag": t, "label": t.rpartition(":")[2], "value": v} for t, v in side_record.items()]
                out["groups"].append({"name": "Sidecar", "file": os.path.basename(side), "rows": rows})
                if "XMP-xmp:Rating" in side_record:
                    out["rating"] = listing._rating(side_record["XMP-xmp:Rating"])
            return jsonify(dict(out, pick=_pick_of(filepath)))
        if group == "summary":
            side_record = sidecars.read([filepath]).get(filepath, {}) if side else {}
            if side:
                record = sidecars.overlay(record, side_record)
            # Protect RAW originals' read rule: a field hidden in PhotoShell isn't shown
            record = sidecars.resolve({filepath: record}, {filepath: side_record})[filepath]
            hidden, conflicts = record.pop("_hidden", []), record.pop("_conflicts", [])
            return jsonify({"group": group, "metadata": record, "pick": _pick_of(filepath),
                            "sidecar": os.path.basename(side) if side else None,
                            "hidden": hidden, "conflicts": conflicts})
        return jsonify({"group": group, "metadata": record})
    except ExifToolError as exc:
        if "timed out" in str(exc):
            return jsonify({"error": "Metadata extraction timed out"}), 504
        return jsonify({"error": "exiftool failed"}), 500
    except Exception as exc:
        logger.error("File metadata failed: %s", exc)
        return jsonify({"error": "An error occurred"}), 500


@app.route("/api/search_meta", methods=["POST"])
def api_search_meta():
    """Return metadata (UserComment, Caption, Keywords) for a list of files.

    Expects JSON: {"files": ["/path/to/file1.jpg", ...]}
    Returns: {"results": [{"file": ..., "comment": ..., "caption": ..., "keywords": ...}, ...]}
    """
    data = request.get_json(force=True)
    raw_files = data.get("files", [])
    if not raw_files:
        return jsonify({"results": []})

    # Sanitize and normalize paths; skip any that fail validation
    files = []
    for f in raw_files[:200]:
        try:
            files.append(_sanitize_path(f))
        except ValueError:
            continue

    try:
        # The service passes each argument on its own argfile line, so a
        # user-supplied path can't be read as an option; paths are absolute.
        exif_data = get_service().json(
            files,
            ["-charset", "exif=UTF8", "-charset", "iptc=UTF8",
             "-UserComment", "-IPTC:Caption-Abstract", "-IPTC:Keywords",
             "-IPTC:Headline", "-EXIF:ImageDescription", "-FileName"],
            timeout=60)
        if not exif_data:
            return jsonify({"results": []})
    except Exception as exc:
        logger.error("search_meta exiftool failed: %s", exc)
        return jsonify({"results": []})

    import sidecars
    overlaid = sidecars.with_sidecars({rec.get("SourceFile", ""): rec for rec in exif_data})   # a RAW's sidecar wins
    results = []
    for rec in overlaid.values():
        src = rec.get("SourceFile", "")
        comment = rec.get("UserComment") or ""
        caption = rec.get("Caption-Abstract") or ""
        keywords = rec.get("Keywords") or ""
        if isinstance(keywords, list):
            # exiftool returns numeric-looking keywords (e.g. 2017) as numbers
            keywords = ", ".join(str(k) for k in keywords)
        elif not isinstance(keywords, str):
            keywords = str(keywords)
        # Clean binary markers
        if isinstance(comment, str):
            comment = comment.strip()
        if isinstance(caption, str):
            caption = caption.strip()

        headline = rec.get("Headline") or ""
        description = rec.get("ImageDescription") or ""
        if isinstance(headline, str):
            headline = headline.strip()
        if isinstance(description, str):
            description = description.strip()

        results.append({
            "file": src,
            "filename": rec.get("FileName", os.path.basename(src)),
            "comment": comment,
            "caption": caption,
            "keywords": keywords,
            "headline": headline,
            "description": description,
        })

    return jsonify({"results": results})


@app.route("/api/preflight", methods=["POST"])
def api_preflight():
    """Check that all required external tools are available for enabled steps."""
    logger.info("POST /api/preflight")
    data = request.get_json(force=True)
    enabled = [k for k in DEFAULT_STEP_ORDER if data.get(k)]
    if not enabled:
        return jsonify({"ok": True, "tools": {}, "missing": []})
    cloud = {k for k, prefix in ANNOTATE_PREFIXES.items() if _is_cloud_model(data.get(prefix + "_model"))}
    return jsonify(run_preflight(enabled, cloud))


@app.route("/api/advisory", methods=["POST"])
def api_advisory():
    """Run advisory checks on the photo directory for the enabled steps.

    Returns a list of advisory objects with keys: key, level, icon, title,
    detail.  These are informational -- they do not block execution.
    """
    logger.info("POST /api/advisory")
    data = request.get_json(force=True)
    photo_dir = data.get("photo_dir", "").strip()
    if not photo_dir:
        return jsonify([])

    # Resolve partial paths the same way the browser does
    target, error = _resolve_directory(photo_dir)
    if error:
        return jsonify([])

    enabled = [k for k in DEFAULT_STEP_ORDER if data.get(k)]
    advisories = run_advisory_checks(target, enabled)
    return jsonify(advisories)


def _parse_ticked_files(data, folders):
    """``data["files"]`` as {realpath(folder): [canonical file, ...]} or None; ValueError if invalid.

    Each key must be one of ``folders`` (the run's photo folder, or a project's
    subfolders) and each file must lie inside its folder.
    """
    raw = data.get("files")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("files must map folders to lists of photos")
    allowed = {os.path.realpath(f): f for f in folders}
    out = {}
    for folder, paths in raw.items():
        real_folder = os.path.realpath(_normalize_browser_path(str(folder)))
        if real_folder not in allowed or not isinstance(paths, list):
            raise ValueError("files lists a folder that is not part of this run: %s" % folder)
        checked = []
        for path in paths:
            if not isinstance(path, str) or "\n" in path or "\r" in path or not path:
                raise ValueError("invalid file name in files")
            canonical = run_recorder.canonical(_normalize_browser_path(path))
            if not canonical.startswith(real_folder + os.sep):
                raise ValueError("file is outside its folder: %s" % path)
            checked.append(canonical)
        out[real_folder] = checked
    return out


def _write_file_list(files, run=None):
    """Write a --files-from list (into the run's folder when there is a record)."""
    if run is not None:
        path = os.path.join(runs.run_dir(run), "files.txt")
    else:
        fd, path = tempfile.mkstemp(prefix="photoshell-files-", suffix=".txt")
        os.close(fd)
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as fh:
        fh.write("".join(f + "\n" for f in files))
    return path


def _with_file_list(steps, list_path):
    """Steps that take a file list get ``--files-from list_path``; the others run as built."""
    return [dict(s, cmd=s["cmd"] + ["--files-from", list_path]) if s.get("takes_files") else s
            for s in steps]


def _write_values_file(values, run=None):
    """Write an edit's per-photo values as --values-from JSON lines (into the
    run's folder when there is a record, so it stays with the run)."""
    if run is not None:
        path = os.path.join(runs.run_dir(run), "values.jsonl")
    else:
        fd, path = tempfile.mkstemp(prefix="photoshell-values-", suffix=".jsonl")
        os.close(fd)
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as fh:
        for entry in values:
            line = dict(entry["fields"], file=run_recorder.canonical(_normalize_browser_path(entry["file"])))
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")
    return path


def _with_values_file(steps, path):
    """The Edit metadata step of an ``edit_values`` request gets ``--values-from path``."""
    return [dict(s, cmd=s["cmd"] + ["--values-from", path]) if s.get("takes_values") else s for s in steps]


def _move_request_error(data, photo_dir):
    """Why a Move rejects request is invalid, or None. Each shot of ``move_shots``
    is a list of its files, inside ``photo_dir``, no file twice; they become the
    run's ``files`` (what it records and may touch)."""
    shots = data.get("move_shots")
    if not isinstance(shots, list) or not shots:
        return "move_shots must list the shots to move"
    if not photo_dir:
        return "photo_dir is required"
    root = os.path.realpath(photo_dir)
    seen, clean = set(), []
    for shot in shots:
        if not isinstance(shot, list) or not shot or not all(
                isinstance(p, str) and p and not any(c in p for c in "\n\r\t") for p in shot):
            return "each shot of move_shots is a list of its files"
        files = []
        for path in shot:
            canonical = run_recorder.canonical(_normalize_browser_path(path))
            if not canonical.startswith(root + os.sep):
                return "%s is outside %s" % (path, photo_dir)
            if canonical in seen:
                return "move_shots lists %s twice" % os.path.basename(canonical)
            seen.add(canonical)
            files.append(canonical)
        clean.append(files)
    data["move_shots"] = clean
    data["files"] = {photo_dir: [f for shot in clean for f in shot]}
    return None


def _write_shots_file(shots, run=None):
    """Write Move rejects' --shots-from list: one shot per line, its files TAB-separated
    (into the run's folder when there is a record, so it stays with the run)."""
    if run is not None:
        path = os.path.join(runs.run_dir(run), "shots.tsv")
    else:
        fd, path = tempfile.mkstemp(prefix="photoshell-shots-", suffix=".tsv")
        os.close(fd)
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as fh:
        fh.write("".join("\t".join(shot) + "\n" for shot in shots))
    return path


def _with_shots_file(steps, path):
    return [dict(s, cmd=s["cmd"] + ["--shots-from", path]) if s.get("takes_shots") else s for s in steps]


class _TempFiles(list):
    """Temporary files a request makes for its job: removed when the job ends,
    or when the request ends without starting one."""

    handed_off = False

    def remove(self):
        for path in self:
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path, ignore_errors=True)
                continue
            try:
                os.unlink(path)
            except OSError:
                pass

    def then_remove(self, target):
        """``target`` wrapped to remove these files once it returns (the job owns them now)."""
        self.handed_off = True

        def run(*args):
            try:
                return target(*args)
            finally:
                self.remove()
        return run


@app.route("/api/run", methods=["POST"])
def api_run():
    temp = _TempFiles()
    try:
        return _api_run(temp)
    finally:
        if not temp.handed_off:
            temp.remove()


def _api_run(temp):
    logger.info("POST /api/run")
    _cleanup_stale_jobs()

    data = request.get_json(force=True)
    data.pop("_suggest_exclude", None)          # (the server makes that list)
    photo_dir = data.get("photo_dir", "").strip()

    # Check if only photofolders is enabled (it creates directories, doesn't need one)
    enabled_keys = [k for k in DEFAULT_STEP_ORDER if data.get(k)]
    only_photofolders = enabled_keys == ["enable_photofolders"]

    if not photo_dir and not only_photofolders:
        return jsonify({"error": "photo_dir is required"}), 400

    if photo_dir:
        # Normalize the path for the current platform (e.g. C:\... -> /mnt/c/... on WSL)
        photo_dir = _normalize_browser_path(photo_dir)
    data["photo_dir"] = photo_dir
    library = _library_arg(data.get("library"))

    changed_since = []
    if data.get("enable_edit_metadata"):
        problem = _edit_request_error(data)
        if problem:
            return jsonify({"error": problem}), 400
        try:
            changed_since = _drop_changed_since(data)
        except ExifToolError as exc:
            return jsonify({"error": "Could not read the photos: %s" % exc}), 500
        if data.get("edit_values") == []:
            return jsonify({"job_id": None, "run_id": None, "steps": [], "photo_dir": photo_dir,
                            "changed_since": changed_since})
        if data.get("with_copies") is True:
            photo_dir = _add_copies(data)
    if data.get("enable_move_rejects"):
        problem = _move_request_error(data, photo_dir)
        if problem:
            return jsonify({"error": problem}), 400
    steps = build_pipeline(data)
    if not steps:
        return jsonify({"error": "No steps selected"}), 400
    if any(s.get("takes_shots") for s in steps) and (len(steps) > 1 or data.get("project_folders")):
        return jsonify({"error": "Move rejects runs on its own"}), 400
    problem = _originals_error(data, photo_dir)
    if problem:
        return jsonify({"error": problem}), 400
    if data.get("files") is None and photo_dir and any(s.get("suggest") for s in steps):
        # a whole folder (or shoot): ask the model once per full export, not again for its copies
        folders = data.get("project_folders") if isinstance(data.get("project_folders"), list) else None
        folders = [f for f in (_normalize_browser_path(str(f)) for f in folders or []) if os.path.isdir(f)] or None
        skipped = _copies_to_skip(photo_dir, folders, data.get("include_originals") is True)
        if skipped:
            data["_suggest_exclude"] = _write_file_list(skipped)
            temp.append(data["_suggest_exclude"])
            steps = build_pipeline(data)
    problem, ai_dirs = _attach_cloud(steps, data, temp)
    if problem:
        return jsonify({"error": problem}), 400
    # A writing step that can't take a file list changes every photo in the
    # folder: with selected photos, the user confirms that first.
    whole = [s["label"] for s in steps if s.get("writes") and not s.get("takes_files")]
    if data.get("files") is not None and whole and not data.get("whole_folder_ok"):
        return jsonify({"needs_whole_folder": True, "steps": whole,
                        "error": "%s changes every photo in its folders, not only the selected ones"
                                 % ", ".join(whole)}), 409

    # Preflight: abort early if required tools are missing
    enabled = [k for k in DEFAULT_STEP_ORDER if data.get(k)]
    preflight = run_preflight(enabled, {k for k, prefix in ANNOTATE_PREFIXES.items()
                                        if _is_cloud_model(data.get(prefix + "_model"))})
    if not preflight["ok"]:
        lines = ["Missing required tools:"]
        for m in preflight["missing"]:
            lines.append("  - %s (needed by: %s)" % (
                m["label"], ", ".join(m["needed_by"])))
        return jsonify({"error": "\n".join(lines)}), 400

    # Project mode: run pipeline across multiple subfolders
    project_folders = data.get("project_folders")
    if project_folders and isinstance(project_folders, list) and len(project_folders) > 0:
        # Validate all folder paths
        valid_folders = []
        for fp in project_folders:
            try:
                fp = _sanitize_dir_path(fp)
            except ValueError:
                continue
            if os.path.isdir(fp):
                valid_folders.append(fp)
        if not valid_folders:
            return jsonify({"error": "No valid subfolders found"}), 400

        folder_info = [{"path": fp, "name": os.path.basename(fp), "status": "pending"}
                       for fp in valid_folders]
        try:
            files_by_folder = _parse_ticked_files(data, valid_folders)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        if files_by_folder is not None and not any(files_by_folder.values()):
            return jsonify({"error": "No photos are ticked"}), 400
        refused = _raw_refused_response(_raw_refusals(steps, data, valid_folders, files_by_folder), data)
        if refused:
            return refused
        writes = any(s.get("writes") for s in steps)
        if photo_dir and writes and not data.get("no_undo"):
            without = [f for f in [photo_dir] + list(valid_folders) if not runs.can_record(f)]
            if without:
                return _needs_confirm_response(without)
        try:
            job_id = job_manager.create(
                "pipeline", [s["label"] for s in steps], folder=photo_dir or None,
                lock="exclusive" if photo_dir else None,
                current_folder=0, folders=folder_info, library=library,
                include_originals=data.get("include_originals") is True,
                raw_leave_out=data.get("_raw_leave_out") is True)
        except FolderBusy as busy:
            return _busy_response(busy)
        project_run = None
        try:
            if photo_dir:
                try:
                    project_run = _create_run_registered(job_id, photo_dir, "project", [s["label"] for s in steps],
                                                         [s["cmd"] for s in steps])
                except runs.RunsNotWritable:
                    project_run = None
                    if writes and not data.get("no_undo"):         # can_record passed, yet it failed: ask
                        job_manager.finish(job_id, "failed")
                        return _needs_confirm_response([photo_dir])
            if project_run is not None:
                runs.prune_runs(photo_dir)
                job_manager.update(job_id, log_sink=_run_log_sink(project_run))
                job_manager.append(job_id, "Run %s\n" % project_run["id"])
        except Exception as exc:  # noqa: BLE001 - never leave the folder locked
            return _setup_failed(job_id, exc)
        job_manager.append(job_id, "Project mode: %d folders, %d steps each\n" % (len(valid_folders), len(steps)))
        logger.info("Project job %s: %d folders, %d steps", job_id, len(valid_folders), len(steps))

        job_manager.start_thread(job_id, temp.then_remove(_run_project_pipeline), job_id, data, valid_folders,
                                 project_run, files_by_folder)

        return jsonify({
            "job_id": job_id,
            "steps": [s["label"] for s in steps],
            "folders": folder_info,
            "project": True,
        })

    # Single-folder mode
    try:
        files_by_folder = _parse_ticked_files(data, [photo_dir] if photo_dir else [])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    ticked = (files_by_folder or {}).get(os.path.realpath(photo_dir)) if files_by_folder is not None else None
    if files_by_folder is not None and not ticked:
        return jsonify({"error": "No photos are ticked"}), 400
    if photo_dir:
        refused = _raw_refused_response(_raw_refusals(steps, data, [photo_dir], files_by_folder), data)
        if refused:
            return refused
    writes = any(s.get("writes") for s in steps)
    if photo_dir and writes and not data.get("no_undo") and not runs.can_record(photo_dir):
        return _needs_confirm_response()
    try:
        job_id = job_manager.create(
            "pipeline", [s["label"] for s in steps], folder=photo_dir or None,
            lock="exclusive" if photo_dir else None, library=library,
            include_originals=data.get("include_originals") is True,
            raw_leave_out=data.get("_raw_leave_out") is True)
    except FolderBusy as busy:
        return _busy_response(busy)
    if ai_dirs:
        job_manager.update(job_id, ai_dir=ai_dirs[0])        # (the cloud plan and cache: removed with the job)
    recorder = None
    run = None
    file_list = None
    try:
        if photo_dir:
            try:
                kind = "edit" if all(s.get("key") == "enable_edit_metadata" for s in steps) else "run"
                run = _create_run_registered(job_id, photo_dir, kind, [s["label"] for s in steps],
                                             [s["cmd"] for s in steps])
            except runs.RunsNotWritable:
                run = None            # confirmed (no_undo), or nothing to undo
                if writes and not data.get("no_undo"):         # can_record passed, yet it failed: ask
                    job_manager.finish(job_id, "failed")
                    return _needs_confirm_response([photo_dir])
            if run is not None:
                if ticked and (kind == "edit" or any(s.get("takes_shots") for s in steps)):
                    # which folders its photos are in: a shoot-level edit (copies) or a move of
                    # rejects is listed there too, where its Undo is wanted
                    run["file_dirs"] = sorted({os.path.dirname(f) for f in ticked})
                    runs.save_run(run)
                runs.prune_runs(photo_dir)
                job_manager.update(job_id, log_sink=_run_log_sink(run))
                job_manager.append(job_id, "Run %s\n" % run["id"])
        if ticked is not None:
            file_list = _FileList(_write_file_list(ticked, run), ticked)
            steps = _with_file_list(steps, file_list.path)
            job_manager.append(job_id, "Only the %d ticked photo(s)\n" % len(ticked))
        if any(s.get("takes_values") for s in steps):
            steps = _with_values_file(steps, _write_values_file(data["edit_values"], run))
        if any(s.get("takes_shots") for s in steps):
            shots_path = _write_shots_file(data["move_shots"], run)
            if run is None:
                temp.append(shots_path)
            steps = _with_shots_file(steps, shots_path)
        if run is not None:
            recorder = _new_recorder(job_id, run, photo_dir, steps, ticked, file_list)
        elif file_list is not None:
            job_manager.update(job_id, on_rename=file_list.on_rename)
    except Exception as exc:  # noqa: BLE001 - never leave the folder locked
        return _setup_failed(job_id, exc)
    job_manager.append(job_id, "Photo directory: %s\nSteps: %d\n" % (photo_dir, len(steps)))
    logger.info("Job %s created with %d steps for %s", job_id, len(steps), photo_dir)

    pipeline_cwd = photo_dir if photo_dir else os.path.expanduser("~")
    job_manager.start_thread(job_id, temp.then_remove(_run_pipeline), job_id, steps, pipeline_cwd, recorder,
                             file_list)

    return jsonify({"job_id": job_id, "steps": [s["label"] for s in steps], "run_id": run["id"] if run else None,
                    "photo_dir": photo_dir, "changed_since": changed_since})


@app.route("/api/status/<job_id>")
def api_status(job_id):
    job = job_manager.get(job_id)
    if not job:
        return jsonify({"error": "not found"}), 404
    result = {
        "status": job["status"],
        "current_step": job["current_step"],
        "steps": job["steps"],
        # Only the tail: pollers that need every line use /api/log?since=N
        "log": job_manager.tail(job_id, 200),
        "log_lines": job_manager.line_count(job_id),
        "warnings": job.get("warnings", 0),
        "warning_steps": job.get("warning_steps", []),
        "progress": job.get("progress"),
        "renamed": job.get("renamed", []),
        "result": job.get("result"),
    }
    if "folders" in job:
        result["folders"] = job["folders"]
        result["current_folder"] = job.get("current_folder", 0)
    return jsonify(result)


@app.route("/api/log/<job_id>")
def api_log(job_id):
    """Return the log lines from absolute line index ``since`` (default 0)."""
    try:
        since = max(0, int(request.args.get("since", 0)))
    except (TypeError, ValueError):
        since = 0
    job = job_manager.get(job_id)
    if not job:
        return jsonify({"error": "not found"}), 404
    lines, next_index = job_manager.lines_since(job_id, since)
    result = {
        "lines": lines,
        "next": next_index,
        "status": job["status"],
        "current_step": job["current_step"],
        "total_steps": len(job["steps"]),
        "warnings": job.get("warnings", 0),
        "warning_steps": job.get("warning_steps", []),
        "progress": job.get("progress"),
        "renamed": job.get("renamed", []),
    }
    if "folders" in job:
        result["folders"] = job["folders"]
        result["current_folder"] = job.get("current_folder", 0)
    return jsonify(result)


@app.route("/api/cancel/<job_id>", methods=["POST"])
def api_cancel(job_id):
    logger.info("POST /api/cancel/%s", job_id)
    job = job_manager.get(job_id)
    if not job:
        return jsonify({"error": "not found"}), 404
    archive_path = job.get("archive_path")
    pid = job_manager.request_cancel(job_id)
    job_manager.append(job_id, "\n*** Cancelled by user ***\n")

    if pid:
        # SIGTERM the whole process group now (e.g. backup_folder.sh + its
        # tar workers, whose trap cleans up partial archives). Steps run in
        # their own session, so pgid == pid. The step's watchdog sees
        # cancel_requested and escalates to SIGKILL while the step is still
        # alive; a blind timer here could hit a reused pid.
        _kill_group(pid, signal.SIGTERM)

    # Clean up incomplete backup archive if present (single-file jobs).
    # Multi-part/bundled backups are cleaned up by the bash signal trap.
    if archive_path and os.path.isfile(archive_path):
        try:
            os.remove(archive_path)
            job_manager.append(job_id, "Incomplete archive removed: %s\n" % os.path.basename(archive_path))
        except OSError:
            pass

    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Preview: the pipeline as a dry run, as a table of planned changes
# ---------------------------------------------------------------------------

def _is_tag_pattern(tag):
    name = tag.rsplit(":", 1)[-1]
    return "*" in name or "?" in name or name.lower() == "all"


def _tag_matches(key, tag):
    """Does exiftool's ``-G0:1`` key (e.g. EXIF:IFD0:Artist) name the plan's TAG?

    Like exiftool, case doesn't matter, and the plan tag may be a pattern:
    ``Caption*``, ``IPTC:all``.
    """
    import fnmatch
    parts = key.lower().split(":")
    name, groups = parts[-1], parts[:-1]
    group, _, tag_name = tag.lower().rpartition(":")
    if group and group not in groups:
        return False
    if tag_name == "all":
        return True
    return fnmatch.fnmatchcase(name, tag_name)


def _same_value(a, b):
    if isinstance(a, list) or isinstance(b, list):
        as_list = lambda v: [str(x) for x in (v if isinstance(v, list) else [v])]  # noqa: E731
        return as_list(a) == as_list(b)
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return str(a) == str(b)


def _raw_targets(rows):
    """Preview rows of a protected camera file say where the change goes (``to``: its sidecar), and a
    removal there is a field hidden in PhotoShell."""
    rp = raw_policy.lib()
    if not rp.protected():
        return rows
    kinds = {}
    for row in rows:
        path = row["file"]
        if not rp.is_camera_file(path):
            continue
        if path not in kinds:
            kinds[path] = rp.write_target(path)
        target = kinds[path]
        if target["kind"] == "sidecar":
            row["to"] = os.path.basename(target["path"])
            if row.get("new") is None and not row.get("ai") and not row.get("note") and row["tag"] != "FileName":
                row["note"] = "hidden in PhotoShell"
    return rows


def _preview_rows(folder, step_label, plans, renames):
    """Plan lines + renames -> table rows with current values; no-op rows dropped."""
    merged = {}
    for plan in plans:
        path = run_recorder.canonical(plan["file"])
        key = (path, plan["tag"])
        if key in merged and not plan.get("ai") and not plan.get("note"):
            prev = merged[key]["new"]
            merged[key]["new"] = (prev if isinstance(prev, list) else [prev]) + [plan.get("new")]
            continue
        merged[key] = {"folder": folder, "step": step_label, "file": path, "tag": plan["tag"],
                       "now": None, "new": plan.get("new"), "ai": bool(plan.get("ai")),
                       "note": plan.get("note"), "rename_to": None}
    rows = list(merged.values())
    tags = sorted({r["tag"] for r in rows if r["tag"] != "*"})
    files = sorted({r["file"] for r in rows if r["tag"] != "*"})
    current = {}
    for start in range(0, len(files), 200):
        chunk = files[start:start + 200]
        try:
            records = get_service().json(chunk, ["-G0:1", "-n"] + [exiftool_tag_arg(t) for t in tags], timeout=120)
        except ExifToolError:
            records = []
        for rec in records:
            current[run_recorder.canonical(rec.get("SourceFile", ""))] = rec
    kept = []
    for row in rows:
        if row["tag"] != "*" and _is_tag_pattern(row["tag"]):
            # A pattern (Scrub's "Caption*", "all"): one row per field it matches
            rec = current.get(row["file"], {})
            for key, value in rec.items():
                if key != "SourceFile" and _tag_matches(key, row["tag"]):
                    parts = key.split(":")
                    kept.append(dict(row, tag=":".join(parts[-2:]), now=value))
            continue
        if row["tag"] != "*":
            rec = current.get(row["file"], {})
            for key, value in rec.items():
                if key != "SourceFile" and _tag_matches(key, row["tag"]):
                    row["now"] = value
                    break
            if not row["ai"] and not row["note"]:
                if row["now"] is None and row["new"] is None:
                    continue                    # deleting something that isn't there
                if row["now"] is not None and row["new"] is not None and _same_value(row["now"], row["new"]):
                    continue                    # writing the value it already has
        kept.append(row)
    for frm, to in renames:
        kept.append({"folder": folder, "step": step_label, "file": run_recorder.canonical(frm),
                     "tag": "FileName", "now": os.path.basename(frm), "new": os.path.basename(to),
                     "ai": False, "note": None, "rename_to": run_recorder.canonical(to)})
    return kept


def _preview_folder(job_id, folder, data, sections, rows, files=None, steps=None):
    """Dry-run the steps on one folder (only ``files`` when given)."""
    folder_data = dict(data)
    folder_data["photo_dir"] = folder
    steps = build_pipeline(folder_data) if steps is None else steps
    list_path = _write_file_list(files) if files is not None else None
    try:
        _preview_steps(job_id, folder, _with_file_list(steps, list_path) if list_path else steps, sections, rows)
    finally:
        if list_path:
            try:
                os.unlink(list_path)
            except OSError:
                pass


def _preview_steps(job_id, folder, steps, sections, rows):
    for i, step in enumerate(steps):
        if _cancel_requested(job_id):
            return
        section = {"folder": folder, "step": step["label"], "note": None, "rows_total": 0}
        if step["key"] == "enable_metadata_consistency" and "--fix" in step["cmd"]:
            section["note"] = "not previewed: needs the model"
        elif not step["writes"] and step["key"] in WRITE_STEP_KEYS:
            section["note"] = "its own Dry run option is on, so it changes nothing"
        elif not step["writes"]:
            section["note"] = "doesn't change photos"
        else:
            plans, renames, refused = [], [], []
            job_manager.update(job_id, on_plan=lambda _i, plan: plans.append(plan),
                               on_rename=lambda frm, to: renames.append((frm, to)),
                               on_refused=lambda item: refused.append(item))
            cmd = step["cmd"][:2] + ["-n"] + step["cmd"][2:]
            rc = _run_step(job_id, i, cmd, folder, _originals_env(job_id, folder))
            step_rows = _raw_targets(_preview_rows(folder, step["label"], plans, renames))
            section["rows_total"] = len(step_rows)
            if refused:
                # (Protect RAW originals: left out of the plan; Run asks what to do with them)
                section["refused"] = list({item["file"]: item for item in refused}.values())
            if rc not in (0, PARTIAL_FAILURE_EXIT):
                section["error"] = "the dry run failed (exit %d); see the log" % rc
            rows.extend(step_rows)
        sections.append(section)
        with job_manager.edit(job_id) as job:
            job["preview"] = {"sections": list(sections), "rows": rows}


def _run_preview(job_id, data, folders, files_by_folder=None, project=False):
    sections, rows = [], []
    job_manager.update(job_id, preview={"sections": sections, "rows": rows})
    folder_data = _split_root_steps(data)[0] if project else data
    if project:
        before = _root_steps(data, "before")
        if before:
            _preview_folder(job_id, data["photo_dir"], data, sections, rows, steps=before)
    for folder in folders:
        if _cancel_requested(job_id):
            return
        files = None
        if files_by_folder is not None:
            files = files_by_folder.get(os.path.realpath(folder))
            if not files:
                continue
        if len(folders) > 1:
            job_manager.append(job_id, "\n# Folder %s\n" % os.path.basename(folder))
        _preview_folder(job_id, folder, folder_data, sections, rows, files=files)
    if project and not _cancel_requested(job_id):
        after = _root_steps(data, "after")
        if after:
            _preview_folder(job_id, data["photo_dir"], data, sections, rows, steps=after)
    job_manager.append(job_id, "\n*** Preview ready: %d change(s) ***\n" % len(rows))
    job_manager.update(job_id, status="done")


@app.route("/api/preview", methods=["POST"])
def api_preview():
    """Dry-run the selected steps and collect what they would change (nothing is written)."""
    data = request.get_json(force=True, silent=True) or {}
    photo_dir = _normalize_browser_path(str(data.get("photo_dir", "")).strip())
    if not photo_dir or not os.path.isdir(photo_dir):
        return jsonify({"error": "photo_dir must be an existing folder"}), 400
    data["photo_dir"] = photo_dir
    if data.get("enable_edit_metadata"):
        problem = _edit_request_error(data)
        if problem:
            return jsonify({"error": problem}), 400
    steps = build_pipeline(data)
    if not steps:
        return jsonify({"error": "No steps selected"}), 400
    problem = _originals_error(data, photo_dir)
    if problem:
        return jsonify({"error": problem}), 400
    folders = [photo_dir]
    project_folders = data.get("project_folders")
    if project_folders and isinstance(project_folders, list):
        folders = []
        for fp in project_folders:
            try:
                fp = _sanitize_dir_path(fp)
            except ValueError:
                continue
            if os.path.isdir(fp):
                folders.append(fp)
        if not folders:
            return jsonify({"error": "No valid subfolders found"}), 400
    try:
        files_by_folder = _parse_ticked_files(data, folders)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if files_by_folder is not None and not any(files_by_folder.values()):
        return jsonify({"error": "No photos are ticked"}), 400
    try:
        job_id = job_manager.create("preview", [s["label"] for s in steps], folder=photo_dir,
                                    lock="exclusive", log="Preview (dry run): nothing is changed\n",
                                    include_originals=data.get("include_originals") is True)
    except FolderBusy as busy:
        return _busy_response(busy)
    job_manager.start_thread(job_id, _run_preview, job_id, data, folders, files_by_folder,
                             bool(project_folders and isinstance(project_folders, list)))
    return jsonify({"job_id": job_id, "steps": [s["label"] for s in steps]})


@app.route("/api/preview/<job_id>")
def api_preview_result(job_id):
    job = job_manager.get(job_id)
    if not job or job.get("kind") != "preview":
        return jsonify({"error": "not found"}), 404
    try:
        offset = max(0, int(request.args.get("offset", 0)))
        limit = min(1000, max(1, int(request.args.get("limit", 200))))
    except (TypeError, ValueError):
        offset, limit = 0, 200
    preview = job.get("preview") or {"sections": [], "rows": []}
    return jsonify({"status": job["status"], "sections": preview["sections"],
                    "rows": preview["rows"][offset:offset + limit], "total": len(preview["rows"])})


# ---------------------------------------------------------------------------
# Library catalog freshness
# ---------------------------------------------------------------------------

def _library_arg(raw):
    """A request's "library" as a sanitized existing folder, or None."""
    if not raw or not isinstance(raw, str):
        return None
    try:
        library = _sanitize_dir_path(_normalize_browser_path(raw.strip()))
    except ValueError:
        return None
    return library if os.path.isdir(library) else None


def _library_catalog(library):
    return os.path.join(library, ".photoshell", "catalog.db")


def _inside_folder(path, folder):
    real, root = os.path.realpath(path), os.path.realpath(folder)
    return real == root or real.startswith(root + os.sep)


def _rejects_env(folder):
    """The catalog script leaves _rejects out; on a case-insensitive volume, any spelling."""
    from functions.constants import case_insensitive
    return {"PHOTOSHELL_SKIP_REJECTS": "ci" if case_insensitive(folder) else "1"}


def _run_catalog_update(job_id, cmd, cwd):
    rc = _run_step(job_id, 0, cmd, cwd, _rejects_env(cwd))
    with job_manager.edit(job_id) as job:
        if job["status"] == "running":
            job["status"] = "done" if rc in (0, PARTIAL_FAILURE_EXIT) else "failed"


def _schedule_catalog_update(library, folder):
    """Start a background catalog update of ``folder`` (inside ``library``); its job id, or None."""
    db = _library_catalog(library)
    if not os.path.isfile(db) or not _inside_folder(folder, library):
        return None
    cmd = ["bash", _script("catalog_build.sh"), "-d", db, "-m", "update", "-v", folder]
    try:
        job_id = job_manager.create("catalog", ["Catalog update"], folder=db, lock="exclusive",
                                    lock_scope="catalog", log="Catalog update: %s\n" % folder)
    except FolderBusy:
        return None
    job_manager.start_thread(job_id, _run_catalog_update, job_id, cmd, library)
    return job_id


_reindex_lock = threading.Lock()
_reindex_pending = {}          # library -> folders waiting for its catalog to be free
_reindex_worker = [None]
REINDEX_PATIENCE_SECONDS = 900


def _queue_catalog_update(library, folder):
    """Re-index ``folder`` now, or as soon as the library's catalog is free.

    Folders waiting together are merged into one update of their common
    folder. True when an update was started or queued."""
    if not os.path.isfile(_library_catalog(library)) or not _inside_folder(folder, library):
        return False
    if _schedule_catalog_update(library, folder):
        return True
    with _reindex_lock:
        _reindex_pending.setdefault(library, set()).add(folder)
        worker = _reindex_worker[0]
        if worker is None or not worker.is_alive():
            worker = threading.Thread(target=_reindex_loop, daemon=True)
            _reindex_worker[0] = worker
            worker.start()
    return True


def _reindex_loop():
    while True:
        with _reindex_lock:
            if not _reindex_pending:
                _reindex_worker[0] = None
                return
            library, folders = _reindex_pending.popitem()
        target = os.path.commonpath(sorted(folders))
        if not _inside_folder(target, library):
            target = library
        give_up = time.time() + REINDEX_PATIENCE_SECONDS
        while True:
            job_id = _schedule_catalog_update(library, target)
            if job_id:
                while (job_manager.get(job_id) or {}).get("active"):
                    time.sleep(0.5)
                break
            if time.time() > give_up:
                logger.warning("Catalog of %s stayed busy; %s not re-indexed", library, target)
                break
            time.sleep(1)


@app.route("/api/catalog/update", methods=["POST"])
def api_catalog_update():
    """Bring the library catalog up to date for one folder (new, changed and deleted files)."""
    body = request.get_json(force=True, silent=True) or {}
    library = _library_arg(body.get("library"))
    folder = _library_arg(body.get("folder"))
    if not library or not folder:
        return jsonify({"error": "library and folder must be existing folders"}), 400
    if not os.path.isfile(_library_catalog(library)):
        return jsonify({"error": "The library catalog is not built yet"}), 400
    if not _inside_folder(folder, library):
        return jsonify({"error": "The folder is not inside the library"}), 400
    job_id = _schedule_catalog_update(library, folder)
    if job_id is None:
        return jsonify({"error": "The library catalog is already being updated"}), 409
    return jsonify({"job_id": job_id}), 202


# ---------------------------------------------------------------------------
# Workspace search (one search bar: this folder or the whole library)
# ---------------------------------------------------------------------------

def _folder_param(raw, name):
    """An optional folder argument: (folder or None, error message or None)."""
    if raw in (None, ""):
        return None, None
    folder = _library_arg(raw) if isinstance(raw, str) and os.path.isabs(_normalize_browser_path(raw.strip())) else None
    if not folder:
        return None, "%s must be an existing folder (a full path)" % name
    return folder, None


@app.route("/api/query", methods=["POST"])
def api_query():
    """Search photos: the library catalog first, exiftool for a folder it doesn't cover."""
    body = request.get_json(force=True, silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "Send the search as a JSON object"}), 400
    scope = body.get("scope") or "folder"
    if scope not in ("folder", "library"):
        return jsonify({"error": "scope must be folder or library"}), 400
    try:
        q = normalize_query(body)
        page = max(1, int(body.get("page") or 1))
        per_page = min(200, max(1, int(body.get("per_page") or 120)))
    except (QueryError, TypeError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400
    library, error = _folder_param(body.get("library"), "library")
    if error:
        return jsonify({"error": error}), 400
    folder, error = _folder_param(body.get("folder"), "folder")
    if error:
        return jsonify({"error": error}), 400
    if scope == "library" and not library:
        return jsonify({"error": "Choose the library folder first"}), 400
    if scope == "folder" and not folder:
        return jsonify({"error": "Choose a folder first"}), 400
    try:
        result = search.run(q, scope, folder=folder, library=library, this_level=bool(body.get("this_level")),
                            page=page, per_page=per_page, paths_only=bool(body.get("paths_only")),
                            include_originals=body.get("include_originals") is True)
    except ExifToolError as exc:
        return jsonify({"error": "Could not read the photos: %s" % exc}), 500
    return jsonify(result)


# ---------------------------------------------------------------------------
# The AI inbox (Annotate's suggestions, kept beside the photos until approved)
# ---------------------------------------------------------------------------

def _inbox_now(paths):
    """{path: {field: value now}} from the search's per-file cache."""
    import inbox
    usable = [p for p in paths if os.path.isfile(p) and "\n" not in p and "\r" not in p and search._utf8(p)]
    out = {}
    for path, rec in search._read(usable, search._BASE_TAGS, cached=True).items():
        out[path] = {"caption": str(rec.get("Caption-Abstract") or "").strip(),
                     "headline": str(rec.get("Headline") or "").strip(),
                     "keywords": inbox.keyword_list(rec.get("Keywords"))}
    return out


def _inbox_same(field, a, b):
    if field == "keywords":
        return sorted(w.casefold() for w in a or []) == sorted(w.casefold() for w in b or [])
    return str(a or "").strip() == str(b or "").strip()


def _inbox_items(entries, root):
    """The inbox's entries as one item per photo, with each field's value now."""
    grouped = {}
    for e in entries:
        grouped.setdefault(e["path"], {})[e["field"]] = e
    now = _inbox_now(list(grouped))
    items = []
    for path, fields in grouped.items():
        rel = os.path.relpath(os.path.dirname(path), root) if root else ""
        here = now.get(path)
        out = {}
        for field, e in fields.items():
            value_now = here.get(field) if here else None
            out[field] = {"value": e["value"], "current": e["current"], "now": value_now,
                          "changed_since": here is not None and not _inbox_same(field, value_now, e["current"]),
                          "model": e.get("model", ""), "prompt": e.get("prompt", ""),
                          "created_at": e.get("created_at")}
        items.append({"path": path, "name": os.path.basename(path), "folder": "" if rel == "." else rel,
                      "missing": not os.path.isfile(path), "fields": out})
    return items


@app.route("/api/inbox")
def api_inbox():
    """The suggestions waiting for the photos at (``recursive=1``: and below) ``path``."""
    import inbox
    target, failure = _listing_target()
    if failure:
        return failure
    recursive, include = _flag("recursive"), _flag("originals")
    folders, error = _fs_op_with_timeout(lambda: listing.folders(target, recursive, include_originals=include),
                                         timeout=LISTING_TIMEOUT_SECONDS)
    if error:
        return _filesystem_error_response(error)
    try:
        items = _inbox_items(inbox.entries(folders), target)
    except ExifToolError as exc:
        return jsonify({"error": "Could not read the photos: %s" % exc}), 500
    return jsonify({"items": items, "total": len(items), "path": target})


@app.route("/api/inbox/photo")
def api_inbox_photo():
    """One photo's suggestions (the viewer), or ``item: null``."""
    import inbox
    raw = request.args.get("path", "")
    if not raw or "\0" in raw:
        return jsonify({"error": "path is required"}), 400
    path = os.path.normpath(_normalize_browser_path(raw))
    entries = list(inbox.for_photo(path).values())
    if not entries:
        return jsonify({"item": None})
    try:
        (item,) = _inbox_items(entries, os.path.dirname(path))
    except ExifToolError as exc:
        return jsonify({"error": "Could not read the photo: %s" % exc}), 500
    return jsonify({"item": item})


@app.route("/api/inbox/discard", methods=["POST"])
def api_inbox_discard():
    """Drop suggestions: ``{items: [{path, fields?, written?}]}`` (no fields: all of
    the photo's). With ``written`` ({field: value}, after an approval) a field
    goes only if the photo now holds that value, so what an edit couldn't
    write stays in the inbox."""
    import inbox
    body = request.get_json(force=True, silent=True)
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list) or not all(
            isinstance(i, dict) and isinstance(i.get("path"), str) and i["path"] and "\0" not in i["path"]
            and (i.get("fields") is None or (isinstance(i["fields"], list)
                                              and all(f in inbox.FIELDS for f in i["fields"])))
            and (i.get("written") is None or isinstance(i["written"], dict))
            for i in items):
        return jsonify({"error": "items must be [{path, fields?, written?}] (fields: caption, keywords, headline)"}), 400
    paths = [os.path.normpath(_normalize_browser_path(i["path"])) for i in items]
    checked = [p for p, i in zip(paths, items) if i.get("written") is not None]
    try:
        now = _inbox_now(checked) if checked else {}
    except ExifToolError as exc:
        return jsonify({"error": "Could not read the photos: %s" % exc}), 500
    gone = kept = 0
    for path, i in zip(paths, items):
        fields = i.get("fields")
        written = i.get("written")
        if written is not None:
            fields = fields if fields is not None else list(written)
            here = now.get(path) or {}
            landed = [f for f in fields if f in written and here
                      and _inbox_same(f, here.get(f), inbox.keyword_list(written[f]) if f == "keywords" else written[f])]
            kept += len(fields) - len(landed)
            fields = landed
            if not fields:
                continue
        gone += inbox.discard(path, fields)
    return jsonify({"discarded": gone, "kept": kept})


MAP_POINTS_MAX = 5000


@app.route("/api/map_points", methods=["POST"])
def api_map_points():
    """The map's markers and its "No GPS" tray, for what the grid shows: a
    folder (and below) or a search. ``no_gps`` lists a full export once, not
    its copies (they follow it)."""
    body = request.get_json(force=True, silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("source"), dict):
        return jsonify({"error": "Send {source: {kind: folder|query, ...}}"}), 400
    source = body["source"]
    include = body.get("include_originals") is True
    library, error = _folder_param(body.get("library"), "library")
    if error:
        return jsonify({"error": error}), 400
    if source.get("kind") == "folder":
        root, error = _folder_param(source.get("path"), "path")
        if error or not root:
            return jsonify({"error": error or "path is required"}), 400
        items, error = _fs_op_with_timeout(
            lambda: listing.list_media(root, bool(source.get("recursive")), include_originals=include),
            timeout=LISTING_TIMEOUT_SECONDS)
        if error:
            return _filesystem_error_response(error)
        paths = [i["path"] for i in items]
    elif source.get("kind") == "query":
        query = source.get("body")
        if not isinstance(query, dict) or (query.get("scope") or "folder") not in ("folder", "library"):
            return jsonify({"error": "source.body must be a search (scope folder or library)"}), 400
        scope = query.get("scope") or "folder"
        try:
            q = normalize_query(query)
        except QueryError as exc:
            return jsonify({"error": str(exc)}), 400
        qlib, error = _folder_param(query.get("library"), "library")
        folder, error2 = _folder_param(query.get("folder"), "folder")
        if error or error2 or (scope == "library" and not qlib) or (scope == "folder" and not folder):
            return jsonify({"error": error or error2 or "the search names no folder"}), 400
        library = library or qlib
        try:
            found = search.run(q, scope, folder=folder, library=qlib, this_level=bool(query.get("this_level")),
                               paths_only=True, include_originals=include or query.get("include_originals") is True)
        except ExifToolError as exc:
            return jsonify({"error": "Could not read the photos: %s" % exc}), 500
        root = qlib if scope == "library" else folder
        paths = [p for p in found.get("paths") or [] if os.path.exists(p)]
    elif source.get("kind") == "paths":
        # a fixed list the grid shows (AI search results)
        raw = source.get("paths")
        if (not isinstance(raw, list) or len(raw) > search.MAX_PATHS
                or not all(isinstance(p, str) and "\0" not in p
                           and (os.path.isabs(p) or re.match(r"^[A-Za-z]:[\\/]", p)) for p in raw)):
            return jsonify({"error": "source.paths must be a list of full paths"}), 400
        paths = [p for p in (os.path.normpath(_normalize_browser_path(p)) for p in raw) if os.path.isfile(p)]
        root = os.path.commonpath([os.path.dirname(p) for p in paths]) if paths else ""
    else:
        return jsonify({"error": "source.kind must be folder, query or paths"}), 400
    library = library or (_library_for(root) if root else None)
    try:
        facts = listing.map_facts(paths, library)
    except ExifToolError as exc:
        return jsonify({"error": "Could not read the photos: %s" % exc}), 500

    def where(path):
        rel = os.path.relpath(os.path.dirname(path), root)
        return "" if rel == "." else rel

    import copies
    indexes = {}
    points, missing = [], []
    for path in paths:
        f = facts.get(path) or {}
        if f.get("lat") is None:
            missing.append(path)
        else:
            # a copy's marker names the full export it follows: dragging it moves them all
            full = copies.full_export_of(path, indexes)
            points.append({"path": path, "name": os.path.basename(path), "folder": where(path),
                           "lat": f["lat"], "lon": f["lon"], "model": f.get("model"), "date": f.get("date"),
                           "export": full if full and full != os.path.normpath(path) else None})
    truncated = len(points) > MAP_POINTS_MAX or len(missing) > MAP_POINTS_MAX
    missing = copies.collapse(missing[:MAP_POINTS_MAX])       # (only what is shown: slow on /mnt/c)
    return jsonify({"points": points[:MAP_POINTS_MAX], "total": len(paths), "truncated": truncated,
                    "no_gps": [{"path": p, "name": os.path.basename(p), "folder": where(p)}
                               for p in missing[:MAP_POINTS_MAX]]})


@app.route("/api/query/folders")
def api_query_folders():
    """Folder names in the library containing ``prefix`` (suggestions for in:)."""
    library, error = _folder_param(request.args.get("library"), "library")
    if error or not library:
        return jsonify({"error": error or "library is required"}), 400
    names, source = search.folder_suggestions(library, request.args.get("prefix", ""),
                                              include_originals=_flag("originals"))
    return jsonify({"folders": names, "source": source})


# ---------------------------------------------------------------------------
# Picks (the library catalog's pick flag; each change is a recorded run)
# ---------------------------------------------------------------------------

@app.route("/api/picks", methods=["POST"])
def api_picks():
    """Pick or unpick photos of the library; recorded as a run at the library."""
    body = request.get_json(force=True, silent=True) or {}
    library, error = _folder_param(body.get("library"), "library")
    if error or not library:
        return jsonify({"error": error or "Picks need the library folder"}), 400
    if not picks.available(library):
        return jsonify({"error": "Picks need the library catalog: build it in Settings"}), 400
    files = body.get("files")
    if not isinstance(files, list) or not files or not all(isinstance(f, str) for f in files):
        return jsonify({"error": "files must be a list of photo paths"}), 400
    if not isinstance(body.get("pick"), bool):
        return jsonify({"error": "pick must be true or false"}), 400
    paths = []
    for raw in files:
        try:
            path = _sanitize_path(raw)
        except ValueError:
            return jsonify({"error": "invalid path: %s" % raw}), 400
        if not _inside_folder(path, library) or not os.path.isfile(path):
            return jsonify({"error": "Only photos in the library can be picked: %s" % raw}), 400
        paths.append(path)
    if not runs.can_record(library):
        return jsonify({"error": "The library folder can't store undo information, so picks can't be recorded"}), 409
    # A short catalog lock: a Build swaps in a new catalog file at its end
    try:
        lock_id = job_manager.create("picks", ["Pick"], folder=picks.db_path(library), lock="exclusive",
                                     lock_scope="catalog")
    except FolderBusy as busy:
        return _busy_response(busy)
    try:
        changes = picks.set_many(library, paths, body["pick"])
    finally:
        job_manager.finish(lock_id, "done")
    if not changes:
        return jsonify({"run_id": None, "changed": 0})
    run = runs.create_run(library, "edit", ["Pick" if body["pick"] else "Unpick"], [])
    run.update(status="done", finished_at=time.time(), picks=changes, has_changes=True,
               counts={"changed": len(changes), "renamed": 0, "skipped": 0})
    runs.save_run(run)
    runs.prune_runs(library)
    return jsonify({"run_id": run["id"], "changed": len(changes)})


# ---------------------------------------------------------------------------
# Copy selected photos (creates new files only; never overwrites)
# ---------------------------------------------------------------------------

def _free_name(dest, name, also=()):
    """Reserve and return a path in ``dest`` for ``name``: "a.jpg", then "a (2).jpg", "a (3).jpg"…

    ``also``: other extensions (e.g. ".xmp", a RAW's sidecar) that get the same
    name and number; they are reserved too, and all the paths are returned (the main one first)."""
    stem, ext = os.path.splitext(name)
    n = 1
    while True:
        base = stem if n == 1 else "%s (%d)" % (stem, n)
        candidates = [os.path.join(dest, base + e) for e in (ext,) + tuple(also)]
        made = []
        try:
            for candidate in candidates:
                fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                os.close(fd)
                made.append(candidate)
        except FileExistsError:
            for path in made:
                os.unlink(path)
            n += 1
            continue
        return candidates[0] if not also else candidates


@app.route("/api/copy_files", methods=["POST"])
def api_copy_files():
    """Copy photos (with their metadata and dates) into a folder; a name already
    there gets " (2)", " (3)"… so nothing is ever overwritten."""
    body = request.get_json(force=True, silent=True) or {}
    files = body.get("files")
    if not isinstance(files, list) or not all(isinstance(f, str) for f in files) or not files:
        return jsonify({"error": "files must be a list of photo paths"}), 400
    dest, error = _folder_param(body.get("dest"), "dest")
    if error or not dest:
        return jsonify({"error": error or "Choose where to copy the photos"}), 400
    if ".photoshell" in os.path.realpath(dest).split(os.sep):
        return jsonify({"error": "Photos can't be copied into PhotoShell's own .photoshell folder"}), 400
    without = body.get("without_location") is True
    try:
        job_id = job_manager.create("copy", ["Copy photos"], folder=dest, lock="exclusive",
                                    log="Copying %d photo(s) to %s%s\n" % (len(files), dest,
                                                                         " without location" if without else ""))
    except FolderBusy as busy:
        return _busy_response(busy)
    job_manager.start_thread(job_id, _copy_files_job, job_id, files, dest, without)
    return jsonify({"job_id": job_id}), 202


# Copy without location: what a copy loses (never the original), and how it is checked afterwards
LOCATION_DELETIONS = ["-gps:all=", "-XMP-exif:GPS*=", "-XMP-iptcExt:LocationShown=",
                      "-XMP-iptcExt:LocationCreated=", "-IPTC:City=", "-IPTC:Province-State=",
                      "-IPTC:Country-PrimaryLocationName=", "-IPTC:Country-PrimaryLocationCode=",
                      "-IPTC:Sub-location=", "-XMP-photoshop:City=", "-XMP-photoshop:State=",
                      "-XMP-photoshop:Country=", "-XMP-iptcCore:Location=", "-XMP-iptcCore:CountryCode=",
                      "-IPTC:ContentLocationName=", "-IPTC:ContentLocationCode=", "-MakerNotes:GPS*="]
_LOCATION_NAMES = re.compile(r"^(GPS.*|City|Province-State|State|Country.*|Sub-location|Location.*|"
                             r"ContentLocation.*)$")


def _strip_location(path):
    """Remove GPS and location fields from a copy (or its sidecar's copy); [Group:Tag] still there after."""
    subprocess.run(["exiftool", "-q", "-q", "-m", "-overwrite_original"] + LOCATION_DELETIONS + [path],
                   capture_output=True, timeout=120)
    proc = subprocess.run(["exiftool", "-j", "-G1", "-a", "-q", "-q", path], capture_output=True, timeout=120)
    try:
        record = (json.loads(proc.stdout.decode("utf-8", "replace") or "[]") or [{}])[0]
    except ValueError:
        return ["(couldn't be read back)"]
    left = []
    for key in record:
        group, _sep, name = key.rpartition(":")
        if group in ("File", "System", "ExifTool", "Composite", "") or key == "SourceFile":
            continue
        if _LOCATION_NAMES.match(name):
            left.append(key)
    return left


def _copy_one(raw, dest):
    """Copy one photo into ``dest``: (the copy's path, None) or (None, why it was skipped)."""
    try:
        src = _sanitize_path(raw, allow_line_breaks=True)    # copied by Python, never via exiftool
    except ValueError:
        return None, "not a valid path"
    if os.path.splitext(src)[1].lower() not in PHOTO_EXTENSIONS | VIDEO_EXTENSIONS:
        return None, "not a photo"
    if not os.path.isfile(src):
        return None, "not found"
    import sidecars
    side = sidecars.sidecar_of(src)          # a RAW's sidecar comes along, with the same name
    try:
        if side:
            target, side_target = _free_name(dest, os.path.basename(src), also=(".xmp",))
        else:
            target, side_target = _free_name(dest, os.path.basename(src)), None
    except OSError as exc:                        # e.g. a read-only destination
        return None, exc.strerror or str(exc)
    try:
        shutil.copy2(src, target)
        if side_target:
            shutil.copy2(side, side_target)
    except OSError as exc:
        for path in (target, side_target):
            try:
                if path:
                    os.unlink(path)
            except OSError:
                pass
        return None, exc.strerror or str(exc)
    return target, None


def _copy_files_job(job_id, files, dest, without_location=False):
    """The copy job: one photo at a time, with progress; the result goes in the job. ``without_location``:
    each copy (and its sidecar's) loses its location fields and is read back for any left."""
    import sidecars
    copied, skipped, located = [], [], []
    total = len(files)
    crashed = True                  # until the loop ends normally
    try:
        for i, raw in enumerate(files, 1):
            if _cancel_requested(job_id):
                break
            target, reason = _copy_one(raw, dest)
            if target:
                copied.append(target)
                if without_location:
                    for path in [target] + [p for p in [sidecars.sidecar_of(target)] if p]:
                        left = _strip_location(path)
                        if left:
                            located.append({"file": path, "fields": left})
                            job_manager.append(job_id, "Still has a location: %s (%s)\n"
                                               % (os.path.basename(path), ", ".join(left)))
            else:
                skipped.append({"path": raw if reason == "not a valid path" else _display_path(raw),
                                "reason": reason})
            job_manager.update(job_id, progress={"step": 0, "i": i, "n": total,
                                                 "file": os.path.basename(str(raw))})
        crashed = False
    finally:
        job_manager.append(job_id, "Copied %d, skipped %d\n" % (len(copied), len(skipped)))
        result = {"copied": len(copied), "files": copied, "skipped": skipped, "dest": dest}
        if without_location:
            result["still_located"] = located
            if located:
                with job_manager.edit(job_id) as job:
                    job["warnings"] = job.get("warnings", 0) + 1
        job_manager.update(job_id, result=result)
        if crashed:
            job_manager.update(job_id, status="failed")      # (the error itself goes to the log)
        elif not _cancel_requested(job_id):
            job_manager.update(job_id, status="done")


# ---------------------------------------------------------------------------
# Ingest from card
# ---------------------------------------------------------------------------

INGEST_NOT_UNDOABLE = ("An ingest can't be undone: the card may have been formatted since, and removing the "
                       "copies would delete the only ones. Delete files by hand if you need to.")
_INGEST_BAD_NAME = re.compile(r"[\\/:*?<>|\x00-\x1f]")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _ingest_hook(job_id, run):
    """Collects an ingest's @@ingest / @@ingest-summary / @@ingested lines into the job's result
    (and, for a real run, each verified file into the run's manifest.jsonl)."""
    manifest = os.path.join(runs.run_dir(run), "manifest.jsonl") if run is not None else None

    def hook(kind, item):
        with job_manager.edit(job_id) as job:
            if job is None:
                return
            result = job["result"]
            if kind == "ingest":
                job.setdefault("ingest_files", []).append(
                    {k: item.get(k) for k in ("src", "dest", "action", "camera", "equipment", "kind", "size",
                                              "camera_unknown")})
            elif kind == "ingest-summary":
                result["summary"] = item
            elif kind == "ingested":
                result["copied"] += 1
                size = item.get("size")
                result["bytes_copied"] += size if isinstance(size, int) and not isinstance(size, bool) else 0
        if kind == "ingested" and manifest:
            line = {k: item.get(k) for k in ("src", "dest", "size", "sha256", "id", "kind")}
            try:
                with open(manifest, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(line, ensure_ascii=False) + "\n")
            except OSError as exc:
                job_manager.append(job_id, "[WARN] could not add %s to the run's manifest: %s\n"
                                   % (os.path.basename(str(item.get("dest"))), exc))
    return hook


def _holds_files(folder, but=None):
    """Whether ``folder`` holds any file (outside ``but``, a folder below it)."""
    skip = os.path.realpath(but) if but else None
    for path, dirs, files in os.walk(folder):
        real = os.path.realpath(path)
        if skip and (real == skip or real.startswith(skip + os.sep)):
            dirs[:] = []
            continue
        if files:
            return True
    return False


def _run_ingest(job_id, cmd, run, shoot, library, dry, created=False):
    rc = _run_step(job_id, 0, cmd, tempfile.gettempdir())
    with job_manager.edit(job_id) as job:
        job["result"]["files"] = job.pop("ingest_files", [])
        copied = job["result"]["copied"]
        summary = job["result"].get("summary") or {}
    cancelled = _cancel_requested(job_id)
    if cancelled:
        outcome = "cancelled"
    elif rc in (0, PARTIAL_FAILURE_EXIT):
        if rc == PARTIAL_FAILURE_EXIT:
            _note_partial_failure(job_id, "Ingest", 0)
        _finish_job(job_id, "Preview ready" if dry else "Ingest done")
        outcome = "done"
    else:
        job_manager.update(job_id, status="failed")
        job_manager.append(job_id, "\n*** The ingest stopped (see above) ***\n")
        outcome = "failed"
    failed = max(0, (summary.get("copy") or 0) - copied) if outcome == "done" and not dry else 0
    with job_manager.edit(job_id) as job:
        job["result"]["failed"] = failed
    if run is not None:
        run.update(status=outcome, warnings=1 if rc == PARTIAL_FAILURE_EXIT else 0, finished_at=time.time(),
                   has_changes=False, undoable=False,
                   counts={"changed": 0, "renamed": 0, "skipped": summary.get("skip") or 0, "copied": copied,
                           "failed": failed})
        try:
            runs.save_run(run)
        except OSError as exc:
            job_manager.append(job_id, "[WARN] could not save the run record: %s\n" % exc)
    if not dry and copied and library:
        _queue_catalog_update(library, shoot)
    if not dry and not copied and created and not _holds_files(shoot, but=os.path.join(shoot, ".photoshell", "runs")):
        # a new shoot that got nothing (failed or cancelled): no empty folder is left in the library
        try:
            shutil.rmtree(shoot)
            job_manager.append(job_id, "Nothing was copied: the new shoot's empty folder was removed\n")
        except OSError:
            pass


# ---------------------------------------------------------------------------
# The Cull: shots, their scores, preparing them
# ---------------------------------------------------------------------------

def _cull_job(folder):
    """The running prepare job for ``folder``, or None."""
    want = os.path.normcase(os.path.realpath(folder))
    for job in job_manager.live_jobs(folder):
        if job.get("kind") == "cull" and os.path.normcase(os.path.realpath(job.get("folder") or "")) == want:
            return job
    return None


def _cull_items(target, include):
    """The photos below ``target`` (videos left out): (items, None) or (None, error response)."""
    import listing as _listing
    items, error = _fs_op_with_timeout(lambda: _listing.list_media(target, True, "photos", include_originals=include),
                                       timeout=LISTING_TIMEOUT_SECONDS)
    if error:
        return None, _filesystem_error_response(error)
    return items, None


@app.route("/api/cull")
def api_cull():
    """The open folder's shots for the Cull, in capture order, with their scores.

    ``originals=1`` includes a shoot's reference originals below the folder.
    Returns {"folder", "rejects_root", "total", "prepared", "job_id", "shots"}."""
    import cull
    opened, failure = _listing_target()
    if failure:
        return failure
    target = cull.cull_folder(opened)               # raw/ or jpg/ beside its partner: the pair's parent
    items, failure = _cull_items(target, _flag("originals"))
    if failure:
        return failure
    try:
        shots, prepared = cull.shots(target, items, _library_for(target))
    except ExifToolError as exc:
        return jsonify({"error": "Couldn't read the photos: %s" % exc}), 502
    job = _cull_job(target)
    return jsonify({"folder": target, "opened": opened, "rejects_root": cull.rejects_root(target),
                    "total": len(shots), "prepared": prepared, "errors": sum(1 for s in shots if s["error"]),
                    "job_id": job["id"] if job else None, "shots": shots})


_CROP_SLOTS = threading.BoundedSemaphore(2)


@app.route("/api/cull/crop")
def api_cull_crop():
    """A 100% crop of a photo around (x, y) (0-1 of the upright photo), as JPEG: the Cull's Z.

    ``size``: the crop's side in pixels (200-2000, default 800; at most the photo's)."""
    import cull
    try:
        filepath = _sanitize_file_path(request.args.get("path", ""))
    except ValueError:
        return jsonify({"error": "Invalid file path"}), 400
    try:
        fx = min(max(float(request.args.get("x", 0.5)), 0.0), 1.0)
        fy = min(max(float(request.args.get("y", 0.5)), 0.0), 1.0)
        size = max(200, min(int(request.args.get("size", 800)), 2000))
    except (TypeError, ValueError):
        return jsonify({"error": "x and y are numbers from 0 to 1, size a number of pixels"}), 400
    try:
        st = os.stat(filepath)
    except OSError:
        return jsonify({"error": "File not found"}), 404
    cache = thumbs.default_cache()
    key = cache.key(filepath, st, "crop%d@%.4f,%.4f" % (size, fx, fy))
    source = cache.get(key)                  # a file in the thumbnail cache, or None
    if source is None:
        # each crop decodes the whole frame (~300 MB for 45 MP): two at a time, the rest wait
        if not _CROP_SLOTS.acquire(timeout=30):
            return jsonify({"error": "Busy cutting other crops; try again"}), 503
        try:
            data = cull.crop(filepath, fx, fy, size)
        except ValueError as exc:
            return jsonify({"error": "Couldn't read the photo: %s" % exc}), 422
        finally:
            _CROP_SLOTS.release()
        try:
            cache.put(key, data)
        except OSError:
            pass                              # a full or read-only cache only costs speed
        source = io.BytesIO(data)
    resp = send_file(source, mimetype="image/jpeg", max_age=3600, etag=False, conditional=False)
    resp.set_etag(key)
    return resp


@app.route("/api/cull/similar")
def api_cull_similar():
    """A photo's near-duplicates where its folder (or one above) was prepared for the cull.

    ``bits``: how far apart two hashes may be (0-20, default 10)."""
    import cull
    try:
        filepath = _sanitize_file_path(request.args.get("path", ""))
    except ValueError:
        return jsonify({"error": "Invalid file path"}), 400
    try:
        bits = max(0, min(int(request.args.get("bits", 10)), 20))
    except (TypeError, ValueError):
        return jsonify({"error": "bits is a number from 0 to 20"}), 400
    return jsonify(cull.similar(filepath, bits))


def _run_cull_prepare(job_id, target, list_path, retry_errors=False):
    import cull
    try:
        rc = _run_step(job_id, 0, [sys.executable, cull.ENGINE, target, "--files-from", list_path]
                       + (["--retry-errors"] if retry_errors else []), tempfile.gettempdir())
    finally:
        try:
            os.unlink(list_path)
        except OSError:
            pass
    if _cancel_requested(job_id):
        return
    if rc in (0, PARTIAL_FAILURE_EXIT):
        if rc == PARTIAL_FAILURE_EXIT:
            _note_partial_failure(job_id, "Preparing the cull", 0)
        _finish_job(job_id, "The cull is ready")
    else:
        job_manager.update(job_id, status="failed")
        job_manager.append(job_id, "\n*** Preparing the cull stopped (see above) ***\n")


@app.route("/api/cull/prepare", methods=["POST"])
def api_cull_prepare():
    """Score the open folder's shots that have no valid scores (a job, kind "cull").

    Body {path, originals}. Returns {job_id} (null when every shot is scored);
    409 while another prepare runs for the folder or a run changes it."""
    import cull
    data = request.get_json(silent=True) or {}
    try:
        path = _sanitize_dir_path(str(data.get("path") or ""))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    target, error = _resolve_directory(path)
    if error:
        return _filesystem_error_response(error)
    target = cull.cull_folder(target)
    running = _cull_job(target)
    if running:
        return jsonify({"error": "The cull of %s is already being prepared" % target, "job_id": running["id"]}), 409
    items, failure = _cull_items(target, bool(data.get("originals")))
    if failure:
        return failure
    try:
        todo = cull.unprepared(target, items, retry_errors=bool(data.get("retry_errors")))
    except ExifToolError as exc:
        return jsonify({"error": "Couldn't read the photos: %s" % exc}), 502
    if not todo:
        return jsonify({"job_id": None})
    try:
        job_id = job_manager.create("cull", ["Prepare the cull"], folder=target, lock="shared")
    except FolderBusy as busy:
        return _busy_response(busy)
    fd, list_path = tempfile.mkstemp(prefix="photoshell-cull-", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("".join(p + "\n" for p in todo if "\n" not in p and "\r" not in p))
    job_manager.start_thread(job_id, _run_cull_prepare, job_id, target, list_path, bool(data.get("retry_errors")))
    return jsonify({"job_id": job_id})


@app.route("/api/ingest", methods=["POST"])
def api_ingest():
    """Preview (``dry_run``) or copy a camera card into a new or existing shoot (ingest_card.sh as a job).

    ``{source, shoot | library + name + date, cameras: {model: "category/equipment"}, dry_run}``. A real
    run into a new shoot needs the date (the preview found it); it locks the shoot and is recorded in
    its Runs (kind "ingest", not undoable) with a manifest of what was copied.
    """
    body = request.get_json(force=True, silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "Send {source, shoot | library + name, ...}"}), 400
    raw_source = str(body.get("source") or "").strip()
    source, hint = mounts.resolve_source(raw_source)
    if source is None:
        if hint:
            return jsonify({"error": "%s isn't mounted" % raw_source[:2].upper(), "hint": hint}), 400
        return jsonify({"error": "No card folder at %s" % (raw_source or "(nothing)")}), 400
    dry = body.get("dry_run") is True
    cameras = body.get("cameras") or {}
    if not isinstance(cameras, dict):
        return jsonify({"error": "cameras maps a camera model to category/equipment"}), 400
    for model, target in cameras.items():
        problem = user_settings._camera_error(model, target)
        if problem or not target:
            return jsonify({"error": problem or "%s: say where its files go" % model}), 400
    mappings = dict(user_settings.load()["cameras"], **cameras)
    library = _library_arg(body.get("library"))
    if body.get("shoot"):
        shoot = _normalize_browser_path(str(body["shoot"]))
        if not os.path.isdir(shoot):
            return jsonify({"error": "No such shoot: %s" % body["shoot"]}), 400
        args = ["--shoot", shoot]
    else:
        name, date = body.get("name"), body.get("date")
        if not library:
            return jsonify({"error": "library must be an existing folder"}), 400
        if not isinstance(name, str) or not name.strip() or name.strip() in (".", "..") \
                or _INGEST_BAD_NAME.search(name) or name != name.strip():
            return jsonify({"error": "The shoot needs a name without / \\ : * ? < > |"}), 400
        if date is not None and (not isinstance(date, str) or not _ISO_DATE.match(date)):
            return jsonify({"error": "date is YYYY-MM-DD"}), 400
        if not dry and not date:
            return jsonify({"error": "A new shoot's date is required (the preview finds it)"}), 400
        shoot = os.path.join(library, "%s %s" % (date, name)) if date else None
        args = ["--library", library, "--name", name] + (["--date", date] if date else [])
    # never a shoot on the card (nothing is written there), nor the card inside the shoot
    for destination in (d for d in (shoot, library if not body.get("shoot") else None) if d):
        if _inside_folder(destination, source):
            return jsonify({"error": "The shoot can't be on the card (%s is inside %s)" % (destination, source)}), 400
    if shoot and _inside_folder(source, shoot):
        return jsonify({"error": "The card's folder %s is inside the shoot %s" % (source, shoot)}), 400
    for model, target in sorted(mappings.items()):
        args += ["--camera", "%s=%s" % (model, target)]
    cmd = ["bash", _script("ingest_card.sh"), source] + args + (["-n"] if dry else [])
    run = None
    try:
        if dry:
            job_id = job_manager.create("ingest", ["Preview ingest"])
        else:
            created = not os.path.exists(shoot)
            try:
                os.makedirs(shoot, exist_ok=True)
            except OSError as exc:
                return jsonify({"error": "Couldn't create %s: %s" % (shoot, exc.strerror or exc)}), 400
            try:
                job_id = job_manager.create("ingest", ["Ingest from card"], folder=shoot, lock="exclusive",
                                            library=library)
            except FolderBusy as busy:
                if created:
                    try:
                        os.rmdir(shoot)
                    except OSError:
                        pass
                return _busy_response(busy)
    except FolderBusy as busy:
        return _busy_response(busy)
    job_manager.update(job_id, result={"summary": None, "files": [], "copied": 0, "bytes_copied": 0})
    if not dry:
        try:
            run = _create_run_registered(job_id, shoot, "ingest", ["Ingest from card"], [cmd])
            run.update(undoable=False, source=raw_source)
            runs.save_run(run)
            job_manager.update(job_id, log_sink=_run_log_sink(run))
            job_manager.append(job_id, "Run %s\n" % run["id"])
        except runs.RunsNotWritable as exc:
            job_manager.finish(job_id, "failed")
            return jsonify({"error": "The shoot can't keep the ingest's record: %s" % exc}), 400
        except Exception as exc:  # noqa: BLE001 - never leave the folder locked
            return _setup_failed(job_id, exc)
        if cameras:
            try:
                user_settings.save({"cameras": cameras})
            except (OSError, ValueError) as exc:
                job_manager.append(job_id, "[WARN] could not remember the camera folders: %s\n" % exc)
    job_manager.update(job_id, on_ingest=_ingest_hook(job_id, run))
    job_manager.start_thread(job_id, _run_ingest, job_id, cmd, run, shoot, library, dry,
                             not dry and created)
    return jsonify({"job_id": job_id, "run_id": run["id"] if run else None, "shoot": shoot, "source": source})


def _display_path(raw):
    try:
        return _sanitize_path(raw, allow_line_breaks=True)
    except ValueError:
        return raw


# ---------------------------------------------------------------------------
# Run history (records written by pipelines; see runs.py and run_recorder.py)
# ---------------------------------------------------------------------------

_recovering = {}           # run id -> folder, while its changes are being worked out
_recovering_lock = threading.Lock()


def _project_subfolders(target):
    """Subfolders of ``target`` that hold photos (what project mode runs on)."""
    found = []
    try:
        for entry in os.scandir(target):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            try:
                if _count_photos_in_directory(entry.path) > 0:
                    found.append(entry.path)
            except OSError:
                continue
    except OSError:
        pass
    return sorted(found, key=lambda p: os.path.basename(p).casefold())


def _runs_folder():
    """The ``dir`` query argument as a sanitized existing folder, or raise ValueError."""
    raw = request.args.get("dir", "").strip()
    if not raw:
        raise ValueError("dir is required")
    folder = _sanitize_dir_path(_normalize_browser_path(raw))
    if not os.path.isdir(folder):
        raise ValueError("Directory not found")
    return folder


def _live_job_for_run(run_id):
    """The job still working on a run, or undoing it (even one already marked cancelled), or None."""
    for job in job_manager.active_jobs():
        if run_id in (job.get("run_ids") or []) or job.get("undo_of") == run_id:
            return job["id"]
    return None


def _unmark_undone(folder, target_id, undo_id):
    """The record of undo ``undo_id`` was deleted: its target is no longer marked undone.

    Deleting a record changes no files: when it was a redo, the run it redid
    has its changes on disk, so that run only loses its "redone" mark and stays
    undoable."""
    target = runs.load_run(folder, target_id)
    if target is None or target.get("undone_by") != undo_id:
        return
    target["undone_by"] = None
    runs.save_run(target)
    if target.get("undo_of"):
        first = runs.load_run(folder, target["undo_of"])
        if first is not None and first.get("redone_by") == undo_id:
            first["redone_by"] = None
            runs.save_run(first)


def _recover_in_background(run):
    """Work out an interrupted run's changes as a job holding its folder's lock.

    If the folder is busy, the job working there recovers it first instead.
    """
    folder = run["photo_dir"]
    with _recovering_lock:
        if run["id"] in _recovering:
            return
    try:
        job_id = job_manager.create("recover", ["Recover"], folder=folder, lock="exclusive")
    except FolderBusy as busy:
        if busy.kind == "recover":           # already being worked out for this folder
            with _recovering_lock:
                _recovering[run["id"]] = folder
        return
    # Flag it now, so the listing that found it already says "working out"
    with _recovering_lock:
        _recovering[run["id"]] = folder
    job_manager.start_thread(job_id, _recover_job, job_id, folder)


def _recover_job(job_id, folder):
    try:
        _recover_folder(job_id, folder)
        job_manager.update(job_id, status="done")
    finally:
        with _recovering_lock:
            for run_id in [rid for rid, f in _recovering.items() if f == folder]:
                del _recovering[run_id]


def _public_run(run):
    out = {k: v for k, v in run.items() if k not in ("argv", "unrecorded")}
    if run.get("kind") == "ingest":
        out["undoable"] = False
    out["live_job_id"] = _live_job_for_run(run["id"]) if run.get("status") == "running" else None
    live = job_manager.get(out["live_job_id"]) if out["live_job_id"] else None
    out["live_job_status"] = live["status"] if live else None
    with _recovering_lock:
        out["recovering"] = run["id"] in _recovering
    return out


@app.route("/api/runs")
def api_runs():
    """List the runs of a folder (and of its photo subfolders when it is a project folder)."""
    try:
        folder = _runs_folder()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    subfolders = [] if _count_photos_in_directory(folder) else _project_subfolders(folder)
    listed = runs.list_runs(folder, subfolders, is_live=lambda rid: _live_job_for_run(rid) is not None)
    # an edit of a full export and its copies, or the Cull's move of rejects, is recorded at
    # the shoot: list it inside the shoot too, in the folders whose photos it changed
    import copies
    shoot = copies.shoot_root(folder)
    if shoot and os.path.realpath(shoot) != os.path.realpath(folder):
        listed += [r for r in runs.list_runs(shoot, is_live=lambda rid: _live_job_for_run(rid) is not None)
                   if r.get("kind") in ("edit", "run") and _edit_touches(r, folder)]
        listed.sort(key=lambda r: (r.get("created_at") or 0, r["id"]), reverse=True)
    for run in listed:
        if run.get("status") == "interrupted" and os.path.exists(
                os.path.join(runs.run_dir(run), "before.json.gz")):
            _recover_in_background(run)
    return jsonify({"runs": [_public_run(r) for r in listed]})


def _edit_touches(run, folder):
    """Whether a run changed photos in ``folder`` or below (its ``file_dirs``: edits and moves of rejects)."""
    real = os.path.realpath(folder)
    return any(d == real or d.startswith(real + os.sep) for d in run.get("file_dirs") or ())


def _load_run_or_404(run_id):
    try:
        folder = _runs_folder()
    except ValueError as exc:
        return None, (jsonify({"error": str(exc)}), 400)
    run = runs.load_run(folder, run_id)
    if run is None:
        return None, (jsonify({"error": "Run not found"}), 404)
    return run, None


@app.route("/api/runs/<run_id>", methods=["GET"])
def api_run_get(run_id):
    run, error = _load_run_or_404(run_id)
    if error:
        return error
    out = _public_run(run)
    if request.args.get("log") == "1":
        out["log"] = runs.read_log_tail(run, 2000)
    return jsonify(out)


@app.route("/api/runs/<run_id>/changes")
def api_run_changes(run_id):
    """What a run changed: per file, tags before/after and renames (paged)."""
    run, error = _load_run_or_404(run_id)
    if error:
        return error
    try:
        offset = max(0, int(request.args.get("offset", 0)))
        limit = min(1000, max(1, int(request.args.get("limit", 200))))
    except (TypeError, ValueError):
        offset, limit = 0, 200
    path = os.path.join(runs.run_dir(run), "changes.json.gz")
    try:
        import snapshots
        changes = snapshots.read_changes(path)
    except (OSError, ValueError):
        changes = []
    changes = [{"path": p["path"], "tag": "PhotoShell:Pick", "before": p["before"], "after": p["after"]}
               for p in run.get("picks") or []] + changes
    items = changes[offset:offset + limit]
    for item in items:
        # a sidecar's fields show under its RAW's name
        if str(item.get("path", "")).lower().endswith(".xmp"):
            raw = _raw_of_sidecar(item.get("new_path") or item["path"])
            if raw:
                item["raw"] = raw
    return jsonify({"total": len(changes), "items": items})


def _raw_of_sidecar(path):
    """The proprietary RAW beside a sidecar (same name), or None."""
    import sidecars
    folder, name = os.path.split(path)
    stem = os.path.splitext(name)[0]
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    for other in sorted(names):
        base, ext = os.path.splitext(other)
        if base == stem and ext.lower() in sidecars.RAW_EXTENSIONS:
            return os.path.join(folder, other)
    return None


def _undo_one(job_id, run, undo_run):
    """Undo one folder's run into ``undo_run`` (its own snapshot and changes)."""
    import snapshots
    _recover_folder(job_id, run["photo_dir"])       # e.g. the run being undone was interrupted
    run = runs.load_run(run["photo_dir"], run["id"]) or run
    run_path = runs.run_dir(run)
    try:
        changes = snapshots.read_changes(os.path.join(run_path, "changes.json.gz"))
    except (OSError, ValueError):
        changes = []
    files = [run_recorder.canonical(c.get("new_path") or c["path"]) for c in changes]
    marker_changes = run_recorder.read_marker_changes(run)
    recorder = run_recorder.RunRecorder(undo_run, [f for f in files if os.path.exists(f)], writes=True,
                                        marker_folders={m["folder"] for m in marker_changes})
    with job_manager.edit(job_id) as job:
        job.setdefault("run_ids", []).append(undo_run["id"])
    outcome = "done"
    result = {"restored_tags": 0, "renamed_back": 0, "restored_files": 0, "skipped": [], "renames": []}
    try:
        if not _record_before(job_id, recorder):
            outcome = "cancelled" if _cancel_requested(job_id) else "failed"
        else:
            result = snapshots.undo_changes(
                changes, kept_dir=os.path.join(run_path, "replaced"),
                keep_dir=os.path.join(runs.run_dir(undo_run), "replaced"),
                folder=run["photo_dir"],
                keep_base=os.path.realpath(run["photo_dir"]),
                progress=lambda i, n: job_manager.update(job_id, progress={"step": 0, "i": i, "n": n, "file": ""}),
                cancelled=lambda: _cancel_requested(job_id))
            job_manager.update(job_id, progress=None)
            for frm, to in result["renames"]:
                recorder.on_rename(frm, to)
                _note_rename(job_id, frm, to)
            if marker_changes and not result.get("cancelled"):
                # Protect RAW originals' markers: back as they were, where still as the run left them
                done_markers, changed_since = raw_policy.lib().undo_markers(marker_changes)
                result["restored_markers"] = len(done_markers)
                for change in changed_since:
                    result["skipped"].append({"path": os.path.join(change["folder"], change["name"]),
                                              "what": "hidden " + change["field"], "reason": "changed since"})
            if result.get("cancelled"):
                outcome = "cancelled"
                job_manager.append(job_id, "Undo cancelled: what was restored so far is recorded (and can be undone)\n")
            elif run.get("picks"):
                # under the catalog's lock, as a pick change is (a Build swaps the file)
                lock = _hold_catalog(job_id, picks.db_path(run["photo_dir"]))
                if lock is None:
                    done, skipped = [], []
                    outcome = "cancelled"
                else:
                    try:
                        done, skipped = picks.revert(run["photo_dir"], run["picks"])
                    finally:
                        job_manager.finish(lock, "done")
                undo_run["picks"] = done
                for path in skipped:
                    result["skipped"].append({"path": path, "what": "pick", "reason": "changed since"})
                job_manager.append(job_id, "Picks restored: %d\n" % len(done))
            for item in result["skipped"]:
                job_manager.append(job_id, "SKIP %s: %s (%s)\n" % (item["path"], item["what"], item["reason"]))
            job_manager.append(job_id, "Restored %d field(s), %d file(s), renamed back %d; skipped %d\n" % (
                result["restored_tags"], result["restored_files"], result["renamed_back"], len(result["skipped"])))
            if result["skipped"]:
                _note_partial_failure(job_id, "Undo", 0)
    except Exception as exc:  # noqa: BLE001 - the record must still be closed
        outcome = "failed"
        job_manager.append(job_id, "\n[ERROR] Undo failed: %s\n" % exc)
    finally:
        undo_run["undo_result"] = {k: (len(v) if k == "skipped" else v) for k, v in result.items()
                                   if k != "renames"}
        undo_run["skipped_items"] = result["skipped"][:200]
        _record_after(job_id, recorder, outcome)
        if undo_run.get("picks"):            # catalog changes count as changes too
            counts = undo_run.setdefault("counts", {})
            counts["changed"] = (counts.get("changed") or 0) + len(undo_run["picks"])
            undo_run["has_changes"] = True
            runs.save_run(undo_run)
    if outcome == "done":
        _mark_undone(run, undo_run)
    return outcome


def _mark_undone(run, undo_run):
    """Link a run and the undo that reversed it (an undo that is undone means: redone)."""
    run = runs.load_run(run["photo_dir"], run["id"]) or run
    run["undone_by"] = undo_run["id"]
    runs.save_run(run)
    if run.get("undo_of"):
        target = runs.load_run(run["photo_dir"], run["undo_of"])
        if target is not None:
            target["undone_by"] = None
            target["redone_by"] = undo_run["id"]
            runs.save_run(target)


def _run_undo(job_id, run, undo_run):
    if run.get("kind") == "project":
        outcome = "done"
        for folder, child_id in run.get("children", []):
            if _cancel_requested(job_id):
                outcome = "cancelled"
                break
            child = runs.load_run(folder, child_id)
            if child is None or child.get("undone_by") or not child.get("has_changes"):
                continue
            job_manager.append(job_id, "\n# Folder %s\n" % os.path.basename(folder))
            try:
                child_undo = _create_run_registered(job_id, folder, "undo", ["Undo"], [],
                                                    project_id=undo_run["id"], undo_of=child_id)
            except runs.RunsNotWritable:
                job_manager.append(job_id, "[WARN] %s can't store undo information; skipped\n" % folder)
                outcome = "failed"
                continue
            undo_run["children"].append([folder, child_undo["id"]])
            runs.save_run(undo_run)
            job_manager.update(job_id, log_sink=_run_log_sink(undo_run, child_undo))
            folder_outcome = _undo_one(job_id, child, child_undo)
            job_manager.update(job_id, log_sink=_run_log_sink(undo_run))
            if folder_outcome != "done":
                outcome = folder_outcome
        _finish_project_run(undo_run, outcome if outcome != "failed" else "done", [])
        if outcome == "done":
            _mark_undone(run, undo_run)
    else:
        outcome = _undo_one(job_id, run, undo_run)
    if outcome == "failed":
        job_manager.update(job_id, status="failed")
        job_manager.append(job_id, "\n*** Undo stopped due to error ***\n")
    elif outcome == "done":
        _finish_job(job_id, "Undo completed")


def _camera_writes(run):
    """How many camera files undoing ``run`` would write into that Protect RAW originals now keeps as shot
    (a run from before protection, or its redo); 0 when protection is off."""
    import snapshots
    rp = raw_policy.lib()
    if not rp.protected():
        return 0
    if run.get("kind") == "project":
        total = 0
        for folder, child_id in run.get("children", []):
            child = runs.load_run(folder, child_id)
            if child is not None and not child.get("undone_by"):
                total += _camera_writes(child)
        return total
    try:
        changes = snapshots.read_changes(os.path.join(runs.run_dir(run), "changes.json.gz"))
    except (OSError, ValueError):
        return 0
    paths = {c.get("new_path") or c["path"] for c in changes if c.get("tags")}
    return sum(1 for p in paths if rp.is_camera_file(p) and rp.write_target(p)["kind"] != "file")


@app.route("/api/runs/<run_id>/undo", methods=["POST"])
def api_run_undo(run_id):
    """Undo a run (or an undo); returns 202 with the undo job and its run record."""
    body = request.get_json(force=True, silent=True) or {}
    raw = str(body.get("dir", "")).strip()
    try:
        folder = _sanitize_dir_path(_normalize_browser_path(raw)) if raw else None
    except ValueError:
        folder = None
    if not folder or not os.path.isdir(folder):
        return jsonify({"error": "dir must be an existing folder"}), 400
    run = runs.load_run(folder, run_id)
    if run is None:
        return jsonify({"error": "Run not found"}), 404
    if run.get("status") == "running" or _live_job_for_run(run_id):
        return jsonify({"error": "The run is still working"}), 409
    if run.get("undone_by"):
        return jsonify({"error": "This run was already undone"}), 409
    if run.get("kind") == "ingest":
        return jsonify({"error": INGEST_NOT_UNDOABLE}), 409
    recoverable = os.path.exists(os.path.join(runs.run_dir(run), "before.json.gz"))
    if run.get("kind") != "project" and not run.get("has_changes") and not recoverable:
        return jsonify({"error": "This run changed nothing that can be undone"}), 409
    if body.get("confirm_camera_writes") is not True:
        count = _camera_writes(run)
        if count:
            return jsonify({"needs_camera_confirm": True, "count": count, "error": (
                "This undo writes into %d camera files changed before protection was on: their metadata goes "
                "back, but their bytes won't match the original exactly. Undo anyway?" % count)}), 409
    try:
        job_id = job_manager.create("undo", ["Undo"], folder=folder, lock="exclusive",
                                    library=_library_arg(body.get("library")), undo_of=run_id)
    except FolderBusy as busy:
        return _busy_response(busy)
    try:
        kind = "project" if run.get("kind") == "project" else "undo"
        try:
            undo_run = _create_run_registered(job_id, folder, kind, ["Undo"], [], undo_of=run_id)
        except runs.RunsNotWritable:
            job_manager.finish(job_id, "failed")
            return _needs_confirm_response()
        undo_run["undo_of"] = run_id
        runs.save_run(undo_run)
        job_manager.update(job_id, log_sink=_run_log_sink(undo_run))
    except Exception as exc:  # noqa: BLE001 - never leave the folder locked
        return _setup_failed(job_id, exc)
    job_manager.append(job_id, "Run %s\nUndo of run %s (%s)\n" % (
        undo_run["id"], run_id, ", ".join(run.get("steps", []))))
    job_manager.start_thread(job_id, _run_undo, job_id, run, undo_run)
    return jsonify({"job_id": job_id, "run_id": undo_run["id"]}), 202


@app.route("/api/runs/<run_id>", methods=["DELETE"])
def api_run_delete(run_id):
    run, error = _load_run_or_404(run_id)
    if error:
        return error
    if run.get("status") == "running" or _live_job_for_run(run_id):
        return jsonify({"error": "The run is still working (or being undone)"}), 409
    runs.delete_run(run)
    if run.get("undo_of"):
        _unmark_undone(run["photo_dir"], run["undo_of"], run["id"])
    return jsonify({"ok": True})


@app.route("/api/search/count")
def api_search_count():
    """Fast photo file count, with auto-recursion detection.

    Query params:
      path      - directory to count (required)
      recursive - 0 or 1 (default 0)
    """
    path = request.args.get("path", "").strip()
    if not path:
        return jsonify({"error": "path is required"}), 400
    try:
        target = _sanitize_dir_path(path)
    except ValueError:
        return jsonify({"error": "Invalid path"}), 400
    if not os.path.isdir(target):
        return jsonify({"error": "Directory not found"}), 404
    recursive = request.args.get("recursive", "0") in ("1", "true", "yes")
    try:
        count, actually_recursive = count_photo_files(target, recursive=recursive)
        return jsonify({
            "count": count,
            "recursive": actually_recursive,
            "auto_recursive": actually_recursive and not recursive,
        })
    except Exception as exc:
        logger.error("Count failed: %s", exc)
        return jsonify({"count": 0, "recursive": recursive, "auto_recursive": False})


@app.route("/api/search/discover")
def api_search_discover():
    """Discover available EXIF/IPTC fields by sampling photos in a directory.

    Query params:
      path        - directory to scan (required)
      recursive   - 0 or 1 (default 0)
      sample_size - number of files to sample (default 30)
    """
    logger.info("GET /api/search/discover")
    path = request.args.get("path", "").strip()
    if not path:
        return jsonify({"error": "path is required"}), 400

    recursive = request.args.get("recursive", "0") in ("1", "true", "yes")

    try:
        sample_size = int(request.args.get("sample_size", 30))
    except (ValueError, TypeError):
        sample_size = 30

    try:
        target = _sanitize_dir_path(path)
    except ValueError:
        return jsonify({"error": "Invalid path"}), 400
    if not os.path.isdir(target):
        return jsonify({"error": "Directory not found: %s" % target}), 404

    try:
        result = discover_fields(target, recursive=recursive, sample_size=sample_size)
    except FileNotFoundError:
        return jsonify({"error": "Directory not found: %s" % target}), 404
    except subprocess.TimeoutExpired:
        return jsonify({"error": "exiftool timed out while scanning"}), 504
    except Exception as exc:
        logger.error("discover_fields failed: %s", exc, exc_info=True)
        return jsonify({"error": "An error occurred while processing your request"}), 500

    return jsonify(result)


# ---------------------------------------------------------------------------
# Backup folder
# ---------------------------------------------------------------------------

def _dir_size(path, recursive):
    """Calculate total size in bytes and file/dir counts."""
    total = 0
    file_count = 0
    dir_count = 0
    try:
        if recursive:
            for root, dirs, files in os.walk(path):
                dir_count += len(dirs)
                for f in files:
                    fp = os.path.join(root, f)
                    try:
                        total += os.path.getsize(fp)
                        file_count += 1
                    except OSError:
                        pass
        else:
            with os.scandir(path) as it:
                for entry in it:
                    try:
                        if entry.is_file():
                            total += entry.stat().st_size
                            file_count += 1
                    except OSError:
                        pass
    except OSError:
        pass
    return total, file_count, dir_count


def _human_size(nbytes):
    """Format bytes into a human-readable string."""
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if abs(nbytes) < 1024:
            if unit == "bytes":
                return "%d %s" % (nbytes, unit)
            return "%.2f %s" % (nbytes, unit)
        nbytes /= 1024.0
    return "%.2f PB" % nbytes


@app.route("/api/backup/estimate", methods=["POST"])
def api_backup_estimate():
    """Estimate backup size and available space at the destination."""
    logger.info("POST /api/backup/estimate")
    data = request.get_json(force=True)
    source = data.get("source", "").strip()
    dest = data.get("dest", "").strip()
    recursive = data.get("recursive", False)

    if not source:
        return jsonify({"error": "source is required"}), 400

    try:
        source = _sanitize_dir_path(source)
    except ValueError:
        return jsonify({"error": "Invalid source path"}), 400
    if not os.path.isdir(source):
        return jsonify({"error": "Source directory does not exist: %s" % source}), 400

    if dest:
        try:
            dest = _sanitize_dir_path(dest)
        except ValueError:
            return jsonify({"error": "Invalid destination path"}), 400
    else:
        dest = source

    if not os.path.isdir(dest):
        return jsonify({"error": "Destination directory does not exist: %s" % dest}), 400

    size_bytes, file_count, dir_count = _dir_size(source, recursive)

    # Photos/media don't compress well; estimate ~85% of original
    estimated_archive = int(size_bytes * 0.85) if size_bytes > 1024 else size_bytes

    # Available space at destination
    try:
        usage = shutil.disk_usage(dest)
        avail_bytes = usage.free
    except OSError:
        avail_bytes = 0

    return jsonify({
        "source": source,
        "dest": dest,
        "recursive": recursive,
        "size_bytes": size_bytes,
        "size_human": _human_size(size_bytes),
        "file_count": file_count,
        "dir_count": dir_count,
        "estimated_archive_bytes": estimated_archive,
        "estimated_archive_human": _human_size(estimated_archive),
        "avail_bytes": avail_bytes,
        "avail_human": _human_size(avail_bytes),
        "space_ok": estimated_archive < avail_bytes,
    })


@app.route("/api/backup/run", methods=["POST"])
def api_backup_run():
    """Create a backup archive of the source folder."""
    logger.info("POST /api/backup/run")
    data = request.get_json(force=True)
    source = data.get("source", "").strip()
    dest = data.get("dest", "").strip()
    recursive = data.get("recursive", False)
    jobs_param = str(data.get("jobs", "auto")).strip() or "auto"
    compress = (data.get("compress") or "none").strip().lower()

    if not source:
        return jsonify({"error": "source is required"}), 400

    if jobs_param != "auto" and (not jobs_param.isdigit() or int(jobs_param) < 1):
        return jsonify({"error": "jobs must be a positive integer or 'auto'"}), 400
    if compress not in ("none", "gzip", "pigz", "zstd"):
        return jsonify({"error": "compress must be one of: none, gzip, pigz, zstd"}), 400

    try:
        source = _sanitize_dir_path(source)
    except ValueError:
        return jsonify({"error": "Invalid source path"}), 400
    if not os.path.isdir(source):
        return jsonify({"error": "Source directory does not exist"}), 400

    if dest:
        try:
            dest = _sanitize_dir_path(dest)
        except ValueError:
            return jsonify({"error": "Invalid destination path"}), 400
    else:
        dest = source

    if not os.path.isdir(dest):
        return jsonify({"error": "Destination directory does not exist"}), 400

    cmd = ["bash", _script("backup_folder.sh"),
           "--source", source, "--dest", dest,
           "--jobs", jobs_param, "--compress", compress]
    if recursive:
        cmd.append("--recursive")

    try:
        job_id = job_manager.create(
            "backup", ["Backup Folder"], folder=source, lock="shared",
            log="Backup source: %s\nDestination: %s\nRecursive: %s\nWorkers: %s\nCompression: %s\n"
                % (source, dest, recursive, jobs_param, compress))
    except FolderBusy as busy:
        return _busy_response(busy)

    step = {"label": "Backup Folder", "cmd": cmd}
    job_manager.start_thread(job_id, _run_backup, job_id, step, source)

    return jsonify({"job_id": job_id})


def _run_backup(job_id, step, cwd):
    """Execute the backup step."""
    rc = _run_step(job_id, 0, step["cmd"], cwd)
    with job_manager.edit(job_id) as job:
        if job["status"] == "cancelled":
            return
        if rc == 0:
            job["status"] = "done"
            job_manager.append(job_id, "\n*** Backup completed ***\n")
        else:
            job["status"] = "failed"
            job_manager.append(job_id, "\n*** Backup failed ***\n")


def get_primary_ip():
    """Return the server's primary (non-loopback) IP address."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Doesn't actually send anything; just resolves the route
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


if __name__ == "__main__":
    user_settings.first_start()        # (Protect RAW originals: written down once, 2.6)
    parser = argparse.ArgumentParser(description="PhotoShell Flask UI")
    parser.add_argument(
        "--primary-ip", action="store_true",
        help="Bind to the server's primary IP (default port becomes 443)")
    parser.add_argument(
        "--host",
        help="Bind address (default: 127.0.0.1, or primary IP with --primary-ip). "
             "Use 0.0.0.0 to allow other machines on the network.")
    parser.add_argument(
        "--port", type=int,
        help="Port number (default: 5050, or 443 with --primary-ip)")
    parser.add_argument(
        "--debug", action="store_true",
        help="Enable the Werkzeug debugger (localhost only; never on a network interface)")
    args = parser.parse_args()

    if args.primary_ip:
        host = args.host or get_primary_ip()
        port = args.port or 443
    else:
        host = args.host or "127.0.0.1"
        port = args.port or 5050

    is_localhost = host in _LOOPBACK_HOSTS
    # The Werkzeug debugger allows code execution from the browser: opt-in,
    # and only on loopback.
    use_debug = args.debug and is_localhost
    use_reload = True  # auto-restart on file changes

    configure_allowed_hosts(host, os.environ.get("PHOTOSHELL_ALLOWED_HOSTS", ""))
    print("Starting PhotoShell on %s:%d%s" % (host, port, " (debug mode)" if use_debug else ""))
    if not is_localhost:
        print("WARNING: listening on %s; anyone who can reach this port can read and "
              "modify photos" % host)
        print("Allowed Host names: %s (add more with PHOTOSHELL_ALLOWED_HOSTS)"
              % ", ".join(sorted(ALLOWED_HOSTS)))

    app.run(debug=use_debug, use_reloader=use_reload, host=host, port=port)
