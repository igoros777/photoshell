"""Integration tests for PhotoShell Flask API endpoints."""

import json
import os

import pytest


class TestIndex:
    def test_index_returns_html(self, client):
        r = client.get("/")
        assert r.status_code == 200
        assert b"PhotoShell" in r.data


class TestBrowse:
    def test_browse_tmp(self, client):
        r = client.get("/api/browse?path=/tmp")
        assert r.status_code == 200
        data = r.get_json()
        assert "current" in data
        assert "dirs" in data

    def test_browse_nonexistent(self, client):
        r = client.get("/api/browse?path=/nonexistent_dir_xyz")
        assert r.status_code in (400, 404)


class TestValidateFolder:
    def test_valid_folder(self, client, photo_dir):
        r = client.get("/api/validate_folder?path=" + photo_dir)
        data = r.get_json()
        assert data["valid"] is True
        assert data["photo_count"] == 3
        assert data["path"] == photo_dir

    def test_empty_folder(self, client, empty_dir):
        r = client.get("/api/validate_folder?path=" + empty_dir)
        data = r.get_json()
        assert data["valid"] is True
        assert data["photo_count"] == 0
        assert "warning" in data

    def test_nonexistent_folder(self, client):
        r = client.get("/api/validate_folder?path=/nonexistent_path_xyz")
        data = r.get_json()
        assert data["valid"] is False

    def test_no_path(self, client):
        r = client.get("/api/validate_folder")
        data = r.get_json()
        assert data["valid"] is False

    def test_subfolders_detected(self, client, photo_dir, tmp_path):
        # Create a subfolder with photos
        sub = tmp_path / "sub1"
        sub.mkdir()
        (sub / "a.jpg").write_bytes(b"\xff" * 50)
        r = client.get("/api/validate_folder?path=" + str(tmp_path))
        data = r.get_json()
        assert data["valid"] is True
        assert "subfolders" in data
        assert len(data["subfolders"]) >= 1


class TestPhotos:
    def test_list_photos(self, client, photo_dir):
        r = client.get("/api/photos?path=" + photo_dir)
        data = r.get_json()
        assert data["total"] == 3
        assert len(data["files"]) == 3
        assert data["page"] == 1

    def test_pagination(self, client, photo_dir):
        r = client.get("/api/photos?path=" + photo_dir + "&per_page=2&page=1")
        data = r.get_json()
        assert len(data["files"]) == 2
        assert data["has_more"] is True

    def test_nonexistent_dir(self, client):
        r = client.get("/api/photos?path=/nonexistent_xyz")
        assert r.status_code in (400, 404)


class TestLog:
    def test_invalid_job(self, client):
        r = client.get("/api/log/nonexistent")
        assert r.status_code == 404

    def test_invalid_status(self, client):
        r = client.get("/api/status/nonexistent")
        assert r.status_code == 404


REPO_PRESETS = os.path.join(os.path.dirname(__file__), "..", ".photoshell", "presets")


def _list_repo_presets():
    return sorted(os.listdir(REPO_PRESETS)) if os.path.isdir(REPO_PRESETS) else None


