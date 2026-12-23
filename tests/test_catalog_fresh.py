"""Catalog freshness: file times, a real update, catalog-scope locks, re-index after runs."""

import json
import os
import sqlite3
import subprocess
import time

import pytest

import app as app_module
from script_helpers import make_jpeg, needs_tools, run_script, write_tags

pytestmark = needs_tools("convert", "exiftool", "sqlite3")


def _rows(db):
    conn = sqlite3.connect(str(db))
    try:
        return {os.path.basename(r[0]): r for r in conn.execute(
            "SELECT file_path, file_mtime, caption, credit FROM photos")}
    finally:
        conn.close()


def _build(lib):
    db = lib / ".photoshell" / "catalog.db"
    proc = run_script("catalog_build.sh", ["-d", db, lib], cwd=lib)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return db


def _library(tmp_path):
    lib = tmp_path / "lib"
    x = make_jpeg(lib / "a" / "x.jpg", {"IPTC:Caption-Abstract": "old"})
    y = make_jpeg(lib / "a" / "y.jpg")
    z = make_jpeg(lib / "b" / "z.jpg")
    return lib, x, y, z


def test_catalog_records_mtime(tmp_path):
    lib, x, y, z = _library(tmp_path)
    rows = _rows(_build(lib))
    assert abs(rows["x.jpg"][1] - os.stat(x).st_mtime) < 1
    assert all(r[1] for r in rows.values())


def test_catalog_update_reindexes_changed_and_prunes_missing(tmp_path):
    lib, x, y, z = _library(tmp_path)
    db = _build(lib)
    write_tags(x, {"IPTC:Caption-Abstract": "new"})
    st = os.stat(x)
    os.utime(x, (st.st_atime, st.st_mtime + 10))
    os.remove(y)
    os.remove(z)
    proc = run_script("catalog_build.sh", ["-d", db, "-m", "update", lib / "a"], cwd=lib)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    rows = _rows(db)
    assert rows["x.jpg"][2] == "new"
    assert "y.jpg" not in rows
    assert "z.jpg" in rows            # outside the updated folder: left alone


