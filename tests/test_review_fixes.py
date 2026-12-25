"""Fixes from the final review: complete undo records, Apply after renames,
run-record isolation, preview patterns, liveness, recovery, process hygiene."""

import json
import os
import shutil
import signal
import subprocess
import sys
import time

import pytest

import app as app_module
import runs
import snapshots
from script_helpers import SCRIPTS, make_jpeg, needs_tools, read_tag, run_script, write_stub, write_tags
from test_undo import CONSISTENCY_OLLAMA, _latest, _post, _run_ok, _snapshot_folder, _undo, _wait, stubs  # noqa: F401

pytestmark = needs_tools("convert", "exiftool", "jq")


def _clip(folder, name="GH010137.MP4"):
    folder.mkdir(parents=True, exist_ok=True)
    jpg = make_jpeg(folder / "c.jpg", {"CreateDate": "2024:05:01 09:00:00"})
    jpg.rename(folder / name)
    return folder / name


def test_gopro_run_is_undoable(client, tmp_path, stubs):
    clip = _clip(tmp_path / "clips")
    _run_ok(client, {"photo_dir": str(clip.parent), "enable_gopro": True})
    assert not clip.exists()
    run = _latest(client, clip.parent)
    assert run["counts"]["renamed"] == 1 and run["has_changes"] is True
    _undo(client, clip.parent, run["id"])
    assert clip.exists()


def test_apply_with_consistency_records_whole_folder(client, tmp_path, stubs):
    write_stub(stubs, "ollama", CONSISTENCY_OLLAMA)
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg", {"IPTC:Caption-Abstract": "Sunrise at Cape Lookout"})
    b = make_jpeg(photos / "b.jpg", {"IPTC:Caption-Abstract": "Sunset at Cape Hatteras"})
    make_jpeg(photos / "c.jpg", {"IPTC:Caption-Abstract": "Sunrise at Cape Lookout"})
    original = _snapshot_folder(photos)
    # (2.0: with a file list, the user confirms Consistency's whole-folder change)
    _run_ok(client, {"photo_dir": str(photos), "enable_metadata_copyright": True, "mc_author": "Jane",
                     "enable_metadata_consistency": True, "mcon_fix": True, "files": {str(photos): [str(a)]},
                     "whole_folder_ok": True})
    assert read_tag(b, "IPTC:Caption-Abstract") == "Sunrise at Cape Lookout"    # Consistency ran folder-wide
    _undo(client, photos, _latest(client, photos)["id"])
    assert _snapshot_folder(photos) == original


def test_run_records_files_of_any_type(client, tmp_path, stubs):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    jfif = make_jpeg(photos / "b.jpg")
    jfif = jfif.rename(photos / "b.jfif")
    _run_ok(client, {"photo_dir": str(photos), "enable_metadata_copyright": True, "mc_author": "Jane",
                     "mc_types": "jpg,jfif"})
    assert read_tag(jfif, "EXIF:Artist") == "Jane"
    _undo(client, photos, _latest(client, photos)["id"])
    assert read_tag(jfif, "EXIF:Artist") == ""


def test_apply_maps_file_list_through_renames(client, tmp_path, stubs):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "DSCF0001.jpg", {"DateTimeOriginal": "2024:04:30 07:00:00", "Model": "X-T3"})
    b = make_jpeg(photos / "DSCF0002.jpg", {"DateTimeOriginal": "2024:04:30 07:01:00", "Model": "X-T3"})
    job = _run_ok(client, {"photo_dir": str(photos), "enable_geo_rename": True, "enable_metadata_copyright": True,
                           "mc_author": "Jane", "files": {str(photos): [str(a), str(b)]}})
    log = app_module.job_manager.log_text(job["id"])
    assert "listed file not found" not in log
    renamed = sorted(p for p in photos.iterdir() if p.suffix == ".jpg")
    assert len(renamed) == 2 and [read_tag(p, "EXIF:Artist") for p in renamed] == ["Jane", "Jane"]


