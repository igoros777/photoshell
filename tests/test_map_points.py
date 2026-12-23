"""POST /api/map_points: the map's markers and its "No GPS" tray follow the grid."""

import json

import pytest

import app as app_module
from script_helpers import make_jpeg, needs_tools, run_script

pytestmark = needs_tools("convert", "exiftool")

FULL = "processed/photos/exports/full"
SOUTH_WEST = {"GPSLatitude": 38.7745, "GPSLatitudeRef": "S", "GPSLongitude": 75.1393, "GPSLongitudeRef": "W",
              "Model": "NIKON Z 9", "DateTimeOriginal": "2026:10:10 10:00:00"}


@pytest.fixture
def shoot(tmp_path):
    root = tmp_path / "lib" / "2026-10-10 Winterthur"
    make_jpeg(root / FULL / "DSC_0001.jpg", dict(SOUTH_WEST, **{"IPTC:Caption-Abstract": "fountain"}))
    make_jpeg(root / FULL / "DSC_0002.jpg", {"IPTC:Caption-Abstract": "bridge"})
    make_jpeg(root / "processed/social/instagram/DSC_0001.jpg")
    make_jpeg(root / "processed/social/instagram/DSC_0002.jpg")
    make_jpeg(root / "originals/photo_cameras/Z9/photos/jpg/DSC_0001.JPG", SOUTH_WEST)
    make_jpeg(root / "top.jpg", {"GPSLatitude": 47.5, "GPSLatitudeRef": "N", "GPSLongitude": 8.72,
                                 "GPSLongitudeRef": "E"})
    return root


def _points(client, status=200, **body):
    r = client.post("/api/map_points", data=json.dumps(body), content_type="application/json")
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _rel(paths, root):
    return sorted(p[len(str(root)) + 1:] for p in paths)


def test_map_points_signed(client, shoot):
    data = _points(client, source={"kind": "folder", "path": str(shoot / FULL), "recursive": True})
    (point,) = data["points"]
    assert point["name"] == "DSC_0001.jpg" and point["path"] == str(shoot / FULL / "DSC_0001.jpg")
    assert abs(point["lat"] + 38.7745) < 1e-6 and abs(point["lon"] + 75.1393) < 1e-6
    assert point["model"] == "NIKON Z 9" and point["date"].startswith("2026:10:10")
    assert data["total"] == 2 and data["truncated"] is False


def test_map_points_folder_and_below_without_originals(client, shoot):
    data = _points(client, source={"kind": "folder", "path": str(shoot), "recursive": True})
    assert _rel([p["path"] for p in data["points"]], shoot) == [FULL + "/DSC_0001.jpg", "top.jpg"]
    assert data["points"][0]["folder"] in ("", FULL)
    data = _points(client, source={"kind": "folder", "path": str(shoot), "recursive": True}, include_originals=True)
    assert "originals/photo_cameras/Z9/photos/jpg/DSC_0001.JPG" in _rel([p["path"] for p in data["points"]], shoot)
    data = _points(client, source={"kind": "folder", "path": str(shoot), "recursive": False})
    assert _rel([p["path"] for p in data["points"]], shoot) == ["top.jpg"] and data["no_gps"] == []


def test_map_points_from_a_query(client, shoot):
    lib = shoot.parent
    proc = run_script("catalog_build.sh", ["-d", lib / ".photoshell" / "catalog.db", lib], cwd=lib)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    query = {"scope": "library", "library": str(lib), "in": [], "text": ["fountain"], "regex": [], "filters": [],
             "has": [], "missing": [], "type": None, "tags": [], "is": [], "groups": {"exif": [], "iptc": []}}
    data = _points(client, source={"kind": "query", "body": query}, library=str(lib))
    assert [p["name"] for p in data["points"]] == ["DSC_0001.jpg"] and data["no_gps"] == []
    assert abs(data["points"][0]["lon"] + 75.1393) < 1e-6
    query["text"] = ["bridge"]
    data = _points(client, source={"kind": "query", "body": query}, library=str(lib))
    assert data["points"] == [] and [p["name"] for p in data["no_gps"]] == ["DSC_0002.jpg"]
    _points(client, 400, source={"kind": "query", "body": dict(query, scope="nowhere")})
    _points(client, 400, source={"kind": "elsewhere"})


def test_map_points_no_gps_collapses_copies(client, shoot):
    data = _points(client, source={"kind": "folder", "path": str(shoot / "processed"), "recursive": True})
    # DSC_0002's Instagram copy follows its full export; DSC_0001's copy has no GPS while its export has: listed
    assert _rel([p["path"] for p in data["no_gps"]], shoot) == [FULL + "/DSC_0002.jpg",
                                                                "processed/social/instagram/DSC_0001.jpg"]
    assert all(set(p) >= {"path", "name", "folder"} for p in data["no_gps"])


def test_map_points_truncates(client, shoot, monkeypatch):
    monkeypatch.setattr(app_module, "MAP_POINTS_MAX", 1)
    data = _points(client, source={"kind": "folder", "path": str(shoot), "recursive": True}, include_originals=True)
    assert len(data["points"]) == 1 and data["truncated"] is True and data["total"] == 6


def test_map_points_for_a_list_of_photos(client, shoot):
    paths = [str(shoot / FULL / "DSC_0001.jpg"), str(shoot / FULL / "DSC_0002.jpg"), str(shoot / "gone.jpg")]
    data = _points(client, source={"kind": "paths", "paths": paths})
    assert [p["name"] for p in data["points"]] == ["DSC_0001.jpg"]
    assert [p["name"] for p in data["no_gps"]] == ["DSC_0002.jpg"] and data["total"] == 2
    _points(client, 400, source={"kind": "paths", "paths": "x"})
    _points(client, 400, source={"kind": "paths", "paths": ["relative.jpg"]})


def test_map_points_name_a_copys_full_export(client, shoot):
    # DSC_0001's Instagram copy gets a position: its marker says which full export it follows
    from script_helpers import write_tags
    copy = shoot / "processed/social/instagram/DSC_0001.jpg"
    write_tags(copy, {"GPSLatitude": 47.5, "GPSLatitudeRef": "N", "GPSLongitude": 8.7, "GPSLongitudeRef": "E"})
    points = {p["path"]: p for p in _points(client, source={"kind": "folder", "path": str(shoot / "processed"),
                                                            "recursive": True})["points"]}
    assert points[str(copy)]["export"] == str(shoot / FULL / "DSC_0001.jpg")
    assert points[str(shoot / FULL / "DSC_0001.jpg")]["export"] is None
