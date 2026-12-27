#!/usr/bin/env python3
"""Protect RAW originals: where an edit of a camera file goes, and what PhotoShell shows.

With protection on (``protected()``), nothing PhotoShell does changes a camera
file — a proprietary RAW (NEF, CR3, ARW…) or a DNG:

- **The write rule** (``write_target``): a RAW's edit goes to its XMP sidecar
  (an existing one; a new one, made from the RAW's own XMP, for a RAW
  PhotoShell ingested or whose shoot allows sidecars); an older RAW without one
  is refused (Lightroom may know it: a new sidecar could reset its develop
  settings). A DNG keeps its metadata inside: refused unless its shoot allows
  edits inside DNGs. With protection off, today's rule (common.sh's
  ps_edit_target).
- **Markers** ("Hidden in PhotoShell"): clearing a value the camera file itself
  holds records the field as hidden in ``<folder>/.photoshell/hidden.json``
  instead of touching the file. A set replaces the marker; Restore removes it.
  Changes are journaled per photo (``.photoshell/pending/<name>.json``:
  ``stage``, then ``commit``), so a crash between the sidecar write and the
  marker leaves something ``reconcile`` can finish or drop.
- **The read rule** (``apply_markers``): marker (hidden) → sidecar → the
  file's own value, whatever the setting. A sidecar value set outside
  PhotoShell after the field was hidden is a **conflict**.
- **Shoot switches** (``<shoot>/.photoshell/raw_policy.json``): ``sidecars``
  (older RAWs may get one) and ``dng_inside`` (DNGs may be edited inside).

The scripts call this as a CLI (``check``, ``target``, ``hidden``, ``stage``,
``commit``, ``hide``, ``unhide``, ``keep``, ``rename``, ``reconcile``); the
server imports it.
"""

import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
RAW_EXTENSIONS = frozenset([".nef", ".nrw", ".cr2", ".cr3", ".arw", ".orf", ".raf", ".rw2", ".pef", ".srw", ".x3f"])

OLDER_REASON = ("An older shoot: Lightroom may already know this RAW, and a new sidecar could reset its develop "
                "settings when Lightroom reads it. Allow sidecars for this shoot to edit it here.")
DNG_REASON = ("A DNG keeps its metadata inside the file; PhotoShell doesn't change it while Protect RAW originals "
              "is on. Allow edits inside DNGs for this shoot to edit it here.")

# field -> its sidecar tag (exiftool, group 1) and the record keys readers see (exiftool tag names)
FIELDS = {
    "caption": {"sidecar": ["XMP-dc:Description"], "keys": ["Caption-Abstract", "Description"]},
    "headline": {"sidecar": ["XMP-photoshop:Headline"], "keys": ["Headline"]},
    "keywords": {"sidecar": ["XMP-dc:Subject"], "keys": ["Keywords", "Subject"]},
    "rating": {"sidecar": ["XMP-xmp:Rating"], "keys": ["Rating"]},
    "gps": {"sidecar": ["XMP-exif:GPSLatitude", "XMP-exif:GPSLongitude"],
            "keys": ["GPSLatitude", "GPSLongitude", "GPSPosition", "GPSAltitude", "GPSLatitudeRef",
                     "GPSLongitudeRef"]},
    "city": {"sidecar": ["XMP-photoshop:City"], "keys": ["City"]},
    "state": {"sidecar": ["XMP-photoshop:State"], "keys": ["Province-State", "State"]},
    "country": {"sidecar": ["XMP-photoshop:Country"], "keys": ["Country-PrimaryLocationName", "Country"]},
    "copyright": {"sidecar": ["XMP-dc:Rights"], "keys": ["CopyrightNotice", "Copyright", "Rights"]},
    "creator": {"sidecar": ["XMP-dc:Creator"], "keys": ["Artist", "By-line", "Creator"]},
    "credit": {"sidecar": ["XMP-photoshop:Credit"], "keys": ["Credit"]},
    "title": {"sidecar": ["XMP-dc:Title"], "keys": ["ObjectName", "Title"]},
    "source": {"sidecar": ["XMP-photoshop:Source"], "keys": ["Source"]},
    "creator_contact": {"sidecar": ["XMP-iptcCore:CreatorWorkEmail", "XMP-iptcCore:CreatorWorkURL"],
                        "keys": ["CreatorWorkEmail", "CreatorWorkURL"]},
    "alt_text": {"sidecar": ["XMP-iptcCore:AltTextAccessibility"], "keys": ["AltTextAccessibility"]},
    "sublocation": {"sidecar": ["XMP-iptcCore:Location"], "keys": ["Sub-location", "Location"]},
}

