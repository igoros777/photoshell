"""Runs and previews on a selection across subfolders and shoots; steps that run once at the root."""

import json
import os
import time

import app as app_module
import runs
from script_helpers import make_jpeg, needs_tools, read_tag, run_script

pytestmark = needs_tools("convert", "exiftool")


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _wait(job_id, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            return job
        time.sleep(0.1)
    raise AssertionError("job %s still running" % job_id)


def _shoot(tmp_path):
    shoot = tmp_path / "shoot"
    paths = {}
    for rel in ("originals/x-t3/day1/a.jpg", "originals/x-t3/day1/b.jpg", "originals/d750/day2/c.jpg",
                "originals/d750/day2/d.jpg", "originals/d750/day2/e.jpg"):
        paths[os.path.basename(rel)] = make_jpeg(shoot / rel)
    return shoot, paths


def test_run_on_selection_in_subfolders_changes_only_selected(client, tmp_path):
    shoot, p = _shoot(tmp_path)
    day1, day2 = str(p["a.jpg"].parent), str(p["c.jpg"].parent)
    body = {"enable_metadata_copyright": True, "mc_credit": "Jane", "photo_dir": str(shoot),
            "project_folders": [day1, day2], "files": {day1: [str(p["a.jpg"])], day2: [str(p["c.jpg"])]}}
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    credits = {name: read_tag(path, "IPTC:Credit") for name, path in p.items()}
    assert credits == {"a.jpg": "Jane", "b.jpg": "", "c.jpg": "Jane", "d.jpg": "", "e.jpg": ""}
    project = [r for r in runs.list_runs(str(shoot)) if r["kind"] == "project"]
    assert len(project) == 1 and len(project[0]["children"]) == 2
    assert [r["counts"]["changed"] for r in runs.list_runs(day1)] == [1]


@needs_tools("montage")
def test_root_only_steps_run_once(client, tmp_path):
    shoot, p = _shoot(tmp_path)
    day1, day2 = str(p["a.jpg"].parent), str(p["c.jpg"].parent)
    r = _post(client, "/api/run", {"enable_contact_sheet": True, "photo_dir": str(shoot),
                                   "project_folders": [day1, day2]})
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    log = app_module.job_manager.log_text(r.get_json()["job_id"])
    assert job["status"] == "done", log
    assert (shoot / "contact_sheet.jpg").is_file(), log
    assert not os.path.exists(os.path.join(day1, "contact_sheet.jpg"))
    assert not os.path.exists(os.path.join(day2, "contact_sheet.jpg"))
    assert log.count("Contact Sheet") >= 1 and "Folder 1/2" not in log.split("Contact Sheet")[0][-200:]


@needs_tools("montage")
def test_root_only_steps_run_around_the_folders(client, tmp_path):
    shoot, p = _shoot(tmp_path)
    day1, day2 = str(p["a.jpg"].parent), str(p["c.jpg"].parent)
    r = _post(client, "/api/run", {"enable_contact_sheet": True, "enable_metadata_copyright": True, "mc_credit": "Jane",
                                   "photo_dir": str(shoot), "project_folders": [day1, day2],
                                   "step_order": ["enable_contact_sheet", "enable_metadata_copyright"]})
    assert r.status_code == 200, r.get_json()
    job_id = r.get_json()["job_id"]
    assert _wait(job_id)["status"] == "done", app_module.job_manager.log_text(job_id)
    log = app_module.job_manager.log_text(job_id)
    # the copyright step ran in both folders before the one contact sheet at the root
    assert log.index("Folder 2/2") < log.rindex("Contact Sheet")
    assert read_tag(p["e.jpg"], "IPTC:Credit") == "Jane"
    assert (shoot / "contact_sheet.jpg").is_file()


def test_library_selection_runs_per_folder(client, tmp_path):
    lib = tmp_path / "lib"
    x = make_jpeg(lib / "2025 Longwood" / "x.jpg")
    y = make_jpeg(lib / "2025 Beach" / "y.jpg")
    other = make_jpeg(lib / "2025 Beach" / "z.jpg")
    proc = run_script("catalog_build.sh", ["-d", lib / ".photoshell" / "catalog.db", lib], cwd=lib)
    assert proc.returncode == 0
    body = {"enable_metadata_copyright": True, "mc_credit": "Jane", "photo_dir": str(lib), "library": str(lib),
            "project_folders": [str(x.parent), str(y.parent)],
            "files": {str(x.parent): [str(x)], str(y.parent): [str(y)]}}
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert [read_tag(f, "IPTC:Credit") for f in (x, y, other)] == ["Jane", "Jane", ""]
    assert len(runs.list_runs(str(x.parent))) == 1 and len(runs.list_runs(str(y.parent))) == 1


def test_preview_honours_selected_files(client, tmp_path):
    shoot, p = _shoot(tmp_path)
    day1, day2 = str(p["a.jpg"].parent), str(p["c.jpg"].parent)
    r = _post(client, "/api/preview", {"enable_metadata_copyright": True, "mc_credit": "Jane", "photo_dir": str(shoot),
                                       "project_folders": [day1, day2],
                                       "files": {day1: [str(p["b.jpg"])], day2: [str(p["c.jpg"]), str(p["e.jpg"])]}})
    assert r.status_code == 200, r.get_json()
    job_id = r.get_json()["job_id"]
    assert _wait(job_id)["status"] == "done", app_module.job_manager.log_text(job_id)
    rows = client.get("/api/preview/" + job_id + "?limit=1000").get_json()["rows"]
    assert sorted({os.path.basename(row["file"]) for row in rows}) == ["b.jpg", "c.jpg", "e.jpg"]
    assert read_tag(p["b.jpg"], "IPTC:Credit") == ""          # nothing written


def test_preview_rejects_files_outside_their_folder(client, tmp_path):
    shoot, p = _shoot(tmp_path)
    day1 = str(p["a.jpg"].parent)
    r = _post(client, "/api/preview", {"enable_metadata_copyright": True, "mc_credit": "Jane", "photo_dir": day1,
                                       "files": {day1: [str(p["c.jpg"])]}})
    assert r.status_code == 400


def test_one_subfolder_selection_is_listed_at_the_open_folder(client, tmp_path):
    shoot, p = _shoot(tmp_path)
    day1 = str(p["a.jpg"].parent)
    r = _post(client, "/api/run", {"enable_metadata_copyright": True, "mc_credit": "Jane", "photo_dir": str(shoot),
                                   "project_folders": [day1], "files": {day1: [str(p["a.jpg"])]}})
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    listed = client.get("/api/runs", query_string={"dir": str(shoot)}).get_json()["runs"]
    assert [r["kind"] for r in listed] == ["project"] and listed[0]["counts"]["changed"] == 1


def test_selection_with_a_whole_folder_writing_step_needs_confirming(client, tmp_path):
    shoot, p = _shoot(tmp_path)
    day1 = str(p["a.jpg"].parent)
    body = {"enable_metadata_consistency": True, "mcon_fix": True, "mcon_model": "stub", "photo_dir": day1,
            "files": {day1: [str(p["a.jpg"])]}}
    steps = app_module.build_pipeline(dict(body))
    assert any(s["key"] == "enable_metadata_consistency" and s["writes"] and not s["takes_files"] for s in steps)
    r = _post(client, "/api/run", body)
    assert r.status_code == 409 and r.get_json()["needs_whole_folder"]
    assert "every photo in its folders" in r.get_json()["error"]
    assert read_tag(p["b.jpg"], "IPTC:Caption-Abstract") == ""         # nothing ran
