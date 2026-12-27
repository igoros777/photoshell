"""A JSON file of PhotoShell's own beside a shoot's photos (``<shoot>/.photoshell/<name>.json``): read, and changed
atomically under a lock after re-reading it, so two writers keep both changes. A file that isn't valid JSON is set
aside (``<file>.damaged-<time>``), never overwritten; one that can't be read (an I/O error) is never taken for
damaged. Used by critics_store (critics.json) and nearly_store (nearly_missed.json)."""

import json
import os
import tempfile
import threading
import time

_lock = threading.RLock()


class StoreError(OSError):
    """The shoot's file couldn't be written (or read before a write): what was asked is shown, not kept."""


def read(path, empty, key, strict=False):
    """(data, damaged): the file's object (``empty()`` when there's none); invalid JSON, or an object without the list
    ``key``, reads as ``empty()`` with damaged True. An I/O error reads as ``empty()`` (not damaged), or raises
    StoreError when ``strict`` (before a write)."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return empty(), False
    except ValueError:
        return empty(), True
    except OSError as exc:
        if strict:
            raise StoreError(exc.errno, "can't read %s: %s" % (path, exc.strerror or exc)) from None
        return empty(), False
    if not isinstance(data, dict) or not isinstance(data.get(key), list):
        return empty(), True
    return data, False


def write(path, data, damaged):
    folder = os.path.dirname(path)
    try:
        os.makedirs(folder, exist_ok=True)
        if damaged and os.path.exists(path):       # (set aside, never overwritten: the photographer's record)
            os.replace(path, "%s.damaged-%d" % (path, time.time()))
        stem = os.path.splitext(os.path.basename(path))[0]
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".%s-" % stem, suffix=".json")
    except OSError as exc:
        raise StoreError(exc.errno, "can't write %s: %s" % (path, exc.strerror or exc)) from None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise StoreError(exc.errno, "can't write %s: %s" % (path, exc.strerror or exc)) from None


def change(path, empty, key, fn):
    """Re-read the file, apply ``fn(data)``, write it back atomically; ``fn``'s result."""
    with _lock:
        data, damaged = read(path, empty, key, strict=True)
        result = fn(data)
        write(path, data, damaged)
        return result