# field -> the tags of a photo's own metadata that hold it (what a step writes), per sidecar twin tag:
# {twin: [sources]}; the shadow of a protected RAW gets the sidecar's value in every source
SOURCES = {
    "caption": {"XMP-dc:Description": ["XMP-dc:Description", "IPTC:Caption-Abstract"]},
    "headline": {"XMP-photoshop:Headline": ["XMP-photoshop:Headline", "IPTC:Headline"]},
    "keywords": {"XMP-dc:Subject": ["XMP-dc:Subject", "IPTC:Keywords"]},
    "rating": {"XMP-xmp:Rating": ["XMP-xmp:Rating"]},
    "gps": {"XMP-exif:GPSLatitude": ["XMP-exif:GPSLatitude", "GPS:GPSLatitude", "GPS:GPSLatitudeRef"],
            "XMP-exif:GPSLongitude": ["XMP-exif:GPSLongitude", "GPS:GPSLongitude", "GPS:GPSLongitudeRef"]},
    "city": {"XMP-photoshop:City": ["XMP-photoshop:City", "IPTC:City"]},
    "state": {"XMP-photoshop:State": ["XMP-photoshop:State", "IPTC:Province-State"]},
    "country": {"XMP-photoshop:Country": ["XMP-photoshop:Country", "IPTC:Country-PrimaryLocationName"]},
    "copyright": {"XMP-dc:Rights": ["XMP-dc:Rights", "IFD0:Copyright", "IPTC:CopyrightNotice"]},
    "creator": {"XMP-dc:Creator": ["XMP-dc:Creator", "IFD0:Artist", "IPTC:By-line"]},
    "credit": {"XMP-photoshop:Credit": ["XMP-photoshop:Credit", "IPTC:Credit"]},
    "title": {"XMP-dc:Title": ["XMP-dc:Title", "IPTC:ObjectName"]},
    "source": {"XMP-photoshop:Source": ["XMP-photoshop:Source", "IPTC:Source"]},
    "creator_contact": {"XMP-iptcCore:CreatorWorkEmail": ["XMP-iptcCore:CreatorWorkEmail"],
                        "XMP-iptcCore:CreatorWorkURL": ["XMP-iptcCore:CreatorWorkURL"]},
    "alt_text": {"XMP-iptcCore:AltTextAccessibility": ["XMP-iptcCore:AltTextAccessibility"]},
    "sublocation": {"XMP-iptcCore:Location": ["XMP-iptcCore:Location", "IPTC:Sub-location"]},
}
# fields a step may write that have no sidecar twin: skipped for a protected RAW (a Log line)
NO_TWIN = {"usercomment": ["ExifIFD:UserComment", "XMP-exif:UserComment"],
           "imagedescription": ["IFD0:ImageDescription"]}
# (tags by exiftool's family-1 groups, as -G1 reads them: EXIF's are IFD0:/ExifIFD:)

_locks = {}
_locks_lock = threading.Lock()
_folders = {}            # folder -> (hidden.json mtime_ns, photos, changed): one parse per change
STALE_AFTER = 6 * 3600   # a journal whose writer is still alive but this old is reconciled anyway


# ---------------------------------------------------------------------------
# The setting
# ---------------------------------------------------------------------------

def data_dir():
    return os.environ.get("PHOTOSHELL_DATA_DIR") or os.path.join(os.path.expanduser("~"), ".local", "share",
                                                                 "photoshell")


