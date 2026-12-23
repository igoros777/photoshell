"""On-disk run records: create, list, recover, prune, delete."""

import json
import os
import re
import time

import pytest

import runs
from runs import RunsNotWritable

DAY = 86400


def _run(photo_dir, age_days=0.0, status="done", kind="run", **fields):
    run = runs.create_run(str(photo_dir), kind, ["Copyright / Creator"], [["bash", "x.sh"]])
    run["created_at"] = time.time() - age_days * DAY
    run["status"] = status
    run.update(fields)
    runs.save_run(run)
    return run


def test_create_and_load_run(tmp_path):
    run = runs.create_run(str(tmp_path), "run", ["A", "B"], [["bash", "a.sh"], ["bash", "b.sh"]])
    assert re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{4}", run["id"])
    d = runs.run_dir(run)
    assert d == os.path.join(str(tmp_path), ".photoshell", "runs", run["id"])
    on_disk = json.loads(open(os.path.join(d, "run.json")).read())
    assert on_disk["status"] == "running" and on_disk["steps"] == ["A", "B"]
    assert on_disk["counts"] == {"changed": 0, "renamed": 0, "skipped": 0}
    loaded = runs.load_run(str(tmp_path), run["id"])
    assert loaded["argv"] == [["bash", "a.sh"], ["bash", "b.sh"]]
    runs.append_log(run, "line one\n")
    runs.append_log(run, "é line two\n")
    assert open(os.path.join(d, "log.txt"), encoding="utf-8").read() == "line one\né line two\n"


def test_ids_unique_in_same_second(tmp_path):
    ids = {runs.create_run(str(tmp_path), "run", ["A"], [])["id"] for _ in range(30)}
    assert len(ids) == 30


def test_list_newest_first_with_subfolders(tmp_path):
    root, sub = tmp_path / "proj", tmp_path / "proj" / "cam1"
    sub.mkdir(parents=True)
    old = _run(root, age_days=2, kind="project")
    new_sub = _run(sub, age_days=1)
    newest = _run(root, age_days=0.5)
    listed = runs.list_runs(str(root), subfolders=[str(sub)])
    assert [r["id"] for r in listed] == [newest["id"], new_sub["id"], old["id"]]
    assert listed[1]["folder"] == str(sub) and listed[0]["folder"] == str(root)
    assert runs.list_runs(str(tmp_path / "nothing-here")) == []


def test_stale_running_becomes_interrupted(tmp_path):
    live = _run(tmp_path, status="running")
    dead = _run(tmp_path, status="running")
    listed = {r["id"]: r for r in runs.list_runs(str(tmp_path), is_live=lambda rid: rid == live["id"])}
    assert listed[live["id"]]["status"] == "running"
    assert listed[dead["id"]]["status"] == "interrupted"
    assert runs.load_run(str(tmp_path), dead["id"])["status"] == "interrupted"


def test_corrupt_record_skipped(tmp_path):
    good = _run(tmp_path)
    bad = _run(tmp_path)
    with open(os.path.join(runs.run_dir(bad), "run.json"), "w") as fh:
        fh.write("{truncated")
    assert [r["id"] for r in runs.list_runs(str(tmp_path))] == [good["id"]]


def test_prune_age_and_count(tmp_path):
    ancient = [_run(tmp_path, age_days=91 + i) for i in range(3)]
    middle = [_run(tmp_path, age_days=10 + i) for i in range(55)]      # 10..64 days old
    recent = [_run(tmp_path, age_days=1 + i * 0.1) for i in range(5)]  # under 7 days
    removed = set(runs.prune_runs(str(tmp_path)))
    kept = {r["id"] for r in runs.list_runs(str(tmp_path))}
    assert {r["id"] for r in ancient} <= removed
    # 50 newest kept: the 5 recent + the 45 newest of the middle group
    assert {r["id"] for r in recent} <= kept
    assert {r["id"] for r in middle[:45]} <= kept
    assert {r["id"] for r in middle[45:]} <= removed
    assert len(kept) == 50


