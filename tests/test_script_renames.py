"""Renaming scripts report @@rename lines; Sync keeps replaced exports; --files-from."""

import json
import os

from script_helpers import make_jpeg, needs_tools, read_tag, run_script

pytestmark = needs_tools("convert", "exiftool")

UI = {"PHOTOSHELL_PROGRESS": "1", "GEOCODIO_API_KEY": ""}


def _renames(stdout):
    prefix = "@@rename "
    return [json.loads(l[len(prefix):]) for l in stdout.splitlines() if l.startswith(prefix)]


def _photos(folder, names):
    for i, name in enumerate(names):
        make_jpeg(folder / name, {"DateTimeOriginal": "2024:04:30 07:0%d:00" % i, "Model": "X-T3"})
    return folder


def test_geo_rename_reports_renames(tmp_path):
    photos = _photos(tmp_path / "photos", ["DSCF0001.jpg", "DSCF0002.jpg"])
    proc = run_script("geo_rename_photos.sh", [], cwd=photos, env=UI)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    renames = _renames(proc.stdout)
    assert sorted(r["from"] for r in renames) == [str(photos / "DSCF0001.jpg"), str(photos / "DSCF0002.jpg")]
    for r in renames:
        assert r["to"].startswith(str(photos) + "/") and "mystery_town" in r["to"]
        assert not (photos / r["from"].rsplit("/", 1)[1]).exists()
        assert os.path.exists(r["to"])


def test_geo_rename_dry_run_reports_planned_renames(tmp_path):
    photos = _photos(tmp_path / "photos", ["DSCF0001.jpg"])
    proc = run_script("geo_rename_photos.sh", ["-n"], cwd=photos, env=UI)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    renames = _renames(proc.stdout)
    assert [r["from"] for r in renames] == [str(photos / "DSCF0001.jpg")]
    assert sorted(p.name for p in photos.iterdir()) == ["DSCF0001.jpg"]


def test_geo_rename_no_rename_lines_on_command_line(tmp_path):
    photos = _photos(tmp_path / "photos", ["DSCF0001.jpg"])
    proc = run_script("geo_rename_photos.sh", [], cwd=photos, env={"GEOCODIO_API_KEY": ""})
    assert proc.returncode == 0 and "@@" not in proc.stdout


def test_geo_rename_files_from(tmp_path):
    photos = _photos(tmp_path / "photos", ["DSCF0001.jpg", "DSCF0002.jpg"])
    (photos / "pick.txt").write_text("DSCF0002.jpg\nmissing.jpg\n")
    proc = run_script("geo_rename_photos.sh", ["--files-from", photos / "pick.txt"], cwd=photos, env=UI)
    assert proc.returncode == 3, proc.stdout + proc.stderr          # missing.jpg counts as failed
    assert (photos / "DSCF0001.jpg").exists() and not (photos / "DSCF0002.jpg").exists()
    assert [r["from"] for r in _renames(proc.stdout)] == [str(photos / "DSCF0002.jpg")]


def _clips(folder, names):
    folder.mkdir(parents=True, exist_ok=True)
    for i, name in enumerate(names):
        jpg = make_jpeg(folder / ("c%d.jpg" % i), {"CreateDate": "2024:05:0%d 09:00:00" % (i + 1)})
        jpg.rename(folder / name)         # exiftool renames by content, not extension
    return folder


def test_gopro_reports_renames(tmp_path):
    clips = _clips(tmp_path / "clips", ["GH010137.MP4"])
    proc = run_script("gopro_geo_rename.sh", [], cwd=clips, env=UI, timeout=60)
    renames = _renames(proc.stdout)
    assert [r["from"] for r in renames] == [str(clips / "GH010137.MP4")], proc.stdout + proc.stderr
    assert os.path.exists(renames[0]["to"]) and not (clips / "GH010137.MP4").exists()
    name = os.path.basename(renames[0]["to"])
    assert name.startswith("20240501-0900") and name.endswith("-GH010137.MP4.mp4")


