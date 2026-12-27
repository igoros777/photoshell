"""Protect RAW originals, every batch step: on a protected NEF the camera file's bytes never change; what
the step does goes to the NEF's sidecar (develop settings kept) or to a marker; an older-shoot NEF without a
sidecar is refused before the step's first write; Summary skips the EXIF fields a sidecar can't hold; Scrub
refuses; Geo Rename renames the NEF and its sidecar together and records the old name in the sidecar."""

import hashlib
import importlib.util
import json
import subprocess

import pytest

from script_helpers import SCRIPTS, make_jpeg, make_nef, needs_tools, read_tag, run_script, write_stub
from test_geonames import geonames, make_source

pytestmark = needs_tools("convert", "exiftool", "jq", "python3")

Z9 = {"Make": "NIKON CORPORATION", "Model": "NIKON Z 9", "DateTimeOriginal": "2024:04:30 07:00:00"}
PROTECT = {"PHOTOSHELL_RAW_PROTECT": "1"}


def _rp():
    spec = importlib.util.spec_from_file_location("rp_steps", SCRIPTS / "lib" / "raw_protect.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _xmp(path, *assignments):
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-n"] + list(assignments) + [str(path)], check=True)


def _env(tmp_path, **extra):
    scratch = tmp_path / "tmp"
    scratch.mkdir(exist_ok=True)
    return dict(PROTECT, TMPDIR=str(scratch), PHOTOSHELL_PROGRESS="1", **extra)


@pytest.fixture
def shoot(tmp_path):
    """A NEF with its own caption and headline, and a sidecar with develop settings."""
    folder = tmp_path / "raw"
    nef = make_nef(folder / "DSC_0001.NEF", dict(Z9, **{"IPTC:Caption-Abstract": "Old Town square",
                                                          "IPTC:Headline": "Old Town"}))
    _xmp(folder / "DSC_0001.xmp", "-XMP-crs:Exposure2012=0.5", "-XMP-xmp:Rating=2")
    return folder, nef, _sha(nef)


@pytest.fixture
def places(tmp_path):
    data = tmp_path / "photoshell-data"
    assert geonames("download", data / "geonames",
                    env={"PHOTOSHELL_GEONAMES_URL": make_source(tmp_path / "src")}).returncode == 0
    return {"PHOTOSHELL_DATA_DIR": str(data), "GEOCODIO_API_KEY": ""}


def _kept(folder, nef, sha, tmp_path):
    side = folder / "DSC_0001.xmp"
    assert _sha(nef) == sha
    assert read_tag(side, "XMP-crs:Exposure2012", numeric=True) == "0.5" and read_tag(side, "XMP-xmp:Rating") == "2"
    assert not list((tmp_path / "tmp").iterdir())                                 # (no shadow left behind)
    return side


def test_copyright(tmp_path, shoot):
    folder, nef, sha = shoot
    proc = run_script("metadata_copyright.sh", ["-a", "Jane Doe", "-c", "© 2026 Jane Doe", "--credit", "JD",
                                                "--source", "Jane's archive", "--email", "jane@example.com", folder],
                      cwd=folder, env=_env(tmp_path))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    side = _kept(folder, nef, sha, tmp_path)
    assert read_tag(side, "XMP-dc:Creator") == "Jane Doe" and read_tag(side, "XMP-dc:Rights") == "© 2026 Jane Doe"
    assert read_tag(side, "XMP-photoshop:Credit") == "JD" and read_tag(side, "XMP-photoshop:Source") == "Jane's archive"
    assert read_tag(side, "XMP-iptcCore:CreatorWorkEmail") == "jane@example.com"


def test_set_location(tmp_path, shoot, places):
    folder, nef, sha = shoot
    proc = run_script("gps_set_location.sh", ["-l", "Lewes, DE", folder], cwd=folder, env=_env(tmp_path, **places))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    side = _kept(folder, nef, sha, tmp_path)
    assert abs(float(read_tag(side, "XMP-exif:GPSLatitude", numeric=True)) - 38.7745) < 1e-5
    assert abs(float(read_tag(side, "XMP-exif:GPSLongitude", numeric=True)) + 75.1393) < 1e-5


def test_gap_fill_fills_a_hidden_position_into_the_sidecar(tmp_path, shoot):
    folder, nef, sha = shoot
    make_jpeg(folder / "a_donor.jpg", {"Model": "X-T3", "DateTimeOriginal": "2024:04:30 07:00:30",
                                       "GPSLatitude": 40, "GPSLatitudeRef": "N", "GPSLongitude": 74,
                                       "GPSLongitudeRef": "W"})
    _rp().hide(str(nef), "gps", "47.5,8.7", None)
    proc = run_script("gps_gap_fill.sh", [folder], cwd=folder, env=_env(tmp_path))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    side = _kept(folder, nef, sha, tmp_path)
    assert float(read_tag(side, "XMP-exif:GPSLatitude", numeric=True)) == 40
    assert "gps" not in _rp().markers(str(nef))                                    # (the set replaced the marker)


def test_replace(tmp_path, shoot):
    folder, nef, sha = shoot
    _xmp(folder / "DSC_0001.xmp", "-XMP-dc:Description=Old Town square")
    proc = run_script("metadata_replace.sh", ["-s", "Old Town", "-R", "Altstadt", "-F", "Caption-Abstract,Headline",
                                              folder], cwd=folder, env=_env(tmp_path))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "DSC_0001.NEF" in proc.stdout and ".exv" not in proc.stdout
    side = _kept(folder, nef, sha, tmp_path)
    assert read_tag(side, "XMP-dc:Description") == "Altstadt square"
    assert read_tag(side, "XMP-photoshop:Headline") == "Altstadt"


def test_annotate(tmp_path, shoot):
    from test_script_annotate import _install_ollama_stub
    folder, nef, sha = shoot
    bin_dir = _install_ollama_stub(tmp_path / "bin")
    for flag in ("--description", "--keywords", "--headline"):
        proc = run_script("annotate_photos_with_ollama.sh", [flag, "--overwrite"], cwd=folder, stub_dir=bin_dir,
                          env=_env(tmp_path, OLLAMA_REPLY="A grey square"))
        assert proc.returncode == 0, (flag, proc.stdout + proc.stderr)
    side = _kept(folder, nef, sha, tmp_path)
    assert read_tag(side, "XMP-dc:Description") == "A grey square"
    assert read_tag(side, "XMP-photoshop:Headline") == "A grey square"
    assert read_tag(side, "XMP-dc:Subject") != ""


def test_consistency_fixes_into_the_sidecar(tmp_path, shoot):
    folder, nef, sha = shoot
    _xmp(folder / "DSC_0001.xmp", "-XMP-dc:Description=Sunset at the beach")
    for name in ("a.jpg", "b.jpg"):
        make_jpeg(folder / name, {"IPTC:Caption-Abstract": "Sunrise at the beach"})
    bin_dir = tmp_path / "bin"
    reply = json.dumps([{"file": "DSC_0001.NEF", "issue": "sunset vs sunrise", "suggested": "Sunrise at the beach"}])
    write_stub(bin_dir, "ollama", 'case "$1" in list) exit 0 ;; run) cat >/dev/null; echo \'%s\' ;; esac' % reply)
    proc = run_script("metadata_consistency.sh", ["--fix", folder], cwd=folder, stub_dir=bin_dir, env=_env(tmp_path))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "FIXED  DSC_0001.NEF" in proc.stdout
    side = _kept(folder, nef, sha, tmp_path)
    assert read_tag(side, "XMP-dc:Description") == "Sunrise at the beach"


@pytest.mark.parametrize("script,args", [
    ("metadata_copyright.sh", ["-a", "Jane"]),
    ("gps_set_location.sh", ["-l", "Lewes, DE", "-f"]),
    ("metadata_replace.sh", ["-s", "Old", "-R", "New"]),
    ("gps_gap_fill.sh", []),
])
def test_an_older_shoot_is_refused_before_the_first_write(tmp_path, places, script, args):
    folder = tmp_path / "old"
    nef = make_nef(folder / "DSC_0009.NEF", dict(Z9, **{"IPTC:Caption-Abstract": "Old caption"}))
    make_jpeg(folder / "a.jpg", {"Model": "X-T3", "DateTimeOriginal": "2024:04:30 07:00:30", "GPSLatitude": 40,
                                 "GPSLatitudeRef": "N", "GPSLongitude": 74, "GPSLongitudeRef": "W",
                                 "IPTC:Caption-Abstract": "Old caption"})
    jpg_sha = _sha(folder / "a.jpg")
    sha = _sha(nef)
    proc = run_script(script, args + [folder], cwd=folder, env=_env(tmp_path, **places))
    assert proc.returncode == 4, (script, proc.stdout + proc.stderr)
    refused = [json.loads(l[len("@@refused "):]) for l in proc.stdout.splitlines() if l.startswith("@@refused ")]
    assert [r["switch"] for r in refused] == ["sidecars"]
    assert _sha(nef) == sha and not (folder / "DSC_0009.xmp").exists()
    assert _sha(folder / "a.jpg") == jpg_sha                                      # (nothing at all is written)
    # "Leave these out and run": the rest is done, the NEF left alone
    proc = run_script(script, args + [folder], cwd=folder,
                      env=_env(tmp_path, PHOTOSHELL_RAW_LEAVE_OUT="1", **places))
    assert proc.returncode == 0, (script, proc.stdout + proc.stderr)
    assert _sha(nef) == sha and not (folder / "DSC_0009.xmp").exists()


def test_summary_skips_a_protected_raw(tmp_path, shoot):
    folder, nef, sha = shoot
    proc = run_script("extract_photo_summary.sh", ["-t", "nef", nef], cwd=folder, env=_env(tmp_path))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "DSC_0001.NEF: the summary lives in EXIF fields a sidecar can't hold" in proc.stdout
    _kept(folder, nef, sha, tmp_path)


def test_scrub_refuses_a_protected_raw(tmp_path, shoot):
    folder, nef, sha = shoot
    proc = run_script("scrub_selected_metadata.sh", [folder], cwd=folder, env=_env(tmp_path))
    assert proc.returncode == 4, proc.stdout + proc.stderr
    assert "Copy without location" in proc.stdout + proc.stderr
    _kept(folder, nef, sha, tmp_path)


def test_geo_rename_moves_the_sidecar_and_records_the_old_name_there(tmp_path, shoot, places):
    folder, nef, sha = shoot
    _xmp(folder / "DSC_0001.xmp", "-XMP-exif:GPSLatitude=38.78", "-XMP-exif:GPSLongitude=-75.15")
    _rp().hide(str(nef), "caption", "Old Town square", None)
    proc = run_script("geo_rename_photos.sh", [], cwd=folder, env=_env(tmp_path, **places))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    names = sorted(p.name for p in folder.iterdir() if p.is_file())
    assert len(names) == 2 and all("lewes" in n for n in names), names
    new = folder / next(n for n in names if n.endswith(".nef"))
    side = new.with_suffix(".xmp")
    assert _sha(new) == sha                                                       # (renamed, not rewritten)
    assert read_tag(side, "XMP-xmpMM:PreservedFileName") == "DSC_0001"
    assert "caption" in _rp().markers(str(new)) and _rp().markers(str(nef)) == {}  # (its markers went with it)


def test_protection_off_keeps_todays_results(tmp_path, shoot):
    folder, nef, sha = shoot
    proc = run_script("metadata_copyright.sh", ["-a", "Jane Doe", folder], cwd=folder,
                      env={"PHOTOSHELL_RAW_PROTECT": "0"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(nef, "IPTC:By-line") == "Jane Doe" and _sha(nef) != sha
    assert read_tag(folder / "DSC_0001.xmp", "XMP-dc:Creator") == "Jane Doe"
