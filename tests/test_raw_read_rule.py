"""Protect RAW originals, the read rule on the server: a field hidden in PhotoShell is hidden wherever
PhotoShell shows the photo (badges, viewer, both searches, the catalog, the map, the cloud's context),
whatever the setting; a sidecar value set outside PhotoShell after the field was hidden is a conflict."""

import importlib.util
import json
import os
import subprocess
import time

import pytest

from script_helpers import SCRIPTS, make_nef, needs_tools, run_script

pytestmark = needs_tools("convert", "exiftool", "python3")


def _lib(name):
    spec = importlib.util.spec_from_file_location("rp_" + name, SCRIPTS / "lib" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _xmp(path, *assignments):
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-n"] + list(assignments) + [str(path)], check=True)


@pytest.fixture
def lib(tmp_path):
    """DSC_0001.NEF: GPS and a caption inside, a sidecar caption, its GPS hidden in PhotoShell;
    DSC_0002.NEF: GPS inside, nothing hidden."""
    root = tmp_path / "Photos"
    folder = root / "2026-10-10 Winterthur" / "raw"
    gps = {"GPSLatitude": "47.5", "GPSLatitudeRef": "N", "GPSLongitude": "8.7", "GPSLongitudeRef": "E"}
    make_nef(folder / "DSC_0001.NEF", dict(gps, **{"Model": "NIKON Z 9", "IPTC:Caption-Abstract": "Raw caption",
                                                   "DateTimeOriginal": "2026:10:10 10:00:01"}))
    make_nef(folder / "DSC_0002.NEF", dict(gps, **{"Model": "NIKON Z 9", "DateTimeOriginal": "2026:10:10 10:00:02"}))
    _xmp(folder / "DSC_0001.xmp", "-XMP-dc:Description=Sidecar caption")
    _lib("raw_protect").hide(str(folder / "DSC_0001.NEF"), "gps", "47.5,8.7", None)
    return root, folder


def _query(client, **body):
    base = {"in": [], "text": [], "regex": [], "filters": [], "has": [], "missing": [], "type": None,
            "tags": [], "is": [], "groups": {"exif": [], "iptc": []}}
    base.update(body)
    r = client.post("/api/query", data=json.dumps(base), content_type="application/json")
    assert r.status_code == 200, r.get_json()
    return sorted(i["name"] for i in r.get_json()["items"])


def _build(root, mode="build"):
    proc = run_script("catalog_build.sh", ["-d", root / ".photoshell" / "catalog.db", "-m", mode, root], cwd=root)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _map(client, folder, root=None):
    body = {"source": {"kind": "folder", "path": str(folder)}}
    if root:
        body["library"] = str(root)
    r = client.post("/api/map_points", data=json.dumps(body), content_type="application/json")
    data = r.get_json()
    return sorted(os.path.basename(p["path"]) for p in data["points"]), \
        sorted(os.path.basename(p["path"]) for p in data["no_gps"])


def test_a_hidden_field_is_hidden_everywhere(client, lib):
    root, folder = lib
    nef = folder / "DSC_0001.NEF"
    files = client.get("/api/photos", query_string={"path": str(folder), "badges": 1}).get_json()["files"]
    badges = {f["name"]: f["badges"] for f in files}
    assert badges["DSC_0001.NEF"]["gps"] is False and badges["DSC_0002.NEF"]["gps"] is True
    assert badges["DSC_0001.NEF"]["caption"] is True                      # (only the GPS is hidden)
    summary = client.get("/api/file_metadata", query_string={"path": str(nef), "group": "summary"}).get_json()
    assert "GPSLatitude" not in summary["metadata"] and summary["metadata"]["Caption-Abstract"] == "Sidecar caption"
    assert summary["hidden"] == ["gps"] and summary["conflicts"] == []
    assert _query(client, scope="folder", folder=str(folder), has=["gps"]) == ["DSC_0002.NEF"]
    assert _map(client, folder) == (["DSC_0002.NEF"], ["DSC_0001.NEF"])
    _build(root)
    assert _query(client, scope="library", library=str(root), has=["gps"]) == ["DSC_0002.NEF"]
    assert _map(client, folder, root) == (["DSC_0002.NEF"], ["DSC_0001.NEF"])
    records = _lib("cloud_ai").read_records([str(nef)])
    assert "GPSLatitude" not in records[str(nef)]


def test_the_catalog_update_notices_a_marker_change(client, lib):
    root, folder = lib
    nef = folder / "DSC_0001.NEF"
    rp = _lib("raw_protect")
    rp.unhide(str(nef), "gps")
    _build(root)
    assert _query(client, scope="library", library=str(root), has=["gps"]) == ["DSC_0001.NEF", "DSC_0002.NEF"]
    time.sleep(0.05)
    rp.hide(str(nef), "gps", "47.5,8.7", None)                  # nothing else changes: not the NEF, not the sidecar
    assert _map(client, folder, root) == (["DSC_0002.NEF"], ["DSC_0001.NEF"])   # (the row is stale: the file is read)
    _build(root, "update")
    assert _query(client, scope="library", library=str(root), has=["gps"]) == ["DSC_0002.NEF"]
    time.sleep(0.05)
    rp.unhide(str(nef), "gps")                                  # Restore: the camera's own value shows again
    _build(root, "update")
    assert _query(client, scope="library", library=str(root), has=["gps"]) == ["DSC_0001.NEF", "DSC_0002.NEF"]


def test_a_value_set_outside_after_hiding_is_a_conflict(client, lib):
    root, folder = lib
    nef = folder / "DSC_0001.NEF"
    rp = _lib("raw_protect")
    _xmp(folder / "DSC_0001.xmp", "-XMP-dc:Description=")      # PhotoShell's hide took it out of the sidecar
    rp.hide(str(nef), "caption", "Raw caption", None)
    summary = client.get("/api/file_metadata", query_string={"path": str(nef), "group": "summary"}).get_json()
    assert summary["hidden"] == ["caption", "gps"] and summary["conflicts"] == []
    assert "Caption-Abstract" not in summary["metadata"]
    _xmp(folder / "DSC_0001.xmp", "-XMP-dc:Description=Lightroom's caption")   # set outside PhotoShell
    summary = client.get("/api/file_metadata", query_string={"path": str(nef), "group": "summary"}).get_json()
    assert summary["conflicts"] == ["caption"] and "Caption-Abstract" not in summary["metadata"]
    rp.keep_hidden(str(nef), "caption", "Lightroom's caption")                # Keep hidden: the conflict goes
    summary = client.get("/api/file_metadata", query_string={"path": str(nef), "group": "summary"}).get_json()
    assert summary["conflicts"] == [] and summary["hidden"] == ["caption", "gps"]
