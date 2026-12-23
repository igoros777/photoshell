"""JobManager: line-based logs, tails, and per-folder locks."""

import threading

import pytest

from jobs import FolderBusy, JobManager


def test_log_lines_since_and_tail():
    jm = JobManager()
    jid = jm.create("pipeline", ["Step"])
    jm.append(jid, "a\nb\nc")
    jm.append(jid, "d\n")
    assert jm.lines_since(jid, 0) == (["a", "b", "cd"], 3)
    assert jm.lines_since(jid, 2) == (["cd"], 3)
    assert jm.tail(jid, 2) == "b\ncd"


def test_partial_line_shown_in_tail_and_flushed_on_finish():
    jm = JobManager()
    jid = jm.create("pipeline", ["Step"])
    jm.append(jid, "done\nhalf")
    assert jm.lines_since(jid, 0) == (["done"], 1)
    assert jm.tail(jid, 5) == "done\nhalf"
    jm.finish(jid)
    assert jm.lines_since(jid, 0) == (["done", "half"], 2)


def test_log_cap_drops_oldest():
    jm = JobManager(max_lines=5)
    jid = jm.create("pipeline", ["Step"])
    jm.append(jid, "".join("line%d\n" % i for i in range(8)))
    job = jm.get(jid)
    assert job["line_base"] == 3
    assert jm.lines_since(jid, 0) == (["line3", "line4", "line5", "line6", "line7"], 8)
    assert jm.lines_since(jid, 6) == (["line6", "line7"], 8)


def test_log_sink_receives_text():
    jm = JobManager()
    seen = []
    jid = jm.create("pipeline", ["Step"], log_sink=seen.append)
    jm.append(jid, "hello\n")
    assert seen == ["hello\n"]


def _dirs(tmp_path, *names):
    out = {}
    for name in names:
        d = tmp_path / name
        d.mkdir(parents=True, exist_ok=True)
        out[name] = str(d)
    return out


def test_lock_same_parent_child_conflict(tmp_path):
    d = _dirs(tmp_path, "p", "p/a", "p/a/b", "p/ab", "p/c")
    jm = JobManager()
    holder = jm.create("pipeline", ["S"], folder=d["p/a"], lock="exclusive")
    for name in ("p/a", "p", "p/a/b"):
        with pytest.raises(FolderBusy) as exc:
            jm.create("pipeline", ["S"], folder=d[name], lock="exclusive")
        assert exc.value.job_id == holder
        assert exc.value.kind == "pipeline"
    for name in ("p/ab", "p/c"):
        jm.create("pipeline", ["S"], folder=d[name], lock="exclusive")


def test_shared_lock_semantics(tmp_path):
    d = _dirs(tmp_path, "lib", "lib/shoot", "other")
    jm = JobManager()
    b1 = jm.create("backup", ["Backup"], folder=d["lib"], lock="shared")
    jm.create("backup", ["Backup"], folder=d["lib"], lock="shared")
    with pytest.raises(FolderBusy) as exc:
        jm.create("pipeline", ["S"], folder=d["lib/shoot"], lock="exclusive")
    assert exc.value.kind == "backup"
    jm.create("pipeline", ["S"], folder=d["other"], lock="exclusive")
    jm2 = JobManager()
    jm2.create("pipeline", ["S"], folder=d["lib/shoot"], lock="exclusive")
    with pytest.raises(FolderBusy):
        jm2.create("backup", ["Backup"], folder=d["lib"], lock="shared")
    assert b1


def test_finish_releases_lock(tmp_path):
    d = _dirs(tmp_path, "x")
    jm = JobManager()
    jid = jm.create("pipeline", ["S"], folder=d["x"], lock="exclusive")
    jm.finish(jid)
    jm.finish(jid)  # idempotent
    jm.create("pipeline", ["S"], folder=d["x"], lock="exclusive")


def test_no_lock_never_conflicts(tmp_path):
    d = _dirs(tmp_path, "x")
    jm = JobManager()
    jm.create("pipeline", ["S"], folder=d["x"], lock="exclusive")
    jm.create("search", ["Search"], folder=d["x"], lock=None)


