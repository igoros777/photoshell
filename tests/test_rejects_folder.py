"""A shoot's `_rejects/` (where the Cull moves rejected shots) stays out of
listings, counts, both searches, the map, the inbox and whole-folder runs,
like Blur's output. Opened directly it is listed as any folder."""

import hashlib
import json
import os
import time

import pytest

import app as app_module
import inbox
from script_helpers import make_jpeg, needs_tools, read_tag, run_script

pytestmark = needs_tools("convert", "exiftool")

KEPT = "processed/photos/exports/full/a.jpg"
REJECT = "_rejects/originals/photo_cameras/Z9/photos/jpg/b.JPG"
GPS = {"GPSLatitude": 47.5, "GPSLatitudeRef": "N", "GPSLongitude": 8.72, "GPSLongitudeRef": "E",
       "IPTC:Caption-Abstract": "fountain", "Model": "NIKON Z 9"}


@pytest.fixture
def shoot(tmp_path):
    root = tmp_path / "lib" / "2026-10-10 Winterthur"
    (root / "originals" / "photo_cameras").mkdir(parents=True)
    for rel in (KEPT, REJECT):
        make_jpeg(root / rel, GPS)
    return root


def _get(client, url, **params):
    r = client.get(url, query_string=params)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _post(client, url, body):
    r = client.post(url, data=json.dumps(body), content_type="application/json")
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _query(client, **body):
    base = {"in": [], "text": [], "regex": [], "filters": [], "has": [], "missing": [], "type": None,
            "tags": [], "is": [], "groups": {"exif": [], "iptc": []}}
    base.update(body)
    return _post(client, "/api/query", base)


def _names(items, key="name"):
    return sorted(os.path.basename(i[key]) if key == "path" else i[key] for i in items)


def _md5(path):
    return hashlib.md5(path.read_bytes()).hexdigest()


def _run(client, body):
    r = client.post("/api/run", data=json.dumps(body), content_type="application/json")
    assert r.status_code == 200, r.get_json()
    job_id = r.get_json()["job_id"]
    deadline = time.time() + 120
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            assert job["status"] == "done", app_module.job_manager.log_text(job_id)
            return job
        time.sleep(0.1)
    raise AssertionError("run still going")


def test_rejects_left_out_everywhere(client, shoot):
    for originals in (0, 1):
        files = _get(client, "/api/photos", path=str(shoot), recursive=1, originals=originals)["files"]
        assert _names(files) == ["a.jpg"], originals
        assert _get(client, "/api/folder_summary", path=str(shoot), recursive=1, originals=originals)["total"] == 1
        folders = [f["relative"] for f in _get(client, "/api/photo_folders", path=str(shoot),
                                                 originals=originals)["folders"]]
        assert not any("_rejects" in f for f in folders), folders
    for originals in (False, True):
        data = _query(client, scope="folder", folder=str(shoot), text=["fountain"], include_originals=originals)
        assert data["engine"] == "exiftool" and _names(data["items"], "path") == ["a.jpg"], data
    lib = shoot.parent
    proc = run_script("catalog_build.sh", ["-d", lib / ".photoshell" / "catalog.db", lib], cwd=lib)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for originals in (False, True):
        data = _query(client, scope="library", library=str(lib), text=["fountain"], include_originals=originals)
        assert data["engine"] == "catalog" and data["total"] == 1, data
    names = _get(client, "/api/query/folders", library=str(lib), prefix="")["folders"]
    assert "_rejects" not in names and "jpg" not in names
    for originals in (False, True):
        points = _post(client, "/api/map_points", {"source": {"kind": "folder", "path": str(shoot), "recursive": True},
                                                  "include_originals": originals})["points"]
        assert _names(points) == ["a.jpg"], points
    inbox.add(str(shoot / REJECT), "caption", "x", "m", "1", "")
    inbox.add(str(shoot / KEPT), "caption", "y", "m", "1", "")
    items = _get(client, "/api/inbox", path=str(shoot), recursive=1, originals=1)["items"]
    assert _names(items) == ["a.jpg"]


def test_opening_rejects_lists_it(client, shoot):
    files = _get(client, "/api/photos", path=str(shoot / "_rejects"), recursive=1)["files"]
    assert _names(files) == ["b.JPG"]
    assert _get(client, "/api/folder_summary", path=str(shoot / "_rejects"), recursive=1)["total"] == 1


def test_recursive_script_run_skips_rejects(client, shoot, tmp_path):
    reject = shoot / REJECT
    before = _md5(reject)
    env = dict(os.environ, PHOTOSHELL_SKIP_REJECTS="1")
    proc = run_script("metadata_copyright.sh", ["-a", "Jane Doe", "-r", shoot], cwd=tmp_path, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _md5(reject) == before and read_tag(shoot / KEPT, "EXIF:Artist") == "Jane Doe"
    proc = run_script("metadata_copyright.sh", ["-a", "Jane Doe", "-r", shoot], cwd=tmp_path)   # the CLI as before
    assert proc.returncode == 0 and read_tag(reject, "EXIF:Artist") == "Jane Doe"


def test_page_runs_skip_rejects_even_with_originals(client, shoot):
    before = _md5(shoot / REJECT)
    for originals in (False, True):
        _run(client, {"enable_metadata_copyright": True, "mc_author": "Jane Doe", "mc_recursive": True,
                      "photo_dir": str(shoot), "include_originals": originals})
    assert _md5(shoot / REJECT) == before
    assert read_tag(shoot / KEPT, "EXIF:Artist") == "Jane Doe"
    _run(client, {"enable_metadata_copyright": True, "mc_author": "Jane Doe", "photo_dir": str(shoot / REJECT).rsplit("/", 1)[0]})
    assert read_tag(shoot / REJECT, "EXIF:Artist") == "Jane Doe"          # opened directly: as any folder


def test_rejects_any_spelling_on_a_case_insensitive_volume(client, tmp_path, monkeypatch):
    import jobs
    root = tmp_path / "shoot"
    make_jpeg(root / "_Rejects" / "jpg" / "b.JPG", GPS)
    make_jpeg(root / "processed" / "a.jpg", GPS)
    listed = lambda: _names(_get(client, "/api/photos", path=str(root), recursive=1)["files"])
    assert listed() == ["a.jpg", "b.JPG"]                 # a case-sensitive disk: the exact name only
    monkeypatch.setattr(jobs, "_case_insensitive", lambda path: True)
    assert listed() == ["a.jpg"]
    before = _md5(root / "_Rejects" / "jpg" / "b.JPG")
    _run(client, {"enable_metadata_copyright": True, "mc_author": "Jane Doe", "mc_recursive": True,
                  "photo_dir": str(root)})
    assert _md5(root / "_Rejects" / "jpg" / "b.JPG") == before
