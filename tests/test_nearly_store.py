"""One frame I nearly missed: sessions and rounds kept per shoot (nearly_store, on shoot_store)."""

import json
import threading

import pytest

import nearly_store as store


def _round(key, challenger=None, vote=None):
    return {"pick": {"key": key, "show": "originals/%s.JPG" % key, "export": None}, "shortlist": [],
            "challenger": challenger, "chooser": None, "left": None, "vote": vote, "why": None, "voted_at": None,
            "reviews": {"pick": None, "challenger": None}, "outcomes": []}


def _session(rounds, use="fine_art"):
    return {"use": {"id": use, "name": "Fine art or exhibition"}, "gap": 5, "bits": 10, "rounds": rounds}


def test_a_session_is_kept_in_the_shoot(tmp_path):
    kept = store.add_session(str(tmp_path), _session([_round("a")]))
    assert kept["id"] and kept["created_at"] and kept["spent"] == 0 and kept["stopped_at_cap"] is False
    data = json.loads((tmp_path / ".photoshell" / "nearly_missed.json").read_text())
    assert data["version"] == 1 and [s["id"] for s in data["sessions"]] == [kept["id"]]
    assert store.session(str(tmp_path), kept["id"])["rounds"][0]["pick"]["key"] == "a"
    assert store.session(str(tmp_path), "nope") is None


def test_two_writers_keep_both_sessions(tmp_path):
    threads = [threading.Thread(target=store.add_session, args=(str(tmp_path), _session([]))) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(store.sessions(str(tmp_path))) == 20


def test_an_update_rereads_and_a_missing_session_is_a_key_error(tmp_path):
    a = store.add_session(str(tmp_path), _session([_round("a")]))
    store.add_session(str(tmp_path), _session([]))
    store.update_session(str(tmp_path), a["id"], lambda s: s["rounds"][0].update(vote="pick"))
    assert store.session(str(tmp_path), a["id"])["rounds"][0]["vote"] == "pick"
    assert len(store.sessions(str(tmp_path))) == 2
    with pytest.raises(KeyError):
        store.update_session(str(tmp_path), "nope", lambda s: None)


def test_played_lists_earlier_challengers_per_pick(tmp_path):
    store.add_session(str(tmp_path), _session([_round("a", "originals/x.JPG"), _round("b", None)]))
    store.add_session(str(tmp_path), _session([_round("a", "originals/y.JPG")]))
    assert store.played(str(tmp_path)) == {"a": ["originals/x.JPG", "originals/y.JPG"]}


def test_the_tally_counts_voted_rounds():
    rounds = [_round("a", "x", "pick"), _round("b", "y", "challenger"), _round("c", "z", "same"),
              _round("d", "w", None)]
    assert store.tally(rounds) == {"rounds": 3, "kept": 1, "other": 1, "same": 1}


def test_an_unwritable_shoot_raises_StoreError(tmp_path):
    (tmp_path / ".photoshell").write_text("a file where the folder would be")
    with pytest.raises(store.StoreError):
        store.add_session(str(tmp_path), _session([]))


def test_a_pick_without_a_capture_time_is_known_by_its_path(tmp_path):
    a, b = _round(None, "originals/x.JPG"), _round(None, "originals/y.JPG")
    a["pick"]["show"], b["pick"]["show"] = "originals/p1.JPG", "originals/p2.JPG"
    store.add_session(str(tmp_path), _session([a, b]))
    assert store.played(str(tmp_path)) == {"originals/p1.JPG": ["originals/x.JPG"], "originals/p2.JPG": ["originals/y.JPG"]}
    assert store.pick_id({"key": None, "show": "originals/p1.JPG"}) == "originals/p1.JPG"
