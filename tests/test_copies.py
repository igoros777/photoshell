"""Copies of a full export: same-named versions elsewhere under a shoot's
processed/ (Instagram versions) follow the export they were made from."""

import json
import os
import time

import pytest

import app as app_module
import copies
import runs
from script_helpers import make_jpeg, needs_tools, read_tag
from test_edit_metadata import _snapshot

FULL = "processed/photos/exports/full"


@pytest.fixture
def shoot(tmp_path):
    root = tmp_path / "lib" / "2026-10-10 Winterthur"
    (root / "originals" / "photo_cameras").mkdir(parents=True)
    for rel in (FULL + "/DSC_0001.jpg", FULL + "/DSC_0002.jpg", "processed/social/instagram/DSC_0001.JPG",
                "processed/social/instagram/posted/DSC_0001.jpg", "processed/social/instagram/DSC_0009.jpg",
                "processed/social/instagram/DSC_0001-crop.jpg", "processed/social/instagram/DSC_0001.txt"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    return root


def test_copies_of_a_full_export(shoot):
    full = str(shoot / FULL / "DSC_0001.jpg")
    assert copies.shoot_root(full) == str(shoot)
    assert copies.full_export_of(full) == full
    assert copies.copies_of(full) == [str(shoot / "processed/social/instagram/DSC_0001.JPG"),
                                      str(shoot / "processed/social/instagram/posted/DSC_0001.jpg")]
    assert copies.copies_of(str(shoot / FULL / "DSC_0002.jpg")) == []


def test_copies_match_case_and_extension(shoot):
    copy = str(shoot / "processed/social/instagram/DSC_0001.JPG")
    assert copies.full_export_of(copy) == str(shoot / FULL / "DSC_0001.jpg")
    assert copies.copies_of(copy) == []                             # only a full export has copies
    assert copies.full_export_of(str(shoot / "processed/social/instagram/DSC_0009.jpg")) is None
    assert copies.full_export_of(str(shoot / "processed/social/instagram/DSC_0001-crop.jpg")) is None


def test_collapse_keeps_copies_without_their_full_export(shoot):
    full = str(shoot / FULL / "DSC_0001.jpg")
    insta = str(shoot / "processed/social/instagram/DSC_0001.JPG")
    lone = str(shoot / "processed/social/instagram/DSC_0009.jpg")
    assert copies.collapse([insta, full, lone]) == [full, lone]
    assert copies.collapse([insta, lone]) == [insta, lone]


def test_no_copies_outside_a_shoot(tmp_path):
    root = tmp_path / "trip"
    for rel in ("processed/full/a.jpg", "processed/insta/a.jpg"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    assert copies.shoot_root(str(root / "processed/full/a.jpg")) is None
    assert copies.copies_of(str(root / "processed/full/a.jpg")) == []
    assert copies.collapse([str(root / "processed/insta/a.jpg"), str(root / "processed/full/a.jpg")]) == [
        str(root / "processed/insta/a.jpg"), str(root / "processed/full/a.jpg")]


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _wait(job_id):
    deadline = time.time() + 60
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            return job
        time.sleep(0.1)
    raise AssertionError("still running")


@needs_tools("convert", "exiftool")
def test_edit_with_copies_is_one_run_at_the_shoot(client, tmp_path):
    shoot = tmp_path / "2026-10-10 Winterthur"
    (shoot / "originals").mkdir(parents=True)
    full = shoot / FULL
    a = make_jpeg(full / "DSC_0001.jpg")
    b = make_jpeg(full / "DSC_0002.jpg")
    insta = make_jpeg(shoot / "processed/social/instagram/DSC_0001.jpg")
    posted = make_jpeg(shoot / "processed/social/instagram/posted/DSC_0001.jpg")
    original = _snapshot(shoot / "processed")
    body = {"enable_edit_metadata": True, "photo_dir": str(full), "with_copies": True,
            "edit_values": [{"file": str(a), "fields": {"caption": "Alpha", "gps": [47.5, 8.72]}},
                            {"file": str(b), "fields": {"caption": "Beta"}}]}
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["photo_dir"] == str(shoot)
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    for p in (a, insta, posted):
        assert read_tag(p, "IPTC:Caption-Abstract") == "Alpha"
        assert abs(float(read_tag(p, "GPSLatitude", numeric=True)) - 47.5) < 1e-6
    assert read_tag(b, "IPTC:Caption-Abstract") == "Beta"
    assert [x["counts"]["changed"] for x in runs.list_runs(str(shoot))] == [4]
    listed = client.get("/api/runs", query_string={"dir": str(full)}).get_json()["runs"]
    assert [(x["id"], x["folder"]) for x in listed] == [(r.get_json()["run_id"], str(shoot))]
    u = _post(client, "/api/runs/%s/undo" % listed[0]["id"], {"dir": str(shoot)})
    assert u.status_code == 202, u.get_json()
    assert _wait(u.get_json()["job_id"])["status"] == "done"
    assert _snapshot(shoot / "processed") == original
    # without with_copies, an edit is exactly its photos, rooted where it was asked
    r = _post(client, "/api/run", {"enable_edit_metadata": True, "photo_dir": str(full),
                                   "edit_fields": {"rating": 3}, "files": {str(full): [str(a)]}})
    assert r.status_code == 200 and r.get_json()["photo_dir"] == str(full)
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert read_tag(insta, "XMP-xmp:Rating") == ""


def test_blur_output_folders_are_not_copies(shoot):
    # Blur's results (analyzed/, selected/ beside it, scenes/) hold same-named photos: never copies
    for rel in ("processed/social/instagram/analyzed/3495_DSC_0001.jpg", "processed/social/instagram/selected/DSC_0001.jpg",
                "processed/photos/exports/full/scenes/scene_0000000001/DSC_0001.jpg",
                "processed/photos/exports/full/.photoshell/kept/DSC_0001.jpg"):
        p = shoot / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    assert copies.copies_of(str(shoot / FULL / "DSC_0001.jpg")) == [
        str(shoot / "processed/social/instagram/DSC_0001.JPG"),
        str(shoot / "processed/social/instagram/posted/DSC_0001.jpg")]


def test_shoot_root_is_memoised(shoot, monkeypatch):
    calls = []
    real = os.path.isdir
    monkeypatch.setattr(copies.os.path, "isdir", lambda p: calls.append(p) or real(p))
    folder = shoot / "processed/social/instagram"
    paths = [str(folder / ("IMG_%04d.jpg" % i)) for i in range(500)]
    copies.collapse(paths)
    copies.with_copies(paths)
    ancestors = {}
    for p in calls:
        ancestors[p] = ancestors.get(p, 0) + 1
    assert calls and max(ancestors.values()) <= 3, sorted(ancestors.items(), key=lambda kv: -kv[1])[:3]


def test_map_points_collapses_after_the_cap(client, tmp_path, monkeypatch):
    import listing
    folder = tmp_path / "many"
    folder.mkdir()
    items = [{"path": str(folder / ("p%05d.jpg" % i))} for i in range(6000)]
    monkeypatch.setattr(listing, "list_media", lambda *a, **kw: items)
    monkeypatch.setattr(listing, "map_facts", lambda paths, library: {})
    calls = []
    real = copies.full_export_of
    monkeypatch.setattr(copies, "full_export_of", lambda p, indexes=None: calls.append(p) or real(p, indexes))
    r = client.post("/api/map_points", data=json.dumps({"source": {"kind": "folder", "path": str(folder)}}),
                    content_type="application/json")
    assert r.status_code == 200, r.get_json()
    data = r.get_json()
    assert len(data["no_gps"]) == app_module.MAP_POINTS_MAX and data["truncated"] is True
    assert len(calls) <= app_module.MAP_POINTS_MAX


def test_add_copies_handles_a_repeated_path(shoot):
    a = str(shoot / FULL / "DSC_0001.jpg")
    b = str(shoot / FULL / "DSC_0002.jpg")
    (shoot / "processed/social/instagram/DSC_0002.jpg").write_bytes(b"x")
    data = {"photo_dir": str(shoot / FULL), "files": {str(shoot / FULL): [a, a, b]},
            "edit_fields": {"rating": 3}}
    root = app_module._add_copies(data)
    listed = data["files"][root]
    copy_a = str(shoot / "processed/social/instagram/DSC_0001.JPG")
    copy_b = str(shoot / "processed/social/instagram/DSC_0002.jpg")
    assert listed.count(copy_a) == 1 and listed.count(copy_b) == 1, listed
