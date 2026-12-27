"""The final review's findings, each pinned (C1, C2, I1, I2, I4, the store's read errors)."""

import io
import json

import pytest
from PIL import Image

import ai_keys
import app as app_module
import critics_shots as cs
import critics_store
import user_settings
from script_helpers import make_jpeg, make_nef, needs_tools
from test_critics_run import _ask, _photo, _post, keyed, scoring  # noqa: F401

pytestmark = needs_tools("convert", "exiftool")


# C1: an unexpected error in one critic's request keeps the others' paid answers
def test_an_unexpected_error_in_one_critic_keeps_the_others(keyed, tmp_path, cloud_stub, monkeypatch):  # noqa: F811
    lib = ai_keys.cloud_lib()
    real = lib.ask

    def flaky(model_id, *args, **kw):
        if model_id.startswith("cloud:openai/"):
            raise RuntimeError("the connection broke mid-answer")
        return real(model_id, *args, **kw)
    monkeypatch.setattr(lib, "ask", flaky)
    photos = [_photo(tmp_path, "DSC_%04d.jpg" % i) for i in range(1, 3)]
    job = _ask(keyed, photos)
    assert job["status"] == "done"
    for shot in job["result"]["shots"]:
        status = {c["provider"]: c["status"] for c in shot["review"]["critics"]}
        assert status == {"anthropic": "ok", "openai": "missing", "google": "ok"}
        openai = [c for c in shot["review"]["critics"] if c["provider"] == "openai"][0]
        assert "connection broke" in openai["error"]
    assert job["progress"]["openai"] == [2, 2]
    assert len(keyed.get("/api/ai/critics", query_string={"path": str(photos[0])}).get_json()["reviews"]) == 1


def test_a_model_not_in_the_catalog_is_refused_in_settings(client):
    r = client.post("/api/user_settings", data=json.dumps({"critics_models": {"openai": "cloud:openai/gpt-9-not-listed"}}),
                    content_type="application/json")
    assert r.status_code == 400


# C2: a JPEG comment is metadata too: never sent
def test_a_jpeg_comment_never_goes_out(tmp_path):
    path = tmp_path / "c.jpg"
    Image.new("RGB", (900, 600), (90, 120, 60)).save(path, "JPEG", comment=b"shot by Jane Photographer, Lewes")
    shot, = cs.shots_for([str(path)])
    r = cs.rendition(shot, "camera_preview", True)
    for data in (r["jpeg"], r["feed"], ai_keys.cloud_lib().prepare_image(str(path))):
        assert b"Jane Photographer" not in data and "comment" not in Image.open(io.BytesIO(data)).info


# I1: two frames with the same second and no sub-seconds are two shots
NOSUB = {"DateTimeOriginal": "2026:10:10 17:07:39", "Model": "DJI Mavic"}


def _bracket(tmp_path):
    shoot = tmp_path / "shoot"
    a = make_jpeg(shoot / "originals" / "jpg" / "DJI_0001.JPG", NOSUB, size="300x200", color="green")
    b = make_jpeg(shoot / "originals" / "jpg" / "DJI_0002.JPG", NOSUB, size="300x200", color="blue")
    export = make_jpeg(shoot / "processed" / "full" / "DJI_0001.jpg", NOSUB, size="300x200", color="green")
    return shoot, a, b, export


def test_frames_sharing_a_second_without_subseconds_are_told_apart(tmp_path):
    shoot, a, b, export = _bracket(tmp_path)
    shot_a, = cs.shots_for([str(a)])
    shot_b, = cs.shots_for([str(b)])
    assert shot_a["key"] != shot_b["key"]
    assert cs.finished_edit(shot_a) == str(export)
    assert cs.finished_edit(shot_b) is None                          # (not A's export)
    assert cs.shots_for([str(export)])[0]["key"] == shot_a["key"]    # (the export shares A's history)
    assert cs.camera_preview_of(str(export)) == str(a)


def test_a_bracket_frame_doesnt_show_its_neighbours_review(keyed, tmp_path, cloud_stub):  # noqa: F811
    shoot, a, b, export = _bracket(tmp_path)
    _ask(keyed, [a])
    assert len(keyed.get("/api/ai/critics", query_string={"path": str(a)}).get_json()["reviews"]) == 1
    assert keyed.get("/api/ai/critics", query_string={"path": str(b)}).get_json()["reviews"] == []


# I2: the outcome and argue endpoints find the review from any of the shot's files
def test_an_outcome_from_the_raw_of_a_loose_pair(keyed, tmp_path, cloud_stub):  # noqa: F811
    trip = tmp_path / "trip"
    jpg = make_jpeg(trip / "jpg" / "DSC_0001.JPG", {"DateTimeOriginal": "2026:10:10 17:07:39", "Model": "Z"},
                    size="900x600", color="green")
    nef = make_nef(trip / "raw" / "DSC_0001.NEF", {"DateTimeOriginal": "2026:10:10 17:07:39", "Model": "Z"})
    job = _ask(keyed, [jpg])
    review = job["result"]["shots"][0]["review"]
    assert sorted(job["result"]["shots"][0]["files"]) == sorted([str(jpg), str(nef)])
    got = keyed.get("/api/ai/critics", query_string={"path": str(nef)}).get_json()
    assert [r["id"] for r in got["reviews"]] == [review["id"]]
    r = _post(keyed, "/api/ai/critics/outcome", {"review_id": review["id"], "file": str(nef), "kind": "new_edit",
                                                 "on": True})
    assert r.status_code == 200, r.get_json()


# I4: a shot no critic answered is said to be so, not "reviewed"
def test_a_shot_no_critic_answered_is_reported(keyed, tmp_path, cloud_stub):  # noqa: F811
    photo = _photo(tmp_path)
    cloud_stub.reply = scoring({}, status={"anthropic": 401, "openai": 401, "google": 401})
    job = _ask(keyed, [photo])
    shot = job["result"]["shots"][0]
    assert shot["kept"] is False and "no critic answered" in shot["failed"]
    assert "Claude" in shot["failed"]


# Re-graded: a read error isn't damage — the history is never set aside for it
def test_a_read_error_doesnt_set_the_history_aside(tmp_path, monkeypatch):
    critics_store.add_review(str(tmp_path), {"shot": {"key": "k", "files": []}, "critics": []})
    real_open = open

    def failing(path, *args, **kw):
        if str(path).endswith("critics.json") and "r" in (args[0] if args else kw.get("mode", "r")):
            raise OSError(5, "Input/output error")
        return real_open(path, *args, **kw)
    monkeypatch.setattr("builtins.open", failing)
    with pytest.raises(critics_store.StoreError):
        critics_store.add_review(str(tmp_path), {"shot": {"key": "k", "files": []}, "critics": []})
    monkeypatch.setattr("builtins.open", real_open)
    assert not [p for p in (tmp_path / ".photoshell").iterdir() if ".damaged-" in p.name]
    assert len(critics_store.reviews_for(str(tmp_path), "k", "")) == 1
