"""One frame I nearly missed: starting a session (scores, shortlists, order) and its estimate."""

import hashlib
import json
import os
import time

import app as app_module
import nearly_store
import user_settings
from nearly_helpers import frame, shoot, when
from script_helpers import needs_tools
from test_critics_run import _post, _wait, keyed  # noqa: F401

pytestmark = needs_tools("convert", "exiftool")


def _body(root, **extra):
    return dict({"path": str(root), "use": "fine_art", "rounds": 10, "gap": 5, "bits": 10}, **extra)


def _start(client, root, status=200, **extra):
    r = _post(client, "/api/nearly/start", _body(root, **extra))
    assert r.status_code == status, r.get_json()
    if status != 200:
        return r.get_json()
    job = _wait(r.get_json()["job_id"], timeout=120)
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    return job


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def test_the_estimate_counts_rounds_scoring_and_cost(keyed, tmp_path, cloud_stub):  # noqa: F811
    root, frames, exports = shoot(tmp_path)
    got = _post(keyed, "/api/nearly/estimate", _body(root)).get_json()
    assert got["picks"] == 3 and got["rounds"] == 3 and got["to_score"] == 9
    assert got["shoot"] == "2026-11-20 Longwood Gardens"
    assert got["cost"] > 0 and got["cap"] == 5.0 and got["chooser"] == "Claude Haiku 5.5"
    job = _wait(_post(keyed, "/api/ai/critics", {"files": [str(frames[1])], "uses": ["fine_art"], "brief": None,
                                                  "rendition": "camera_preview"}).get_json()["job_id"])
    assert job["status"] == "done"
    again = _post(keyed, "/api/nearly/estimate", _body(root)).get_json()
    assert again["cost"] < got["cost"]                                   # (pick 1's critics answered already: free)


def test_start_scores_then_builds_shortlists(keyed, tmp_path, cloud_stub):  # noqa: F811
    root, frames, exports = shoot(tmp_path)
    before = {str(p): _sha(p) for p in list(frames.values()) + list(exports.values())}
    job = _start(keyed, root)
    cull_json = root / "originals" / "photo_cameras" / "Z9" / "photos" / ".photoshell" / "cull.json"
    assert cull_json.exists()
    session, = nearly_store.sessions(str(root))
    assert job["result"]["session"] == session["id"] and len(session["rounds"]) == 3
    for r in session["rounds"]:
        assert r["shortlist"] and all(s.startswith("originals/") for s in r["shortlist"])
        assert r["pick"]["show"].startswith("originals/") and r["pick"]["export"].startswith("processed/")
        assert r["challenger"] is None and r["left"] is None and r["vote"] is None
    first = [r for r in session["rounds"] if r["pick"]["show"].endswith("DSC_0001.JPG")][0]
    assert [os.path.basename(s) for s in first["shortlist"]][:2] == ["DSC_0002.JPG", "DSC_0003.JPG"]
    assert {str(p): _sha(p) for p in before} == before                     # (nothing written to a photo)


def test_unplayed_picks_come_first(keyed, tmp_path, cloud_stub):  # noqa: F811
    root, frames, exports = shoot(tmp_path)
    _start(keyed, root)
    first, = nearly_store.sessions(str(root))

    def play(s):
        for r in s["rounds"]:
            if not r["pick"]["show"].endswith("DSC_0007.JPG"):
                r["challenger"] = r["shortlist"][0]
    nearly_store.update_session(str(root), first["id"], play)
    for _ in range(3):
        _start(keyed, root)
        newest = nearly_store.sessions(str(root))[0]
        assert newest["rounds"][0]["pick"]["show"].endswith("DSC_0007.JPG")


def test_a_pick_with_no_different_frame_is_named(keyed, tmp_path, cloud_stub):  # noqa: F811
    root, frames, exports = shoot(tmp_path, picks=(1,), layout={1: (10, 0), 2: (10, 1)})
    frame(frames[2], seed=1, tags=when(10, 1, 2))                         # (the same picture again: a near-duplicate)
    job = _start(keyed, root)
    assert job["result"]["rounds"] == 0 and job["result"]["session"] is None
    assert [s["reason"] for s in job["result"]["skipped"]] == ["no different frame nearby"]
    assert nearly_store.sessions(str(root)) == []                       # (nothing to play: no session kept)


def test_unreadable_frames_are_left_out(keyed, tmp_path, cloud_stub):  # noqa: F811
    root, frames, exports = shoot(tmp_path)
    frames[2].write_bytes(frames[2].read_bytes()[:200])                    # (a truncated file)
    _start(keyed, root)
    session, = nearly_store.sessions(str(root))
    assert not any(s.endswith("DSC_0002.JPG") for r in session["rounds"] for s in r["shortlist"])


def test_starting_needs_picks_consent_and_a_key(client, tmp_path, cloud_stub):
    root, frames, exports = shoot(tmp_path, picks=())
    user_settings.save({"critics_consent": True})
    client.put("/api/ai/keys/anthropic", data=json.dumps({"key": "sk-ant-x-1234"}), content_type="application/json")
    assert "No picks in this shoot" in _start(client, root, status=400)["error"]
    root2, _, _ = shoot(tmp_path / "two")
    user_settings.save({"critics_consent": False})
    assert "Agree to send pictures" in _start(client, root2, status=400)["error"]
    user_settings.save({"critics_consent": True})
    client.delete("/api/ai/keys/anthropic")
    assert "Add a key in Settings" in _start(client, root2, status=400)["error"]
