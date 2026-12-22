"""gps_gap_fill.sh: dry run anywhere on the command line, optional folder argument."""

from script_helpers import make_jpeg, needs_tools, read_tag, run_script

pytestmark = needs_tools("convert", "exiftool")


def _pair(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg", {"DateTimeOriginal": "2024:04:30 07:00:00", "GPSLatitude": "38.77",
                                 "GPSLatitudeRef": "N", "GPSLongitude": "75.14", "GPSLongitudeRef": "W"})
    target = make_jpeg(photos / "b.jpg", {"DateTimeOriginal": "2024:04:30 07:10:00"})
    return photos, target


def test_gap_fill_dry_run_flag_anywhere(tmp_path):
    photos, target = _pair(tmp_path)
    proc = run_script("gps_gap_fill.sh", [photos, "-n"], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "b.jpg" in proc.stdout
    assert read_tag(target, "GPSLatitude", numeric=True) == ""


def test_gap_fill_folder_argument(tmp_path):
    photos, target = _pair(tmp_path)
    proc = run_script("gps_gap_fill.sh", [photos], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert abs(float(read_tag(target, "GPSLatitude", numeric=True)) - 38.77) < 1e-6
    assert abs(float(read_tag(target, "GPSLongitude", numeric=True)) + 75.14) < 1e-6


def test_gap_fill_rejects_recursive(tmp_path):
    photos, _ = _pair(tmp_path)
    proc = run_script("gps_gap_fill.sh", [photos, "-r"], cwd=tmp_path)
    assert proc.returncode == 1
    assert "not supported" in proc.stderr


def test_gap_fill_progress_lines(tmp_path):
    photos, _ = _pair(tmp_path)
    proc = run_script("gps_gap_fill.sh", [photos], cwd=tmp_path, env={"PHOTOSHELL_PROGRESS": "1"})
    assert [l for l in proc.stdout.splitlines() if l.startswith("@@progress")] == [
        '@@progress {"i":1,"n":2,"file":"a.jpg"}', '@@progress {"i":2,"n":2,"file":"b.jpg"}']