def test_lock_race_one_winner(tmp_path):
    d = _dirs(tmp_path, "x")
    jm = JobManager()
    barrier = threading.Barrier(20)
    wins, busy = [], []

    def go():
        barrier.wait()
        try:
            wins.append(jm.create("pipeline", ["S"], folder=d["x"], lock="exclusive"))
        except FolderBusy:
            busy.append(1)

    threads = [threading.Thread(target=go) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(wins) == 1 and len(busy) == 19


def test_request_cancel_marks_and_returns_pid():
    jm = JobManager()
    jid = jm.create("pipeline", ["S"])
    jm.update(jid, pid=4242)
    assert jm.request_cancel(jid) == 4242
    job = jm.get(jid)
    assert job["cancel_requested"] and job["status"] == "cancelled"
    assert jm.request_cancel("nope") is None


def test_get_returns_copy():
    jm = JobManager()
    jid = jm.create("pipeline", ["S"])
    job = jm.get(jid)
    job["status"] = "hacked"
    assert jm.get(jid)["status"] == "running"


def test_job_active_until_released():
    jm = JobManager()
    jid = jm.create("pipeline", ["S"])
    jm.request_cancel(jid)                      # status says cancelled...
    assert [j["id"] for j in jm.active_jobs()] == [jid]   # ...but the work is still ending
    jm.release(jid)
    assert jm.active_jobs() == []


def test_lock_scopes_are_independent(tmp_path):
    d = _dirs(tmp_path, "lib", "lib/.photoshell")
    jm = JobManager()
    jm.create("catalog", ["C"], folder=d["lib/.photoshell"], lock="exclusive", lock_scope="catalog")
    jm.create("pipeline", ["S"], folder=d["lib"], lock="exclusive")          # different scope: fine
    with pytest.raises(FolderBusy):
        jm.create("catalog", ["C"], folder=d["lib/.photoshell"], lock="exclusive", lock_scope="catalog")


def test_lock_case_insensitive_mount(tmp_path, monkeypatch):
    import jobs
    upper = tmp_path / "Shoots" / "Beach"
    lower = tmp_path / "shoots" / "beach"
    upper.mkdir(parents=True)
    lower.mkdir(parents=True)                      # a case-sensitive disk: two folders
    jm = JobManager()
    jm.create("pipeline", ["A"], folder=str(upper), lock="exclusive")
    jm.create("pipeline", ["B"], folder=str(lower), lock="exclusive")      # no conflict here
    # the same paths on a disk that ignores case (simulated probe): one folder, two spellings
    monkeypatch.setattr(jobs, "_probe_case_insensitive", lambda path: True)
    jobs._CASE_CACHE.clear()
    jm2 = JobManager()
    jm2.create("pipeline", ["A"], folder=str(upper), lock="exclusive")
    with pytest.raises(FolderBusy):
        jm2.create("pipeline", ["B"], folder=str(lower), lock="exclusive")
    with pytest.raises(FolderBusy):
        jm2.create("pipeline", ["C"], folder=str(tmp_path / "SHOOTS"), lock="exclusive")   # a parent, any case
    jobs._CASE_CACHE.clear()


def test_case_probe_is_cached_per_mount(tmp_path, monkeypatch):
    import jobs
    calls = []
    monkeypatch.setattr(jobs, "_probe_case_insensitive", lambda path: calls.append(path) or False)
    jobs._CASE_CACHE.clear()
    for name in ("Aa", "Bb", "Cc"):
        (tmp_path / name).mkdir()
        jobs._case_insensitive(str(tmp_path / name))
    assert len(calls) == 1
    jobs._CASE_CACHE.clear()


def test_lock_folding_is_decided_per_volume_not_per_path(tmp_path, monkeypatch):
    """Final review I5: a lock on a folder with no letters below the mount point
    (undecided probe) was stored unfolded, so a later lock inside it, spelled in
    another case, didn't conflict."""
    import jobs
    mount = tmp_path / "PHOTOS"
    (mount / "2025" / "Acadia").mkdir(parents=True)
    # the volume's mount point, however the path spells its letters
    monkeypatch.setattr(jobs, "_mount_point",
                        lambda path: str(mount) if path.casefold().startswith(str(mount).casefold()) else "/")

    def probe(path):
        rest = path[len(str(mount)):]
        return None if rest.swapcase() == rest else True     # a case-insensitive volume, as far as it can tell

    monkeypatch.setattr(jobs, "_probe_case_insensitive", probe)
    jobs._CASE_CACHE.clear()
    try:
        jm = JobManager()
        jm.create("pipeline", ["A"], folder=str(mount / "2025"), lock="exclusive")
        with pytest.raises(FolderBusy):
            jm.create("pipeline", ["B"], folder=str(mount / "2025" / "Acadia").replace("PHOTOS", "photos"),
                      lock="exclusive")
    finally:
        jobs._CASE_CACHE.clear()
