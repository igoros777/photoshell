"""Scripts leave a shoot's reference originals alone when the web UI asks
(PHOTOSHELL_SKIP_ORIGINALS=1); on the command line they behave as before."""

import hashlib

import pytest

from script_helpers import make_jpeg, needs_tools, read_tag, run_script
from test_script_annotate import _install_ollama_stub

pytestmark = needs_tools("convert", "exiftool")

SKIP = {"PHOTOSHELL_SKIP_ORIGINALS": "1"}


@pytest.fixture
def shoot(tmp_path):
    root = tmp_path / "2026-10-10 Winterthur"
    make_jpeg(root / "originals" / "photo_cameras" / "Z9" / "photos" / "jpg" / "DSC_0001.JPG",
              {"Model": "NIKON Z 9", "DateTimeOriginal": "2026:10:10 10:00:00"})
    make_jpeg(root / "processed" / "photos" / "exports" / "full" / "DSC_0001.jpg")
    return root


def _md5(path):
    return hashlib.md5(path.read_bytes()).hexdigest()


def _original(shoot):
    return shoot / "originals" / "photo_cameras" / "Z9" / "photos" / "jpg" / "DSC_0001.JPG"


def _export(shoot):
    return shoot / "processed" / "photos" / "exports" / "full" / "DSC_0001.jpg"


def test_copyright_recursive_skips_originals_with_env(shoot):
    before = _md5(_original(shoot))
    proc = run_script("metadata_copyright.sh", ["-a", "Jane Doe", "-r", shoot], cwd=shoot, env=SKIP)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _md5(_original(shoot)) == before and read_tag(_export(shoot), "EXIF:Artist") == "Jane Doe"
    proc = run_script("metadata_copyright.sh", ["-a", "Jane Doe", "-r", shoot], cwd=shoot)     # command line: as today
    assert proc.returncode == 0 and read_tag(_original(shoot), "EXIF:Artist") == "Jane Doe"


def test_annotate_recursive_skips_originals_with_env(shoot, tmp_path):
    before = _md5(_original(shoot))
    bin_dir = _install_ollama_stub(tmp_path / "bin")
    proc = run_script("annotate_photos_with_ollama.sh", ["--headline", "--recursive", shoot], cwd=shoot,
                      stub_dir=bin_dir, env=dict(SKIP, OLLAMA_REPLY="A headline"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _md5(_original(shoot)) == before and read_tag(_export(shoot), "IPTC:Headline") == "A headline"


def test_scrub_recursive_skips_originals_with_env(shoot):
    before = _md5(_original(shoot))
    proc = run_script("scrub_selected_metadata.sh", ["--exif", "Model", "-r", shoot], cwd=shoot, env=SKIP)
    assert proc.returncode in (0, 3), proc.stdout + proc.stderr
    assert _md5(_original(shoot)) == before


def test_contact_sheet_recursive_skips_originals_with_env(shoot, tmp_path):
    out = tmp_path / "sheet.jpg"
    proc = run_script("contact_sheet.sh", ["-r", "-s", shoot, "-o", out], cwd=shoot, env=SKIP)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "DSC_0001.JPG" not in proc.stdout and "[1/1] DSC_0001.jpg" in proc.stdout


def test_sync_still_reads_originals_with_env(shoot):
    before = _md5(_original(shoot))
    full = _export(shoot).parent
    proc = run_script("sync_exif_and_rename.sh", [full], cwd=full, env=SKIP)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(_export(shoot), "EXIF:Model") == "NIKON Z 9"                  # EXIF came from the original
    assert _md5(_original(shoot)) == before


@pytest.mark.parametrize("shoot_name", ["[Client] Wedding", "Best * of ? 2026", "back\\slash"])
def test_recursive_run_skips_originals_under_glob_like_names(tmp_path, shoot_name):
    lib = tmp_path / "lib"
    original = make_jpeg(lib / shoot_name / "originals" / "z9" / "a.jpg", {"Model": "NIKON Z 9"})
    export = make_jpeg(lib / shoot_name / "processed" / "full" / "a.jpg")
    before = _md5(original)
    proc = run_script("metadata_copyright.sh", ["-a", "Jane Doe", "-r", lib], cwd=lib, env=SKIP)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _md5(original) == before and read_tag(export, "EXIF:Artist") == "Jane Doe"


@pytest.mark.parametrize("names", [("Originals", "Processed"), ("ORIGINALS", "processed")])
def test_mixed_case_originals_on_a_case_insensitive_volume(tmp_path, names, monkeypatch):
    # (tmp_path is case-sensitive: the rule must not hide them here; /mnt/c is case-insensitive)
    orig, proc_name = names
    shoot = tmp_path / "s"
    original = make_jpeg(shoot / orig / "a.jpg")
    make_jpeg(shoot / proc_name / "b.jpg")
    before = _md5(original)
    proc = run_script("metadata_copyright.sh", ["-a", "Jane Doe", "-r", shoot], cwd=shoot, env=SKIP)
    assert proc.returncode == 0
    assert _md5(original) != before                   # case-sensitive disk: exact names only, as the spec says


def test_case_insensitive_mode_prunes_either_spelling(tmp_path):
    # the server passes "ci" for a case-insensitive volume (/mnt/c): Originals beside Processed counts
    shoot = tmp_path / "s"
    original = make_jpeg(shoot / "Originals" / "a.jpg")
    export = make_jpeg(shoot / "Processed" / "b.jpg")
    before = _md5(original)
    proc = run_script("metadata_copyright.sh", ["-a", "Jane Doe", "-r", shoot], cwd=shoot,
                      env={"PHOTOSHELL_SKIP_ORIGINALS": "ci"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _md5(original) == before and read_tag(export, "EXIF:Artist") == "Jane Doe"


def test_prune_does_not_walk_into_originals(tmp_path, shoot):
    # a find stub logs each call's arguments, then runs the real find
    bin_dir = tmp_path / "bin"
    log = tmp_path / "find.log"
    from script_helpers import write_stub
    import shutil
    write_stub(bin_dir, "find", 'printf "%%s\\n" "$*" >> "%s"; exec %s "$@"' % (log, shutil.which("find")))
    from test_common_lib import run_probe
    for mode, match in (("1", "-name"), ("ci", "-iname")):
        log.write_text("")
        proc = run_probe(tmp_path, 'mapfile -d "" -t a < <(ps_originals_prune_args "$1"); printf "%s\\n" "${a[@]}"',
                         env={"PHOTOSHELL_SKIP_ORIGINALS": mode, "PATH": "%s:%s" % (bin_dir, __import__("os").environ["PATH"])},
                         args=[shoot])
        assert proc.returncode == 0, proc.stderr
        assert "-prune" in proc.stdout and "originals" in proc.stdout
        scans = [line for line in log.read_text().splitlines() if "%s originals" % match in line]
        assert scans, log.read_text()
        tail = scans[0].split("%s originals" % match, 1)[1]
        assert "-prune" in tail, scans[0]