def _settings():
    try:
        with open(os.path.join(data_dir(), "settings.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def protected():
    """Whether Protect RAW originals is on: PHOTOSHELL_RAW_PROTECT, else settings.json, else on."""
    env = os.environ.get("PHOTOSHELL_RAW_PROTECT")
    if env in ("0", "1"):
        return env == "1"
    value = _settings().get("raw_protect")
    return value if isinstance(value, bool) else True


def _raw_edits():
    return os.environ.get("PHOTOSHELL_RAW_EDITS") or _settings().get("raw_edits") or "sidecar"


# ---------------------------------------------------------------------------
# Which files, which shoot
# ---------------------------------------------------------------------------

def is_raw(path):
    return os.path.splitext(path)[1].lower() in RAW_EXTENSIONS


def is_dng(path):
    return os.path.splitext(path)[1].lower() == ".dng"


def is_camera_file(path):
    return is_raw(path) or is_dng(path)


def sidecar_path(path):
    return os.path.splitext(path)[0] + ".xmp"


def shoot_of(path):
    """The shoot: the nearest folder above the photo holding originals/ and processed/, else its own folder."""
    folder = os.path.abspath(path) if os.path.isdir(path) else os.path.dirname(os.path.abspath(path))
    probe = folder
    while True:
        if os.path.isdir(os.path.join(probe, "originals")) and os.path.isdir(os.path.join(probe, "processed")):
            return probe
        parent = os.path.dirname(probe)
        if parent == probe:
            return folder
        probe = parent


def _policy_file(path):
    return os.path.join(shoot_of(path), ".photoshell", "raw_policy.json")


def shoot_policy(path):
    try:
        with open(_policy_file(path), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    return {"sidecars": data.get("sidecars") is True, "dng_inside": data.get("dng_inside") is True}


def set_shoot_policy(path, **switches):
    """Turn a shoot's switches (sidecars, dng_inside) on or off; returns the shoot's policy."""
    policy = shoot_policy(path)
    for name, value in switches.items():
        if name not in policy:
            raise ValueError("unknown switch: %s" % name)
        policy[name] = bool(value)
    _write_json(_policy_file(path), policy)
    return policy


_ingest = None


def _ingest_mod():
    global _ingest
    if _ingest is None:
        spec = importlib.util.spec_from_file_location("photoshell_ingest", os.path.join(HERE, "ingest.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _ingest = mod
    return _ingest


def ingested(path):
    """Whether the shot came in through ingest_card.sh (scripts/lib/ingest.py)."""
    try:
        return bool(_ingest_mod().was_ingested(path))
    except Exception:              # noqa: BLE001 - an unreadable manifest: not ingested
        return False


def ingested_many(paths):
    """The paths among ``paths`` that came in through ingest_card.sh: each shoot's records read once, the
    shots' identities in one exiftool run per shoot (not one per photo)."""
    mod = _ingest_mod()
    out = set()
    groups = {}
    for path in paths:
        try:
            manifest = mod.find_manifest(path)
        except Exception:          # noqa: BLE001
            manifest = None
        if manifest:
            groups.setdefault(manifest, []).append(path)
    for manifest, members in groups.items():
        try:
            known = {(i["id"], i["kind"]) for i in mod.read_manifest(os.path.dirname(os.path.dirname(manifest)))}
            if not known:
                continue
            exif = mod.read_exif([os.path.abspath(p) for p in members])
            for path in members:
                identity = mod.fingerprint(exif.get(os.path.abspath(path), {}))
                if identity and (identity, mod.kind_of(os.path.basename(path))) in known:
                    out.add(path)
        except Exception:          # noqa: BLE001 - unreadable records: not ingested
            continue
    return out


# ---------------------------------------------------------------------------
# The write rule
# ---------------------------------------------------------------------------

def write_target(path, protect=None, is_ingested=None, policies=None):
    """{"kind": "file"|"sidecar", "path"} or {"kind": "refuse", "reason", "switch"}. ``is_ingested`` (a
    function) and ``policies`` (a per-shoot cache) let a batch answer without a lookup per photo."""
    protect = protected() if protect is None else protect
    is_ingested = is_ingested or ingested
    side = sidecar_path(path)

    def policy():
        if policies is None:
            return shoot_policy(path)
        shoot = shoot_of(path)
        if shoot not in policies:
            policies[shoot] = shoot_policy(path)
        return policies[shoot]

    if not protect or not is_camera_file(path):
        # (today's rule: common.sh's ps_edit_target)
        if is_raw(path) and (os.path.isfile(side) or (_raw_edits() != "inside" and is_ingested(path))):
            return {"kind": "sidecar", "path": side}
        return {"kind": "file", "path": path}
    if is_dng(path):
        if policy()["dng_inside"]:
            return {"kind": "file", "path": path}
        return {"kind": "refuse", "reason": DNG_REASON, "switch": "dng_inside"}
    if os.path.isfile(side) or policy()["sidecars"] or is_ingested(path):
        return {"kind": "sidecar", "path": side}
    return {"kind": "refuse", "reason": OLDER_REASON, "switch": "sidecars"}


IN_FILE_REASON = ("Scrub removes data from the file itself, and Protect RAW originals never changes a camera "
                  "file. Use Copy without location to share a copy without it.")


def refused(paths, protect=None, in_file=False):
    """[{"file", "reason", "switch", "shoot"}] for the paths the write rule refuses (``in_file``: a step that
    must change the file itself — Scrub — also refuses what would go to a sidecar)."""
    out = []
    protect = protected() if protect is None else protect
    policies = {}
    ask = [p for p in paths if is_raw(p) and not os.path.isfile(sidecar_path(p))]
    known = ingested_many(ask) if protect and ask else set()
    for path in paths:
        target = write_target(path, protect, is_ingested=lambda p: p in known, policies=policies)
        # ("given": the path as the caller spelled it, so a script can leave out exactly what it was given)
        if target["kind"] == "refuse" and not in_file:
            out.append({"file": os.path.abspath(path), "given": path, "reason": target["reason"],
                        "switch": target["switch"], "shoot": shoot_of(path)})
        elif in_file and target["kind"] != "file" and protect:
            out.append({"file": os.path.abspath(path), "given": path, "reason": IN_FILE_REASON,
                        "switch": "dng_inside" if is_dng(path) else None, "shoot": shoot_of(path)})
    return out


# ---------------------------------------------------------------------------
# Markers ("Hidden in PhotoShell")
# ---------------------------------------------------------------------------

def _normal(value):
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ", ".join(sorted(str(v).strip().lower() for v in value if str(v).strip()))
    if isinstance(value, float):
        return "%.6f" % value
    return str(value).strip()


def fingerprint(value):
    """A short hash of a field's value (None for an empty one)."""
    text = _normal(value)
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:12] if text else None


def _store(folder):
    return os.path.join(folder, ".photoshell", "hidden.json")


@contextlib.contextmanager
def _locked(folder):
    """One writer at a time for a folder's markers: in this process (a lock) and across them (flock)."""
    key = os.path.realpath(folder)
    with _locks_lock:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        side = os.path.join(folder, ".photoshell")
        os.makedirs(side, exist_ok=True)
        with open(os.path.join(side, "hidden.lock"), "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _load(folder, fresh=False):
    """(photos, changed) of a folder's hidden.json: the markers, and when each photo's last changed.
    Readers share a parse while the file is unchanged; writers (``fresh``, under the lock) read the disk."""
    path = _store(folder)
    try:
        st = os.stat(path)
    except OSError:
        return {}, {}
    mtime = (st.st_mtime_ns, st.st_size, st.st_ino)       # (every save is a new file: a new inode)
    hit = _folders.get(folder)
    if hit and hit[0] == mtime and not fresh:
        return hit[1], hit[2]
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}, {}
    photos = data.get("photos") if isinstance(data, dict) else None
    changed = data.get("changed") if isinstance(data, dict) else None
    photos = photos if isinstance(photos, dict) else {}
    changed = changed if isinstance(changed, dict) else {}
    _folders[folder] = (mtime, photos, changed)
    return photos, changed


def _read(folder):
    photos, _changed = _load(folder, fresh=True)
    return {name: dict(fields) for name, fields in photos.items()}


def _save(folder, photos, touched=()):
    """Write the folder's markers; ``touched`` photos get a new change time (the catalog re-reads them)."""
    _old, changed = _load(folder, fresh=True)
    changed = dict(changed)
    now = time.time()
    for name in touched:
        changed[name] = now
    photos = {name: fields for name, fields in photos.items() if fields}
    if not photos and not changed:
        try:
            os.remove(_store(folder))
        except OSError:
            pass
        _folders.pop(folder, None)
        return
    _write_json(_store(folder), {"version": 1, "photos": photos, "changed": changed})
    _folders.pop(folder, None)


def marker_mtime(path):
    """When the photo's markers last changed (epoch seconds), or None: part of its freshness."""
    _photos, changed = _load(os.path.dirname(os.path.abspath(path)))
    value = changed.get(os.path.basename(path))
    return value if isinstance(value, (int, float)) else None


def markers(path):
    """{field: {"at", "raw", "sidecar"}} for the photo (after finishing any leftover pending change)."""
    folder = os.path.dirname(os.path.abspath(path))
    if os.path.exists(_pending(path)):
        try:
            reconcile(folder)
        except Exception:          # noqa: BLE001 - a read never fails on a journal it can't finish
            pass
    photos, _changed = _load(folder)
    return dict(photos.get(os.path.basename(path)) or {})


def _apply(photos, name, op):
    kind, field = op[0], op[1]
    fields = photos.setdefault(name, {})
    if kind == "hide":
        raw_value, side_value = (list(op[2:4]) + [None, None])[:2]
        fields[field] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "raw": fingerprint(raw_value), "sidecar": fingerprint(side_value)}
    elif kind == "keep":
        if field in fields:
            fields[field]["sidecar"] = fingerprint(op[2] if len(op) > 2 else None)
    else:                          # "set", "restore", "unhide": the marker goes
        fields.pop(field, None)


def _pending(path):
    return os.path.join(os.path.dirname(os.path.abspath(path)), ".photoshell", "pending",
                        os.path.basename(path) + ".json")


def stage(path, ops, owner=None):
    """Journal the photo's marker changes (ops: ("hide", field, raw, sidecar) | ("set"|"restore"|"unhide",
    field) | ("keep", field, sidecar)) in .photoshell/pending/<name>.json; ``commit`` applies them to the
    folder's markers, ``abort`` drops them, ``reconcile`` decides once the writer (``owner``, a pid: this
    process by default) is gone."""
    _write_json(_pending(path), {"ops": [list(op) for op in ops], "owner": owner or os.getpid(), "at": time.time()})


def _journal(path):
    try:
        with open(_pending(path), encoding="utf-8", errors="surrogateescape") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return None


def _ops(path):
    data = _journal(path)
    return None if data is None else (data.get("ops") or [])


def _alive(pid):
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, ValueError, TypeError, OverflowError):
        return False
    except PermissionError:
        return True
    return True


def _stale(data):
    """A journal its writer left behind: the writer has exited (or it's hours old)."""
    return not _alive(data.get("owner")) or time.time() - float(data.get("at") or 0) > STALE_AFTER


def commit(path):
    folder = os.path.dirname(os.path.abspath(path))
    with _locked(folder):
        ops = _ops(path)
        if ops is None:
            return
        photos = _read(folder)
        for op in ops:
            _apply(photos, os.path.basename(path), op)
        _save(folder, photos, [os.path.basename(path)])
        os.remove(_pending(path))
        _tidy(folder)


def _tidy(folder):
    """No journals left: the pending folder goes (readers then take the quick path again)."""
    try:
        os.rmdir(os.path.join(folder, ".photoshell", "pending"))
    except OSError:
        pass


def abort(path):
    try:
        os.remove(_pending(path))
    except OSError:
        pass
    _tidy(os.path.dirname(os.path.abspath(path)))


def _sidecar_has(path, field):
    """Whether the photo's sidecar holds ``field`` now (one exiftool read)."""
    import subprocess
    side = sidecar_path(path)
    if not os.path.isfile(side):
        return False
    tags = ["-" + t for t in FIELDS[field]["sidecar"]]
    out = subprocess.run(["exiftool", "-q", "-q", "-s3"] + tags + [side], capture_output=True, text=True).stdout
    return bool(out.strip())


def reconcile(folder, sidecar_has=None):
    """Finish or drop marker changes a crash left journaled: each op holds if the sidecar shows it happened
    (a hide or restore: the field gone from the sidecar; a set: the field there)."""
    sidecar_has = sidecar_has or _sidecar_has
    pending = os.path.join(folder, ".photoshell", "pending")
    try:
        names = [n[:-len(".json")] for n in os.listdir(pending) if n.endswith(".json")]
    except OSError:
        return
    if not names:
        _tidy(folder)
        return
    with _locked(folder):
        photos = _read(folder)
        touched = []
        for name in names:
            path = os.path.join(folder, name)
            data = _journal(path)
            if data is None and os.path.exists(_pending(path)):
                os.remove(_pending(path))      # (unreadable: written whole or not at all, so it's corrupt)
                continue
            if data is None or not _stale(data):
                continue                       # (its writer is still at work: commit or abort is coming)
            for op in data.get("ops") or []:
                has = sidecar_has(path, op[1])
                if (op[0] == "set" and has) or (op[0] in ("hide", "restore") and not has) or op[0] in ("keep", "unhide"):
                    _apply(photos, name, op)
            os.remove(_pending(path))
            touched.append(name)
        if touched:
            _save(folder, photos, touched)
    _tidy(folder)


def hide(path, field, raw_value, sidecar_value):
    stage(path, [("hide", field, raw_value, sidecar_value)])
    commit(path)


def unhide(path, field):
    stage(path, [("unhide", field)])
    commit(path)


def keep_hidden(path, field, sidecar_value):
    stage(path, [("keep", field, sidecar_value)])
    commit(path)


def rename(old, new):
    """A photo renamed or moved: its markers go with it."""
    old_folder, new_folder = os.path.dirname(os.path.abspath(old)), os.path.dirname(os.path.abspath(new))
    with _locked(old_folder):
        photos = _read(old_folder)
        moved = photos.pop(os.path.basename(old), None)
        if not moved:
            return
        _save(old_folder, photos, [os.path.basename(old)])
    with _locked(new_folder):
        photos = _read(new_folder)
        photos.setdefault(os.path.basename(new), {}).update(moved)
        _save(new_folder, photos, [os.path.basename(new)])


# ---------------------------------------------------------------------------
# Runs and undo: a run records its folders' markers before and after
# ---------------------------------------------------------------------------

def folders_state(folders):
    """{folder: {name: {field: entry}}} of each folder's markers now."""
    return {folder: _read(folder) for folder in folders}


def marker_diff(before, after):
    """[{folder, name, field, before, after}] for every marker a run changed (entries or None)."""
    out = []
    for folder in sorted(set(before) | set(after)):
        old, new = before.get(folder) or {}, after.get(folder) or {}
        for name in sorted(set(old) | set(new)):
            a, b = old.get(name) or {}, new.get(name) or {}
            for field in sorted(set(a) | set(b)):
                if a.get(field) != b.get(field):
                    out.append({"folder": folder, "name": name, "field": field,
                                "before": a.get(field), "after": b.get(field)})
    return out


def undo_markers(changes):
    """Put each marker back as it was before the run, where it is still as the run left it.
    Returns (done, skipped): the changes undone, and those changed since."""
    done, skipped = [], []
    by_folder = {}
    for change in changes:
        by_folder.setdefault(change["folder"], []).append(change)
    for folder, items in by_folder.items():
        with _locked(folder):
            photos = _read(folder)
            touched = set()
            for change in items:
                fields = photos.setdefault(change["name"], {})
                if fields.get(change["field"]) != change["after"]:
                    skipped.append(change)
                    continue
                if change["before"] is None:
                    fields.pop(change["field"], None)
                else:
                    fields[change["field"]] = change["before"]
                touched.add(change["name"])
                done.append(change)
            if touched:
                _save(folder, photos, sorted(touched))
    return done, skipped


# ---------------------------------------------------------------------------
# The read rule
# ---------------------------------------------------------------------------

def _record_value(record, field):
    keys = FIELDS[field]["keys"]
    if field == "gps":
        lat, lon = record.get("GPSLatitude"), record.get("GPSLongitude")
        return None if lat in (None, "") or lon in (None, "") else "%s,%s" % (lat, lon)
    for key in keys:
        if record.get(key) not in (None, "", []):
            return record[key]
    return None


def _resolve(record, marks, side):
    out = dict(record)
    hidden, conflicts = [], []
    for field, entry in sorted(marks.items()):
        if field not in FIELDS:
            continue
        hidden.append(field)
        for key in FIELDS[field]["keys"]:
            out.pop(key, None)
        now = fingerprint(_record_value(side or {}, field))
        if now is not None and now != (entry or {}).get("sidecar"):
            conflicts.append(field)
    return out, hidden, conflicts


def apply_markers(path, record, side=None):
    """(record without its hidden fields, [hidden fields], [conflicts]) — marker → sidecar → the file.
    ``side``: the sidecar's own record (to spot a value set outside PhotoShell after the field was hidden)."""
    marks = markers(path)
    if not marks:
        return record, [], []
    return _resolve(record, marks, side)


def resolve_all(records, sides=None):
    """{path: record} with the read rule's markers applied: a photo with hidden fields loses them and gets
    ``_hidden`` (and ``_conflicts`` when a sidecar value appeared after hiding). One look per folder."""
    sides = sides or {}
    folders = {}
    out = {}
    for path, record in records.items():
        folder = os.path.dirname(os.path.abspath(path)) if path else ""
        if folder not in folders:
            pending = os.path.join(folder, ".photoshell", "pending")
            if folder and os.path.isdir(pending):
                try:
                    reconcile(folder)
                except Exception:      # noqa: BLE001 - a read never fails on a journal it can't finish
                    pass
            folders[folder] = _load(folder)[0] if folder else {}
        marks = folders[folder].get(os.path.basename(path)) if folders[folder] else None
        if not marks:
            out[path] = record
            continue
        resolved, hidden, conflicts = _resolve(record, marks, sides.get(path))
        resolved["_hidden"] = hidden
        if conflicts:
            resolved["_conflicts"] = conflicts
        out[path] = resolved
    return out


# ---------------------------------------------------------------------------
# Batch steps: the shadow of a protected RAW (ps_write_begin / ps_write_commit)
# ---------------------------------------------------------------------------

class Refused(Exception):
    pass


def _exiftool(args, check=True):
    import subprocess
    proc = subprocess.run(["exiftool"] + args, capture_output=True, text=True, errors="surrogateescape")
    if check and proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "exiftool failed").strip().splitlines()[-1])
    return proc


