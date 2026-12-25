"""POST /api/ingest: a card's preview and import as a job, recorded in the shoot's Runs (not undoable)."""

import json
import os
import time

import pytest

import app as app_module
import mounts
import runs
import user_settings
from script_helpers import make_jpeg, needs_tools
from test_script_ingest import Z9, _shot, card  # noqa: F401  (fixture)

pytestmark = needs_tools("convert", "exiftool", "python3")


def _post(client, body):
    return client.post("/api/ingest", data=json.dumps(body), content_type="application/json")


def _wait(job_id, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            return job
        time.sleep(0.1)
    raise AssertionError("job %s still running" % job_id)


def _status(client, job_id):
    r = client.get("/api/status/" + job_id)
    assert r.status_code == 200
    return r.get_json()


def test_ingest_preview_job_result(client, tmp_path, card):  # noqa: F811
    lib = tmp_path / "lib"
    lib.mkdir()
    r = _post(client, {"source": str(card), "library": str(lib), "name": "Winterthur", "dry_run": True})
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    result = _status(client, job["id"])["result"]
    assert result["summary"]["shoot"] == str(lib / "2026-10-10 Winterthur")
    assert (result["summary"]["copy"], result["summary"]["other"]) == (7, 1)
    assert len(result["files"]) == 8 and result["copied"] == 0
    assert {f["action"] for f in result["files"]} == {"copy", "other"}
    assert not (lib / "2026-10-10 Winterthur").exists()
    assert os.listdir(lib) == []


def test_ingest_run_recorded_not_undoable(client, tmp_path, card):  # noqa: F811
    lib = tmp_path / "lib"
    lib.mkdir()
    body = {"source": str(card), "library": str(lib), "name": "Winterthur", "date": "2026-10-10"}
    r = _post(client, body)
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    shoot = lib / "2026-10-10 Winterthur"
    result = _status(client, job["id"])["result"]
    assert result["copied"] == 7 and result["bytes_copied"] > 0
    run = runs.list_runs(str(shoot))[0]
    assert run["id"] == r.get_json()["run_id"] and run["kind"] == "ingest" and run["status"] == "done"
    assert run["counts"]["copied"] == 7
    manifest = [json.loads(line) for line in open(os.path.join(runs.run_dir(run), "manifest.jsonl"))]
    assert len(manifest) == 7 and all({"src", "dest", "size", "sha256"} <= set(m) for m in manifest)
    listed = client.get("/api/runs", query_string={"dir": str(shoot)}).get_json()["runs"][0]
    assert listed["undoable"] is False
    u = client.post("/api/runs/%s/undo" % run["id"], data=json.dumps({"dir": str(shoot)}),
                    content_type="application/json")
    assert u.status_code == 409 and "can't be undone" in u.get_json()["error"]
    # a real run needs the date the preview found
    r = _post(client, {"source": str(card), "library": str(lib), "name": "Other"})
    assert r.status_code == 400 and "date" in r.get_json()["error"]


def test_ingest_unmounted_drive_hint(client, monkeypatch):
    monkeypatch.setattr(mounts, "mounts_text", lambda: "C:\\134 /mnt/c 9p rw,aname=drvfs;path=C:\\;x 0 0\n")
    r = _post(client, {"source": "F:\\", "library": "/tmp", "name": "W", "dry_run": True})
    assert r.status_code == 400
    data = r.get_json()
    assert "isn't mounted" in data["error"] and data["hint"] == "sudo mkdir -p /mnt/f && sudo mount -t drvfs F: /mnt/f"
    r = _post(client, {"source": "/no/such/card", "library": "/tmp", "name": "W", "dry_run": True})
    assert r.status_code == 400 and "hint" not in r.get_json()


def test_ingest_remembers_camera_mappings(client, tmp_path, card):  # noqa: F811
    make_jpeg(card / "DCIM" / "100CANON" / "IMG_0001.JPG",
              {"Make": "Canon", "Model": "Canon EOS R5", "DateTimeOriginal": "2026:10:10 11:00:00"})
    lib = tmp_path / "lib"
    lib.mkdir()
    bad = _post(client, {"source": str(card), "library": str(lib), "name": "W", "dry_run": True,
                         "cameras": {"Canon EOS R5": "../R5"}})
    assert bad.status_code == 400
    r = _post(client, {"source": str(card), "library": str(lib), "name": "W", "date": "2026-10-10",
                       "cameras": {"Canon EOS R5": "photo_cameras/R5"}})
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert user_settings.load()["cameras"] == {"Canon EOS R5": "photo_cameras/R5"}
    assert (lib / "2026-10-10 W" / "originals/photo_cameras/R5/photos/jpg/IMG_0001.JPG").is_file()
    # the next preview uses the saved mapping without being told
    r = _post(client, {"source": str(card), "library": str(lib), "name": "Next", "dry_run": True})
    job = _wait(r.get_json()["job_id"])
    files = {os.path.basename(f["src"]): f for f in _status(client, job["id"])["result"]["files"]}
    assert files["IMG_0001.JPG"]["equipment"] == "photo_cameras/R5"


def test_ingest_locks_the_shoot(client, tmp_path, card, monkeypatch):  # noqa: F811
    shoot = tmp_path / "lib" / "2026-10-10 Winterthur"
    (shoot / "originals").mkdir(parents=True)
    (shoot / "processed").mkdir()
    busy = app_module.job_manager.create("pipeline", ["Copyright"], folder=str(shoot), lock="exclusive")
    try:
        r = _post(client, {"source": str(card), "shoot": str(shoot)})
        assert r.status_code == 409, r.get_json()
        # a preview doesn't need the lock
        r = _post(client, {"source": str(card), "shoot": str(shoot), "dry_run": True})
        assert r.status_code == 200
        _wait(r.get_json()["job_id"])
    finally:
        app_module.job_manager.finish(busy, "done")
    # while it copies (each check made slow), a run in the shoot is refused
    import shutil
    from script_helpers import write_stub
    from test_script_ingest import SLOW_SHA
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "sha256sum", SLOW_SHA)
    monkeypatch.setenv("REAL_SHA", shutil.which("sha256sum"))
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    r = _post(client, {"source": str(card), "shoot": str(shoot)})
    assert r.status_code == 200, r.get_json()
    job_id = r.get_json()["job_id"]
    second = client.post("/api/run", data=json.dumps({"enable_metadata_copyright": True, "mc_author": "A",
                                                      "photo_dir": str(shoot)}), content_type="application/json")
    assert app_module.job_manager.get(job_id)["status"] == "running"
    assert second.status_code == 409, second.get_json()
    assert _wait(job_id)["status"] == "done"


