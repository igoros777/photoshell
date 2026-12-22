"""Undo any run through the runs API: exact round trips, conflicts, redo, projects."""

import hashlib
import json
import os
import shutil
import subprocess
import time

import pytest

import app as app_module
import runs
import snapshots
from script_helpers import make_jpeg, needs_tools, read_tag, write_stub, write_tags
from test_script_annotate import _install_ollama_stub

pytestmark = needs_tools("convert", "exiftool", "jq")

GPS = {"GPSLatitude": "38.77", "GPSLatitudeRef": "N", "GPSLongitude": "75.14", "GPSLongitudeRef": "W"}
CONSISTENCY_OLLAMA = r'''
case "$1" in
  list) echo "NAME"; exit 0 ;;
  run) cat >/dev/null
       echo '{"file": "b.jpg", "issue": "wrong place", "current": "Sunset at Cape Hatteras", "suggested": "Sunrise at Cape Lookout"}' ;;
esac
'''


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _wait(job_id, timeout=90):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            return job
        time.sleep(0.1)
    raise AssertionError("job %s still running" % job_id)


def _snapshot_folder(folder):
    files = sorted(str(p) for p in folder.rglob("*") if p.is_file() and ".photoshell" not in p.parts
                   and p.suffix.lower() in (".jpg", ".tif", ".mp4"))
    data, _ = snapshots.snapshot(files)
    return {os.path.relpath(k, folder): v for k, v in data.items()}


def _digests(folder):
    return {os.path.relpath(p, folder): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob("*") if p.is_file() and ".photoshell" not in p.parts}


def _shoot(folder):
    make_jpeg(folder / "a.jpg", dict({"DateTimeOriginal": "2024:04:30 07:00:00", "Model": "X-T3",
                                      "IPTC:Caption-Abstract": "Sunrise at Cape Lookout",
                                      "IPTC:Keywords": ["beach", "old"]}, **GPS))
    make_jpeg(folder / "b.jpg", {"DateTimeOriginal": "2024:04:30 07:10:00", "Model": "X-T3",
                                 "IPTC:Caption-Abstract": "Sunset at Cape Hatteras", "Artist": "Old name"})
    make_jpeg(folder / "c.jpg", {"DateTimeOriginal": "2024:04:30 07:20:00",
                                 "IPTC:Caption-Abstract": "Sunrise at Cape Lookout"})
    return folder


def _run_ok(client, body):
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    return job


def _latest(client, folder):
    return client.get("/api/runs", query_string={"dir": str(folder)}).get_json()["runs"][0]


def _undo(client, folder, run_id, expect=202):
    r = _post(client, "/api/runs/%s/undo" % run_id, {"dir": str(folder)})
    assert r.status_code == expect, r.get_json()
    if expect != 202:
        return r.get_json()
    job = _wait(r.get_json()["job_id"])
    return job


@pytest.fixture
def stubs(tmp_path, monkeypatch):
    bin_dir = _install_ollama_stub(tmp_path / "bin")
    write_stub(bin_dir, "curl", 'printf "%s" "$CURL_REPLY"')
    monkeypatch.setenv("PATH", "%s:%s" % (bin_dir, os.environ["PATH"]))
    monkeypatch.setenv("GEOCODIO_API_KEY", "")
    monkeypatch.setenv("OLLAMA_REPLY", "Café über Ж")
    # Preflight also pings the Ollama server; the stub binary stands in for it
    real_check = app_module._check_tool
    monkeypatch.setattr(app_module, "_check_tool",
                        lambda name: (True, "stub") if name == "ollama" else real_check(name))
    return bin_dir