def _read_tags(path, tags):
    """{tag: value} of ``path`` (-G1 names, numbers as numbers)."""
    proc = _exiftool(["-j", "-n", "-G1", "-q", "-q"] + ["-" + t for t in tags] + [path], check=False)
    try:
        data = json.loads(proc.stdout or "[]")
    except ValueError:
        data = []
    record = data[0] if data and isinstance(data[0], dict) else {}
    record.pop("SourceFile", None)
    return record


def _all_tags():
    tags = set()
    for twins in SOURCES.values():
        for twin, sources in twins.items():
            tags.add(twin)
            tags.update(sources)
    for sources in NO_TWIN.values():
        tags.update(sources)
    return sorted(tags)


def _empty(value):
    return value is None or (isinstance(value, str) and not value.strip()) or value == []


def begin(path):
    """The file a batch step writes into for ``path``: itself, or for a RAW protected into its sidecar a
    metadata-only shadow (.exv, in TMPDIR) of it as PhotoShell shows it — the sidecar's values in every
    source tag, hidden fields gone. Raises Refused (with the reason). Not protected: the photo itself
    (a batch step writes into it, then its sidecar follows, as before)."""
    if not protected():
        return path
    target = write_target(path)
    if target["kind"] == "refuse":
        raise Refused(target["reason"])
    if target["kind"] == "file":
        return path
    folder = tempfile.mkdtemp(prefix="ps-shadow-")
    shadow = os.path.join(folder, os.path.splitext(os.path.basename(path))[0] + ".exv")
    try:
        # (no maker notes: a Z 9's push the shadow's EXIF past one segment; no step needs them)
        _exiftool(["-q", "-q", "-m", "-tagsFromFile", path, "-all:all", "--makernotes", "-o", shadow])
        apply_view(path, shadow)
        before = _read_tags(shadow, _all_tags())
        with open(shadow + ".json", "w", encoding="utf-8", errors="surrogateescape") as fh:
            json.dump({"file": path, "before": before}, fh, ensure_ascii=False)
    except BaseException:
        import shutil
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return shadow


