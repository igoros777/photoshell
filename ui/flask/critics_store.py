"""The critics' reviews, kept per shoot: ``<shoot>/.photoshell/critics.json``.

One file per shoot (the folder holding originals/ and processed/ above the
photo, else the photo's own folder: raw_protect.shoot_of). A review's shot is
keyed by its capture identity, so an original and its finished edit share
one history and renames don't matter; a photo without one is keyed by its
path relative to the shoot and follows PhotoShell's renames
(follow_renames, from the run's rename hook). Paths in a review are relative
to the shoot.

Answers are frozen once stored: round 2 and outcomes are added beside them.
Writes are atomic (a temporary file, then a rename) under a lock, re-reading
the file first, so two runs on one shoot keep both reviews. Nothing here
touches a photo.
"""

import json
import os
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone

VERSION = 1
OUTCOMES = ("changed_pick", "new_edit", "another_use", "disagree")
NOTE_CAP = 1000
_lock = threading.RLock()


class StoreError(OSError):
    """The shoot's critics.json couldn't be written (the review is shown, not kept)."""


def store_path(shoot):
    return os.path.join(shoot, ".photoshell", "critics.json")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _empty():
    return {"version": VERSION, "reviews": []}


def _read(shoot, strict=False):
    """(data, damaged): the shoot's reviews; a file that isn't valid JSON reads as none (damaged True).
    A file that can't be read (an I/O error) isn't damaged: it reads as none, or (``strict``, before a
    write) raises StoreError, so the history is never set aside for it."""
    try:
        with open(store_path(shoot), encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return _empty(), False
    except ValueError:
        return _empty(), True
    except OSError as exc:
        if strict:
            raise StoreError(exc.errno, "can't read %s: %s" % (store_path(shoot), exc.strerror or exc)) from None
        return _empty(), False
    if not isinstance(data, dict) or not isinstance(data.get("reviews"), list):
        return _empty(), True
    return data, False


def _write(shoot, data, damaged):
    path = store_path(shoot)
    folder = os.path.dirname(path)
    try:
        os.makedirs(folder, exist_ok=True)
        if damaged and os.path.exists(path):       # (set aside, never overwritten: the photographer's record)
            os.replace(path, "%s.damaged-%d" % (path, time.time()))
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".critics-", suffix=".json")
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


def _change(shoot, fn):
    """Re-read the shoot's file, apply ``fn(data)``, write it back atomically; ``fn``'s result."""
    with _lock:
        data, damaged = _read(shoot, strict=True)
        result = fn(data)
        _write(shoot, data, damaged)
        return result


def add_review(shoot, review):
    """Keep ``review`` (an id and created_at are given when it has none); the review as kept."""
    review = dict(review)
    review.setdefault("id", uuid.uuid4().hex)
    review.setdefault("created_at", _now())
    review.setdefault("round2", [])
    review.setdefault("outcomes", [])

    def add(data):
        data["reviews"].append(review)
        return review
    return _change(shoot, add)


def _find(data, review_id):
    for review in data["reviews"]:
        if review.get("id") == review_id:
            return review
    raise KeyError(review_id)


def update_review(shoot, review_id, fn):
    """Apply ``fn(review)`` to a kept review (re-read first); the review as kept. KeyError if there's none."""
    def update(data):
        review = _find(data, review_id)
        fn(review)
        return review
    return _change(shoot, update)


def review(shoot, review_id):
    """A kept review, or None."""
    try:
        return _find(_read(shoot)[0], review_id)
    except KeyError:
        return None


def reviews_for(shoot, key, rel_path):
    """The shot's reviews, newest first: by capture identity ``key``, else (key None) by its path
    relative to the shoot."""
    data, _ = _read(shoot)
    def match(r):
        shot = r.get("shot") or {}
        if key:
            return shot.get("key") == key
        return not shot.get("key") and rel_path in (shot.get("files") or [])
    found = [(i, r) for i, r in enumerate(data["reviews"]) if match(r)]
    found.sort(key=lambda ir: (ir[1].get("created_at") or "", ir[0]), reverse=True)    # (same second: file order)
    return [r for _, r in found]


