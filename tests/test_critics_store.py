"""The critics' reviews, one history per shot in its shoot (ui/flask/critics_store.py)."""

import json
import os
import threading

import pytest

import critics_store as store
from script_helpers import make_jpeg, needs_tools
from test_inbox import _run
from test_undo import stubs  # noqa: F401  (fixture: ollama + curl stubs on PATH)

KEY = "2026:10:10 17:07:39|42|NIKON Z 9"


def _review(key=KEY, files=("originals/jpg/DSC_0001.JPG",), hash_="h1", brief="b1", model="cloud:anthropic/m",
            version="critics-1"):
    return {"shot": {"key": key, "show": files[0], "files": list(files)},
            "rendition": {"kind": "camera_preview", "source": files[0], "hash": hash_, "width": 600, "height": 400},
            "brief": {"purposes": ["fine_art"], "custom": None}, "brief_hash": brief, "prompt_version": version,
            "threshold": 3,
            "critics": [{"provider": "anthropic", "model": model, "round": 1, "at": "t", "status": "ok", "error": None,
                         "answers": [{"purpose": "fine_art", "score": 8}], "usage": {"input": 1, "output": 1},
                         "cost": 0.05},
                        {"provider": "openai", "model": "cloud:openai/m", "round": 1, "at": "t", "status": "missing",
                         "error": "timed out", "answers": [], "usage": None, "cost": 0}],
            "round2": [], "outcomes": []}


def test_a_review_is_kept_in_the_shoot(tmp_path):
    added = store.add_review(str(tmp_path), _review())
    assert added["id"] and added["created_at"]
    data = json.loads((tmp_path / ".photoshell" / "critics.json").read_text())
    assert data["version"] == 1 and [r["id"] for r in data["reviews"]] == [added["id"]]
    assert store.store_path(str(tmp_path)) == str(tmp_path / ".photoshell" / "critics.json")


def test_one_history_for_an_original_and_its_export(tmp_path):
    first = store.add_review(str(tmp_path), _review())
    second = store.add_review(str(tmp_path), _review(files=("processed/full/lewes_0001.jpg",)))
    store.add_review(str(tmp_path), _review(key="2026:10:10 17:08:00|1|NIKON Z 9"))
    found = store.reviews_for(str(tmp_path), KEY, "processed/full/whatever.jpg")
    assert [r["id"] for r in found] == [second["id"], first["id"]]            # (newest first)
    assert store.reviews_for(str(tmp_path / "nothing-here"), KEY, "x.jpg") == []


