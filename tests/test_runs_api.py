"""Pipelines record runs (snapshot, renames, changes) and the runs API lists them."""

import json
import os
import time

import app as app_module
import runs
import snapshots
from script_helpers import make_jpeg, needs_tools, read_tag, write_tags

pytestmark = needs_tools("convert", "exiftool")


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _wait(job_id, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running":
            return job
        time.sleep(0.1)
    raise AssertionError("job %s still running" % job_id)


def _copyright(photo_dir, **extra):
    return dict({"photo_dir": str(photo_dir), "enable_metadata_copyright": True, "mc_author": "Jane Doe"}, **extra)


def _runs(client, folder):
    r = client.get("/api/runs", query_string={"dir": str(folder)})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["runs"]


def _changes(client, folder, run_id):
    r = client.get("/api/runs/%s/changes" % run_id, query_string={"dir": str(folder)})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_run_creates_record_and_changes(client, tmp_path):
    photos = tmp_path / "photos"
    a, b = make_jpeg(photos / "a.jpg"), make_jpeg(photos / "b.jpg")
    r = _post(client, "/api/run", _copyright(photos))
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    listed = _runs(client, photos)
    assert len(listed) == 1
    run = listed[0]
    assert run["status"] == "done" and run["kind"] == "run" and run["steps"] == ["Copyright / Creator"]
    assert run["counts"]["changed"] == 2 and run["has_changes"] is True
    changes = _changes(client, photos, run["id"])
    assert changes["total"] == 2
    by_path = {c["path"]: c for c in changes["items"]}
    assert by_path[str(a)]["tags"]["IFD0:Artist"] == [None, "Jane Doe"]
    assert by_path[str(b)]["tags"]["IPTC:By-line"] == [None, "Jane Doe"]
    assert not os.path.exists(os.path.join(runs.run_dir(runs.load_run(str(photos), run["id"])), "before.json.gz"))


def test_run_log_persisted_to_disk(client, tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    job = _wait(_post(client, "/api/run", _copyright(photos)).get_json()["job_id"])
    run_id = _runs(client, photos)[0]["id"]
    assert app_module.job_manager.log_text(job["id"]).startswith("Run %s\n" % run_id)
    log = open(os.path.join(str(photos), ".photoshell", "runs", run_id, "log.txt"), encoding="utf-8").read()
    assert log.startswith("Run %s\n" % run_id)
    assert "Copyright / Creator" in log and "*** All steps completed successfully ***" in log
    r = client.get("/api/runs/%s" % run_id, query_string={"dir": str(photos), "log": "1"})
    assert r.get_json()["log"][0] == "Run %s" % run_id


def test_run_records_renames(client, tmp_path, monkeypatch):
    monkeypatch.setenv("GEOCODIO_API_KEY", "")
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "DSCF0001.jpg", {"DateTimeOriginal": "2024:04:30 07:00:00", "Model": "X-T3"})
    body = {"photo_dir": str(photos), "enable_geo_rename": True}
    job = _wait(_post(client, "/api/run", body).get_json()["job_id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    run = _runs(client, photos)[0]
    assert run["counts"]["renamed"] == 1
    item = _changes(client, photos, run["id"])["items"][0]
    assert item["path"] == str(a) and os.path.exists(item["new_path"]) and not a.exists()
    assert "@@rename" not in app_module.job_manager.log_text(job["id"])


def test_sync_run_marks_kept(client, tmp_path):
    processed, originals = tmp_path / "processed", tmp_path / "originals"
    export = make_jpeg(processed / "DSCF0001-Edit.jpg", {"Artist": "Editor"})
    make_jpeg(originals / "DSCF0001.jpg", {"Artist": "Camera"})
    body = {"photo_dir": str(processed), "enable_sync_exif": True, "sync_orig_dir": str(originals)}
    job = _wait(_post(client, "/api/run", body).get_json()["job_id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    run = _runs(client, processed)[0]
    assert run["sync_kept"] is True
    item = _changes(client, processed, run["id"])["items"][0]
    assert item["path"] == str(export) and item["kept"] is True and item["kept_rel"] == "DSCF0001-Edit.jpg"
    assert item["new_path"] == str(processed / "DSCF0001.jpg")


def test_cancelled_run_still_records_changes(client, tmp_path, monkeypatch):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    real_build = app_module.build_pipeline
    monkeypatch.setattr(app_module, "build_pipeline", lambda data: real_build(data) + [
        {"label": "Slow", "cmd": ["bash", "-c", "sleep 20"], "key": "slow", "writes": False,
         "takes_files": False, "recursive": False}])
    job_id = _post(client, "/api/run", _copyright(photos)).get_json()["job_id"]
    deadline = time.time() + 30
    while app_module.job_manager.get(job_id)["current_step"] < 1 and time.time() < deadline:
        time.sleep(0.1)
    time.sleep(0.5)
    client.post("/api/cancel/" + job_id)
    deadline = time.time() + 30
    while time.time() < deadline and _runs(client, photos)[0]["status"] == "running":
        time.sleep(0.2)
    run = _runs(client, photos)[0]
    assert run["status"] == "cancelled"
    assert run["counts"]["changed"] == 1


def test_interrupted_run_recovered_and_undoable(client, tmp_path):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg", {"IPTC:Headline": "old"})
    run = runs.create_run(str(photos), "run", ["Copyright / Creator"], [])
    data, _ = snapshots.snapshot([str(a)])
    snapshots.write_snapshot(os.path.join(runs.run_dir(run), "before.json.gz"), data)
    write_tags(a, {"IPTC:Headline": "new"})            # the run changed it, then the app died
    listed = _runs(client, photos)
    assert listed[0]["status"] == "interrupted"
    # The very listing that finds it says it's being worked out (never "nothing to undo")
    assert listed[0]["recovering"] or listed[0]["has_changes"]
    deadline = time.time() + 20
    while time.time() < deadline and _runs(client, photos)[0].get("recovering"):
        time.sleep(0.2)
    changes = _changes(client, photos, run["id"])
    assert changes["items"][0]["tags"]["IPTC:Headline"] == ["old", "new"]
    assert _runs(client, photos)[0]["has_changes"] is True


def test_unwritable_folder_needs_confirm(client, tmp_path):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg")
    (photos / ".photoshell").write_text("not a folder")
    r = _post(client, "/api/run", _copyright(photos))
    assert r.status_code == 409 and r.get_json()["needs_confirm"] is True
    assert read_tag(a, "EXIF:Artist") == ""
    r = _post(client, "/api/run", _copyright(photos, no_undo=True))
    assert r.status_code == 200
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done"
    assert read_tag(a, "EXIF:Artist") == "Jane Doe"


def test_run_without_writes_has_record_but_no_snapshot(client, tmp_path, monkeypatch):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    monkeypatch.setattr(app_module, "build_pipeline", lambda data: [
        {"label": "Look", "cmd": ["bash", "-c", "echo looked"], "key": "look", "writes": False,
         "takes_files": False, "recursive": False}])
    monkeypatch.setattr(app_module, "run_preflight", lambda enabled, cloud_steps=(): {"ok": True, "missing": []})
    job = _wait(_post(client, "/api/run", {"photo_dir": str(photos), "enable_blur": True}).get_json()["job_id"])
    assert job["status"] == "done"
    run = _runs(client, photos)[0]
    assert run["status"] == "done" and run["has_changes"] is False


def _project(tmp_path):
    root = tmp_path / "project"
    subs = [root / "cam1", root / "cam2"]
    for s in subs:
        make_jpeg(s / "a.jpg")
    return root, subs


def test_project_run_records_children(client, tmp_path):
    root, subs = _project(tmp_path)
    body = _copyright(root, project_folders=[str(s) for s in subs])
    r = _post(client, "/api/run", body)
    assert r.status_code == 200 and r.get_json()["project"] is True
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    project = [x for x in _runs(client, root) if x["kind"] == "project"][0]
    assert [c[0] for c in project["children"]] == [str(s) for s in subs]
    for folder, child_id in project["children"]:
        child = runs.load_run(folder, child_id)
        assert child["project_id"] == project["id"] and child["counts"]["changed"] == 1


def test_runs_listing_at_project_root_includes_subfolders(client, tmp_path):
    root, subs = _project(tmp_path)
    _wait(_post(client, "/api/run", _copyright(root, project_folders=[str(s) for s in subs])).get_json()["job_id"])
    single = _post(client, "/api/run", _copyright(subs[0], mc_author="Other", mc_force=True))
    _wait(single.get_json()["job_id"])
    listed = _runs(client, root)
    kinds = sorted((x["kind"], x["folder"]) for x in listed)
    assert kinds == [("project", str(root)), ("run", str(subs[0])), ("run", str(subs[0])), ("run", str(subs[1]))]


def test_delete_run(client, tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    _wait(_post(client, "/api/run", _copyright(photos)).get_json()["job_id"])
    run_id = _runs(client, photos)[0]["id"]
    r = client.delete("/api/runs/%s" % run_id, query_string={"dir": str(photos)})
    assert r.status_code == 200
    assert _runs(client, photos) == []
    assert client.delete("/api/runs/%s" % run_id, query_string={"dir": str(photos)}).status_code == 404


def test_runs_listing_cached_until_a_record_changes(client, tmp_path, monkeypatch):
    photos = tmp_path / "photos"
    photos.mkdir()
    made = [runs.create_run(str(photos), "run", ["S%d" % i], []) for i in range(3)]
    for run in made:
        run["status"] = "done"
        runs.save_run(run)
    reads = []
    real_load = runs.load_run
    monkeypatch.setattr(runs, "load_run", lambda folder, run_id: reads.append(run_id) or real_load(folder, run_id))
    assert len(_runs(client, photos)) == 3
    first = len(reads)
    assert first >= 3
    assert len(_runs(client, photos)) == 3
    assert len(reads) == first                       # unchanged: no run.json read again
    made[1]["status"] = "cancelled"
    runs.save_run(made[1])
    listed = {r["id"]: r for r in _runs(client, photos)}
    assert listed[made[1]["id"]]["status"] == "cancelled" and len(reads) > first
    listed[made[0]["id"]]["status"] = "mutated by a caller"
    assert {r["id"]: r for r in _runs(client, photos)}[made[0]["id"]]["status"] == "done"   # copies
