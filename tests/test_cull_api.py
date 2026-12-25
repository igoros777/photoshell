"""The Cull's shots: pairs, their scores and preparing them (ui/flask/cull.py, /api/cull*)."""

import json
import os
import shutil
import subprocess
import time

import pytest

import app as app_module
import cull
from script_helpers import make_nef, needs_tools, read_tag, write_tags

pytestmark = needs_tools("convert", "exiftool")


def test_pairs_and_singles():
    paths = ["/s/photos/raw/DSC_1.NEF", "/s/photos/jpg/DSC_1.JPG", "/s/a/DSC_2.nef", "/s/a/dsc_2.jpg",
             "/s/raw/DSC_3-Edit.tif", "/s/raw/DSC_3-HDR.dng", "/s/raw/DSC_3.NEF",
             "/s/x/DSC_4.JPG", "/s/y/DSC_4.NEF", "/s/photos/dng/DSC_5.dng", "/s/photos/jpg/DSC_5.jpg"]
    shots = cull.pair_shots(paths)
    assert [s["files"] for s in shots] == [
        ["/s/photos/jpg/DSC_1.JPG", "/s/photos/raw/DSC_1.NEF"],
        ["/s/a/dsc_2.jpg", "/s/a/DSC_2.nef"],
        ["/s/raw/DSC_3-Edit.tif"], ["/s/raw/DSC_3-HDR.dng"], ["/s/raw/DSC_3.NEF"],
        ["/s/x/DSC_4.JPG"], ["/s/y/DSC_4.NEF"],
        ["/s/photos/jpg/DSC_5.jpg", "/s/photos/dng/DSC_5.dng"],
    ]
    # 2.4.1: every file of a shot's name goes with it (a DNG beside NEF+JPG, a TIFF beside a NEF)
    three = cull.pair_shots(["/t/photos/raw/DSC_7.NEF", "/t/photos/dng/DSC_7.dng", "/t/photos/jpg/DSC_7.JPG",
                             "/t/a/DSC_8.NEF", "/t/a/DSC_8.tif", "/t/a/DSC_8-Edit.tif"])
    assert [s["files"] for s in three] == [
        ["/t/photos/jpg/DSC_7.JPG", "/t/photos/raw/DSC_7.NEF", "/t/photos/dng/DSC_7.dng"],
        ["/t/a/DSC_8.tif", "/t/a/DSC_8.NEF"],
        ["/t/a/DSC_8-Edit.tif"],
    ]
    assert all(s["show"] == s["files"][0] for s in shots)
    assert cull.hamming("ffff000000000000", "fff0000000000001") == 5


def _photo(path, tags=None, look="circle 120,120 170,170"):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["convert", "-size", "480x320", "gradient:gray20-gray80", "-fill", "white", "-draw", look,
                    str(path)], check=True)
    if tags:
        write_tags(path, tags)
    return path


@pytest.fixture
def shoot(tmp_path):
    root = tmp_path / "lib" / "2026-10-10 Winterthur"
    (root / "processed").mkdir(parents=True)
    photos = root / "originals" / "photo_cameras" / "Z9" / "photos"
    z9 = {"Model": "NIKON Z 9"}
    _photo(photos / "jpg" / "DSC_1.JPG", dict(z9, DateTimeOriginal="2026:10:10 16:30:50"))
    make_nef(photos / "raw" / "DSC_1.NEF", dict(z9, DateTimeOriginal="2026:10:10 16:30:50"), size="120x80")
    _photo(photos / "jpg" / "DSC_2.JPG", dict(z9, DateTimeOriginal="2026:10:10 16:30:47", SubSecTimeOriginal="70",
                                              Rating=2), look="rectangle 300,100 400,250")
    _photo(photos / "jpg" / "DSC_3.JPG")
    make_nef(photos / "raw" / "DSC_4.NEF", dict(z9, DateTimeOriginal="2026:10:10 16:31:10"), size="1200x800")
    return photos


