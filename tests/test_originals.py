"""Reference originals: a shoot's `originals/` (beside `processed/`) stays out
of listings, counts, searches and whole-folder runs unless the user shows it."""

import json

import pytest

from script_helpers import make_jpeg, needs_tools, run_script

pytestmark = needs_tools("convert", "exiftool")

PROCESSED = ["processed/photos/exports/full/DSC_0001.jpg", "processed/social/instagram/DSC_0001.jpg"]
ORIGINALS = ["originals/photo_cameras/Z9/photos/jpg/DSC_0001.JPG", "originals/photo_cameras/Z9/photos/jpg/DSC_0002.JPG"]


@pytest.fixture
def shoot(tmp_path):
    root = tmp_path / "lib" / "2026-10-10 Winterthur"
    for rel in PROCESSED + ORIGINALS:
        make_jpeg(root / rel, {"IPTC:Caption-Abstract": "fountain", "Model": "NIKON Z 9"})
    return root


def _get(client, url, **params):
    r = client.get(url, query_string=params)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _rels(files, root):
    return sorted(f["path"][len(str(root)) + 1:] for f in files)


def _query(client, **body):
    base = {"in": [], "text": [], "regex": [], "filters": [], "has": [], "missing": [], "type": None,
            "tags": [], "is": [], "groups": {"exif": [], "iptc": []}}
    base.update(body)
    r = client.post("/api/query", data=json.dumps(base), content_type="application/json")
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_shoot_listing_leaves_originals_out(client, shoot):
    files = _get(client, "/api/photos", path=str(shoot), recursive=1)["files"]
    assert _rels(files, shoot) == sorted(PROCESSED)
    files = _get(client, "/api/photos", path=str(shoot), recursive=1, originals=1)["files"]
    assert _rels(files, shoot) == sorted(PROCESSED + ORIGINALS)
    inside = _get(client, "/api/photos", path=str(shoot / "originals"), recursive=1)["files"]
    assert len(inside) == 2                                   # opened directly: listed as today


def test_summary_counts_hidden_originals(client, shoot):
    data = _get(client, "/api/folder_summary", path=str(shoot), recursive=1)
    assert data["total"] == 2 and data["originals"] == 2
    data = _get(client, "/api/folder_summary", path=str(shoot), recursive=1, originals=1)
    assert data["total"] == 4 and data["originals"] == 0


def test_photo_folders_leave_originals_out(client, shoot):
    folders = [f["relative"] for f in _get(client, "/api/photo_folders", path=str(shoot))["folders"]]
    assert sorted(folders) == ["processed/photos/exports/full", "processed/social/instagram"]
    folders = [f["relative"] for f in _get(client, "/api/photo_folders", path=str(shoot), originals=1)["folders"]]
    assert "originals/photo_cameras/Z9/photos/jpg" in folders


def test_queries_leave_originals_out_both_engines(client, shoot):
    lib = shoot.parent
    proc = run_script("catalog_build.sh", ["-d", lib / ".photoshell" / "catalog.db", lib], cwd=lib)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    data = _query(client, scope="library", library=str(lib), text=["fountain"])
    assert data["engine"] == "catalog" and data["total"] == 2
    data = _query(client, scope="library", library=str(lib), text=["fountain"], include_originals=True)
    assert data["total"] == 4
    data = _query(client, scope="folder", folder=str(shoot), text=["fountain"])      # no library: exiftool
    assert data["engine"] == "exiftool" and data["total"] == 2
    data = _query(client, scope="folder", folder=str(shoot), text=["fountain"], include_originals=True)
    assert data["total"] == 4


def test_folder_named_originals_without_processed_is_listed(client, tmp_path):
    root = tmp_path / "trip"
    make_jpeg(root / "originals" / "a.jpg")
    make_jpeg(root / "edits" / "b.jpg")
    files = _get(client, "/api/photos", path=str(root), recursive=1)["files"]
    assert sorted(f["name"] for f in files) == ["a.jpg", "b.jpg"]
    assert _get(client, "/api/folder_summary", path=str(root), recursive=1)["originals"] == 0


def test_folder_suggestions_leave_originals_out(client, shoot):
    lib = shoot.parent
    names = _get(client, "/api/query/folders", library=str(lib), prefix="")["folders"]
    assert "Z9" not in names and "photo_cameras" not in names and "instagram" in names
    names = _get(client, "/api/query/folders", library=str(lib), prefix="", originals=1)["folders"]
    assert "Z9" in names


# ---- Task 2: runs never reach into originals/ unless asked ----

import hashlib  # noqa: E402
import time  # noqa: E402

import app as app_module  # noqa: E402


def _md5s(root, rels):
    return {r: hashlib.md5((root / r).read_bytes()).hexdigest() for r in rels}


def _run(client, body, status=200):
    r = client.post("/api/run", data=json.dumps(body), content_type="application/json")
    assert r.status_code == status, r.get_json()
    if status != 200:
        return r.get_json()
    job_id = r.get_json()["job_id"]
    deadline = time.time() + 120
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            assert job["status"] == "done", app_module.job_manager.log_text(job_id)
            return job
        time.sleep(0.1)
    raise AssertionError("run still going")