def apply_view(path, target):
    """Make ``target`` (a copy of ``path``'s metadata: a shadow, a synced export) hold what PhotoShell shows
    for ``path``: its sidecar's values in every source tag, its hidden fields gone."""
    side = sidecar_path(path)
    args = []
    if is_raw(path) and os.path.isfile(side):
        args += ["-codedcharacterset=utf8", "-tagsFromFile", side]
        for twins in SOURCES.values():
            for twin, sources in twins.items():
                args += ["-%s<%s" % (src, twin) for src in sources]
    for field in markers(path):
        for sources in SOURCES.get(field, {}).values():
            args += ["-%s=" % src for src in sources]
    if args:
        _exiftool(["-q", "-q", "-m", "-overwrite_original"] + args + [target])


def _changed(before, after, sources):
    """The new value of a twin from its sources, or (False, None): the first source that changed (the XMP
    twin before IPTC/EXIF, which can lose characters or be cut at a byte limit)."""
    for src in sources:
        if after.get(src) != before.get(src):
            return True, after.get(src)
    return False, None


def _gps_value(record):
    lat, lon = record.get("GPS:GPSLatitude"), record.get("GPS:GPSLongitude")
    if lat in (None, "") or lon in (None, ""):
        lat, lon = record.get("XMP-exif:GPSLatitude"), record.get("XMP-exif:GPSLongitude")
    else:
        if str(record.get("GPS:GPSLatitudeRef", "N")).upper().startswith("S"):
            lat = -abs(float(lat))
        if str(record.get("GPS:GPSLongitudeRef", "E")).upper().startswith("W"):
            lon = -abs(float(lon))
    return None if lat in (None, "") or lon in (None, "") else (float(lat), float(lon))


