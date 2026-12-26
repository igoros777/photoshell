"""Protect RAW originals, the batch steps' write helpers (common.sh): ps_write_begin gives the target a
step writes into — the photo itself, or for a protected RAW a metadata-only shadow (.exv) of it as
PhotoShell sees it — and ps_write_commit turns what changed in the shadow into the RAW's sidecar values
and markers. The RAW's bytes never change."""

import hashlib
import importlib.util
import json
import os
import subprocess

import pytest

from script_helpers import SCRIPTS, make_nef, needs_tools, read_tag

pytestmark = needs_tools("convert", "exiftool", "python3")


def _rp():
    spec = importlib.util.spec_from_file_location("rp_helpers", SCRIPTS / "lib" / "raw_protect.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _xmp(path, *assignments):
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-n"] + list(assignments) + [str(path)], check=True)


def _step(tmp_path, file, body, protect="1"):
    """Run ``body`` as a step would around one photo: target=$(ps_write_begin) … ps_write_commit."""
    probe = tmp_path / "step.sh"
    probe.write_text('#!/usr/bin/env bash\nset -euo pipefail\nsource "%s"\nf="%s"\n%s\n'
                     % (SCRIPTS / "lib" / "common.sh", file, body))
    scratch = tmp_path / "tmp"
    scratch.mkdir(exist_ok=True)
    env = dict(os.environ, PHOTOSHELL_RAW_PROTECT=protect, TMPDIR=str(scratch), PHOTOSHELL_PROGRESS="1")
    return subprocess.run(["bash", str(probe)], capture_output=True, text=True, env=env, cwd=str(tmp_path))


@pytest.fixture
def nef(tmp_path):
    """A NEF with its own caption, keywords and position, and a sidecar holding Lightroom's develop
    settings and two keywords."""
    path = make_nef(tmp_path / "shoot" / "DSC_0001.NEF", {
        "IPTC:Caption-Abstract": "Raw caption", "IPTC:Keywords": "rawkw", "GPSLatitude": "47.5",
        "GPSLatitudeRef": "N", "GPSLongitude": "8.7", "GPSLongitudeRef": "E"})
    _xmp(path.with_suffix(".xmp"), "-XMP-crs:Exposure2012=0.5", "-XMP-dc:Subject=a", "-XMP-dc:Subject=b")
    return path


def test_a_set_goes_to_the_sidecar_and_keeps_the_develop_settings(tmp_path, nef):
    before = _sha(nef)
    proc = _step(tmp_path, nef, 't="$(ps_write_begin "$f")"\n[[ "$t" == *.exv ]]\n'
                                'exiftool -q -overwrite_original -IPTC:Caption-Abstract="New caption" "$t"\n'
                                'ps_write_commit "$f" "$t" caption')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    side = nef.with_suffix(".xmp")
    assert read_tag(side, "XMP-dc:Description") == "New caption"
    assert read_tag(side, "XMP-crs:Exposure2012", numeric=True) == "0.5"
    assert _sha(nef) == before and not list((tmp_path / "tmp").iterdir())     # (the shadow is gone)


def test_clearing_a_value_the_raw_holds_hides_it(tmp_path, nef):
    before = _sha(nef)
    _xmp(nef.with_suffix(".xmp"), "-XMP-exif:GPSLatitude=40", "-XMP-exif:GPSLongitude=1")
    proc = _step(tmp_path, nef, 't="$(ps_write_begin "$f")"\nps_clear_gps "$t"\nps_write_commit "$f" "$t" gps')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(nef.with_suffix(".xmp"), "XMP-exif:GPSLatitude") == ""
    assert "gps" in _rp().markers(str(nef)) and _sha(nef) == before
    # and a set afterwards replaces the marker
    proc = _step(tmp_path, nef, 't="$(ps_write_begin "$f")"\n'
                                'exiftool -q -overwrite_original -n -GPSLatitude=41 -GPSLatitudeRef=N '
                                '-GPSLongitude=2 -GPSLongitudeRef=E "$t"\nps_write_commit "$f" "$t" gps')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(nef.with_suffix(".xmp"), "XMP-exif:GPSLatitude", numeric=True) == "41"
    assert "gps" not in _rp().markers(str(nef)) and _sha(nef) == before


def test_a_shadow_shows_the_photo_as_photoshell_does(tmp_path, nef):
    _rp().hide(str(nef), "caption", "Raw caption", None)
    proc = _step(tmp_path, nef, 't="$(ps_write_begin "$f")"\n'
                                'printf "[%s][%s]" "$(exiftool -q -s3 -IPTC:Caption-Abstract "$t")" '
                                '"$(exiftool -q -s3 -sep , -IPTC:Keywords "$t")"\n'
                                'exiftool -q -overwrite_original "-IPTC:Keywords+=c" "$t"\n'
                                'ps_write_commit "$f" "$t" keywords')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.startswith("[][a,b]")               # (the hidden caption is gone; the sidecar's keywords)
    assert read_tag(nef.with_suffix(".xmp"), "XMP-dc:Subject") == "a, b, c"


def test_a_field_without_a_twin_is_skipped(tmp_path, nef):
    before = _sha(nef)
    proc = _step(tmp_path, nef, 't="$(ps_write_begin "$f")"\n'
                                'exiftool -q -overwrite_original -EXIF:UserComment=Hello "$t"\n'
                                'ps_write_commit "$f" "$t" usercomment')
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "skipped usercomment" in proc.stdout and _sha(nef) == before


def test_a_refused_raw_is_left_alone(tmp_path):
    bare = make_nef(tmp_path / "old" / "DSC_0009.NEF", {"IPTC:Caption-Abstract": "Raw caption"})
    before = _sha(bare)
    proc = _step(tmp_path, bare, 'set +e\nt="$(ps_write_begin "$f")"\necho "rc=$?"')
    assert "rc=4" in proc.stdout and "An older shoot" in proc.stderr
    assert not bare.with_suffix(".xmp").exists() and _sha(bare) == before
    listing = tmp_path / "list.txt"
    listing.write_text("%s\n" % bare)
    proc = _step(tmp_path, bare, 'set +e\nps_refuse_check "%s"\necho "rc=$?"' % listing)
    refused = [json.loads(l[len("@@refused "):]) for l in proc.stdout.splitlines() if l.startswith("@@refused ")]
    assert "rc=4" in proc.stdout and [r["file"] for r in refused] == [str(bare)]


def test_without_protection_the_raw_is_the_target(tmp_path, nef):
    proc = _step(tmp_path, nef, 't="$(ps_write_begin "$f")"\n[[ "$t" == "$f" ]]\n'
                                'exiftool -q -overwrite_original -IPTC:Caption-Abstract="Inside" "$t"\n'
                                'ps_write_commit "$f" "$t" caption', protect="0")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(nef, "IPTC:Caption-Abstract") == "Inside"
    assert read_tag(nef.with_suffix(".xmp"), "XMP-dc:Description") == "Inside"     # (ps_sidecar_sync, as in 2.5)