def test_recursive_steps_skip_run_records(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    kept = make_jpeg(photos / ".photoshell" / "runs" / "20260101-000000-abcd" / "replaced" / "k.jpg",
                     {"IPTC:Keywords": ["keep"]})
    before = kept.read_bytes()
    proc = run_script("metadata_copyright.sh", ["-a", "Jane", "-r", photos], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    proc = run_script("scrub_selected_metadata.sh", ["--iptc", "Keywords", "-r", "5"], cwd=photos)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert kept.read_bytes() == before
    assert read_tag(photos / "a.jpg", "EXIF:Artist") == "Jane"


def _preview(client, body):
    r = _post(client, "/api/preview", body)
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    return client.get("/api/preview/%s" % job["id"], query_string={"limit": 1000}).get_json()


@pytest.mark.parametrize("iptc,exif", [("Caption*", ""), ("keywords", ""), ("", "all")])
def test_preview_scrub_patterns_show_rows(client, tmp_path, iptc, exif):
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg", {"IPTC:Caption-Abstract": "c", "IPTC:Keywords": ["k"], "EXIF:Artist": "A"})
    data = _preview(client, {"photo_dir": str(photos), "enable_scrub": True, "scrub_iptc_tags": iptc,
                             "scrub_exif_tags": exif})
    rows = [r for r in data["rows"] if r["file"] == str(jpg)]
    assert rows, data
    assert all(r["new"] is None and r["now"] is not None for r in rows)


def test_run_registered_before_record_visible(client, tmp_path, monkeypatch):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    seen = []
    real_prune = runs.prune_runs

    def poll_then_prune(folder, now=None):
        listed = runs.list_runs(folder, is_live=lambda rid: app_module._live_job_for_run(rid) is not None)
        seen.extend(r["status"] for r in listed)
        return real_prune(folder, now)

    monkeypatch.setattr(runs, "prune_runs", poll_then_prune)
    _run_ok(client, {"photo_dir": str(photos), "enable_metadata_copyright": True, "mc_author": "Jane"})
    assert seen == ["running"]
    assert _latest(client, photos)["status"] == "done"


def test_recovery_happens_before_a_new_run(client, tmp_path, stubs):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg", {"IPTC:Headline": "old"})
    crashed = runs.create_run(str(photos), "run", ["Annotate (Headline)"], [])
    data, _ = snapshots.snapshot([str(a)])
    snapshots.write_snapshot(os.path.join(runs.run_dir(crashed), "before.json.gz"), data)
    write_tags(a, {"IPTC:Headline": "new"})                  # what the crashed run did
    # A new run starts before anyone looked at the folder's history
    _run_ok(client, {"photo_dir": str(photos), "enable_metadata_copyright": True, "mc_author": "Jane"})
    changes = client.get("/api/runs/%s/changes" % crashed["id"], query_string={"dir": str(photos)}).get_json()
    assert list(changes["items"][0]["tags"]) == ["IPTC:Headline"]
    assert runs.load_run(str(photos), crashed["id"])["status"] == "interrupted"


def test_exiftool_pool_dies_with_its_app(tmp_path):
    code = (
        "import os, sys; sys.path.insert(0, %r)\n"
        "from exiftool_service import ExifToolService\n"
        "svc = ExifToolService(pool_size=1)\n"
        "svc.run(['-ver'])\n"
        "slot = svc._slots.get(); print(slot.proc.pid, flush=True); svc._slots.put(slot)\n"
        "os.kill(os.getpid(), 9)\n" % str(SCRIPTS.parent / "ui" / "flask"))
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
    pid = int(proc.stdout.split()[0])
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    os.kill(pid, signal.SIGKILL)
    pytest.fail("exiftool %d outlived its app" % pid)


def test_runs_list_reports_live_job_status(client, tmp_path, monkeypatch):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    monkeypatch.setattr(app_module, "build_pipeline", lambda data: [
        {"label": "Slow", "cmd": ["bash", "-c", "sleep 3"], "key": "slow", "writes": False,
         "takes_files": False, "recursive": False}])
    monkeypatch.setattr(app_module, "run_preflight", lambda enabled, cloud_steps=(): {"ok": True, "missing": []})
    job_id = _post(client, "/api/run", {"photo_dir": str(photos), "enable_blur": True}).get_json()["job_id"]
    time.sleep(0.5)
    listed = client.get("/api/runs", query_string={"dir": str(photos)}).get_json()["runs"][0]
    assert listed["live_job_id"] == job_id and listed["live_job_status"] == "running"
    client.post("/api/cancel/" + job_id)
    # Still live (the job says cancelled) or already finished (the record
    # says cancelled): either way the list never reports it running.
    listed = client.get("/api/runs", query_string={"dir": str(photos)}).get_json()["runs"][0]
    assert listed["live_job_status"] == "cancelled" or (
        listed["status"] == "cancelled" and listed["live_job_id"] is None), listed
    _wait(job_id)
    listed = client.get("/api/runs", query_string={"dir": str(photos)}).get_json()["runs"][0]
    assert listed["status"] == "cancelled" and listed["live_job_id"] is None


def test_crashed_job_is_marked_failed():
    jid = app_module.job_manager.create("pipeline", ["S"])

    def boom():
        raise RuntimeError("kaboom")

    app_module.job_manager.start_thread(jid, boom).join(timeout=5)
    job = app_module.job_manager.get(jid)
    assert job["status"] == "failed" and not job["active"]
    assert "kaboom" in app_module.job_manager.log_text(jid)


def test_api_run_releases_lock_on_error(client, tmp_path, monkeypatch):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    real = runs.create_run
    monkeypatch.setattr(runs, "create_run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk on fire")))
    r = _post(client, "/api/run", {"photo_dir": str(photos), "enable_metadata_copyright": True, "mc_author": "J"})
    assert r.status_code == 500
    monkeypatch.setattr(runs, "create_run", real)
    r = _post(client, "/api/run", {"photo_dir": str(photos), "enable_metadata_copyright": True, "mc_author": "J"})
    assert r.status_code == 200, r.get_json()
    _wait(r.get_json()["job_id"])


def test_sync_puts_export_back_when_swap_fails(tmp_path):
    processed, originals = tmp_path / "processed", tmp_path / "originals"
    export = make_jpeg(processed / "DSCF0001-Edit.jpg", {"Artist": "Editor"})
    make_jpeg(originals / "DSCF0001.jpg", {"Model": "X-T3"})
    before = export.read_bytes()
    bin_dir = tmp_path / "bin"
    # mv refuses to move the synced temp file into place
    write_stub(bin_dir, "mv", 'for a in "$@"; do [[ "$a" == *.ps_sync.* ]] && exit 1; done; exec /bin/mv "$@"')
    proc = run_script("sync_exif_and_rename.sh", [processed, "--orig-dir", originals], cwd=tmp_path,
                      stub_dir=bin_dir, env={"PHOTOSHELL_RUN_DIR": str(tmp_path / "run")})
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert export.read_bytes() == before


def test_undo_in_copied_folder_leaves_original_alone(client, tmp_path, stubs):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg")
    _run_ok(client, {"photo_dir": str(photos), "enable_metadata_copyright": True, "mc_author": "Jane"})
    copy = tmp_path / "copy"
    shutil.copytree(photos, copy)
    job = _undo(client, copy, _latest(client, copy)["id"])
    assert "outside this folder" in app_module.job_manager.log_text(job["id"])
    assert read_tag(a, "EXIF:Artist") == "Jane"