def commit_shadow(path, shadow, fields):
    """Turn what a step changed in ``shadow`` into ``path``'s sidecar values and markers (one exiftool
    write of the sidecar, the markers journaled around it); returns the fields skipped (no twin)."""
    import shutil
    try:
        with open(shadow + ".json", encoding="utf-8", errors="surrogateescape") as fh:
            before = json.load(fh)["before"]
        after = _read_tags(shadow, _all_tags())
        side = sidecar_path(path)
        sets, clears, ops, skipped, cleared = [], [], [], [], []
        for field in fields:
            if field not in SOURCES:
                if field in NO_TWIN and any(after.get(t) != before.get(t) for t in NO_TWIN[field]):
                    skipped.append(field)
                elif field not in NO_TWIN:
                    skipped.append(field)
                continue
            if field == "gps":
                old, new = _gps_value(before), _gps_value(after)
                if old == new:
                    continue
                if new is None:
                    clears += ["-XMP-exif:GPSLatitude=", "-XMP-exif:GPSLongitude="]
                    cleared.append(field)
                else:
                    sets += ["-XMP-exif:GPSLatitude=%s" % new[0], "-XMP-exif:GPSLongitude=%s" % new[1]]
                    ops.append(("set", field))
                continue
            touched = False
            empty_after = True
            for twin, sources in SOURCES[field].items():
                found, value = _changed(before, after, sources)
                if not found:
                    if not _empty(after.get(twin)) or any(not _empty(after.get(s)) for s in sources):
                        empty_after = False
                    continue
                touched = True
                if _empty(value):
                    clears.append("-%s=" % twin)
                elif isinstance(value, list):
                    sets.append("-%s=" % twin)
                    sets += ["-%s=%s" % (twin, v) for v in value]
                    empty_after = False
                else:
                    sets.append("-%s=%s" % (twin, value))
                    empty_after = False
            if not touched:
                continue
            if empty_after:
                cleared.append(field)
            else:
                ops.append(("set", field))
        if cleared:
            own = _read_tags(path, [src for f in cleared for twins in SOURCES[f].values() for src in twins])
            for field in cleared:
                held = {src: own.get(src) for twins in SOURCES[field].values() for src in twins
                        if not _empty(own.get(src))}
                if field == "gps":
                    raw_value = _gps_value(own)
                    raw_value = None if raw_value is None else "%s,%s" % raw_value
                else:
                    raw_value = next(iter(held.values()), None)
                ops.append(("hide", field, raw_value, None) if raw_value is not None else ("unhide", field))
        if not sets and not clears and not ops:
            return skipped
        stage(path, ops)
        try:
            if sets or clears:
                if not os.path.isfile(side):
                    # a new sidecar from the RAW's own XMP: nothing the camera or another app wrote is lost
                    _exiftool(["-q", "-q", "-m", "-tagsFromFile", path, "-xmp:all", "-o", side, path], check=False)
                _exiftool(["-q", "-q", "-m", "-overwrite_original", "-n"] + clears + sets + [side])
        except BaseException:
            abort(path)
            raise
        commit(path)
        return skipped
    finally:
        shutil.rmtree(os.path.dirname(shadow), ignore_errors=True)