def test_catalog_upgrades_old_schema(tmp_path):
    lib, x, y, z = _library(tmp_path)
    db = _build(lib)
    subprocess.run(["sqlite3", str(db), "ALTER TABLE photos DROP COLUMN file_mtime;"], check=True)
    write_tags(x, {"IPTC:Caption-Abstract": "changed"})
    proc = run_script("catalog_build.sh", ["-d", db, "-m", "update", lib / "a"], cwd=lib)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    rows = _rows(db)
    assert rows["x.jpg"][1] and rows["x.jpg"][2] == "changed"


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _wait(job_id, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            return job
        time.sleep(0.1)
    raise AssertionError("job %s still running" % job_id)


def test_catalog_job_does_not_block_runs(client, tmp_path):
    lib, x, y, z = _library(tmp_path)
    db = _build(lib)
    holder = app_module.job_manager.create("catalog", ["Catalog update"], folder=str(db), lock="exclusive",
                                           lock_scope="catalog")
    try:
        r = _post(client, "/api/run", {"photo_dir": str(lib / "a"), "enable_metadata_copyright": True,
                                       "mc_credit": "Jane"})
        assert r.status_code == 200, r.get_json()
        _wait(r.get_json()["job_id"])
    finally:
        app_module.job_manager.finish(holder)


def test_runs_do_not_block_catalog_updates(client, tmp_path):
    lib, x, y, z = _library(tmp_path)
    _build(lib)
    holder = app_module.job_manager.create("pipeline", ["S"], folder=str(lib / "a"), lock="exclusive")
    try:
        r = _post(client, "/api/catalog/update", {"library": str(lib), "folder": str(lib / "a")})
        assert r.status_code == 202, r.get_json()
        assert _wait(r.get_json()["job_id"])["status"] == "done"
    finally:
        app_module.job_manager.finish(holder)


def test_catalog_update_endpoint_one_at_a_time(client, tmp_path):
    lib, x, y, z = _library(tmp_path)
    db = _build(lib)
    holder = app_module.job_manager.create("catalog", ["Catalog"], folder=str(db), lock="exclusive",
                                           lock_scope="catalog")
    try:
        r = _post(client, "/api/catalog/update", {"library": str(lib), "folder": str(lib / "a")})
        assert r.status_code == 409
    finally:
        app_module.job_manager.finish(holder)


def test_catalog_update_endpoint_rejects_bad_requests(client, tmp_path):
    lib, x, y, z = _library(tmp_path)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    r = _post(client, "/api/catalog/update", {"library": str(lib), "folder": str(lib / "a")})
    assert r.status_code == 400 and "not built" in r.get_json()["error"]
    _build(lib)
    r = _post(client, "/api/catalog/update", {"library": str(lib), "folder": str(outside)})
    assert r.status_code == 400


def test_run_end_reindexes_library_folders(client, tmp_path):
    lib, x, y, z = _library(tmp_path)
    db = _build(lib)
    r = _post(client, "/api/run", {"photo_dir": str(lib / "a"), "enable_metadata_copyright": True,
                                   "mc_credit": "Jane", "library": str(lib)})
    assert r.status_code == 200, r.get_json()
    _wait(r.get_json()["job_id"])
    deadline = time.time() + 30
    while time.time() < deadline and any(j.get("kind") == "catalog" for j in app_module.job_manager.active_jobs()):
        time.sleep(0.2)
    rows = _rows(db)
    assert rows["x.jpg"][3] == "Jane" and rows["y.jpg"][3] == "Jane"
    assert rows["z.jpg"][3] in ("", None)


def test_catalog_status_says_when_it_was_last_written(client, tmp_path):
    lib, x, y, z = _library(tmp_path)
    before = time.time()
    _build(lib)
    data = client.get("/api/catalog/status", query_string={"path": str(lib)}).get_json()
    assert data["exists"] and before - 2 <= data["modified"] <= time.time() + 2


def test_reindex_waits_for_a_busy_catalog(client, tmp_path):
    lib, x, y, z = _library(tmp_path)
    db = _build(lib)
    holder = app_module.job_manager.create("catalog", ["Catalog build"], folder=str(db), lock="exclusive",
                                           lock_scope="catalog")
    try:
        r = _post(client, "/api/run", {"photo_dir": str(lib / "a"), "enable_metadata_copyright": True,
                                       "mc_credit": "Jane", "library": str(lib)})
        assert r.status_code == 200, r.get_json()
        _wait(r.get_json()["job_id"])
    finally:
        app_module.job_manager.finish(holder)          # the catalog frees up after the run ended
    deadline = time.time() + 40
    while time.time() < deadline and _rows(db)["x.jpg"][3] != "Jane":
        time.sleep(0.3)
    assert _rows(db)["x.jpg"][3] == "Jane" and _rows(db)["y.jpg"][3] == "Jane"


def test_catalog_status_notices_a_catalog_of_another_folder(client, tmp_path):
    lib, x, y, z = _library(tmp_path)
    _build(lib)
    moved = tmp_path / "moved-lib"
    os.rename(lib, moved)
    data = client.get("/api/catalog/status", query_string={"path": str(moved)}).get_json()
    assert data["exists"] and data["paths_elsewhere"] == str(lib)
    fresh = client.get("/api/catalog/status", query_string={"path": str(tmp_path / "moved-lib")}).get_json()
    assert fresh["paths_elsewhere"]



def test_catalog_records_rating_and_upgrades(tmp_path):
    lib = tmp_path / "lib"
    make_jpeg(lib / "a" / "r.jpg", {"XMP-xmp:Rating": "4"})
    make_jpeg(lib / "a" / "n.jpg")
    db = _build(lib)
    conn = sqlite3.connect(str(db))
    rows = dict(conn.execute("SELECT file_name, rating FROM photos"))
    conn.close()
    assert rows == {"r.jpg": 4, "n.jpg": None}
    subprocess.run(["sqlite3", str(db), "ALTER TABLE photos DROP COLUMN rating;"], check=True)
    write_tags(lib / "a" / "n.jpg", {"XMP-xmp:Rating": "2"})
    proc = run_script("catalog_build.sh", ["-d", db, "-m", "update", lib / "a"], cwd=lib)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    conn = sqlite3.connect(str(db))
    assert dict(conn.execute("SELECT file_name, rating FROM photos"))["n.jpg"] == 2
    conn.close()


def test_update_catalog_step_waits_for_catalog_lock(client, tmp_path):
    import json as _json
    import time as _time
    import app as app_module
    shoot = tmp_path / "shoot"
    make_jpeg(shoot / "a.jpg")
    db = str(shoot / ".photoshell" / "catalog.db")
    holder = app_module.job_manager.create("catalog", ["Catalog update"], folder=db, lock="exclusive",
                                           lock_scope="catalog")
    r = client.post("/api/run", data=_json.dumps({"photo_dir": str(shoot), "enable_catalog_update": True}),
                    content_type="application/json")
    assert r.status_code == 200, r.get_json()
    job_id = r.get_json()["job_id"]
    _time.sleep(1.5)
    log = app_module.job_manager.log_text(job_id)
    assert "Waiting for the catalog" in log and not os.path.exists(db)       # hasn't started
    app_module.job_manager.finish(holder, "done")
    deadline = _time.time() + 60
    while _time.time() < deadline and app_module.job_manager.get(job_id).get("active"):
        _time.sleep(0.1)
    assert app_module.job_manager.get(job_id)["status"] == "done", app_module.job_manager.log_text(job_id)
    assert os.path.exists(db)


def test_upgraded_catalog_reads_existing_ratings(tmp_path):
    """Final review I4: a 2.0 catalog gains the rating column empty; an Update must fill
    it for photos that haven't changed (their ratings came from Lightroom/Bridge)."""
    lib = tmp_path / "lib"
    make_jpeg(lib / "a" / "r.jpg", {"XMP-xmp:Rating": "4"})
    db = _build(lib)
    subprocess.run(["sqlite3", str(db), "ALTER TABLE photos DROP COLUMN rating;"], check=True)   # a 2.0 catalog
    proc = run_script("catalog_build.sh", ["-d", db, "-m", "update", lib], cwd=lib)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    conn = sqlite3.connect(str(db))
    assert dict(conn.execute("SELECT file_name, rating FROM photos")) == {"r.jpg": 4}
    conn.close()
