"""Preview (structured dry run) and Apply to the ticked photos."""

import hashlib
import json
import os
import time

import pytest

import app as app_module
from script_helpers import make_jpeg, needs_tools, read_tag, write_stub

pytestmark = needs_tools("convert", "exiftool", "jq")


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _wait(job_id, timeout=90):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            return job
        time.sleep(0.1)
    raise AssertionError("job still running")


def _preview(client, body):
    r = _post(client, "/api/preview", body)
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    data = client.get("/api/preview/%s" % job["id"], query_string={"limit": 1000}).get_json()
    assert data["status"] == "done"
    return data


def _digests(folder):
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*")) if p.is_file()}


@pytest.fixture(autouse=True)
def _no_key(monkeypatch):
    monkeypatch.setenv("GEOCODIO_API_KEY", "")


def test_preview_rows_and_now_values(client, tmp_path):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg", {"EXIF:Artist": "Old"})
    before = _digests(tmp_path)
    data = _preview(client, {"photo_dir": str(photos), "enable_metadata_copyright": True, "mc_author": "New"})
    assert _digests(tmp_path) == before
    rows = {(r["file"], r["tag"]): r for r in data["rows"]}
    assert rows[(str(a), "EXIF:Artist")]["now"] == "Old" and rows[(str(a), "EXIF:Artist")]["new"] == "New"
    assert rows[(str(a), "IPTC:By-line")]["now"] is None
    assert rows[(str(a), "IPTC:By-line")]["folder"] == str(photos)
    assert data["sections"] == [{"folder": str(photos), "step": "Copyright / Creator", "note": None,
                                 "rows_total": data["total"]}]
    assert client.get("/api/runs", query_string={"dir": str(photos)}).get_json()["runs"] == []


def test_preview_renames(client, tmp_path):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "DSCF0001.jpg", {"DateTimeOriginal": "2024:04:30 07:00:00", "Model": "X-T3"})
    data = _preview(client, {"photo_dir": str(photos), "enable_geo_rename": True})
    row = [r for r in data["rows"] if r["rename_to"]][0]
    assert row["file"] == str(a) and row["tag"] == "FileName" and row["now"] == "DSCF0001.jpg"
    assert row["new"] == "20240430-070000-xt3-mystery_town.jpg" and a.exists()


def test_preview_drops_no_op_rows(client, tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")                          # no keywords, no caption: nothing to scrub
    k = make_jpeg(photos / "k.jpg", {"IPTC:Keywords": ["x"]})
    data = _preview(client, {"photo_dir": str(photos), "enable_scrub": True, "scrub_iptc_tags": "Keywords",
                             "scrub_exif_tags": ""})
    assert [(r["file"], r["tag"], r["now"], r["new"]) for r in data["rows"]] == [(str(k), "IPTC:Keywords", "x", None)]


def test_preview_merges_repeated_list_rows(client, tmp_path):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg", {"IPTC:Keywords": ["old", "keep"]})
    data = _preview(client, {"photo_dir": str(photos), "enable_metadata_replace": True, "mr_search": "old",
                             "mr_replace": "new"})
    row = [r for r in data["rows"] if r["tag"] == "Keywords"][0]
    assert row["file"] == str(a) and row["now"] == ["old", "keep"] and row["new"] == ["new", "keep"]


def test_preview_consistency_note_and_no_model_call(client, tmp_path, monkeypatch):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg", {"IPTC:Caption-Abstract": "x"})
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "ollama", 'echo "$*" >> "%s"' % (tmp_path / "ollama.log"))
    monkeypatch.setenv("PATH", "%s:%s" % (bin_dir, os.environ["PATH"]))
    data = _preview(client, {"photo_dir": str(photos), "enable_metadata_consistency": True, "mcon_fix": True,
                             "enable_blur": True})
    notes = {s["step"]: s["note"] for s in data["sections"]}
    assert notes["Consistency Audit"] == "not previewed: needs the model"
    assert notes["Detect Blurry Photos"] == "doesn't change photos"
    assert not (tmp_path / "ollama.log").exists()


