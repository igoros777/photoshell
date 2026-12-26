"""Copy without location: the copies (never the originals) lose GPS and location fields, and each copy is
read back; one that still has a location field is reported by name and field, with a warning."""

import hashlib
import json
import shutil
import subprocess

from script_helpers import make_jpeg, make_nef, needs_tools, read_tag, write_stub
from test_copy_files import _wait

pytestmark = needs_tools("convert", "exiftool")

PLACE = {"GPSLatitude": "47.5", "GPSLatitudeRef": "N", "GPSLongitude": "8.7", "GPSLongitudeRef": "E",
         "IPTC:City": "Winterthur", "IPTC:Country-PrimaryLocationName": "Switzerland",
         "XMP-photoshop:City": "Winterthur", "IPTC:Caption-Abstract": "Old town"}


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copy(client, files, dest):
    r = client.post("/api/copy_files", data=json.dumps({"files": [str(f) for f in files], "dest": str(dest),
                                                       "without_location": True}),
                    content_type="application/json")
    assert r.status_code == 202, r.get_json()
    _wait(r.get_json()["job_id"])
    return client.get("/api/status/" + r.get_json()["job_id"]).get_json()


def test_copies_lose_their_location_and_are_checked(client, tmp_path):
    jpg = make_jpeg(tmp_path / "src" / "a.jpg", PLACE)
    nef = make_nef(tmp_path / "src" / "DSC_0001.NEF", PLACE)
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-n", "-XMP-exif:GPSLatitude=47.5",
                    "-XMP-exif:GPSLongitude=8.7", "-XMP-photoshop:City=Winterthur", "-XMP-crs:Exposure2012=0.5",
                    str(nef.with_suffix(".xmp"))], check=True)
    before = [_sha(jpg), _sha(nef), _sha(nef.with_suffix(".xmp"))]
    dest = tmp_path / "share"
    dest.mkdir()
    data = _copy(client, [jpg, nef], dest)
    assert data["status"] == "done" and not data.get("warnings"), data
    assert data["result"]["still_located"] == []
    for copy in (dest / "a.jpg", dest / "DSC_0001.NEF", dest / "DSC_0001.xmp"):
        assert read_tag(copy, "GPSLatitude") == "" and read_tag(copy, "City") == "", copy
    assert read_tag(dest / "a.jpg", "IPTC:Caption-Abstract") == "Old town"           # (the rest stays)
    assert read_tag(dest / "DSC_0001.xmp", "XMP-crs:Exposure2012", numeric=True) == "0.5"
    assert [_sha(jpg), _sha(nef), _sha(nef.with_suffix(".xmp"))] == before


def test_a_copy_that_keeps_a_location_is_named(client, tmp_path, monkeypatch):
    jpg = make_jpeg(tmp_path / "src" / "a.jpg", PLACE)
    real = shutil.which("exiftool")
    # an exiftool that leaves the location in place when asked to remove it
    write_stub(tmp_path / "bin", "exiftool", 'for a in "$@"; do [[ "$a" == "-gps:all=" ]] && exit 0; done\n'
                                             'exec "%s" "$@"' % real)
    monkeypatch.setenv("PATH", str(tmp_path / "bin") + ":" + __import__("os").environ["PATH"])
    dest = tmp_path / "share"
    dest.mkdir()
    data = _copy(client, [jpg], dest)
    assert data["warnings"] >= 1
    located = data["result"]["still_located"]
    assert [item["file"] for item in located] == [str(dest / "a.jpg")]
    assert any(f.endswith(":GPSLatitude") for f in located[0]["fields"])
    assert "Still has a location: a.jpg" in data["log"]