COPYRIGHT = {"enable_metadata_copyright": True, "mc_author": "Jane Doe"}


def test_whole_shoot_run_never_writes_originals(client, shoot):
    before = _md5s(shoot, ORIGINALS)
    folders = [f["path"] for f in _get(client, "/api/photo_folders", path=str(shoot))["folders"]]
    _run(client, dict(COPYRIGHT, photo_dir=str(shoot), project_folders=folders))
    assert _md5s(shoot, ORIGINALS) == before
    from script_helpers import read_tag
    assert all(read_tag(shoot / rel, "EXIF:Artist") == "Jane Doe" for rel in PROCESSED)


def test_recursive_step_at_the_shoot_skips_originals(client, shoot):
    before = _md5s(shoot, ORIGINALS)
    _run(client, dict(COPYRIGHT, photo_dir=str(shoot), mc_recursive=True))
    assert _md5s(shoot, ORIGINALS) == before


def test_run_refuses_originals_unless_included(client, shoot):
    jpg = shoot / "originals" / "photo_cameras" / "Z9" / "photos" / "jpg"
    body = dict(COPYRIGHT, photo_dir=str(shoot), project_folders=[str(jpg)])
    assert "reference originals" in _run(client, body, status=400)["error"]
    files = dict(COPYRIGHT, photo_dir=str(shoot), files={str(shoot): [str(shoot / ORIGINALS[0])]})
    assert "reference originals" in _run(client, files, status=400)["error"]
    _run(client, dict(files, include_originals=True))
    _run(client, dict(COPYRIGHT, photo_dir=str(jpg)))                 # opened inside originals: as today


def test_either_spelling_on_a_case_insensitive_volume(client, tmp_path, monkeypatch):
    import jobs
    root = tmp_path / "shoot"
    original = make_jpeg(root / "Originals" / "z9" / "DSC_1.JPG")
    make_jpeg(root / "Processed" / "full" / "DSC_1.jpg")
    listed = lambda: sorted(f["name"] for f in _get(client, "/api/photos", path=str(root), recursive=1)["files"])
    assert listed() == ["DSC_1.JPG", "DSC_1.jpg"]                  # a case-sensitive disk: exact names only
    monkeypatch.setattr(jobs, "_case_insensitive", lambda path: True)
    assert listed() == ["DSC_1.jpg"]
    assert _get(client, "/api/folder_summary", path=str(root), recursive=1)["originals"] == 1
    body = dict(COPYRIGHT, photo_dir=str(root), files={str(root): [str(original)]})
    assert "reference originals" in _run(client, body, status=400)["error"]
    before = _md5s(root, ["Originals/z9/DSC_1.JPG"])
    _run(client, dict(COPYRIGHT, photo_dir=str(root), mc_recursive=True))     # the script's own recursion too
    assert _md5s(root, ["Originals/z9/DSC_1.JPG"]) == before


def test_run_refuses_originals_outside_photo_dir(client, shoot, tmp_path):
    # the page can't send these, but a request naming them must still be refused
    elsewhere = tmp_path / "elsewhere"
    make_jpeg(elsewhere / "x.jpg")
    original = str(shoot / ORIGINALS[0])
    body = {"enable_edit_metadata": True, "edit_fields": {"rating": 3}, "photo_dir": str(elsewhere),
            "files": {str(elsewhere): [original]}}
    r = client.post("/api/run", data=json.dumps(body), content_type="application/json")
    assert r.status_code == 400 and "reference originals" in r.get_json()["error"], r.get_json()
    body = {"enable_metadata_copyright": True, "mc_author": "A", "photo_dir": str(elsewhere),
            "project_folders": [str(shoot / "originals/photo_cameras/Z9/photos/jpg")]}
    r = client.post("/api/run", data=json.dumps(body), content_type="application/json")
    assert r.status_code == 400 and "reference originals" in r.get_json()["error"], r.get_json()


def test_recursive_run_does_not_snapshot_skipped_originals(client, shoot, monkeypatch):
    import app as app_module
    import run_recorder
    found = run_recorder.target_files(str(shoot), recursive=True, skip_originals=True)
    assert found and not [f for f in found if "/originals/" in f]
    assert [f for f in run_recorder.target_files(str(shoot), recursive=True) if "/originals/" in f]
    seen = []
    real = run_recorder.target_files
    monkeypatch.setattr(app_module.run_recorder, "target_files",
                        lambda *a, **kw: seen.append(kw) or real(*a, **kw))
    body = {"enable_metadata_copyright": True, "mc_author": "A", "mc_recursive": True, "photo_dir": str(shoot)}
    r = client.post("/api/run", data=json.dumps(body), content_type="application/json")
    assert r.status_code == 200, r.get_json()
    from test_edit_metadata import _wait
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert seen and seen[0].get("skip_originals") is True
    body["include_originals"] = True
    seen.clear()
    r = client.post("/api/run", data=json.dumps(body), content_type="application/json")
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert seen and not seen[0].get("skip_originals")