def test_two_writers_keep_both_reviews(tmp_path):
    threads = [threading.Thread(target=store.add_review, args=(str(tmp_path), _review())) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(store.reviews_for(str(tmp_path), KEY, "")) == 20


def test_an_update_rereads_before_it_writes(tmp_path):
    review = store.add_review(str(tmp_path), _review())
    store.add_review(str(tmp_path), _review())          # (another writer meanwhile)
    store.update_review(str(tmp_path), review["id"], lambda r: r["round2"].append({"purpose": "fine_art"}))
    reviews = store.reviews_for(str(tmp_path), KEY, "")
    assert len(reviews) == 2 and [r["round2"] for r in reviews if r["id"] == review["id"]] == [[{"purpose": "fine_art"}]]
    with pytest.raises(KeyError):
        store.update_review(str(tmp_path), "no-such-review", lambda r: None)


def test_the_cache_matches_hash_brief_model_version(tmp_path):
    store.add_review(str(tmp_path), _review())
    hit = store.cached(str(tmp_path), "h1", "b1", "cloud:anthropic/m", "critics-1")
    assert hit["answers"] == [{"purpose": "fine_art", "score": 8}]
    for args in (("h2", "b1", "cloud:anthropic/m", "critics-1"), ("h1", "b2", "cloud:anthropic/m", "critics-1"),
                 ("h1", "b1", "cloud:anthropic/other", "critics-1"), ("h1", "b1", "cloud:anthropic/m", "critics-2")):
        assert store.cached(str(tmp_path), *args) is None
    assert store.cached(str(tmp_path), "h1", "b1", "cloud:openai/m", "critics-1") is None     # (missing isn't kept)


def test_round_two_is_cached_by_peer_hash(tmp_path):
    review = store.add_review(str(tmp_path), _review())
    entry = {"provider": "anthropic", "model": "cloud:anthropic/m", "round": 2, "status": "ok", "peer_hash": "p1",
             "answers": [{"purpose": "fine_art", "opposing_case": "x"}]}
    store.update_review(str(tmp_path), review["id"],
                        lambda r: r["round2"].append({"purpose": "fine_art", "peer_hash": "p1", "critics": [entry]}))
    assert store.cached_round2(str(tmp_path), review["id"], "fine_art", "cloud:anthropic/m", "p1") == entry
    assert store.cached_round2(str(tmp_path), review["id"], "fine_art", "cloud:anthropic/m", "p2") is None


def test_outcomes_toggle_and_tally(tmp_path):
    a = store.add_review(str(tmp_path), _review())
    b = store.add_review(str(tmp_path), _review())
    store.set_outcome(str(tmp_path), a["id"], "changed_pick", True, None)
    store.set_outcome(str(tmp_path), a["id"], "disagree", True, "  The sky is the point.  ")
    store.set_outcome(str(tmp_path), b["id"], "new_edit", True, None)
    outcomes = store.set_outcome(str(tmp_path), b["id"], "new_edit", True, None)       # (on twice: once)
    assert [o["kind"] for o in outcomes] == ["new_edit"]
    assert store.tally(str(tmp_path)) == {"reviews": 2, "changed_pick": 1, "new_edit": 1, "another_use": 0,
                                          "disagree": 1}
    store.set_outcome(str(tmp_path), a["id"], "changed_pick", False, None)
    reviews = {r["id"]: r for r in store.reviews_for(str(tmp_path), KEY, "")}
    assert [(o["kind"], o["note"]) for o in reviews[a["id"]]["outcomes"]] == [("disagree", "The sky is the point.")]
    with pytest.raises(ValueError):
        store.set_outcome(str(tmp_path), a["id"], "liked_it", True, None)
    assert store.tally(str(tmp_path / "elsewhere"))["reviews"] == 0


def test_a_path_keyed_review_follows_a_rename(tmp_path):
    (tmp_path / "originals").mkdir()
    (tmp_path / "processed").mkdir()                    # (tmp_path is the shoot)
    store.add_review(str(tmp_path), _review(key=None, files=("loose/a.jpg",)))
    assert len(store.reviews_for(str(tmp_path), None, "loose/a.jpg")) == 1
    store.follow_renames([(str(tmp_path / "loose" / "a.jpg"), str(tmp_path / "loose" / "2026-10-10_a.jpg"))])
    assert store.reviews_for(str(tmp_path), None, "loose/a.jpg") == []
    moved, = store.reviews_for(str(tmp_path), None, "loose/2026-10-10_a.jpg")
    assert moved["shot"]["show"] == "loose/2026-10-10_a.jpg" and moved["rendition"]["source"] == "loose/2026-10-10_a.jpg"


def test_an_unwritable_shoot_raises_StoreError(tmp_path):
    (tmp_path / ".photoshell").write_text("a file where the folder would be")   # (root ignores chmod)
    with pytest.raises(store.StoreError):
        store.add_review(str(tmp_path), _review())
    assert store.reviews_for(str(tmp_path), KEY, "") == []


def test_a_damaged_file_is_set_aside_not_lost(tmp_path):
    (tmp_path / ".photoshell").mkdir()
    (tmp_path / ".photoshell" / "critics.json").write_text("{not json")
    assert store.reviews_for(str(tmp_path), KEY, "") == []
    store.add_review(str(tmp_path), _review())
    kept = [n for n in os.listdir(tmp_path / ".photoshell") if n.startswith("critics.json.damaged-")]
    assert len(kept) == 1 and (tmp_path / ".photoshell" / kept[0]).read_text() == "{not json"


@needs_tools("convert", "exiftool")
def test_a_rename_run_carries_the_reviews_paths(client, tmp_path, stubs):  # noqa: F811
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg", {"DateTimeOriginal": "2024:04:30 07:00:00", "Model": "X-T3"})
    store.add_review(str(photos), _review(key="2024:04:30 07:00:00||X-T3", files=("a.jpg",)))
    _run(client, {"photo_dir": str(photos), "enable_geo_rename": True})
    (renamed,) = [p for p in os.listdir(photos) if p.endswith(".jpg")]
    review, = store.reviews_for(str(photos), "2024:04:30 07:00:00||X-T3", "")
    assert review["shot"]["files"] == [renamed]
