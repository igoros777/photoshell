"""POST /api/copy_files: copy selected photos somewhere, never overwriting."""

import json

import app as app_module
from script_helpers import make_jpeg, needs_tools, read_tag


def _copy(client, files, dest, status=200):
    r = client.post("/api/copy_files", data=json.dumps({"files": [str(f) for f in files], "dest": str(dest)}),
                    content_type="application/json")
    assert r.status_code == status, r.get_json()
    return r.get_json()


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
