"""One frame I nearly missed: sessions and their rounds, kept per shoot in ``<shoot>/.photoshell/nearly_missed.json``
(shoot_store: atomic, locked, re-read before every write). Paths in a round are relative to the shoot; the critics'
reviews of a round's two frames live in critics.json (critics_store) and are named here by id."""

import os
import uuid
from datetime import datetime, timezone

import shoot_store

VERSION = 1
StoreError = shoot_store.StoreError


def store_path(shoot):
    return os.path.join(shoot, ".photoshell", "nearly_missed.json")


def _empty():
    return {"version": VERSION, "sessions": []}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read(shoot):
    return shoot_store.read(store_path(shoot), _empty, "sessions")[0]


def add_session(shoot, session):
    """Keep a new session (an id, created_at, spent 0 and stopped_at_cap false given); the session as kept."""
    session = dict(session)
    session.setdefault("id", uuid.uuid4().hex)
    session.setdefault("created_at", _now())
    session.setdefault("rounds", [])
    session.setdefault("spent", 0.0)
    session.setdefault("reserved", 0.0)           # (the estimates of rounds whose critics are still answering)
    session.setdefault("stopped_at_cap", False)

    def add(data):
        data["sessions"].append(session)
        return session
    return shoot_store.change(store_path(shoot), _empty, "sessions", add)


def update_session(shoot, session_id, fn):
    """Apply ``fn(session)`` to a kept session (re-read first); the session as kept. KeyError if there's none."""
    def update(data):
        for s in data["sessions"]:
            if s.get("id") == session_id:
                fn(s)
                return s
        raise KeyError(session_id)
    return shoot_store.change(store_path(shoot), _empty, "sessions", update)


def session(shoot, session_id):
    return next((s for s in _read(shoot)["sessions"] if s.get("id") == session_id), None)


def sessions(shoot):
    """The shoot's sessions, newest first."""
    found = list(enumerate(_read(shoot)["sessions"]))
    found.sort(key=lambda i_s: (i_s[1].get("created_at") or "", i_s[0]), reverse=True)
    return [s for _, s in found]


def pick_id(pick):
    """A pick's identity across sessions: its capture identity, else its path relative to the shoot."""
    return (pick or {}).get("key") or (pick or {}).get("show")


def played(shoot):
    """{pick key: [the challengers already shown for it, oldest first]} over the shoot's sessions."""
    out = {}
    for s in reversed(sessions(shoot)):
        for r in s.get("rounds") or []:
            if r.get("challenger"):
                out.setdefault(pick_id(r.get("pick")), []).append(r["challenger"])
    return out


def tally(rounds):
    """The voted rounds: how many, and how many kept the pick, chose the other frame, or called it the same."""
    voted = [r for r in rounds if r.get("vote") in ("pick", "challenger", "same")]
    return {"rounds": len(voted), "kept": sum(r["vote"] == "pick" for r in voted),
            "other": sum(r["vote"] == "challenger" for r in voted), "same": sum(r["vote"] == "same" for r in voted)}