def _project(tmp_path):
    root = tmp_path / "project"
    subs = [root / "cam1", root / "cam2"]
    files = [make_jpeg(s / "a.jpg") for s in subs] + [make_jpeg(subs[0] / "b.jpg")]
    return root, subs, files


def test_preview_project_grouped_by_subfolder(client, tmp_path):
    root, subs, _ = _project(tmp_path)
    data = _preview(client, {"photo_dir": str(root), "project_folders": [str(s) for s in subs],
                             "enable_metadata_copyright": True, "mc_author": "Jane"})
    assert [s["folder"] for s in data["sections"]] == [str(s) for s in subs]
    assert {r["folder"] for r in data["rows"]} == {str(s) for s in subs}


def test_preview_busy_folder_409(client, tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    holder = app_module.job_manager.create("pipeline", ["S"], folder=str(photos), lock="exclusive")
    r = _post(client, "/api/preview", {"photo_dir": str(photos), "enable_metadata_copyright": True,
                                       "mc_author": "Jane"})
    assert r.status_code == 409
    app_module.job_manager.finish(holder)


def test_apply_to_ticked_photos_only(client, tmp_path):
    photos = tmp_path / "photos"
    a, b, c = (make_jpeg(photos / n) for n in ("a.jpg", "b.jpg", "c.jpg"))
    body = {"photo_dir": str(photos), "enable_metadata_copyright": True, "mc_author": "Jane",
            "enable_geo_rename": False, "files": {str(photos): [str(a), str(b)]}}
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    assert [read_tag(p, "EXIF:Artist") for p in (a, b, c)] == ["Jane", "Jane", ""]
    run = client.get("/api/runs", query_string={"dir": str(photos)}).get_json()["runs"][0]
    assert run["counts"]["changed"] == 2
    changes = client.get("/api/runs/%s/changes" % run["id"], query_string={"dir": str(photos)}).get_json()
    assert sorted(i["path"] for i in changes["items"]) == [str(a), str(b)]


@pytest.mark.parametrize("bad", ["/etc/passwd", "../outside.jpg", "a\nb.jpg"])
def test_apply_rejects_file_outside_folder(client, tmp_path, bad):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    path = bad if bad.startswith("/") else str(photos / bad)
    r = _post(client, "/api/run", {"photo_dir": str(photos), "enable_metadata_copyright": True,
                                   "mc_author": "Jane", "files": {str(photos): [path]}})
    assert r.status_code == 400


def test_apply_rejects_nothing_ticked(client, tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    r = _post(client, "/api/run", {"photo_dir": str(photos), "enable_metadata_copyright": True,
                                   "mc_author": "Jane", "files": {str(photos): []}})
    assert r.status_code == 400


def test_apply_project_per_subfolder_lists(client, tmp_path):
    root, subs, (a1, a2, b1) = _project(tmp_path)
    body = {"photo_dir": str(root), "project_folders": [str(s) for s in subs],
            "enable_metadata_copyright": True, "mc_author": "Jane",
            "files": {str(subs[0]): [str(b1)], str(subs[1]): []}}
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    assert [read_tag(p, "EXIF:Artist") for p in (a1, a2, b1)] == ["", "", "Jane"]
    assert [f["status"] for f in job["folders"]] == ["done", "skipped"]


def test_preview_notes_step_with_its_own_dry_run_on(client, tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg", {"IPTC:Caption-Abstract": "old text"})
    data = _preview(client, {"photo_dir": str(photos), "enable_metadata_replace": True, "mr_search": "old",
                             "mr_replace": "new", "mr_dry_run": True})
    notes = {s["step"]: s["note"] for s in data["sections"]}
    assert notes["Metadata Replace"] == "its own Dry run option is on, so it changes nothing"
