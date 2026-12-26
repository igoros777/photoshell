"""Protect RAW originals, the brief's scenario end to end (through the API and the scripts), with the NEF's
SHA-256 checked after every operation: clear a caption and GPS on a NEF with a sidecar, rebuild the catalog,
read it from a new app instance, rename it (Geo Rename), undo, redo; the values right in the viewer, both
searches, the catalog and the map; Lightroom's develop settings kept; a location-free copy. Then the cases
around it: an ingested NEF without a sidecar, an older one (refused, then allowed), a DNG (refused, then
allowed inside) and a write that fails."""

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys

import pytest

import runs
from script_helpers import SCRIPTS, make_nef, needs_tools, read_tag, run_script, write_stub
from test_preview import _post, _wait

pytestmark = needs_tools("convert", "exiftool", "jq", "python3")

FLASK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ui", "flask")


def _lib(name):
    spec = importlib.util.spec_from_file_location("reg_" + name, SCRIPTS / "lib" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _xmp(path, *assignments):
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-n"] + list(assignments) + [str(path)], check=True)


def _run(client, body, ok=True):
    r = _post(client, "/api/run", body)
    if not ok:
        return r
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done", job
    return r.get_json()


def _undo(client, folder, run_id):
    r = _post(client, "/api/runs/%s/undo" % run_id, {"dir": str(folder)})
    assert r.status_code == 202, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    return r.get_json()["run_id"]


def _summary(client, path):
    return client.get("/api/file_metadata", query_string={"path": str(path), "group": "summary"}).get_json()


def _query(client, **body):
    base = {"in": [], "text": [], "regex": [], "filters": [], "has": [], "missing": [], "type": None,
            "tags": [], "is": [], "groups": {"exif": [], "iptc": []}}
    base.update(body)
    r = client.post("/api/query", data=json.dumps(base), content_type="application/json")
    assert r.status_code == 200, r.get_json()
    return sorted(i["name"] for i in r.get_json()["items"])


@pytest.fixture
def protect(monkeypatch):
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "1")


@pytest.fixture
def library(tmp_path, protect):
    root = tmp_path / "Photos"
    shoot = root / "2026-10-10 Winterthur"
    (shoot / "processed").mkdir(parents=True)
    raw = shoot / "originals" / "photo_cameras" / "Z9" / "photos" / "raw"
    nef = make_nef(raw / "DSC_0001.NEF", {
        "Make": "NIKON CORPORATION", "Model": "NIKON Z 9", "DateTimeOriginal": "2026:10:10 10:00:01",
        "IPTC:Caption-Abstract": "Raw caption", "GPSLatitude": "47.5", "GPSLatitudeRef": "N",
        "GPSLongitude": "8.73", "GPSLongitudeRef": "E"})
    _xmp(nef.with_suffix(".xmp"), "-XMP-dc:Description=Sidecar caption", "-XMP-crs:Exposure2012=0.5",
         "-XMP-xmp:Rating=3")
    return root, raw, nef


def test_the_briefs_scenario(client, library, tmp_path):
    root, raw, nef = library
    sha = _sha(nef)
    rp = _lib("raw_protect")
    side = nef.with_suffix(".xmp")

    # clear the caption and the GPS position in the viewer
    edit = _run(client, {"photo_dir": str(raw), "enable_edit_metadata": True,
                         "edit_fields": {"caption": "", "gps": None}, "files": {str(raw): [str(nef)]}})
    assert _sha(nef) == sha
    summary = _summary(client, nef)
    assert summary["hidden"] == ["caption", "gps"]
    assert "Caption-Abstract" not in summary["metadata"] and "GPSLatitude" not in summary["metadata"]
    assert read_tag(side, "XMP-crs:Exposure2012", numeric=True) == "0.5" and read_tag(side, "XMP-xmp:Rating") == "3"
    assert _query(client, scope="folder", folder=str(raw), has=["gps"]) == []
    assert _query(client, scope="folder", folder=str(raw), text=["caption"]) == []

    # rebuild the catalog
    proc = run_script("catalog_build.sh", ["-d", root / ".photoshell" / "catalog.db", "-m", "build", root], cwd=root)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _sha(nef) == sha
    assert _query(client, scope="library", library=str(root), has=["gps"]) == []
    assert _query(client, scope="library", library=str(root), text=["Raw caption"]) == []
    r = _post(client, "/api/map_points", {"source": {"kind": "folder", "path": str(raw)}, "library": str(root)})
    assert [p["name"] for p in r.get_json()["no_gps"]] == ["DSC_0001.NEF"]

    # a new app instance (another process) reads the same
    probe = ("import json, sys; sys.path.insert(0, %r); import app; c = app.app.test_client(); "
             "d = c.get('/api/file_metadata', query_string={'path': %r, 'group': 'summary'}).get_json(); "
             "print(json.dumps(d['hidden']))" % (FLASK, str(nef)))
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, cwd=FLASK)
    assert out.returncode == 0, out.stderr[-2000:]
    assert json.loads(out.stdout.strip().splitlines()[-1]) == ["caption", "gps"]
    assert _sha(nef) == sha

    # rename it (Geo Rename): the sidecar and the markers go with it
    rename = _run(client, {"photo_dir": str(raw), "enable_geo_rename": True})
    names = sorted(p.name for p in raw.iterdir() if p.is_file())
    assert len(names) == 2 and "DSC_0001.NEF" not in names, names
    renamed = raw / next(n for n in names if n.lower().endswith(".nef"))
    assert _sha(renamed) == sha
    assert read_tag(renamed.with_suffix(".xmp"), "XMP-xmpMM:PreservedFileName") == "DSC_0001"
    assert sorted(rp.markers(str(renamed))) == ["caption", "gps"] and rp.markers(str(nef)) == {}

    # undo the rename, then the clear; redo the clear
    _undo(client, raw, rename["run_id"])
    assert nef.exists() and _sha(nef) == sha and sorted(rp.markers(str(nef))) == ["caption", "gps"]
    undo = _undo(client, raw, edit["run_id"])
    assert _sha(nef) == sha and rp.markers(str(nef)) == {}
    summary = _summary(client, nef)
    assert summary["metadata"]["Caption-Abstract"] == "Sidecar caption" and summary["metadata"]["GPSLatitude"] == 47.5
    _undo(client, raw, undo)
    assert _sha(nef) == sha and sorted(rp.markers(str(nef))) == ["caption", "gps"]
    assert read_tag(side, "XMP-crs:Exposure2012", numeric=True) == "0.5"

    # a copy without location to share
    share = tmp_path / "share"
    share.mkdir()
    r = client.post("/api/copy_files", data=json.dumps({"files": [str(nef)], "dest": str(share),
                                                       "without_location": True}), content_type="application/json")
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done" and job["result"]["still_located"] == []
    assert read_tag(share / "DSC_0001.NEF", "GPSLatitude") == "" and _sha(nef) == sha