def test_prune_keeps_recent_runs_past_the_count(tmp_path):
    recent = [_run(tmp_path, age_days=0.01 * i) for i in range(55)]
    runs.prune_runs(str(tmp_path))
    assert len(runs.list_runs(str(tmp_path))) == 55
    assert recent


def test_prune_never_deletes_running(tmp_path):
    running = _run(tmp_path, age_days=200, status="running")
    runs.prune_runs(str(tmp_path))
    assert runs.load_run(str(tmp_path), running["id"]) is not None


def test_prune_drops_kept_sync_files_after_14_days(tmp_path):
    old = _run(tmp_path, age_days=15, sync_kept=True)
    fresh = _run(tmp_path, age_days=3, sync_kept=True)
    for r in (old, fresh):
        os.makedirs(os.path.join(runs.run_dir(r), "replaced"))
        open(os.path.join(runs.run_dir(r), "replaced", "a.jpg"), "wb").close()
    runs.prune_runs(str(tmp_path))
    old_now = runs.load_run(str(tmp_path), old["id"])
    assert old_now is not None and old_now["sync_kept"] is False
    assert not os.path.exists(os.path.join(runs.run_dir(old), "replaced"))
    assert runs.load_run(str(tmp_path), fresh["id"])["sync_kept"] is True
    assert os.path.exists(os.path.join(runs.run_dir(fresh), "replaced", "a.jpg"))


def test_delete_run(tmp_path):
    done = _run(tmp_path)
    running = _run(tmp_path, status="running")
    runs.delete_run(done)
    assert runs.load_run(str(tmp_path), done["id"]) is None
    with pytest.raises(ValueError):
        runs.delete_run(running)


@pytest.mark.parametrize("bad", ["../x", "20261222-000000-zzzz", "", "20261222-000000-abcd/../../x"])
def test_bad_run_id_rejected(tmp_path, bad):
    assert runs.load_run(str(tmp_path), bad) is None


def test_create_run_unwritable_raises(tmp_path):
    (tmp_path / ".photoshell").write_text("not a folder")
    with pytest.raises(RunsNotWritable):
        runs.create_run(str(tmp_path), "run", ["A"], [])


def test_list_runs_never_marks_a_run_that_just_finished_as_interrupted(tmp_path):
    # The run's thread writes its final status and then releases its job. A
    # listing that read "running" just before must not, on finding no live
    # job, save "interrupted" over the status that was just written.
    folder = str(tmp_path)
    run = runs.create_run(folder, "run", ["S"], [])

    def finishes_meanwhile(run_id):
        done = runs.load_run(folder, run_id)
        done["status"] = "cancelled"
        runs.save_run(done)
        return False                      # ... and its job is gone by the time we ask

    listed = runs.list_runs(folder, is_live=finishes_meanwhile)
    assert listed[0]["status"] == "cancelled"
    assert runs.load_run(folder, run["id"])["status"] == "cancelled"


def test_list_runs_marks_an_orphaned_run_interrupted(tmp_path):
    folder = str(tmp_path)
    run = runs.create_run(folder, "run", ["S"], [])
    assert runs.list_runs(folder, is_live=lambda rid: False)[0]["status"] == "interrupted"
    assert runs.load_run(folder, run["id"])["status"] == "interrupted"


def test_edits_do_not_push_runs_out_of_retention(tmp_path):
    """Final review I6: every star press is a run; 60 of them must not prune an
    8-day-old Sync (and its kept originals). Edits have their own, larger count."""
    sync = _run(tmp_path, age_days=8)
    edits = [_run(tmp_path, age_days=1 + i * 0.01, kind="edit") for i in range(60)]
    removed = set(runs.prune_runs(str(tmp_path)))
    assert sync["id"] not in removed and runs.load_run(str(tmp_path), sync["id"]) is not None
    assert not removed & {e["id"] for e in edits}
    old_edits = [_run(tmp_path, age_days=10 + i * 0.001, kind="edit") for i in range(runs.MAX_EDIT_RUNS + 5)]
    removed = set(runs.prune_runs(str(tmp_path)))
    assert len(removed & {e["id"] for e in old_edits}) == 65                # over their own count, past 7 days
    assert sync["id"] not in removed
