"""Run records: the Phase 1 minors (redo bookkeeping, rename chains, photo
identity, the delete guard, bad records)."""

import json
import os
import shutil

import app as app_module
import runs
import snapshots
from script_helpers import make_jpeg, needs_tools, read_tag, write_tags
from test_undo import SCRIPT_BODIES, _latest, _post, _run_ok, _shoot, _snapshot_folder, _undo, _wait, stubs  # noqa: F401

pytestmark = needs_tools("convert", "exiftool")


def test_project_redo_bookkeeping(client, tmp_path, stubs):
    root = tmp_path / "project"
    subs = [_shoot(root / "cam1"), _shoot(root / "cam2")]
    originals = [_snapshot_folder(s) for s in subs]
    _run_ok(client, dict(SCRIPT_BODIES["copyright"], photo_dir=str(root), project_folders=[str(s) for s in subs]))
    project = [r for r in client.get("/api/runs", query_string={"dir": str(root)}).get_json()["runs"]
               if r["kind"] == "project" and not r.get("undo_of")][0]
    assert _undo(client, root, project["id"])["status"] == "done"
    undo = runs.load_run(str(root), runs.load_run(str(root), project["id"])["undone_by"])
    assert _undo(client, root, undo["id"])["status"] == "done"            # redo
    original = runs.load_run(str(root), project["id"])
    assert original["undone_by"] is None and original["redone_by"]
    assert _undo(client, root, project["id"])["status"] == "done"         # undo it again
    assert [_snapshot_folder(s) for s in subs] == originals


def test_rename_chain_undone_newest_first(tmp_path):
    folder = tmp_path / "shoot"
    a = make_jpeg(folder / "a.jpg", {"IPTC:Headline": "first"})
    b = make_jpeg(folder / "b.jpg", {"IPTC:Headline": "second"})
    before, _ = snapshots.snapshot([str(a), str(b)])
    # one run: b.jpg -> c.jpg, then a.jpg -> b.jpg
    os.rename(b, folder / "c.jpg")
    os.rename(a, folder / "b.jpg")
    renames = [(str(b), str(folder / "c.jpg")), (str(a), str(folder / "b.jpg"))]
    after, _ = snapshots.snapshot([str(folder / "b.jpg"), str(folder / "c.jpg")])
    changes = snapshots.diff(before, after, renames)
    result = snapshots.undo_changes(changes, folder=str(folder))
    assert result["skipped"] == []
    assert sorted(p.name for p in folder.iterdir()) == ["a.jpg", "b.jpg"]
    assert read_tag(folder / "a.jpg", "IPTC:Headline") == "first"
    assert read_tag(folder / "b.jpg", "IPTC:Headline") == "second"


def test_undo_skips_a_different_photo_with_the_same_name(client, tmp_path):
    shoot = tmp_path / "shoot"
    a = make_jpeg(shoot / "a.jpg", {"DateTimeOriginal": "2024:01:01 10:00:00", "Model": "X-T3"})
    body = {"enable_edit_metadata": True, "edit_fields": {"headline": "Dawn"}, "photo_dir": str(shoot),
            "files": {str(shoot): [str(a)]}}
    r = _post(client, "/api/run", body)
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    run_id = r.get_json()["run_id"]
    # later, another photo takes the name, with the same headline by chance
    os.remove(a)
    make_jpeg(a, {"DateTimeOriginal": "2025:06:30 18:00:00", "Model": "D750", "IPTC:Headline": "Dawn",
                  "XMP-photoshop:Headline": "Dawn"})
    job = _undo(client, shoot, run_id)
    assert job["status"] == "done"
    assert read_tag(a, "IPTC:Headline") == "Dawn"                        # left alone
    undo = runs.load_run(str(shoot), runs.load_run(str(shoot), run_id)["undone_by"] or "") or \
        [r for r in runs.list_runs(str(shoot)) if r.get("undo_of") == run_id][0]
    assert any("different photo" in s["reason"] for s in undo["skipped_items"])


def test_undo_without_fingerprints_keeps_working(tmp_path):
    folder = tmp_path / "shoot"
    a = make_jpeg(folder / "a.jpg", {"IPTC:Headline": "old"})
    before, _ = snapshots.snapshot([str(a)])
    write_tags(a, {"IPTC:Headline": "new"})
    after, _ = snapshots.snapshot([str(a)])
    changes = snapshots.diff(before, after)
    for entry in changes:
        entry.pop("id", None)                                          # a record from before fingerprints
    assert snapshots.undo_changes(changes, folder=str(folder))["skipped"] == []
    assert read_tag(a, "IPTC:Headline") == "old"


def test_delete_refused_during_undo(client, tmp_path, stubs):
    photos = _shoot(tmp_path / "photos")
    _run_ok(client, dict(SCRIPT_BODIES["copyright"], photo_dir=str(photos)))
    run_id = _latest(client, photos)["id"]
    holder = app_module.job_manager.create("undo", ["Undo"], folder=str(photos), lock="exclusive", undo_of=run_id)
    try:
        r = client.delete("/api/runs/%s" % run_id, query_string={"dir": str(photos)})
        assert r.status_code == 409, r.get_json()
    finally:
        app_module.job_manager.finish(holder, "done")
    assert client.delete("/api/runs/%s" % run_id, query_string={"dir": str(photos)}).status_code == 200


def test_deleting_an_undo_unmarks_the_original(client, tmp_path, stubs):
    photos = _shoot(tmp_path / "photos")
    _run_ok(client, dict(SCRIPT_BODIES["copyright"], photo_dir=str(photos)))
    run_id = _latest(client, photos)["id"]
    assert _undo(client, photos, run_id)["status"] == "done"
    undo_id = runs.load_run(str(photos), run_id)["undone_by"]
    assert client.delete("/api/runs/%s" % undo_id, query_string={"dir": str(photos)}).status_code == 200
    assert runs.load_run(str(photos), run_id)["undone_by"] is None


def test_listing_survives_bad_created_at(client, tmp_path):
    photos = tmp_path / "photos"
    photos.mkdir()
    good = runs.create_run(str(photos), "run", ["A"], [])
    bad = runs.create_run(str(photos), "run", ["B"], [])
    path = os.path.join(runs.run_dir(bad), "run.json")
    with open(path) as fh:
        record = json.load(fh)
    record.update(created_at="yesterday", steps="not a list", counts=5, finished_at={"x": 1})
    with open(path, "w") as fh:
        json.dump(record, fh)
    r = client.get("/api/runs", query_string={"dir": str(photos)})
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    listed = {x["id"]: x for x in r.get_json()["runs"]}
    assert listed[bad["id"]]["created_at"] == 0 and listed[bad["id"]]["steps"] == []
    assert listed[bad["id"]]["counts"] == {} and good["id"] in listed
    assert runs.prune_runs(str(photos)) == [] or True                    # never raises