class TestPresets:
    @pytest.fixture(autouse=True)
    def _isolate_presets(self, monkeypatch, tmp_path):
        import app as app_module
        self.presets_dir = tmp_path / "presets"
        monkeypatch.setattr(app_module, "PRESETS_DIR", str(self.presets_dir))

    def test_save_writes_to_tmp_not_repo(self, client):
        before = _list_repo_presets()
        r = client.post("/api/presets",
                        data=json.dumps({"name": "isolation-check", "config": {}}),
                        content_type="application/json")
        assert r.get_json().get("ok") is True
        assert (self.presets_dir / "isolation-check.json").is_file()
        assert _list_repo_presets() == before

    def test_list_empty(self, client):
        r = client.get("/api/presets")
        data = r.get_json()
        assert "presets" in data

    def test_preset_round_trip_keeps_order(self, client):
        config = {"enable_blur": True, "enable_sync_exif": True, "step_order": ["enable_blur", "enable_sync_exif"]}
        r = client.post("/api/presets", data=json.dumps({"name": "ordered", "config": config}),
                        content_type="application/json")
        assert r.get_json().get("ok") is True
        assert client.get("/api/presets/ordered").get_json()["config"]["step_order"] == ["enable_blur",
                                                                                         "enable_sync_exif"]

    def test_save_and_load(self, client):
        # Save
        r = client.post("/api/presets",
                        data=json.dumps({"name": "test-preset", "config": {"enable_blur": True}}),
                        content_type="application/json")
        data = r.get_json()
        assert data.get("ok") is True

        # Load
        r = client.get("/api/presets/test-preset")
        data = r.get_json()
        assert data["name"] == "test-preset"
        assert data["config"]["enable_blur"] is True

        # Delete
        r = client.delete("/api/presets/test-preset")
        data = r.get_json()
        assert data.get("ok") is True

        # Verify gone
        r = client.get("/api/presets/test-preset")
        assert r.status_code == 404

    def test_invalid_name(self, client):
        r = client.post("/api/presets",
                        data=json.dumps({"name": "../evil", "config": {}}),
                        content_type="application/json")
        assert r.status_code == 400


class TestBlurResults:
    def test_no_results(self, client, photo_dir):
        r = client.get("/api/blur_results?path=" + photo_dir)
        data = r.get_json()
        assert data["has_results"] is False

    def test_with_analyzed_dir(self, client, photo_dir):
        # Create analyzed/ with scored files
        analyzed = os.path.join(photo_dir, "analyzed")
        os.makedirs(analyzed)
        with open(os.path.join(analyzed, "0847_photo1.jpg"), "wb") as f:
            f.write(b"\xff" * 50)
        r = client.get("/api/blur_results?path=" + photo_dir)
        data = r.get_json()
        assert data["has_results"] is True
        assert len(data["analyzed"]) == 1
        assert data["analyzed"][0]["score"] == 847


class TestGpsData:
    def test_gps_data_endpoint(self, client, photo_dir):
        r = client.get("/api/gps_data?path=" + photo_dir)
        # May fail if exiftool isn't installed, but endpoint should respond
        assert r.status_code in (200, 500)

    def test_no_path(self, client):
        r = client.get("/api/gps_data")
        assert r.status_code == 400


class TestRunEndpoint:
    def test_missing_photo_dir(self, client):
        r = client.post("/api/run",
                        data=json.dumps({}),
                        content_type="application/json")
        assert r.status_code == 400

    def test_no_steps(self, client, photo_dir):
        r = client.post("/api/run",
                        data=json.dumps({"photo_dir": photo_dir}),
                        content_type="application/json")
        data = r.get_json()
        assert "error" in data


def test_file_metadata_summary(client, tmp_path):
    import shutil
    if not shutil.which("exiftool") or not shutil.which("convert"):
        import pytest
        pytest.skip("needs exiftool and convert")
    from script_helpers import make_jpeg
    photo = make_jpeg(tmp_path / "a.jpg", {
        "Model": "X-T3", "FNumber": "8", "ExposureTime": "0.004", "ISO": "160",
        "DateTimeOriginal": "2021:07:04 06:08:50", "IPTC:Caption-Abstract": "Sunrise",
        "IPTC:Keywords": ["beach", "sun"], "IPTC:City": "Lewes",
        "GPSLatitude": "38.7745", "GPSLatitudeRef": "N", "GPSLongitude": "75.1393", "GPSLongitudeRef": "W"})
    r = client.get("/api/file_metadata", query_string={"path": str(photo), "group": "summary"})
    assert r.status_code == 200
    meta = r.get_json()["metadata"]
    assert meta["Model"] == "X-T3" and meta["ExposureTime"] == "1/250" and meta["City"] == "Lewes"
    assert meta["Caption-Abstract"] == "Sunrise" and meta["Keywords"] == ["beach", "sun"]
    assert abs(meta["GPSLatitude"] - 38.7745) < 1e-6 and abs(meta["GPSLongitude"] + 75.1393) < 1e-6