def cached(shoot, rendition_hash, brief_hash, model, prompt_version):
    """A kept answer to the same question (any shot in the shoot: the same picture, uses, model and prompt
    version), or None. Only answers ("ok"), never a missing one."""
    data, _ = _read(shoot)
    for r in reversed(data["reviews"]):
        if ((r.get("rendition") or {}).get("hash") != rendition_hash or r.get("brief_hash") != brief_hash
                or r.get("prompt_version") != prompt_version):
            continue
        for critic in r.get("critics") or []:
            if critic.get("model") == model and critic.get("status") == "ok":
                return dict(critic, from_review=r.get("id"))
    return None


def costs(shoot, model, uses):
    """What ``model``'s answers for ``uses`` uses cost in this shoot (round 1, asked, not reused): the
    estimate's evidence once there are a few."""
    data, _ = _read(shoot)
    return [c["cost"] for r in data["reviews"] for c in r.get("critics") or []
            if c.get("model") == model and c.get("status") == "ok" and not c.get("cached")
            and len(c.get("answers") or []) == uses and isinstance(c.get("cost"), (int, float))]


def cached_round2(shoot, review_id, purpose, model, peer_hash):
    """A kept round-2 answer of ``model`` for this review's use, given the same peers, or None."""
    found = review(shoot, review_id)
    for entry in (found or {}).get("round2") or []:
        if entry.get("purpose") != purpose:
            continue
        for critic in entry.get("critics") or []:
            if critic.get("model") == model and critic.get("status") == "ok" and critic.get("peer_hash") == peer_hash:
                return critic
    return None


def set_outcome(shoot, review_id, kind, on, note):
    """Turn an outcome of a review on (with an optional note) or off; the review's outcomes."""
    if kind not in OUTCOMES:
        raise ValueError("Unknown outcome: %s" % kind)
    note = note.strip()[:NOTE_CAP] if isinstance(note, str) and note.strip() else None

    def toggle(review):
        kept = [o for o in review.get("outcomes") or [] if o.get("kind") != kind]
        if on:
            kept.append({"kind": kind, "note": note, "at": _now()})
        review["outcomes"] = kept
    return update_review(shoot, review_id, toggle)["outcomes"]


def tally(shoot):
    """In this shoot: the number of reviews, and of reviews with each outcome."""
    data, _ = _read(shoot)
    out = {"reviews": len(data["reviews"]), **{k: 0 for k in OUTCOMES}}
    for r in data["reviews"]:
        for kind in {o.get("kind") for o in r.get("outcomes") or []}:
            if kind in out:
                out[kind] += 1
    return out


def follow_renames(pairs):
    """Reviews follow photos a run (or an undo) renamed or moved: (old, new) absolute paths. A path-keyed
    shot is found by its new path from now on; every review's paths are kept current for display."""
    import raw_policy
    by_shoot = {}
    for old, new in pairs:
        shoot = raw_policy.lib().shoot_of(old)
        if os.path.isfile(store_path(shoot)):
            by_shoot.setdefault(shoot, []).append((old, new))
    for shoot, moves in by_shoot.items():
        renames = {}
        for old, new in moves:
            rel_new = os.path.relpath(os.path.abspath(new), shoot)
            if not rel_new.startswith(".."):        # (moved out of the shoot: its old path stays)
                renames[os.path.relpath(os.path.abspath(old), shoot)] = rel_new

        def apply(data):
            for r in data["reviews"]:
                shot = r.get("shot") or {}
                shot["files"] = [renames.get(f, f) for f in shot.get("files") or []]
                if shot.get("show") in renames:
                    shot["show"] = renames[shot["show"]]
                rendition = r.get("rendition") or {}
                if rendition.get("source") in renames:
                    rendition["source"] = renames[rendition["source"]]
        if renames:
            _change(shoot, apply)


def follow_rename(old, new):
    follow_renames([(old, new)])