def test_an_ingested_raw_without_a_sidecar_gets_one(client, library):
    root, raw, nef = library
    ingest = _lib("ingest")
    bare = make_nef(raw / "DSC_0002.NEF", {"Model": "NIKON Z 9", "DateTimeOriginal": "2026:10:10 10:00:02",
                                           "IPTC:Caption-Abstract": "Raw caption"})
    shoot = raw.parents[3]
    record = {"id": ingest.fingerprint(ingest.read_exif([str(bare)])[str(bare)]), "kind": ingest.kind_of(bare.name)}
    (shoot / ".photoshell").mkdir(exist_ok=True)
    (shoot / ".photoshell" / "ingested.jsonl").write_text(json.dumps(record) + "\n")
    sha = _sha(bare)
    _run(client, {"photo_dir": str(raw), "enable_edit_metadata": True, "edit_fields": {"caption": "Mine"},
                  "files": {str(raw): [str(bare)]}})
    assert read_tag(bare.with_suffix(".xmp"), "XMP-dc:Description") == "Mine" and _sha(bare) == sha


def test_an_older_raw_is_refused_then_allowed(client, tmp_path, protect):
    folder = tmp_path / "2019 Old"
    nef = make_nef(folder / "DSC_0009.NEF", {"Model": "NIKON D850", "IPTC:Caption-Abstract": "Old"})
    sha = _sha(nef)
    body = {"photo_dir": str(folder), "enable_edit_metadata": True, "edit_fields": {"caption": "New"},
            "files": {str(folder): [str(nef)]}}
    r = _run(client, body, ok=False)
    assert r.status_code == 409 and r.get_json()["refused"][0]["switch"] == "sidecars"
    assert not nef.with_suffix(".xmp").exists() and _sha(nef) == sha
    assert _post(client, "/api/raw/shoots", {"path": str(nef), "sidecars": True}).status_code == 200
    _run(client, body)
    assert read_tag(nef.with_suffix(".xmp"), "XMP-dc:Description") == "New" and _sha(nef) == sha


def test_a_dng_is_refused_then_edited_inside(client, tmp_path, protect):
    folder = tmp_path / "Drone"
    dng = make_nef(folder / "DJI_0001.DNG", {"Model": "FC3582", "IPTC:Caption-Abstract": "Old"})
    sha = _sha(dng)
    body = {"photo_dir": str(folder), "enable_edit_metadata": True, "edit_fields": {"caption": "New"},
            "files": {str(folder): [str(dng)]}}
    r = _run(client, body, ok=False)
    assert r.status_code == 409 and r.get_json()["refused"][0]["switch"] == "dng_inside"
    assert _sha(dng) == sha
    assert _post(client, "/api/raw/shoots", {"path": str(dng), "dng_inside": True}).status_code == 200
    _run(client, body)
    assert read_tag(dng, "IPTC:Caption-Abstract") == "New"


def test_a_write_that_fails_leaves_nothing_half_done(client, library, tmp_path, monkeypatch):
    root, raw, nef = library
    sha, side_sha = _sha(nef), _sha(nef.with_suffix(".xmp"))
    real = shutil.which("exiftool")
    write_stub(tmp_path / "bin", "exiftool",
               'for a in "$@"; do [[ "$a" == *.xmp && " $* " == *" -overwrite_original "* ]] && exit 1; done\n'
               'exec "%s" "$@"' % real)
    monkeypatch.setenv("PATH", str(tmp_path / "bin") + os.pathsep + os.environ["PATH"])
    r = _post(client, "/api/run", {"photo_dir": str(raw), "enable_edit_metadata": True,
                                   "edit_fields": {"caption": ""}, "files": {str(raw): [str(nef)]}})
    assert r.status_code == 200, r.get_json()
    _wait(r.get_json()["job_id"])
    rp = _lib("raw_protect")
    assert rp.markers(str(nef)) == {} and _sha(nef) == sha and _sha(nef.with_suffix(".xmp")) == side_sha
    assert not list((raw / ".photoshell" / "pending").glob("*.json"))