def _needs_exif():
    import shutil
    if not shutil.which("exiftool") or not shutil.which("convert"):
        pytest.skip("needs exiftool and convert")


def test_file_metadata_all_grouped(client, tmp_path):
    _needs_exif()
    from script_helpers import make_jpeg
    photo = make_jpeg(tmp_path / "a.jpg", {
        "Model": "X-T3", "FNumber": "8", "IPTC:Headline": "Dawn", "XMP-dc:Subject": ["beach", "sun"],
        "GPSLatitude": "38.7745", "GPSLatitudeRef": "N", "XMP-xmp:Rating": "4"})
    r = client.get("/api/file_metadata", query_string={"path": str(photo), "group": "all"})
    assert r.status_code == 200, r.get_json()
    data = r.get_json()
    names = [g["name"] for g in data["groups"]]
    order = ["Camera", "Exposure", "GPS", "IPTC", "XMP", "File", "Other"]
    assert names == [n for n in order if n in names] and {"Camera", "Exposure", "GPS", "IPTC", "XMP", "File"} <= set(names)
    rows = {g["name"]: {r["tag"]: r for r in g["rows"]} for g in data["groups"]}
    assert rows["Camera"]["IFD0:Model"]["value"] == "X-T3" and rows["Camera"]["IFD0:Model"]["label"] == "Model"
    assert rows["Exposure"]["ExifIFD:FNumber"]["value"] == 8
    assert "GPS:GPSLatitude" in rows["GPS"]
    assert rows["IPTC"]["IPTC:Headline"]["value"] == "Dawn"
    assert rows["XMP"]["XMP-dc:Subject"]["value"] == ["beach", "sun"]
    assert "System:FileSize" in rows["File"] or "File:FileSize" in rows["File"]
    assert data["rating"] == 4 and data["pick"] is None
    assert all(not str(r["value"]).startswith("(Binary data") for g in data["groups"] for r in g["rows"])


def test_file_metadata_summary_has_rating_and_pick(client, tmp_path):
    _needs_exif()
    from script_helpers import make_jpeg, run_script
    lib = tmp_path / "lib"
    photo = make_jpeg(lib / "a.jpg", {"XMP-xmp:Rating": "-1"})
    r = client.get("/api/file_metadata", query_string={"path": str(photo), "group": "summary"})
    data = r.get_json()
    assert data["metadata"]["Rating"] == -1 and data["pick"] is None
    assert run_script("catalog_build.sh", ["-d", lib / ".photoshell" / "catalog.db", lib], cwd=lib).returncode == 0
    r = client.post("/api/picks", data=json.dumps({"library": str(lib), "files": [str(photo)], "pick": True}),
                    content_type="application/json")
    assert r.status_code == 200, r.get_json()
    data = client.get("/api/file_metadata", query_string={"path": str(photo), "group": "summary",
                                                         "library": str(lib)}).get_json()
    assert data["pick"] is True


def test_status_reports_renames(client, tmp_path, monkeypatch):
    import shutil
    if not shutil.which("exiftool") or not shutil.which("convert"):
        pytest.skip("needs exiftool and convert")
    from script_helpers import make_jpeg, write_stub
    from test_undo import _run_ok
    bin_dir = tmp_path / "bin"                         # Geo Rename offline: no Geocodio key, no network
    write_stub(bin_dir, "curl", 'printf "%s" "$CURL_REPLY"')
    monkeypatch.setenv("PATH", "%s:%s" % (bin_dir, os.environ["PATH"]))
    monkeypatch.setenv("GEOCODIO_API_KEY", "")
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "DSCF0001.jpg", {"DateTimeOriginal": "2024:04:30 07:00:00", "Model": "X-T3"})
    job = _run_ok(client, {"photo_dir": str(photos), "enable_geo_rename": True})
    status = client.get("/api/status/" + job["id"]).get_json()
    assert len(status["renamed"]) == 1 and status["renamed"][0][0] == str(a)
    assert os.path.exists(status["renamed"][0][1]) and not a.exists()
    # the page polls /api/log: it carries them too
    assert client.get("/api/log/" + job["id"]).get_json()["renamed"] == status["renamed"]
