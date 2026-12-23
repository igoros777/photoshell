"""Picks: catalog rows in the library, recorded as undoable runs."""

import json
import os
import sqlite3

import pytest

import app as app_module
import runs
from script_helpers import make_jpeg, needs_tools, run_script
from test_undo import _post, _run_ok, _undo, _wait, stubs  # noqa: F401

pytestmark = needs_tools("convert", "exiftool", "sqlite3")


def _build(lib, mode="build", folder=None):
    db = lib / ".photoshell" / "catalog.db"
    proc = run_script("catalog_build.sh", ["-d", db, "-m", mode, folder or lib], cwd=lib)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return db


def _picked(lib):
    conn = sqlite3.connect(str(lib / ".photoshell" / "catalog.db"))
    try:
        return sorted(os.path.basename(r[0]) for r in conn.execute("SELECT file_path FROM picks WHERE pick = 1"))
    finally:
        conn.close()


@pytest.fixture
def library(tmp_path):
    lib = tmp_path / "lib"
    a = make_jpeg(lib / "shoot" / "a.jpg", {"DateTimeOriginal": "2024:04:30 07:00:00", "Model": "X-T3"})
    b = make_jpeg(lib / "shoot" / "b.jpg", {"DateTimeOriginal": "2024:04:30 07:01:00", "Model": "X-T3"})
    _build(lib)
    return lib, a, b


def _pick(client, lib, files, pick=True, status=200):
    r = _post(client, "/api/picks", {"library": str(lib), "files": [str(f) for f in files], "pick": pick})
    assert r.status_code == status, r.get_json()
    return r.get_json()


def test_pick_and_unpick_recorded(client, library):
    lib, a, b = library
    data = _pick(client, lib, [a])
    assert data["changed"] == 1 and _picked(lib) == ["a.jpg"]
    run = runs.load_run(str(lib), data["run_id"])
    assert run["kind"] == "edit" and run["steps"] == ["Pick"] and run["status"] == "done"
    assert run["has_changes"] and run["picks"] == [{"path": str(a), "before": False, "after": True}]
    assert _pick(client, lib, [a])["changed"] == 0            # already picked
    files = client.get("/api/photos", query_string={"path": str(lib / "shoot"), "badges": 1,
                                                    "library": str(lib)}).get_json()["files"]
    assert {f["name"]: f["badges"]["pick"] for f in files} == {"a.jpg": True, "b.jpg": False}
    files = client.get("/api/photos", query_string={"path": str(lib / "shoot"), "badges": 1}).get_json()["files"]
    assert {f["badges"]["pick"] for f in files} == {None}       # no library given: unknown
    un = _pick(client, lib, [a, b], pick=False)
    assert un["changed"] == 1 and _picked(lib) == []
    assert runs.load_run(str(lib), un["run_id"])["steps"] == ["Unpick"]


def test_pick_undo_and_redo(client, library):
    lib, a, b = library
    run_id = _pick(client, lib, [a, b])["run_id"]
    assert _undo(client, lib, run_id)["status"] == "done"
    assert _picked(lib) == []
    undo_run = [r for r in runs.list_runs(str(lib)) if r.get("undo_of") == run_id][0]
    assert undo_run["has_changes"] and len(undo_run["picks"]) == 2
    assert _undo(client, lib, undo_run["id"])["status"] == "done"
    assert _picked(lib) == ["a.jpg", "b.jpg"]


def test_pick_undo_skips_a_pick_changed_since(client, library):
    lib, a, b = library
    run_id = _pick(client, lib, [a, b])["run_id"]
    _pick(client, lib, [b], pick=False)
    assert _undo(client, lib, run_id)["status"] == "done"
    assert _picked(lib) == []                                 # a undone; b already unpicked, left alone


def test_picks_survive_update_and_build(client, library):
    lib, a, b = library
    _pick(client, lib, [a])
    _build(lib, mode="update", folder=lib / "shoot")
    assert _picked(lib) == ["a.jpg"]
    _build(lib)
    assert _picked(lib) == ["a.jpg"]
    assert not os.path.exists(str(lib / ".photoshell" / "catalog.db.building"))


def test_picks_follow_renames(client, library, stubs):
    lib, a, b = library
    _pick(client, lib, [a])
    _run_ok(client, {"photo_dir": str(lib / "shoot"), "enable_geo_rename": True, "library": str(lib),
                     "files": {str(lib / "shoot"): [str(a)]}})
    assert not a.exists()
    renamed = [p for p in (lib / "shoot").iterdir() if p.suffix == ".jpg" and p.name != "b.jpg"]
    assert len(renamed) == 1 and _picked(lib) == [renamed[0].name]


