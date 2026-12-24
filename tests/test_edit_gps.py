"""GPS coordinates in the Edit metadata step (the map's placements)."""

import json
import shutil

from script_helpers import make_jpeg, needs_tools, read_tag, run_script, write_stub
from test_edit_metadata import _post, _snapshot, _wait
from test_script_gps_set import EXIFTOOL_NO_EXIF_GPS

import runs

pytestmark = needs_tools("convert", "exiftool")


def _edit(*args, cwd, env=None, stub_dir=None):
    return run_script("edit_metadata.sh", [str(a) for a in args], cwd=cwd, env=env, stub_dir=stub_dir)


def _gps(path):
    return float(read_tag(path, "GPSLatitude", numeric=True)), float(read_tag(path, "GPSLongitude", numeric=True))


def test_edit_gps_signed_south_west(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    proc = _edit("--gps", "-38.7745,-75.1393", a, cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lat, lon = _gps(a)
    assert abs(lat + 38.7745) < 1e-6 and abs(lon + 75.1393) < 1e-6
    assert read_tag(a, "EXIF:GPSLatitudeRef") == "South" and read_tag(a, "EXIF:GPSLongitudeRef") == "West"


def test_edit_gps_rounds_to_6_decimals(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    proc = _edit("--gps", "41.123456789,-70.987654321", a, cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lat, lon = _gps(a)
    assert abs(lat - 41.123457) < 1e-7 and abs(lon + 70.987654) < 1e-7


def test_edit_gps_clear(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg", {"GPSLatitude": 41.39, "GPSLatitudeRef": "N", "GPSLongitude": 70.61,
                                       "GPSLongitudeRef": "W", "XMP:GPSLatitude": 41.39, "XMP:GPSLongitude": -70.61})
    proc = _edit("--clear-gps", a, cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(a, "GPSLatitude") == "" and read_tag(a, "XMP:GPSLongitude") == ""


def test_edit_gps_rejects_out_of_range(tmp_path, client):
    a = make_jpeg(tmp_path / "a.jpg")
    for bad in ("91,0", "0,181", "x,1", "1", "nan,0", "1,2,3"):
        proc = _edit("--gps", bad, a, cwd=tmp_path)
        assert proc.returncode == 1, (bad, proc.stdout + proc.stderr)
        assert "latitude" in proc.stdout + proc.stderr, bad
    assert read_tag(a, "GPSLatitude") == ""
    body = {"enable_edit_metadata": True, "photo_dir": str(tmp_path), "files": {str(tmp_path): [str(a)]}}
    for bad in ([91, 0], [0, -181], ["1", "2"], [1], [True, 2], [float("inf"), 0], "41,2"):
        r = _post(client, "/api/run", dict(body, edit_fields={"gps": bad}))
        assert r.status_code == 400, (bad, r.get_json())
        assert "latitude" in r.get_json()["error"], bad
    r = _post(client, "/api/run", dict(body, edit_fields={"gps": [41.5, -70.25]}))
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"


def test_edit_gps_xmp_fallback_signed(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "exiftool", EXIFTOOL_NO_EXIF_GPS)
    proc = _edit("--gps", "-38.7745,-75.1393", a, cwd=tmp_path, stub_dir=bin_dir,
                 env={"REAL_EXIFTOOL": shutil.which("exiftool")})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert abs(float(read_tag(a, "XMP:GPSLatitude", numeric=True)) + 38.7745) < 1e-6
    assert abs(float(read_tag(a, "XMP:GPSLongitude", numeric=True)) + 75.1393) < 1e-6
    assert "XMP" in proc.stdout


def test_edit_gps_undo_exact(client, tmp_path):
    shoot = tmp_path / "shoot"
    a = make_jpeg(shoot / "a.jpg", {"Model": "X-T3"})
    b = make_jpeg(shoot / "b.jpg", {"GPSLatitude": 41.39, "GPSLatitudeRef": "N", "GPSLongitude": 70.61,
                                    "GPSLongitudeRef": "W"})
    original = _snapshot(shoot)
    body = {"enable_edit_metadata": True, "photo_dir": str(shoot), "files": {str(shoot): [str(a), str(b)]},
            "edit_fields": {"gps": [-38.7745, -75.1393]}}
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert abs(_gps(b)[0] + 38.7745) < 1e-6
    run_id = runs.list_runs(str(shoot))[0]["id"]
    u = _post(client, "/api/runs/%s/undo" % run_id, {"dir": str(shoot)})
    assert u.status_code == 202, u.get_json()
    assert _wait(u.get_json()["job_id"])["status"] == "done"
    assert _snapshot(shoot) == original
    r = _post(client, "/api/run", dict(body, edit_fields={"gps": None}))     # null clears
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert read_tag(b, "GPSLatitude") == ""


def test_edit_gps_xmp_fallback_undo_exact(client, tmp_path, monkeypatch):
    # EXIF GPS can't be written (the stub), so the position goes to XMP; undo must still be exact
    shoot = tmp_path / "shoot"
    a = make_jpeg(shoot / "a.jpg", {"Model": "X-T3"})
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "exiftool", EXIFTOOL_NO_EXIF_GPS)
    monkeypatch.setenv("REAL_EXIFTOOL", shutil.which("exiftool"))
    monkeypatch.setenv("PATH", str(bin_dir) + ":" + __import__("os").environ["PATH"])
    original = _snapshot(shoot)
    body = {"enable_edit_metadata": True, "photo_dir": str(shoot), "files": {str(shoot): [str(a)]},
            "edit_fields": {"gps": [-38.7745, -75.1393]}}
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert abs(float(read_tag(a, "XMP:GPSLatitude", numeric=True)) + 38.7745) < 1e-6
    assert read_tag(a, "EXIF:GPSLatitude") == ""
    run_id = runs.list_runs(str(shoot))[0]["id"]
    u = _post(client, "/api/runs/%s/undo" % run_id, {"dir": str(shoot)})
    assert u.status_code == 202, u.get_json()
    assert _wait(u.get_json()["job_id"])["status"] == "done"
    assert _snapshot(shoot) == original


# Fails every EXIF GPS write (setting or clearing), passes XMP writes and reads through.
EXIFTOOL_NO_EXIF_GPS_AT_ALL = r'''
for a in "$@"; do
  case "$a" in -GPS*=*|-GPS:*=*|-EXIF:GPS*=*) exit 1 ;; esac
done
exec "$REAL_EXIFTOOL" "$@"
'''


def test_gps_fallback_reports_the_old_exif_position(client, tmp_path, monkeypatch):
    shoot = tmp_path / "shoot"
    a = make_jpeg(shoot / "a.jpg", {"GPSLatitude": 41.39, "GPSLatitudeRef": "N", "GPSLongitude": 70.61,
                                    "GPSLongitudeRef": "W"})
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "exiftool", EXIFTOOL_NO_EXIF_GPS_AT_ALL)
    env = {"REAL_EXIFTOOL": shutil.which("exiftool")}
    proc = _edit("--gps", "-38.7745,-75.1393", a, cwd=tmp_path, stub_dir=bin_dir, env=env)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "GPS in XMP; the file's EXIF still holds an older position" in proc.stdout
    assert abs(float(read_tag(a, "XMP:GPSLatitude", numeric=True)) + 38.7745) < 1e-6
    # through the page: the run is recorded and undoable
    b = make_jpeg(shoot / "b.jpg", {"GPSLatitude": 41.39, "GPSLatitudeRef": "N", "GPSLongitude": 70.61,
                                    "GPSLongitudeRef": "W"})
    monkeypatch.setenv("REAL_EXIFTOOL", shutil.which("exiftool"))
    monkeypatch.setenv("PATH", str(bin_dir) + ":" + __import__("os").environ["PATH"])
    original = _snapshot(shoot)
    body = {"enable_edit_metadata": True, "photo_dir": str(shoot), "files": {str(shoot): [str(b)]},
            "edit_fields": {"gps": [-38.7745, -75.1393]}}
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert job["status"] in ("done", "failed")
    run = runs.list_runs(str(shoot))[0]
    assert run.get("has_changes"), run
    u = _post(client, "/api/runs/%s/undo" % run["id"], {"dir": str(shoot)})
    assert u.status_code == 202, u.get_json()
    assert _wait(u.get_json()["job_id"])["status"] == "done"
    assert _snapshot(shoot) == original
