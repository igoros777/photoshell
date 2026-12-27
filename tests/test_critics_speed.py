"""The critics find a shot's files without reading a whole shoot's EXIF every time (a real shoot: 700
originals on a Windows drive, 30 s a read)."""

import os

import pytest

import critics_shots as cs
import exiftool_service
from script_helpers import make_jpeg, make_nef, needs_tools

pytestmark = needs_tools("convert", "exiftool")
WHEN = {"DateTimeOriginal": "2026:11:20 17:44:41", "SubSecTimeOriginal": "05", "Model": "NIKON Z 9"}


@pytest.fixture
def reads(monkeypatch):
    """Every file exiftool is asked about, and each call's batch size."""
    seen = {"files": [], "batches": []}
    real = exiftool_service.get_service

    class Counting:
        def __init__(self, svc):
            self.svc = svc

        def json(self, files, args, **kw):
            files = [str(f) for f in files]
            seen["files"] += files
            seen["batches"].append(len(files))
            return self.svc.json(files, args, **kw)

        def __getattr__(self, name):
            return getattr(self.svc, name)
    monkeypatch.setattr(exiftool_service, "get_service", lambda: Counting(real()))
    getattr(cs, "_RECORDS", {}).clear()
    return seen


def _shoot(tmp_path, export_name):
    shoot = tmp_path / "2026-11-20 Longwood Gardens"
    cam = shoot / "originals" / "photo_cameras" / "Z9" / "photos"
    jpg = make_jpeg(cam / "jpg" / "DSC_2529.JPG", WHEN, size="600x400", color="green")
    make_nef(cam / "raw" / "DSC_2529.NEF", WHEN)
    others = [make_jpeg(cam / "jpg" / ("DSC_%04d.JPG" % n), dict(WHEN, SubSecTimeOriginal=str(n % 100)),
                        size="64x48") for n in range(2600, 2606)]
    export = make_jpeg(shoot / "processed" / "photos" / "exports" / "full" / export_name, WHEN, size="600x400")
    return jpg, others, export


def test_an_export_named_like_its_original_reads_only_its_own_files(tmp_path, reads):
    jpg, others, export = _shoot(tmp_path, "DSC_2529.jpg")
    shot, = cs.shots_for([str(export)])
    assert shot["key"] == "2026:11:20 17:44:41|05|NIKON Z 9"
    assert cs.rendition(shot, "camera_preview", False)["source"] == str(jpg)
    assert cs.finished_edit(shot) == str(export)
    assert not set(map(str, others)) & set(reads["files"])            # (the rest of the shoot isn't read)


def test_a_renamed_export_reads_the_shoot_once(tmp_path, reads):
    jpg, others, export = _shoot(tmp_path, "2026-11-20_longwood_2529.jpg")
    assert cs.camera_preview_of(str(export)) == str(jpg)
    first = len(reads["files"])
    assert set(map(str, others)) <= set(reads["files"])              # (by capture identity: the shoot is read)
    shot, = cs.shots_for([str(export)])
    assert cs.rendition(shot, "camera_preview", False)["source"] == str(jpg)
    assert not set(map(str, others)) & set(reads["files"][first:])     # (but only once)


def test_a_changed_file_is_read_again(tmp_path, reads):
    jpg, others, export = _shoot(tmp_path, "2026-11-20_longwood_2529.jpg")
    cs.camera_preview_of(str(export))
    make_jpeg(others[0], dict(WHEN, SubSecTimeOriginal="77"), size="80x60")
    before = len(reads["files"])
    cs.camera_preview_of(str(export))
    assert reads["files"][before:].count(str(others[0])) == 1


def test_a_large_batch_is_read_in_parts(tmp_path, reads):
    folder = tmp_path / "many"
    folder.mkdir()
    paths = []
    for n in range(450):
        p = folder / ("x%03d.jpg" % n)
        p.write_bytes(b"")
        paths.append(str(p))
    cs._records(paths)
    assert sum(reads["batches"]) == 450 and max(reads["batches"]) <= 200


def test_an_edit_that_keeps_the_file_time_is_still_seen(tmp_path, reads):
    import subprocess
    jpg, others, export = _shoot(tmp_path, "2026-11-20_longwood_2529.jpg")
    cs.camera_preview_of(str(export))
    st = os.stat(others[1])
    subprocess.run(["exiftool", "-q", "-P", "-overwrite_original", "-SubSecTimeOriginal=99", str(others[1])], check=True)
    os.utime(others[1], ns=(st.st_atime_ns, st.st_mtime_ns))
    before = len(reads["files"])
    cs.camera_preview_of(str(export))
    assert str(others[1]) in reads["files"][before:]
