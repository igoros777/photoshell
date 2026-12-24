"""POST /api/copy_files: copy selected photos somewhere, never overwriting."""

import errno
import json
import time

import app as app_module
from script_helpers import make_jpeg, needs_tools, read_tag


def _wait(job_id, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            return job
        time.sleep(0.05)
    raise AssertionError("copy job still running")


def _copy(client, files, dest, status=200):
    """Copy as the page does: a job (202), then its result from /api/status."""
    r = client.post("/api/copy_files", data=json.dumps({"files": [str(f) for f in files], "dest": str(dest)}),
                    content_type="application/json")
    if status != 200:
        assert r.status_code == status, r.get_json()
        return r.get_json()
    assert r.status_code == 202, r.get_json()
    _wait(r.get_json()["job_id"])
    data = client.get("/api/status/" + r.get_json()["job_id"]).get_json()
    assert data["status"] == "done", data
    return data["result"]


def _jpeg(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xff\xd8\xff\xe0" + data)
    return path


def test_copy_files_copies_and_never_overwrites(client, tmp_path):
    a = _jpeg(tmp_path / "shoot" / "day1" / "a.jpg", b"one")
    a2 = _jpeg(tmp_path / "shoot" / "day2" / "a.jpg", b"two")
    odd = _jpeg(tmp_path / "shoot" / "odd\nname.jpg", b"odd")
    dest = tmp_path / "picks"
    dest.mkdir()
    _jpeg(dest / "a.jpg", b"already here")
    data = _copy(client, [a, a2, odd, tmp_path / "gone.jpg"], dest)
    assert data["copied"] == 3
    assert data["skipped"] == [{"path": str(tmp_path / "gone.jpg"), "reason": "not found"}]
    assert (dest / "a.jpg").read_bytes().endswith(b"already here")
    assert (dest / "a (2).jpg").read_bytes().endswith(b"one")
    assert (dest / "a (3).jpg").read_bytes().endswith(b"two")
    assert (dest / "odd\nname.jpg").read_bytes().endswith(b"odd")
    assert data["files"] == [str(dest / "a (2).jpg"), str(dest / "a (3).jpg"), str(dest / "odd\nname.jpg")]
    assert a.read_bytes().endswith(b"one")          # sources untouched


def test_copy_files_rejects_bad_destination(client, tmp_path):
    a = _jpeg(tmp_path / "shoot" / "a.jpg")
    _copy(client, [a], tmp_path / "missing", status=400)
    _copy(client, [a], a, status=400)                                   # a file, not a folder
    inner = tmp_path / "shoot" / ".photoshell" / "runs"
    inner.mkdir(parents=True)
    _copy(client, [a], inner, status=400)
    _copy(client, [a], "relative/dest", status=400)
    r = client.post("/api/copy_files", data=json.dumps({"files": "a.jpg", "dest": str(tmp_path)}),
                    content_type="application/json")
    assert r.status_code == 400
    assert _copy(client, [tmp_path / "shoot" / "notes.txt"], tmp_path)["skipped"][0]["reason"] == "not a photo"


def test_copy_files_waits_for_a_run_in_the_destination(client, tmp_path):
    a = _jpeg(tmp_path / "shoot" / "a.jpg")
    dest = tmp_path / "picks"
    dest.mkdir()
    holder = app_module.job_manager.create("pipeline", ["S"], folder=str(dest), lock="exclusive")
    try:
        data = _copy(client, [a], dest, status=409)
        assert "already working on this folder" in data["error"]
    finally:
        app_module.job_manager.finish(holder)
    assert _copy(client, [a], dest)["copied"] == 1


@needs_tools("convert", "exiftool")
def test_copy_files_keeps_metadata(client, tmp_path):
    a = make_jpeg(tmp_path / "shoot" / "a.jpg", {"IPTC:Caption-Abstract": "Barn", "DateTimeOriginal": "2025:01:02 03:04:05"})
    dest = tmp_path / "picks"
    dest.mkdir()
    _copy(client, [a], dest)
    copy = dest / "a.jpg"
    assert read_tag(copy, "IPTC:Caption-Abstract") == "Barn"
    assert abs(copy.stat().st_mtime - a.stat().st_mtime) < 1



def test_copy_files_runs_as_a_job(client, tmp_path, monkeypatch):
    files = [_jpeg(tmp_path / "shoot" / ("%d.jpg" % i), b"%d" % i) for i in range(3)]
    dest = tmp_path / "picks"
    dest.mkdir()
    seen = []
    real_update = app_module.job_manager.update

    def spy(job_id, **fields):
        if fields.get("progress"):
            seen.append((fields["progress"]["i"], fields["progress"]["n"]))
        return real_update(job_id, **fields)

    monkeypatch.setattr(app_module.job_manager, "update", spy)
    r = client.post("/api/copy_files", data=json.dumps({"files": [str(f) for f in files], "dest": str(dest)}),
                    content_type="application/json")
    assert r.status_code == 202 and r.get_json()["job_id"]
    job = _wait(r.get_json()["job_id"])
    assert job["kind"] == "copy" and job["status"] == "done"
    assert seen[-1] == (3, 3)
    result = client.get("/api/status/" + job["id"]).get_json()["result"]
    assert result["copied"] == 3 and result["dest"] == str(dest)


def test_copy_files_reports_unwritable_destination(client, tmp_path, monkeypatch):
    a = _jpeg(tmp_path / "shoot" / "a.jpg")
    b = _jpeg(tmp_path / "shoot" / "b.jpg")
    dest = tmp_path / "picks"
    dest.mkdir()

    def read_only(folder, name):
        raise OSError(errno.EROFS, "Read-only file system")

    monkeypatch.setattr(app_module, "_free_name", read_only)
    result = _copy(client, [a, b], dest)
    assert result["copied"] == 0
    assert [s["reason"] for s in result["skipped"]] == ["Read-only file system"] * 2


def test_copy_files_survives_a_failed_cleanup(client, tmp_path, monkeypatch):
    a = _jpeg(tmp_path / "shoot" / "a.jpg")
    dest = tmp_path / "picks"
    dest.mkdir()
    import shutil

    def full(src, dst):
        raise OSError(errno.ENOSPC, "No space left on device")

    real_unlink = app_module.os.unlink

    def stuck(path):
        if str(path).startswith(str(dest)):
            raise OSError(errno.EROFS, "Read-only file system")
        return real_unlink(path)

    monkeypatch.setattr(shutil, "copy2", full)
    monkeypatch.setattr(app_module.os, "unlink", stuck)
    result = _copy(client, [a], dest)
    assert result["copied"] == 0 and result["skipped"][0]["reason"] == "No space left on device"


def test_copy_job_crash_is_failed(client, tmp_path, monkeypatch):
    files = [_jpeg(tmp_path / "shoot" / ("%d.jpg" % i), b"%d" % i) for i in range(3)]
    dest = tmp_path / "picks"
    dest.mkdir()
    real = app_module._copy_one
    calls = []

    def crash_on_second(raw, d):
        calls.append(raw)
        if len(calls) == 2:
            raise RuntimeError("disk vanished")
        return real(raw, d)

    monkeypatch.setattr(app_module, "_copy_one", crash_on_second)
    r = client.post("/api/copy_files", data=json.dumps({"files": [str(f) for f in files], "dest": str(dest)}),
                    content_type="application/json")
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "failed", job["status"]
    result = client.get("/api/status/" + job["id"]).get_json()["result"]
    assert result["copied"] == 1


def test_copy_files_brings_a_raws_sidecar(client, tmp_path):
    src = tmp_path / "raw"
    nef = _jpeg(src / "DSC_0001.NEF")
    (src / "DSC_0001.xmp").write_text("<x:xmpmeta/>")
    dest = tmp_path / "dest"
    dest.mkdir()
    result = _copy(client, [nef], dest)
    assert sorted(p.name for p in dest.iterdir()) == ["DSC_0001.NEF", "DSC_0001.xmp"], result
    # a clash: both get the same number, and a sidecar name already taken counts too
    (dest / "DSC_0001 (2).xmp").write_text("someone else's")
    _copy(client, [nef], dest)
    assert sorted(p.name for p in dest.iterdir()) == ["DSC_0001 (2).xmp", "DSC_0001 (3).NEF", "DSC_0001 (3).xmp",
                                                       "DSC_0001.NEF", "DSC_0001.xmp"]
    assert (dest / "DSC_0001 (2).xmp").read_text() == "someone else's"
