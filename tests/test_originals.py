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