def field_of_tag(tag):
    """The field an exiftool tag holds (Caption-Abstract, IPTC:Keywords, XMP-dc:Title...), or None."""
    name = tag.lower().rpartition(":")[2]
    for field, twins in SOURCES.items():
        for twin, sources in twins.items():
            if any(t.lower().rpartition(":")[2] == name for t in [twin] + sources):
                return field
    for field, sources in NO_TWIN.items():
        if any(t.lower().rpartition(":")[2] == name for t in sources):
            return field
    return {"description": "caption", "subject": "keywords", "rights": "copyright"}.get(name)


def preserve_name(path):
    """Before a rename: the photo's name (no extension) as PreservedFileName in its sidecar (made from the
    RAW's own XMP when the write rule allows a new one)."""
    side = sidecar_path(path)
    if not os.path.isfile(side):
        _exiftool(["-q", "-q", "-m", "-tagsFromFile", path, "-xmp:all", "-o", side, path], check=False)
    _exiftool(["-q", "-q", "-m", "-overwrite_original",
               "-XMP-xmpMM:PreservedFileName=%s" % os.path.splitext(os.path.basename(path))[0], side])


def edit_ops(path, set_fields, clear_fields):
    """The marker changes of an edit of a protected camera file: a set replaces a marker; a clear of a
    value the file itself holds hides it (else any marker goes)."""
    ops = [("set", f) for f in set_fields]
    if clear_fields:
        own = _read_tags(path, [src for f in clear_fields for twins in SOURCES.get(f, {}).values() for src in twins])
        for field in clear_fields:
            if field == "gps":
                value = _gps_value(own)
                value = None if value is None else "%s,%s" % value
            else:
                value = next((own[src] for twins in SOURCES.get(field, {}).values() for src in twins
                              if not _empty(own.get(src))), None)
            ops.append(("hide", field, value, None) if value is not None else ("unhide", field))
    return ops


def _sidecar_value(path, field):
    """The field's value in the photo's sidecar now (as the read rule compares it), or None."""
    side = sidecar_path(path)
    if not os.path.isfile(side) or field not in FIELDS:
        return None
    proc = _exiftool(["-j", "-n", "-q", "-q"] + ["-" + t for t in FIELDS[field]["sidecar"]] + [side], check=False)
    try:
        record = (json.loads(proc.stdout or "[]") or [{}])[0]
    except ValueError:
        record = {}
    return _record_value(record, field)