def _get(client, path, status=200, **params):
    r = client.get("/api/cull", query_string=dict(path=str(path), **params))
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _wait(job_id, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            return job
        time.sleep(0.05)
    raise AssertionError("job still running")


def _prepare(client, path):
    r = _post(client, "/api/cull/prepare", {"path": str(path), "originals": True})
    assert r.status_code == 200, r.get_json()
    job_id = r.get_json()["job_id"]
    if job_id:
        job = _wait(job_id)
        assert job["status"] == "done", app_module.job_manager.log_text(job_id)
    return job_id


def _by_name(data):
    return {s["name"]: s for s in data["shots"]}


def test_cull_lists_shots_in_time_order(client, shoot):
    data = _get(client, shoot, originals=1)
    assert [s["name"] for s in data["shots"]] == ["DSC_2.JPG", "DSC_1.JPG", "DSC_4.NEF", "DSC_3.JPG"]
    assert data["total"] == 4 and data["prepared"] == 0 and data["job_id"] is None
    assert data["folder"] == str(shoot) and data["rejects_root"] == str(shoot.parents[3])
    one = _by_name(data)["DSC_1.JPG"]
    assert one["files"] == [str(shoot / "jpg" / "DSC_1.JPG"), str(shoot / "raw" / "DSC_1.NEF")]
    assert one["id"] == one["show"] == one["files"][0] and one["folder"] == "jpg"
    assert one["sharpness"] is None and one["hash"] is None
    two = _by_name(data)["DSC_2.JPG"]
    assert two["rating"] == 2 and two["pick"] is None
    assert _by_name(data)["DSC_3.JPG"]["time"] is None
    assert _prepare(client, shoot)
    data = _get(client, shoot, originals=1)
    assert data["prepared"] == 4
    two = _by_name(data)["DSC_2.JPG"]
    assert two["time"] == pytest.approx(_by_name(data)["DSC_1.JPG"]["time"] - 2.3)
    assert 0 <= two["sharpness"] <= 1 and len(two["hash"]) == 16 and len(two["focus"]) == 2
    assert _by_name(data)["DSC_4.NEF"]["files"] == [str(shoot / "raw" / "DSC_4.NEF")]
    assert _prepare(client, shoot) is None                    # all scored: nothing to start


def test_cull_needs_originals_shown_in_a_shoot(client, shoot):
    data = _get(client, shoot.parents[3])                    # at the shoot: originals/ hidden
    assert data["total"] == 0
    assert _get(client, shoot.parents[3], originals=1)["total"] == 4


def _edit(client, folder, values):
    r = _post(client, "/api/run", {"enable_edit_metadata": True, "photo_dir": str(folder), "include_originals": True,
                                   "edit_values": values})
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])


def test_index_survives_metadata_edits(client, shoot):
    (shoot / "raw" / "DSC_4.xmp").write_text('<x:xmpmeta xmlns:x="adobe:ns:meta/"></x:xmpmeta>')
    _prepare(client, shoot)
    before = {n: (s["sharpness"], s["hash"]) for n, s in _by_name(_get(client, shoot, originals=1)).items()}
    jpg = shoot / "jpg" / "DSC_1.JPG"
    size = jpg.stat().st_size
    _edit(client, shoot, [{"file": str(jpg), "fields": {"rating": 3}},
                          {"file": str(shoot / "raw" / "DSC_1.NEF"), "fields": {"rating": 3}},
                          {"file": str(shoot / "raw" / "DSC_4.NEF"), "fields": {"caption": "fountain"}}])
    assert jpg.stat().st_size != size                                         # written into the JPG
    assert read_tag(shoot / "raw" / "DSC_4.xmp", "XMP-dc:Description") == "fountain"   # into the sidecar
    data = _get(client, shoot, originals=1)
    assert {n: (s["sharpness"], s["hash"]) for n, s in _by_name(data).items()} == before
    assert data["prepared"] == 4 and _by_name(data)["DSC_1.JPG"]["rating"] == 3
    assert _prepare(client, shoot) is None


def test_index_redoes_a_replaced_file(client, shoot, tmp_path):
    _prepare(client, shoot)
    other = _photo(tmp_path / "other.JPG", {"Model": "NIKON Z 9", "DateTimeOriginal": "2026:10:11 09:00:00"},
                   look="rectangle 10,10 60,60")
    shutil.copy(other, shoot / "jpg" / "DSC_1.JPG")
    data = _get(client, shoot, originals=1)
    one = _by_name(data)["DSC_1.JPG"]
    assert one["sharpness"] is None and one["hash"] is None and data["prepared"] == 3
    assert _prepare(client, shoot)
    assert _by_name(_get(client, shoot, originals=1))["DSC_1.JPG"]["hash"] is not None


def test_prepare_job_locks_and_reports(client, shoot):
    jm = app_module.job_manager
    busy = jm.create("cull", ["Prepare the cull"], folder=str(shoot), lock="shared")
    try:
        r = _post(client, "/api/cull/prepare", {"path": str(shoot), "originals": True})
        assert r.status_code == 409, r.get_json()
        assert _get(client, shoot, originals=1)["job_id"] == busy
    finally:
        jm.finish(busy, "done")
    run = jm.create("run", ["Edit metadata"], folder=str(shoot.parents[3]), lock="exclusive")
    try:
        assert _post(client, "/api/cull/prepare", {"path": str(shoot), "originals": True}).status_code == 409
    finally:
        jm.finish(run, "done")
    job_id = _prepare(client, shoot)
    job = jm.get(job_id)
    assert job["kind"] == "cull" and job["folder"] == str(shoot)
    log = jm.log_text(job_id)
    assert "4 scored" in log, log
    assert _post(client, "/api/cull/prepare", {"path": "\0"}).status_code == 400


def test_cull_handles_an_unreadable_file(client, shoot):
    (shoot / "jpg" / "DSC_9.JPG").write_text("not a photo")
    r = _post(client, "/api/cull/prepare", {"path": str(shoot), "originals": True})
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done" and job.get("warnings")
    data = _get(client, shoot, originals=1)
    bad = _by_name(data)["DSC_9.JPG"]
    assert bad["error"] and bad["sharpness"] is None and data["prepared"] == 5