SCRIPT_BODIES = {
    "copyright": {"enable_metadata_copyright": True, "mc_author": "Jane Doe", "mc_copyright": "© 2026 Jane"},
    "replace": {"enable_metadata_replace": True, "mr_search": "Cape", "mr_replace": "Point"},
    "scrub": {"enable_scrub": True, "scrub_iptc_tags": "Keywords,Caption-Abstract", "scrub_exif_tags": "Artist"},
    "set_gps": {"enable_gps_set_loc": True, "gps_set_location": "Somewhere"},
    "gap_fill": {"enable_gps_gap_fill": True},
    "summary": {"enable_extract_summary": True},
    "annotate": {"enable_annotate_hl": True},
    "geo_rename": {"enable_geo_rename": True},
    "consistency": {"enable_metadata_consistency": True, "mcon_fix": True},
}


@pytest.mark.parametrize("name", sorted(SCRIPT_BODIES))
def test_undo_roundtrip_per_write_script(client, tmp_path, stubs, monkeypatch, name):
    if name == "set_gps":
        monkeypatch.setenv("GEOCODIO_API_KEY", "k")
        monkeypatch.setenv("CURL_REPLY", '{"results":[{"location":{"lat":40.5,"lng":-75.25},"accuracy_type":"place"}]}')
    if name == "consistency":
        write_stub(stubs, "ollama", CONSISTENCY_OLLAMA)
    photos = _shoot(tmp_path / "photos")
    original = _snapshot_folder(photos)
    _run_ok(client, dict(SCRIPT_BODIES[name], photo_dir=str(photos)))
    assert _snapshot_folder(photos) != original, "the step changed nothing; the test proves nothing"
    run = _latest(client, photos)
    job = _undo(client, photos, run["id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    assert _snapshot_folder(photos) == original
    assert runs.load_run(str(photos), run["id"])["undone_by"]


def test_undo_roundtrip_tiff(client, tmp_path, stubs):
    photos = tmp_path / "photos"
    photos.mkdir()
    subprocess.run(["convert", "-size", "64x48", "xc:gray", str(photos / "t.tif")], check=True)
    original = _snapshot_folder(photos)
    _run_ok(client, dict(SCRIPT_BODIES["copyright"], photo_dir=str(photos)))
    assert read_tag(photos / "t.tif", "EXIF:Artist") == "Jane Doe"
    _undo(client, photos, _latest(client, photos)["id"])
    assert _snapshot_folder(photos) == original


def test_undo_roundtrip_sync_is_byte_identical(client, tmp_path, stubs):
    processed, originals = tmp_path / "processed", tmp_path / "originals"
    make_jpeg(processed / "DSCF0001-Edit.jpg", {"Artist": "Editor"})
    make_jpeg(originals / "DSCF0001.jpg", {"Artist": "Camera", "Model": "X-T3"})
    before = _digests(processed)
    _run_ok(client, {"photo_dir": str(processed), "enable_sync_exif": True, "sync_orig_dir": str(originals)})
    assert sorted(os.listdir(processed)) == [".photoshell", "DSCF0001.jpg"]
    run = _latest(client, processed)
    job = _undo(client, processed, run["id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    assert _digests(processed) == before


ODD_NAMES = ["a b.jpg", 'q"uote.jpg', "#hash.jpg", "é.jpg", "-n.jpg", "tab\there.jpg"]


def test_undo_roundtrip_odd_names(client, tmp_path, stubs):
    photos = tmp_path / "photos"
    for i, name in enumerate(ODD_NAMES):
        make_jpeg(photos / name, {"DateTimeOriginal": "2024:04:30 07:0%d:00" % i, "Model": "X-T3"})
    original = _snapshot_folder(photos)
    _run_ok(client, {"photo_dir": str(photos), "enable_metadata_copyright": True, "mc_author": "Jane",
                     "enable_geo_rename": True})
    assert not any((photos / n).exists() for n in ODD_NAMES)
    run = _latest(client, photos)
    assert run["counts"]["renamed"] == len(ODD_NAMES)
    job = _undo(client, photos, run["id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    assert sorted(p.name for p in photos.iterdir() if p.name != ".photoshell") == sorted(ODD_NAMES)
    assert _snapshot_folder(photos) == original


def test_undo_conflict_reports_and_keeps_hand_edit(client, tmp_path, stubs):
    photos = _shoot(tmp_path / "photos")
    _run_ok(client, dict(SCRIPT_BODIES["copyright"], photo_dir=str(photos)))
    write_tags(photos / "a.jpg", {"EXIF:Artist": "Hand edit"})
    job = _undo(client, photos, _latest(client, photos)["id"])
    log = app_module.job_manager.log_text(job["id"])
    assert "SKIP %s: IFD0:Artist (changed since)" % (photos / "a.jpg") in log
    assert job["warnings"] == 1
    assert read_tag(photos / "a.jpg", "EXIF:Artist") == "Hand edit"
    assert read_tag(photos / "a.jpg", "EXIF:Copyright") == ""
    assert read_tag(photos / "b.jpg", "EXIF:Artist") == "Old name"


def test_undo_of_undo_redoes(client, tmp_path, stubs):
    photos = _shoot(tmp_path / "photos")
    _run_ok(client, dict(SCRIPT_BODIES["copyright"], photo_dir=str(photos)))
    after_run = _snapshot_folder(photos)
    run_id = _latest(client, photos)["id"]
    _undo(client, photos, run_id)
    undo_run = _latest(client, photos)
    assert undo_run["kind"] == "undo" and undo_run["undo_of"] == run_id
    assert _undo(client, photos, run_id, expect=409)["error"] == "This run was already undone"
    _undo(client, photos, undo_run["id"])
    assert _snapshot_folder(photos) == after_run
    original = runs.load_run(str(photos), run_id)
    assert original["undone_by"] is None and original["redone_by"]


def test_undo_interrupted_run(client, tmp_path):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg", {"IPTC:Headline": "old"})
    run = runs.create_run(str(photos), "run", ["Annotate (Headline)"], [])
    data, _ = snapshots.snapshot([str(a)])
    snapshots.write_snapshot(os.path.join(runs.run_dir(run), "before.json.gz"), data)
    write_tags(a, {"IPTC:Headline": "new"})
    client.get("/api/runs", query_string={"dir": str(photos)})       # marks it interrupted, recovers
    deadline = time.time() + 20
    while time.time() < deadline and not runs.load_run(str(photos), run["id"]).get("has_changes"):
        time.sleep(0.2)
    _undo(client, photos, run["id"])
    assert read_tag(a, "IPTC:Headline") == "old"


def test_project_undo_all_children(client, tmp_path, stubs):
    root = tmp_path / "project"
    subs = [_shoot(root / "cam1"), _shoot(root / "cam2")]
    originals = [_snapshot_folder(s) for s in subs]
    _run_ok(client, dict(SCRIPT_BODIES["copyright"], photo_dir=str(root), project_folders=[str(s) for s in subs]))
    project = [r for r in client.get("/api/runs", query_string={"dir": str(root)}).get_json()["runs"]
               if r["kind"] == "project"][0]
    job = _undo(client, root, project["id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    assert [_snapshot_folder(s) for s in subs] == originals
    for folder, child_id in project["children"]:
        assert runs.load_run(folder, child_id)["undone_by"]


def test_undo_refuses_busy_and_unknown(client, tmp_path, stubs):
    photos = _shoot(tmp_path / "photos")
    _run_ok(client, dict(SCRIPT_BODIES["copyright"], photo_dir=str(photos)))
    run_id = _latest(client, photos)["id"]
    holder = app_module.job_manager.create("pipeline", ["S"], folder=str(photos), lock="exclusive")
    assert _post(client, "/api/runs/%s/undo" % run_id, {"dir": str(photos)}).status_code == 409
    app_module.job_manager.finish(holder)
    assert _post(client, "/api/runs/20991231-000000-abcd/undo", {"dir": str(photos)}).status_code == 404


def test_old_undo_endpoints_gone(client):
    assert client.post("/api/undo", data="{}", content_type="application/json").status_code == 404
    assert client.get("/api/undo/check?path=/tmp").status_code == 404
