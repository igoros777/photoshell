"""Phase 0.5 deferred minors: progress everywhere, NUL-safe discovery, portable lib sourcing."""

import json
import os
import shutil

import pytest

from script_helpers import SCRIPTS, make_jpeg, needs_tools, read_tag, run_script, write_stub
from test_script_annotate import _install_ollama_stub

pytestmark = needs_tools("convert", "exiftool")
PROG = {"PHOTOSHELL_PROGRESS": "1", "GEOCODIO_API_KEY": ""}


def _progress(stdout):
    p = "@@progress "
    return [json.loads(l[len(p):]) for l in stdout.splitlines() if l.startswith(p)]


def _two_photos(folder, extra=None):
    for i, name in enumerate(("a.jpg", "b.jpg")):
        make_jpeg(folder / name, dict({"DateTimeOriginal": "2024:04:30 07:0%d:00" % i, "Model": "X-T3",
                                       "IPTC:Caption-Abstract": "Sunrise at the beach"}, **(extra or {})))
    return folder


def _run_geo(tmp_path):
    photos = _two_photos(tmp_path / "photos")
    return run_script("geo_rename_photos.sh", [], cwd=photos, env=PROG)


def _run_sync(tmp_path):
    processed, originals = tmp_path / "processed", tmp_path / "originals"
    for stem in ("DSCF0001", "DSCF0002"):
        make_jpeg(processed / (stem + "-Edit.jpg"))
        make_jpeg(originals / (stem + ".jpg"), {"Model": "X-T3"})
    return run_script("sync_exif_and_rename.sh", [processed, "--orig-dir", originals], cwd=tmp_path, env=PROG)


def _run_contact(tmp_path):
    photos = _two_photos(tmp_path / "photos")
    return run_script("contact_sheet.sh", ["-s", photos, "-o", tmp_path / "sheet.jpg"], cwd=tmp_path, env=PROG)


def _run_consistency(tmp_path):
    photos = _two_photos(tmp_path / "photos")
    # Consistency needs three captions; progress still counts the photos sent
    make_jpeg(photos / "c.jpg", {"IPTC:Caption-Abstract": "Sunrise at the beach"})
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "ollama", 'case "$1" in list) exit 0 ;; run) cat >/dev/null; echo "[]" ;; esac')
    return run_script("metadata_consistency.sh", [photos], cwd=tmp_path, env=PROG, stub_dir=bin_dir)


def _run_stock(tmp_path):
    photos = _two_photos(tmp_path / "photos")
    return run_script("stock_compliance.sh", [photos], cwd=tmp_path, env=PROG)


def _run_catalog(tmp_path):
    photos = _two_photos(tmp_path / "photos")
    return run_script("catalog_build.sh", ["-d", tmp_path / "cat.db", photos], cwd=tmp_path, env=PROG)


@needs_tools("sqlite3", "montage")
@pytest.mark.parametrize("runner", [_run_geo, _run_sync, _run_contact, _run_consistency, _run_stock, _run_catalog],
                         ids=["geo_rename", "sync", "contact_sheet", "consistency", "stock", "catalog"])
def test_progress_lines_in_remaining_scripts(tmp_path, runner):
    proc = runner(tmp_path)
    assert proc.returncode in (0, 3), proc.stdout + proc.stderr
    # The UI reads stdout and stderr together (Catalog reports on stderr)
    lines = _progress(proc.stdout + "\n" + proc.stderr)
    assert lines, proc.stdout + proc.stderr
    expected = 3 if runner is _run_consistency else 2
    assert lines[-1]["i"] == lines[-1]["n"] == expected


def test_no_progress_lines_on_command_line(tmp_path):
    photos = _two_photos(tmp_path / "photos")
    proc = run_script("stock_compliance.sh", [photos], cwd=tmp_path, env={"GEOCODIO_API_KEY": ""})
    assert "@@progress" not in proc.stdout


