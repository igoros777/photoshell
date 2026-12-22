"""-n/--dry-run and --files-from on Sync, Blur, Contact Sheet, Search and Stock Compliance."""

import json
import os
import subprocess

from script_helpers import make_jpeg, needs_tools, read_tag, run_script

pytestmark = needs_tools("convert", "exiftool")


def _sync_layout(tmp_path):
    processed = tmp_path / "processed"
    originals = tmp_path / "originals"
    for stem in ("DSCF0001", "DSCF0002"):
        make_jpeg(processed / ("%s-Edit.jpg" % stem), {"Artist": "Editor"})
        make_jpeg(originals / ("%s.jpg" % stem), {"Model": "X-T3"})
    return processed, originals


def test_sync_n_and_files_from(tmp_path):
    processed, originals = _sync_layout(tmp_path)
    proc = run_script("sync_exif_and_rename.sh", [processed, "--orig-dir", originals, "-n"], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert sorted(os.listdir(processed)) == ["DSCF0001-Edit.jpg", "DSCF0002-Edit.jpg"]
    (tmp_path / "pick.txt").write_text(str(processed / "DSCF0002-Edit.jpg") + "\n")
    proc = run_script("sync_exif_and_rename.sh", [processed, "--orig-dir", originals,
                                                  "--files-from", tmp_path / "pick.txt"], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert sorted(os.listdir(processed)) == ["DSCF0001-Edit.jpg", "DSCF0002.jpg"]
    assert read_tag(processed / "DSCF0002.jpg", "Model") == "X-T3"


def test_blur_files_from_scores_only_listed(tmp_path):
    photos = tmp_path / "photos"
    photos.mkdir()
    subprocess.run(["convert", "-size", "400x300", "pattern:checkerboard", str(photos / "sharp.jpg")], check=True)
    subprocess.run(["convert", str(photos / "sharp.jpg"), "-blur", "0x6", str(photos / "blurry.jpg")], check=True)
    (photos / "pick.txt").write_text("sharp.jpg\n")
    proc = run_script("detect_blurry_photos.sh", ["-i", photos, "-m", "analyze", "-j", "1",
                                                  "--files-from", photos / "pick.txt"], cwd=photos)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert [n.split("_", 1)[1] for n in os.listdir(photos / "analyzed")] == ["sharp.jpg"]


def test_contact_sheet_n_is_dry_run(tmp_path):
    photos = tmp_path / "photos"
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        make_jpeg(photos / name)
    proc = run_script("contact_sheet.sh", ["-s", photos, "-o", tmp_path / "sheet.jpg", "-n"], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not (tmp_path / "sheet.jpg").exists()
    assert "PLAN sheet: %s (3 images)" % (tmp_path / "sheet.jpg") in proc.stdout


def test_contact_sheet_files_from(tmp_path):
    photos = tmp_path / "photos"
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        make_jpeg(photos / name)
    (photos / "pick.txt").write_text("a.jpg\nc.jpg\n")
    proc = run_script("contact_sheet.sh", ["-s", photos, "-o", tmp_path / "sheet.jpg", "-n",
                                           "--files-from", photos / "pick.txt"], cwd=tmp_path)
    assert "(2 images)" in proc.stdout, proc.stdout + proc.stderr


def test_search_n_lists_copies_without_copying(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg", {"Caption-Abstract": "sunset at sea"})
    make_jpeg(photos / "b.jpg")
    out = tmp_path / "out"
    proc = run_script("search_exif_iptc.sh", ["-q", "sunset", "-c", out, "-n", photos], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not out.exists() or os.listdir(out) == []
    assert "PLAN copy" in proc.stdout and "a.jpg" in proc.stdout


def test_stock_compliance_files_from(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    make_jpeg(photos / "b.jpg")
    (photos / "pick.txt").write_text("b.jpg\n")
    proc = run_script("stock_compliance.sh", ["--files-from", photos / "pick.txt", photos], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    results = json.loads((photos / ".photoshell" / "stock_compliance_results.json").read_text())
    assert results["files_checked"] == 1


# ---- Final review fixes ----

import re  # noqa: E402

import pytest  # noqa: E402

from script_helpers import SCRIPTS  # noqa: E402

HELP_SCRIPTS = sorted(p.name for p in SCRIPTS.glob("*.sh")
                      if p.name not in ("photofolders.config.sh",))


@pytest.mark.parametrize("name", HELP_SCRIPTS)
def test_help_text_uses_n_only_for_dry_run(tmp_path, name):
    proc = run_script(name, ["-h"], cwd=tmp_path, timeout=20)
    text = proc.stdout + proc.stderr
    assert not re.search(r"-n,?\s+--no-recursive", text), name
    for line in text.splitlines():
        if re.match(r"\s*-n,", line):
            assert "dry" in line.lower(), (name, line)
        if name == "search_exif_iptc.sh" and "search_exif_iptc.sh" in line and re.search(r"\s-n\s", line):
            assert "--copy-to" in line, line


def test_search_n_without_copy_to_announces_dry_run(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg", {"Caption-Abstract": "zebra"})
    proc = run_script("search_exif_iptc.sh", ["-q", "zebra", "-n", photos], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Dry run (-n): nothing is copied" in proc.stdout
    assert "--no-recursive" in proc.stdout


def _missing_list(photos):
    make_jpeg(photos / "a.jpg")
    listing = photos / "pick.txt"
    listing.write_text("a.jpg\nmissing.jpg\n")
    return listing


def test_contact_sheet_missing_listed_file_exit_3(tmp_path):
    photos = tmp_path / "photos"
    listing = _missing_list(photos)
    proc = run_script("contact_sheet.sh", ["-s", photos, "-o", tmp_path / "cs.jpg", "--files-from", listing],
                      cwd=tmp_path)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    proc = run_script("contact_sheet.sh", ["-s", photos, "-o", tmp_path / "cs2.jpg", "-n",
                                           "--files-from", listing], cwd=tmp_path)
    assert proc.returncode == 3, proc.stdout + proc.stderr


def test_scrub_dry_run_missing_listed_file_exit_3(tmp_path):
    photos = tmp_path / "photos"
    listing = _missing_list(photos)
    proc = run_script("scrub_selected_metadata.sh", ["-n", "--files-from", listing], cwd=photos)
    assert proc.returncode == 3, proc.stdout + proc.stderr


def test_stock_compliance_only_missing_listed_file_exit_3(tmp_path):
    photos = tmp_path / "photos"
    photos.mkdir()
    listing = photos / "pick.txt"
    listing.write_text("missing.jpg\n")
    proc = run_script("stock_compliance.sh", ["--files-from", listing, photos], cwd=tmp_path)
    assert proc.returncode == 3, proc.stdout + proc.stderr