def _similar(client, path, status=200, **params):
    r = client.get("/api/cull/similar", query_string=dict(path=str(path), **params))
    assert r.status_code == status, r.get_data(as_text=True)[:200]
    return r.get_json()


def test_similar_finds_near_duplicates(client, tmp_path):
    parent = tmp_path / "trip"
    a = parent / "day1" / "jpg" / "DSC_1.JPG"            # a photo-like image: structure in every direction
    a.parent.mkdir(parents=True)
    subprocess.run(["convert", "-seed", "1", "-size", "480x320", "plasma:fractal", str(a)], check=True)
    for i, quality in ((2, "60"), (3, "35")):
        subprocess.run(["convert", str(a), "-quality", quality, str(parent / "day1" / "jpg" / ("DSC_%d.JPG" % i))],
                       check=True)
    (parent / "day2").mkdir(parents=True)
    subprocess.run(["convert", str(a), "-resize", "50%", str(parent / "day2" / "DSC_4.JPG")], check=True)
    subprocess.run(["convert", "-seed", "5", "-size", "480x320", "xc:", "+noise", "Random",
                    str(parent / "day2" / "DSC_5.JPG")], check=True)                  # another look altogether
    make_nef(parent / "day1" / "raw" / "DSC_1.NEF", size="120x80")
    assert _similar(client, a) == {"prepared": False, "items": []}
    _prepare(client, parent)
    data = _similar(client, a)
    assert data["prepared"] is True
    names = [(i["name"], i["distance"]) for i in data["items"]]
    assert [d for _n, d in names] == sorted(d for _n, d in names)          # nearest first
    assert {n for n, _d in names} == {"DSC_2.JPG", "DSC_3.JPG", "DSC_4.JPG"}, names
    assert all(d <= 2 for _n, d in names)
    assert all(i["path"].startswith(str(parent)) for i in data["items"])
    # a RAW is found through its JPG's scores; the photo itself is never listed
    raw = _similar(client, parent / "day1" / "raw" / "DSC_1.NEF")
    assert raw["prepared"] is True and {i["name"] for i in raw["items"]} == {"DSC_2.JPG", "DSC_3.JPG", "DSC_4.JPG"}
    assert [i["name"] for i in _similar(client, parent / "day2" / "DSC_5.JPG")["items"]] == []
    assert all(i["distance"] == 0 for i in _similar(client, a, bits=0)["items"])
    _similar(client, "\0", status=400)
    _similar(client, a, bits="many", status=400)


def test_similar_not_prepared(client, tmp_path):
    a = _photo(tmp_path / "x" / "a.jpg")
    assert _similar(client, a) == {"prepared": False, "items": []}


def test_culling_the_jpg_or_raw_folder_keeps_pairs(client, shoot):
    """Final review C1: opening photos/jpg (or raw) and culling it split pairs: a move left the NEFs behind."""
    for sub in ("jpg", "raw"):
        data = _get(client, shoot / sub, originals=1)
        assert data["folder"] == str(shoot), sub                   # the camera's photos folder: raw/ and jpg/ together
        one = _by_name(data)["DSC_1.JPG"]
        assert one["files"] == [str(shoot / "jpg" / "DSC_1.JPG"), str(shoot / "raw" / "DSC_1.NEF")], sub
        assert data["total"] == 4
    r = _post(client, "/api/cull/prepare", {"path": str(shoot / "jpg"), "originals": True})
    job = _wait(r.get_json()["job_id"])
    assert job["folder"] == str(shoot) and (shoot / ".photoshell" / "cull.json").is_file()
    assert _get(client, shoot / "jpg", originals=1)["prepared"] == 4
    # the page's move of a reject, as cull.js sends it: both files leave together
    data = _get(client, shoot / "jpg", originals=1)
    files = _by_name(data)["DSC_1.JPG"]["files"]
    r = _post(client, "/api/run", {"enable_move_rejects": True, "photo_dir": data["rejects_root"],
                                   "include_originals": True, "move_shots": [files]})
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert not any(os.path.exists(f) for f in files)
    # a folder named jpg without a raw/ beside it is culled as itself
    lone = shoot.parents[3] / "processed" / "jpg"
    _photo(lone / "a.jpg")
    assert _get(client, lone)["folder"] == str(lone)


def test_shots_that_could_not_be_read_can_be_tried_again(client, shoot):
    (shoot / "jpg" / "DSC_9.JPG").write_text("not a photo")
    _prepare(client, shoot)
    data = _get(client, shoot, originals=1)
    assert data["errors"] == 1 and data["prepared"] == data["total"]
    r = _post(client, "/api/cull/prepare", {"path": str(shoot), "originals": True})
    assert r.get_json()["job_id"] is None                          # nothing new to score
    r = _post(client, "/api/cull/prepare", {"path": str(shoot), "originals": True, "retry_errors": True})
    job = _wait(r.get_json()["job_id"])
    assert "1 failed" in app_module.job_manager.log_text(job["id"])
