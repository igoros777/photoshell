"""Remaining metadata writers: UTF-8 IPTC, honest exit codes, resilient catalog batches."""

import shutil
import sqlite3

from script_helpers import make_jpeg, needs_tools, read_tag, run_script, write_stub

pytestmark = needs_tools("convert", "exiftool", "python3")

# Fails any exiftool call that writes (has -overwrite_original), passes reads.
EXIFTOOL_NO_WRITES = r'''
for a in "$@"; do [[ "$a" == -overwrite_original ]] && exit 1; done
exec "$REAL_EXIFTOOL" "$@"
'''


def _failing_writes(tmp_path):
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "exiftool", EXIFTOOL_NO_WRITES)
    return bin_dir, {"REAL_EXIFTOOL": shutil.which("exiftool")}


def test_copyright_utf8_author(tmp_path):
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg")
    proc = run_script("metadata_copyright.sh", ["-a", "Игорь Оселедко"], cwd=photos)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(jpg, "IPTC:By-line") == "Игорь Оселедко"
    assert read_tag(jpg, "IPTC:CodedCharacterSet") == "UTF8"


def test_copyright_write_failure_exit_3(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    bin_dir, env = _failing_writes(tmp_path)
    proc = run_script("metadata_copyright.sh", ["-a", "Igor"], cwd=photos, stub_dir=bin_dir, env=env)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "1 failed" in proc.stdout


def test_replace_utf8_replacement(tmp_path):
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg", {"Caption-Abstract": "Sunset over Plovdiv"})
    proc = run_script("metadata_replace.sh", ["-s", "Sunset", "-R", "Закат", "-F", "Caption-Abstract"],
                      cwd=photos)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(jpg, "Caption-Abstract") == "Закат over Plovdiv"


def test_replace_write_failure_exit_3(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg", {"Caption-Abstract": "Sunset over Plovdiv"})
    bin_dir, env = _failing_writes(tmp_path)
    proc = run_script("metadata_replace.sh", ["-s", "Sunset", "-R", "Dusk", "-F", "Caption-Abstract"],
                      cwd=photos, stub_dir=bin_dir, env=env)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "FAIL" in proc.stdout


def test_catalog_batch_survives_one_bad_file(tmp_path):
    photos = tmp_path / "photos"
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        make_jpeg(photos / name, {"Model": "X-T3"})
    (photos / "empty.jpg").write_bytes(b"")
    proc = run_script("catalog_build.sh", ["-m", "build", photos], cwd=photos)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    db = sqlite3.connect(str(photos / ".photoshell" / "catalog.db"))
    names = sorted(r[0] for r in db.execute("SELECT file_name FROM photos"))
    assert names == ["a.jpg", "b.jpg", "c.jpg"]