def test_pick_outside_library_refused(client, library, tmp_path):
    lib, a, b = library
    outside = make_jpeg(tmp_path / "elsewhere" / "c.jpg")
    _pick(client, lib, [outside], status=400)
    nocat = tmp_path / "nocat"
    d = make_jpeg(nocat / "d.jpg")
    _pick(client, nocat, [d], status=400)
    r = _post(client, "/api/picks", {"library": str(lib), "files": "a.jpg", "pick": True})
    assert r.status_code == 400
    # outside the library a photo's pick is unknown (null), so the viewer hides Pick
    meta = client.get("/api/file_metadata", query_string={"path": str(outside), "group": "summary",
                                                         "library": str(lib)}).get_json()
    assert meta["pick"] is None
    files = client.get("/api/photos", query_string={"path": str(outside.parent), "badges": 1,
                                                    "library": str(lib)}).get_json()["files"]
    assert [f["badges"]["pick"] for f in files] == [None]


def _query(client, **body):
    base = {"in": [], "text": [], "regex": [], "filters": [], "has": [], "missing": [], "type": None,
            "tags": [], "is": ["pick"], "groups": {"exif": [], "iptc": []}}
    base.update(body)
    r = client.post("/api/query", data=json.dumps(base), content_type="application/json")
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_query_is_pick(client, library):
    lib, a, b = library
    _pick(client, lib, [b])
    data = _query(client, scope="library", library=str(lib))
    assert data["engine"] == "catalog" and [i["name"] for i in data["items"]] == ["b.jpg"]
    fresh = make_jpeg(lib / "new" / "n.jpg")                  # not indexed: the exiftool engine
    make_jpeg(lib / "new" / "m.jpg")
    _pick(client, lib, [fresh])
    data = _query(client, scope="folder", folder=str(lib / "new"), library=str(lib))
    assert data["engine"] == "exiftool" and [i["name"] for i in data["items"]] == ["n.jpg"]
    assert data["items"][0]["badges"]["pick"] is True
    outside = make_jpeg(lib.parent / "out" / "o.jpg")
    data = _query(client, scope="folder", folder=str(outside.parent))
    assert data["items"] == [] and data["notes"] == ["is:pick needs the library catalog"]


def test_runs_changes_list_picks(client, library):
    lib, a, b = library
    run_id = _pick(client, lib, [a])["run_id"]
    data = client.get("/api/runs/%s/changes" % run_id, query_string={"dir": str(lib)}).get_json()
    assert data["items"] == [{"path": str(a), "tag": "PhotoShell:Pick", "before": False, "after": True}]


def test_pick_waits_for_a_catalog_job(client, library):
    lib, a, b = library
    db = str(lib / ".photoshell" / "catalog.db")
    busy = app_module.job_manager.create("catalog", ["Catalog build"], folder=db, lock="exclusive",
                                         lock_scope="catalog")
    try:
        r = _post(client, "/api/picks", {"library": str(lib), "files": [str(a)], "pick": True})
        assert r.status_code == 409 and r.get_json()["busy"]["job_id"] == busy
        assert _picked(lib) == []
    finally:
        app_module.job_manager.finish(busy, "done")
    assert _pick(client, lib, [a])["changed"] == 1
    assert not [j for j in app_module.job_manager.live_jobs() if j.get("kind") == "picks"]


def test_build_replaces_a_damaged_catalog(tmp_path):
    lib = tmp_path / "lib"
    make_jpeg(lib / "shoot" / "a.jpg")
    db = lib / ".photoshell" / "catalog.db"
    db.parent.mkdir(parents=True)
    db.write_bytes(b"this is not a database" * 100)
    proc = run_script("catalog_build.sh", ["-d", db, "-m", "build", lib], cwd=lib)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Traceback" not in proc.stdout + proc.stderr
    assert "picks" in (proc.stdout + proc.stderr).lower()          # it says the old picks couldn't be kept
    conn = sqlite3.connect(str(db))
    try:
        assert conn.execute("SELECT count(*) FROM photos").fetchone()[0] == 1
    finally:
        conn.close()


def test_pick_undo_waits_for_the_catalog_lock(client, library):
    lib, a, b = library
    run_id = _pick(client, lib, [a])["run_id"]
    db = str(lib / ".photoshell" / "catalog.db")
    busy = app_module.job_manager.create("catalog", ["Catalog build"], folder=db, lock="exclusive",
                                         lock_scope="catalog")
    try:
        r = _post(client, "/api/runs/%s/undo" % run_id, {"dir": str(lib), "library": str(lib)})
        assert r.status_code == 202, r.get_json()
        job_id = r.get_json()["job_id"]
        import time
        time.sleep(1.5)
        assert _picked(lib) == ["a.jpg"]                   # the undo waits for the catalog
        assert app_module.job_manager.get(job_id)["status"] == "running"
    finally:
        app_module.job_manager.finish(busy, "done")
    assert _wait(job_id)["status"] == "done"
    assert _picked(lib) == []
