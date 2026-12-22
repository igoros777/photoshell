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


# ---- Existing Latin-1 IPTC (written by 1.7.0 or other tools) must survive ----

LATIN1 = {"IPTC:CopyrightNotice": "© 2025 Zoë Müller", "IPTC:By-line": "Zoë Müller"}


def _latin1_jpeg(path, extra=None):
    from script_helpers import write_tags_latin1
    jpg = make_jpeg(path)
    write_tags_latin1(jpg, dict(LATIN1, **(extra or {})))
    assert read_tag(jpg, "IPTC:CopyrightNotice") == "© 2025 Zoë Müller"
    return jpg


def _assert_latin1_intact(jpg):
    assert read_tag(jpg, "IPTC:CopyrightNotice") == "© 2025 Zoë Müller"
    assert read_tag(jpg, "IPTC:By-line") == "Zoë Müller"
    assert read_tag(jpg, "IPTC:CodedCharacterSet") == "UTF8"


def test_copyright_keeps_existing_latin1_text(tmp_path):
    jpg = _latin1_jpeg(tmp_path / "photos" / "a.jpg")
    proc = run_script("metadata_copyright.sh", ["--credit", "Полевая съёмка"], cwd=jpg.parent)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    _assert_latin1_intact(jpg)
    assert read_tag(jpg, "IPTC:Credit") == "Полевая съёмка"


def test_replace_keeps_existing_latin1_text(tmp_path):
    jpg = _latin1_jpeg(tmp_path / "photos" / "a.jpg", {"IPTC:Caption-Abstract": "Sunset at the café"})
    proc = run_script("metadata_replace.sh", ["-s", "Sunset", "-R", "Закат", "-F", "Caption-Abstract"],
                      cwd=jpg.parent)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    _assert_latin1_intact(jpg)
    assert read_tag(jpg, "Caption-Abstract") == "Закат at the café"


def test_replace_keyword_in_latin1_file(tmp_path):
    jpg = _latin1_jpeg(tmp_path / "photos" / "a.jpg")
    subprocess_run = __import__("subprocess").run
    subprocess_run(["exiftool", "-q", "-overwrite_original", "-IPTC:Keywords=café",
                    "-IPTC:Keywords=sunset", str(jpg)], check=True)
    proc = run_script("metadata_replace.sh", ["-s", "sunset", "-R", "закат", "-F", "Keywords"],
                      cwd=jpg.parent)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    _assert_latin1_intact(jpg)
    assert read_tag(jpg, "Keywords") == "café, закат"


# ---- Phase 0.5: shared discovery, --files-from, progress ----

def _two_photos(tmp_path, tags=None):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg", tags)
    b = make_jpeg(photos / "b.jpg", tags)
    listing = photos / "selection.txt"
    listing.write_text("b.jpg\n")
    return photos, a, b, listing


def test_copyright_files_from_only_listed(tmp_path):
    photos, a, b, listing = _two_photos(tmp_path)
    proc = run_script("metadata_copyright.sh", ["-a", "Igor", "--files-from", listing], cwd=photos)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(b, "IPTC:By-line") == "Igor"
    assert read_tag(a, "IPTC:By-line") == ""


def test_replace_files_from_only_listed(tmp_path):
    photos, a, b, listing = _two_photos(tmp_path, {"Caption-Abstract": "Sunset"})
    proc = run_script("metadata_replace.sh", ["-s", "Sunset", "-R", "Dusk", "-F", "Caption-Abstract",
                                              "--files-from", listing], cwd=photos)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(b, "Caption-Abstract") == "Dusk"
    assert read_tag(a, "Caption-Abstract") == "Sunset"


def test_scrub_files_from_only_listed(tmp_path):
    photos, a, b, listing = _two_photos(tmp_path, {"Keywords": "secret"})
    proc = run_script("scrub_selected_metadata.sh", ["--iptc", "Keywords", "--files-from", listing],
                      cwd=photos)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(b, "Keywords") == ""
    assert read_tag(a, "Keywords") == "secret"


def test_writers_progress_lines(tmp_path):
    photos, _, _, _ = _two_photos(tmp_path)
    proc = run_script("metadata_copyright.sh", ["-a", "Igor"], cwd=photos,
                      env={"PHOTOSHELL_PROGRESS": "1"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = [l for l in proc.stdout.splitlines() if l.startswith("@@progress ")]
    assert lines == ['@@progress {"i":1,"n":2,"file":"a.jpg"}', '@@progress {"i":2,"n":2,"file":"b.jpg"}']
    assert "@@progress" not in run_script("metadata_copyright.sh", ["-a", "Igor"], cwd=photos).stdout


def test_copyright_missing_listed_file_exit_3(tmp_path):
    photos, a, b, listing = _two_photos(tmp_path)
    listing.write_text("b.jpg\nmissing.jpg\n")
    proc = run_script("metadata_copyright.sh", ["-a", "Igor", "--files-from", listing], cwd=photos)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "listed file not found: missing.jpg" in proc.stderr
    assert read_tag(b, "IPTC:By-line") == "Igor"


def test_writers_accept_no_recursive(tmp_path):
    photos, a, _, _ = _two_photos(tmp_path)
    sub = make_jpeg(photos / "sub" / "c.jpg")
    proc = run_script("metadata_copyright.sh", ["-a", "Igor", "-r", "--no-recursive"], cwd=photos)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(a, "IPTC:By-line") == "Igor" and read_tag(sub, "IPTC:By-line") == ""


def test_scrub_failure_counts_and_continues(tmp_path):
    photos, a, b, _ = _two_photos(tmp_path, {"Keywords": "secret"})
    (photos / "0bad.jpg").write_bytes(b"not a jpeg")
    proc = run_script("scrub_selected_metadata.sh", ["--iptc", "Keywords"], cwd=photos)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert read_tag(a, "Keywords") == "" and read_tag(b, "Keywords") == ""


def test_catalog_names_unreadable_file(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    (photos / "empty.jpg").write_bytes(b"")
    proc = run_script("catalog_build.sh", ["-m", "build", photos], cwd=photos)
    assert proc.returncode == 3
    assert "empty.jpg" in proc.stdout + proc.stderr


def test_catalog_leaves_no_temp_file(tmp_path):
    import os
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    tmp = tmp_path / "t"
    tmp.mkdir()
    proc = run_script("catalog_build.sh", ["-m", "build", photos], cwd=photos, env={"TMPDIR": str(tmp)})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert os.listdir(tmp) == []