def settle_conflict(path, field, choice):
    """A value set outside PhotoShell after ``field`` was hidden: "keep" (stays hidden, this value too) or
    "use" (the marker goes: the sidecar's value shows)."""
    if choice == "keep":
        keep_hidden(path, field, _sidecar_value(path, field))
    elif choice == "use":
        unhide(path, field)
    else:
        raise ValueError("keep or use")


def written(path, fields):
    """A step wrote ``fields`` into the photo itself (not protected): its value is the truth, markers go."""
    marks = markers(path)
    gone = [f for f in fields if f in marks]
    if gone:
        stage(path, [("set", f) for f in gone])
        commit(path)


# ---------------------------------------------------------------------------
# CLI (the scripts)
# ---------------------------------------------------------------------------

def _say(line):
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def main(argv):
    if not argv:
        sys.stderr.write("usage: raw_protect.py check|target|hidden|stage|commit|abort|hide|unhide|keep|rename|"
                         "reconcile|policy ...\n")
        return 1
    cmd, args = argv[0], argv[1:]
    if cmd == "check":                        # check [--in-file] (--files-from LIST | FILE...)
        in_file = args[:1] == ["--in-file"]
        args = args[1:] if in_file else args
        files = args
        if args[:1] == ["--files-from"]:
            with open(args[1], encoding="utf-8", errors="surrogateescape") as fh:
                files = [l.rstrip("\n") for l in fh if l.strip()]
        found = refused(files, in_file=in_file)
        for item in found:
            _say("@@refused " + json.dumps(item, ensure_ascii=False))
        return 4 if found else 0
    if cmd == "begin":                        # begin FILE: prints the step's target (4: refused)
        try:
            _say(begin(args[0]))
        except Refused as exc:
            sys.stderr.write("%s: %s\n" % (os.path.basename(args[0]), exc))
            return 4
        except RuntimeError as exc:
            sys.stderr.write("%s: %s\n" % (os.path.basename(args[0]), exc))
            return 1
        return 0
    if cmd == "commit-shadow":                # commit-shadow FILE SHADOW FIELD...
        try:
            for field in commit_shadow(args[0], args[1], args[2:]):
                _say("skipped %s" % field)
        except RuntimeError as exc:
            sys.stderr.write("%s: %s\n" % (os.path.basename(args[0]), exc))
            return 1
        return 0
    if cmd == "stage-edit":                   # stage-edit FILE SET_FIELDS CLEAR_FIELDS (comma lists)
        ops = edit_ops(args[0], [f for f in args[1].split(",") if f], [f for f in args[2].split(",") if f])
        stage(args[0], ops, owner=os.getppid())
        _say(" ".join(op[1] for op in ops if op[0] == "hide"))
        return 0
    if cmd == "restore":                      # restore FILE FIELD
        stage(args[0], [("restore", args[1])])
        commit(args[0])
        return 0
    if cmd == "conflict":                     # conflict FILE FIELD keep|use
        settle_conflict(args[0], args[1], args[2])
        return 0
    if cmd == "preserve-name":                # preserve-name FILE (its sidecar)
        preserve_name(args[0])
        return 0
    if cmd == "field-of":                     # field-of TAG
        _say(field_of_tag(args[0]) or "")
        return 0
    if cmd == "written":                      # written FILE FIELD...
        written(args[0], args[1:])
        return 0
    if cmd == "apply-view":                   # apply-view PHOTO TARGET (Sync: the export of PHOTO)
        try:
            apply_view(args[0], args[1])
        except RuntimeError as exc:
            sys.stderr.write("%s: %s\n" % (os.path.basename(args[0]), exc))
            return 1
        return 0
    if cmd == "kind":                         # kind FILE: file | sidecar | refuse
        _say(write_target(args[0])["kind"] if protected() else "file")
        return 0
    if cmd == "target":
        _say(json.dumps(write_target(args[0]), ensure_ascii=False))
        return 0
    if cmd == "hidden":                       # hidden FILE [FIELD]: exit 0 when (that field is) hidden
        marks = markers(args[0])
        if len(args) > 1:
            return 0 if args[1] in marks else 1
        _say(" ".join(sorted(marks)))
        return 0 if marks else 1
    if cmd == "stage":                        # stage FILE OPS-JSON
        stage(args[0], [tuple(op) for op in json.loads(args[1])], owner=os.getppid())
        return 0
    if cmd == "commit":
        commit(args[0])
        return 0
    if cmd == "abort":
        abort(args[0])
        return 0
    if cmd == "hide":
        hide(args[0], args[1], args[2] if len(args) > 2 else None, args[3] if len(args) > 3 else None)
        return 0
    if cmd == "unhide":
        unhide(args[0], args[1])
        return 0
    if cmd == "keep":
        keep_hidden(args[0], args[1], args[2] if len(args) > 2 else None)
        return 0
    if cmd == "rename":
        rename(args[0], args[1])
        return 0
    if cmd == "reconcile":
        reconcile(args[0])
        return 0
    if cmd == "protected":
        return 0 if protected() else 1
    sys.stderr.write("raw_protect.py: unknown command %s\n" % cmd)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
