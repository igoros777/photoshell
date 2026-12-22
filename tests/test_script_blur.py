"""detect_blurry_photos.sh: real scores, bounded memory, unscorable files fail."""

import os
import subprocess

from script_helpers import needs_tools, run_script

pytestmark = needs_tools("convert", "exiftool")


def _scored(analyzed_dir):
    """Map original file name -> integer score from '<score>_<name>' copies."""
    scores = {}
    for name in os.listdir(analyzed_dir):
        score, _, original = name.partition("_")
        scores[original] = int(score)
    return scores


def _make_pair(photo_dir):
    photo_dir.mkdir()
    sharp = photo_dir / "sharp.jpg"
    subprocess.run(["convert", "-size", "800x600", "pattern:checkerboard", str(sharp)], check=True)
    subprocess.run(["convert", str(sharp), "-blur", "0x6", str(photo_dir / "blurry.jpg")], check=True)


def test_blur_scores_are_real_and_ordered(tmp_path):
    photos = tmp_path / "photos"
    _make_pair(photos)
    proc = run_script("detect_blurry_photos.sh", ["-i", photos, "-m", "analyze", "-j", "2"], cwd=photos)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    scores = _scored(photos / "analyzed")
    assert set(scores) == {"sharp.jpg", "blurry.jpg"}
    assert scores["blurry.jpg"] > 0
    assert scores["sharp.jpg"] > scores["blurry.jpg"]


def test_blur_unreadable_file_is_failure(tmp_path):
    photos = tmp_path / "photos"
    _make_pair(photos)
    (photos / "bad.jpg").write_bytes(os.urandom(4096))
    proc = run_script("detect_blurry_photos.sh", ["-i", photos, "-m", "analyze", "-j", "2"], cwd=photos)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 3, out
    assert "FAIL  bad.jpg" in out
    assert "bad.jpg" not in _scored(photos / "analyzed")
    assert "sharp.jpg" in _scored(photos / "analyzed")


def test_blur_select_mode_skips_unscorable(tmp_path):
    photos = tmp_path / "photos"
    _make_pair(photos)
    (photos / "bad.jpg").write_bytes(os.urandom(4096))
    proc = run_script("detect_blurry_photos.sh", ["-i", photos, "-m", "select", "-j", "2"], cwd=photos)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 3, out
    selected = os.listdir(photos / "selected")
    assert selected and not any("bad.jpg" in s for s in selected)


def test_blur_scores_fit_the_per_worker_memory_budget(tmp_path):
    """Each worker must score correctly inside the 768 MB the worker count
    assumes. ImageMagick's default one-thread-per-core allocation needs far
    more and, when capped, prints wrong scores instead of failing."""
    from script_helpers import SCRIPTS
    scores = {}
    for label, limit in (("free", ""), ("capped", "ulimit -v 786432; ")):
        photos = tmp_path / label
        _make_pair(photos)
        cmd = '%sexec bash "$0" -i "$1" -m analyze -j 1' % limit
        proc = subprocess.run(["bash", "-c", cmd, str(SCRIPTS / "detect_blurry_photos.sh"),
                               str(photos)], cwd=photos, capture_output=True, text=True, timeout=120)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        scores[label] = _scored(photos / "analyzed")
    assert scores["capped"] == scores["free"]


def test_blur_counts_each_bad_file_once(tmp_path):
    photos = tmp_path / "photos"
    _make_pair(photos)
    (photos / "bad.jpg").write_bytes(os.urandom(4096))
    proc = run_script("detect_blurry_photos.sh", ["-i", photos, "-m", "all", "-j", "2"], cwd=photos)
    assert proc.returncode == 3
    assert "Done. 1 image(s) could not be scored." in proc.stdout


def test_blur_reports_progress(tmp_path):
    import json
    photos = tmp_path / "photos"
    _make_pair(photos)
    proc = run_script("detect_blurry_photos.sh", ["-i", photos, "-m", "analyze", "-j", "2"], cwd=photos,
                      env={"PHOTOSHELL_PROGRESS": "1"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = [json.loads(l[len("@@progress "):]) for l in proc.stdout.splitlines()
             if l.startswith("@@progress ")]
    assert lines and lines[-1]["i"] == 2 and lines[-1]["n"] == 2
    assert "@@progress" not in run_script("detect_blurry_photos.sh", ["-i", photos, "-m", "analyze",
                                                                      "-j", "2"], cwd=photos).stdout