def test_gopro_dry_run_reports_planned_renames(tmp_path):
    clips = _clips(tmp_path / "clips", ["GH010137.MP4"])
    proc = run_script("gopro_geo_rename.sh", ["-n"], cwd=clips, env=UI, timeout=60)
    assert [r["from"] for r in _renames(proc.stdout)] == [str(clips / "GH010137.MP4")], proc.stdout
    assert (clips / "GH010137.MP4").exists()


def test_gopro_files_from(tmp_path):
    clips = _clips(tmp_path / "clips", ["GH010137.MP4", "GH010138.MP4"])
    (clips / "pick.txt").write_text("GH010138.MP4\n")
    proc = run_script("gopro_geo_rename.sh", ["--files-from", clips / "pick.txt"], cwd=clips, env=UI,
                      timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (clips / "GH010137.MP4").exists() and not (clips / "GH010138.MP4").exists()


def _sync_layout(tmp_path):
    processed, originals = tmp_path / "processed", tmp_path / "originals"
    export = make_jpeg(processed / "DSCF0001-Edit.jpg", {"Artist": "Editor"})
    make_jpeg(originals / "DSCF0001.jpg", {"Artist": "Camera", "Model": "X-T3"})
    return processed, originals, export


def test_sync_reports_renames_and_keeps_replaced(tmp_path):
    processed, originals, export = _sync_layout(tmp_path)
    export_bytes = export.read_bytes()
    run_dir = tmp_path / "run"
    proc = run_script("sync_exif_and_rename.sh", [processed, "--orig-dir", originals], cwd=tmp_path,
                      env={"PHOTOSHELL_PROGRESS": "1", "PHOTOSHELL_RUN_DIR": str(run_dir)})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    kept = run_dir / "replaced" / "DSCF0001-Edit.jpg"
    assert kept.read_bytes() == export_bytes
    assert _renames(proc.stdout) == [{"from": str(processed / "DSCF0001-Edit.jpg"),
                                      "to": str(processed / "DSCF0001.jpg")}]
    assert read_tag(processed / "DSCF0001.jpg", "Artist") == "Camera"


def test_sync_keeps_nothing_without_run_dir(tmp_path):
    processed, originals, _ = _sync_layout(tmp_path)
    proc = run_script("sync_exif_and_rename.sh", [processed, "--orig-dir", originals], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "@@" not in proc.stdout
    assert sorted(p.name for p in tmp_path.rglob("*") if "replaced" in p.parts) == []


def test_sync_dry_run_reports_planned_renames(tmp_path):
    processed, originals, export = _sync_layout(tmp_path)
    before = export.read_bytes()
    proc = run_script("sync_exif_and_rename.sh", [processed, "--orig-dir", originals, "-n"], cwd=tmp_path,
                      env={"PHOTOSHELL_PROGRESS": "1", "PHOTOSHELL_RUN_DIR": str(tmp_path / "run")})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert [r["to"] for r in _renames(proc.stdout)] == [str(processed / "DSCF0001.jpg")]
    assert export.read_bytes() == before and not (tmp_path / "run").exists()


def test_gap_fill_files_from_tags_only_listed(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg", {"DateTimeOriginal": "2024:04:30 07:00:00", "GPSLatitude": "38.77",
                                 "GPSLatitudeRef": "N", "GPSLongitude": "75.14", "GPSLongitudeRef": "W"})
    b = make_jpeg(photos / "b.jpg", {"DateTimeOriginal": "2024:04:30 07:10:00"})
    c = make_jpeg(photos / "c.jpg", {"DateTimeOriginal": "2024:04:30 07:20:00"})
    (photos / "pick.txt").write_text("b.jpg\n")
    proc = run_script("gps_gap_fill.sh", ["--files-from", photos / "pick.txt"], cwd=photos)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(b, "GPSLatitude", numeric=True) == "38.77"
    assert read_tag(c, "GPSLatitude") == ""
    (photos / "pick2.txt").write_text("c.jpg\nmissing.jpg\n")
    proc = run_script("gps_gap_fill.sh", ["--files-from", photos / "pick2.txt"], cwd=photos)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert read_tag(c, "GPSLatitude", numeric=True) == "38.77"