def test_ingest_refuses_a_shoot_on_the_card(client, tmp_path, card):  # noqa: F811
    from test_script_ingest import tree
    before = tree(card)
    r = _post(client, {"source": str(card), "library": str(card), "name": "Oops", "date": "2026-10-10"})
    assert r.status_code == 400 and "card" in r.get_json()["error"], r.get_json()
    (card / "myshoot").mkdir()
    before = tree(card)
    r = _post(client, {"source": str(card), "shoot": str(card / "myshoot")})
    assert r.status_code == 400 and "card" in r.get_json()["error"]
    assert tree(card) == before


def test_ingest_from_a_folder_inside_the_library(client, tmp_path, card):  # noqa: F811
    import shutil
    lib = tmp_path / "lib"
    shutil.copytree(card, lib / "card dump")
    r = _post(client, {"source": str(lib / "card dump"), "library": str(lib), "name": "W", "dry_run": True})
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"


def test_failed_ingest_removes_the_empty_shoot_folder(client, tmp_path, card, monkeypatch):  # noqa: F811
    import shutil
    from script_helpers import write_stub
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "sha256sum", 'printf "%064d  a\\n%064d  b\\n" 0 1')      # every check fails
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    lib = tmp_path / "lib"
    lib.mkdir()
    r = _post(client, {"source": str(card), "library": str(lib), "name": "Winterthur", "date": "2026-10-10"})
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert _status(client, job["id"])["result"]["copied"] == 0
    assert os.listdir(lib) == []
    # an existing shoot is never removed
    shoot = lib / "2026-10-10 Mine"
    (shoot / "notes").mkdir(parents=True)
    r = _post(client, {"source": str(card), "shoot": str(shoot)})
    _wait(r.get_json()["job_id"])
    assert shoot.is_dir() and (shoot / "notes").is_dir()
    shutil.rmtree(shoot)


def test_progress_lines_keep_the_bytes_done():
    p = app_module._parse_progress('@@progress {"i": 2, "n": 5, "file": "DSC_0002.MOV", "bytes": 16777216}')
    assert p == {"i": 2, "n": 5, "file": "DSC_0002.MOV", "bytes": 16777216}
    assert "bytes" not in app_module._parse_progress('@@progress {"i": 1, "n": 2, "file": "a", "bytes": "x"}')