def test_blur_handles_newline_names(tmp_path):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg", {"DateTimeOriginal": "2024:04:30 07:00:00"}, size="320x240")
    shutil.copy(a, photos / "odd\nname.jpg")
    proc = run_script("detect_blurry_photos.sh", ["-i", photos, "-m", "analyze", "-j", "2"], cwd=photos)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    assert "Images found: 2" in out and "FAIL" not in out


def test_sync_handles_newline_names(tmp_path):
    processed, originals = tmp_path / "processed", tmp_path / "originals"
    make_jpeg(processed / "odd\nname-Edit.jpg")
    make_jpeg(originals / "odd\nname.jpg", {"Model": "X-T3"})
    proc = run_script("sync_exif_and_rename.sh", [processed, "--orig-dir", originals], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    synced = processed / "odd\nname.jpg"
    assert synced.exists() and read_tag(synced, "Model") == "X-T3"


def test_annotate_dry_run_says_planned(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    bin_dir = _install_ollama_stub(tmp_path / "bin")
    proc = run_script("annotate_photos_with_ollama.sh", ["--headline", "-n"], cwd=photos, stub_dir=bin_dir)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Done. planned=1" in proc.stdout and "ok=" not in proc.stdout


def test_search_checks_environment(tmp_path):
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "date", 'for a in "$@"; do [[ "$a" == -d ]] && { echo "date: illegal option -- d" >&2; exit 1; }; done; exec /bin/date "$@"')
    proc = run_script("search_exif_iptc.sh", ["-q", "x", tmp_path], cwd=tmp_path, stub_dir=bin_dir)
    assert proc.returncode == 1
    assert "brew install bash coreutils gawk" in proc.stderr


def test_scripts_found_through_symlink_without_readlink_f(tmp_path):
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "readlink", 'for a in "$@"; do [[ "$a" == -f ]] && { echo "readlink: illegal option -- f" >&2; exit 1; }; done; exec /usr/bin/readlink "$@"')
    link_dir = tmp_path / "links"
    link_dir.mkdir()
    for name in ("metadata_copyright.sh", "search_exif_iptc.sh", "catalog_build.sh"):
        (link_dir / name).symlink_to(SCRIPTS / name)
        proc = run_script(str(link_dir / name), ["-h"], cwd=tmp_path, stub_dir=bin_dir)
        assert proc.returncode == 0, (name, proc.stdout + proc.stderr)
        assert "Usage" in proc.stdout or "usage" in proc.stdout.lower(), name


def test_blur_final_progress_once(tmp_path):
    photos = tmp_path / "photos"
    for i, color in enumerate(("gray", "white")):
        make_jpeg(photos / ("p%d.jpg" % i), {"DateTimeOriginal": "2024:04:30 07:00:0%d" % i}, size="320x240",
                  color=color)
    proc = run_script("detect_blurry_photos.sh", ["-i", photos, "-m", "analyze", "-j", "2"], cwd=photos, env=PROG)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    finals = [p for p in _progress(proc.stdout) if p["i"] == p["n"] == 2]
    assert len(finals) == 1, _progress(proc.stdout)


def test_copyright_list_entry_with_leading_dash(tmp_path):
    photos = tmp_path / "photos"
    odd = make_jpeg(photos / "-n.jpg")
    (photos / "pick.txt").write_text("-n.jpg\n")
    proc = run_script("metadata_copyright.sh", ["-a", "Jane", "--files-from", photos / "pick.txt", photos],
                      cwd=photos)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(odd, "EXIF:Artist") == "Jane"


def test_blur_parallel_workers_keep_records_whole(tmp_path):
    # Many names with line breaks and 8 workers: records must never interleave
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg", {"DateTimeOriginal": "2024:04:30 07:00:00"}, size="320x240")
    for i in range(24):
        shutil.copy(a, photos / ("odd %02d\nname.jpg" % i))
    proc = run_script("detect_blurry_photos.sh", ["-i", photos, "-m", "analyze", "-j", "8"], cwd=photos, timeout=180)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    assert "cannot stat" not in out and "FAIL" not in out
    assert len(list((photos / "analyzed").iterdir())) == 25
