"""Shots, their finished edits and the picture judged (ui/flask/critics_shots.py)."""

import hashlib
import io
import os

import pytest
from PIL import Image

import critics_shots as cs
from script_helpers import make_jpeg, make_nef, needs_tools

pytestmark = needs_tools("convert", "exiftool")
WHEN = {"DateTimeOriginal": "2026:10:10 17:07:39", "SubSecTimeOriginal": "42", "Model": "NIKON Z 9"}


def _shoot(tmp_path, export_name=None, export_tags=WHEN, raw=True):
    shoot = tmp_path / "2026-10-10 Lewes"
    jpg = make_jpeg(shoot / "originals" / "nikon" / "jpg" / "DSC_0001.JPG", WHEN, size="600x400", color="green")
    nef = make_nef(shoot / "originals" / "nikon" / "raw" / "DSC_0001.NEF", WHEN) if raw else None
    (shoot / "processed").mkdir(parents=True, exist_ok=True)
    export = None
    if export_name:
        export = make_jpeg(shoot / "processed" / "photos" / "exports" / "full" / export_name, export_tags,
                           size="600x400", color="blue")
    return shoot, jpg, nef, export


def test_capture_key():
    assert cs.capture_key(WHEN) == "2026:10:10 17:07:39|42|NIKON Z 9"
    assert cs.capture_key({"DateTimeOriginal": "2026:10:10 17:07:39"}) == "2026:10:10 17:07:39||"
    assert cs.capture_key({"Model": "NIKON Z 9"}) is None


def test_a_shot_is_its_files_and_its_shoot(tmp_path):
    shoot, jpg, nef, _ = _shoot(tmp_path)
    shot, = cs.shots_for([str(jpg)])
    assert shot["show"] == str(jpg) and shot["files"] == [str(jpg), str(nef)]
    assert shot["shoot"] == str(shoot) and shot["key"] == "2026:10:10 17:07:39|42|NIKON Z 9"
    assert cs.shots_for([str(nef), str(jpg)]) == [shot]                       # (one shot, shown from its JPG)


def test_a_finished_edit_is_found_by_capture_identity_after_a_rename(tmp_path):
    _, jpg, _, export = _shoot(tmp_path, "2026-10-10_lewes_0001.jpg")
    shot, = cs.shots_for([str(jpg)])
    assert cs.finished_edit(shot) == str(export)


def test_by_name(tmp_path):
    _, jpg, _, export = _shoot(tmp_path, "DSC_0001-Edit.jpg", export_tags=None)
    shot, = cs.shots_for([str(jpg)])
    assert cs.finished_edit(shot) == str(export)


def test_the_full_export_is_chosen_over_its_copies(tmp_path):
    shoot, jpg, _, export = _shoot(tmp_path, "lewes_0001.jpg")
    make_jpeg(shoot / "processed" / "social" / "instagram" / "lewes_0001.jpg", WHEN, size="1080x720")
    shot, = cs.shots_for([str(jpg)])
    assert cs.finished_edit(shot) == str(export)


def test_another_shots_export_isnt_matched(tmp_path):
    _, jpg, _, _ = _shoot(tmp_path, "lewes_0002.jpg", export_tags=dict(WHEN, SubSecTimeOriginal="43"))
    shot, = cs.shots_for([str(jpg)])
    assert cs.finished_edit(shot) is None


def test_none_falls_back(tmp_path):
    _, jpg, _, _ = _shoot(tmp_path)
    shot, = cs.shots_for([str(jpg)])
    assert cs.finished_edit(shot) is None
    with pytest.raises(cs.NoRendition, match="no finished edit"):
        cs.rendition(shot, "finished_edit", False)
    assert cs.rendition(shot, "camera_preview", False)["source"] == str(jpg)


def test_an_export_opened_finds_its_original(tmp_path):
    _, jpg, _, export = _shoot(tmp_path, "2026-10-10_lewes_0001.jpg")
    shot, = cs.shots_for([str(export)])
    assert shot["key"] == "2026:10:10 17:07:39|42|NIKON Z 9"
    assert cs.camera_preview_of(str(export)) == str(jpg)
    assert cs.finished_edit(shot) == str(export)
    assert cs.rendition(shot, "camera_preview", False)["source"] == str(jpg)
    assert cs.rendition(shot, "finished_edit", False)["source"] == str(export)


def test_an_export_without_an_original(tmp_path):
    shoot = tmp_path / "shoot"
    (shoot / "originals").mkdir(parents=True)
    export = make_jpeg(shoot / "processed" / "full" / "alone.jpg", size="300x200")
    shot, = cs.shots_for([str(export)])
    with pytest.raises(cs.NoRendition, match="camera preview not found"):
        cs.rendition(shot, "camera_preview", False)


def test_a_thumbnail_only_raw_has_no_rendition(tmp_path):
    nef = make_nef(tmp_path / "loose" / "DSC_0009.NEF", WHEN)
    shot, = cs.shots_for([str(nef)])
    with pytest.raises(cs.NoRendition, match="no usable preview"):
        cs.rendition(shot, "camera_preview", False)


def test_the_rendition_hash_is_of_the_bytes_sent(tmp_path):
    path = make_jpeg(tmp_path / "loose" / "vista.jpg", size="3000x2000", color="skyblue")
    shot, = cs.shots_for([str(path)])
    r = cs.rendition(shot, "camera_preview", True)
    assert hashlib.sha256(r["jpeg"]).hexdigest() == r["hash"] and r["kind"] == "camera_preview"
    assert (r["width"], r["height"]) == (3000, 2000)
    assert max(Image.open(io.BytesIO(r["jpeg"])).size) == 1568
    assert max(Image.open(io.BytesIO(r["feed"])).size) == 400
    assert cs.rendition(shot, "camera_preview", False)["feed"] is None
    assert cs.rendition(shot, "camera_preview", False)["hash"] == r["hash"]    # (the same picture, the same hash)
    assert os.path.getsize(path) > 0
