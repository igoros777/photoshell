"""Protect RAW originals, Sync EXIF & Rename: an export gets the values PhotoShell shows for its original
(the sidecar's over the RAW's own, hidden fields left out); the original isn't touched."""

import hashlib
import importlib.util
import subprocess

from script_helpers import SCRIPTS, make_jpeg, make_nef, needs_tools, read_tag, run_script

pytestmark = needs_tools("convert", "exiftool", "python3")


def _rp():
    spec = importlib.util.spec_from_file_location("rp_sync", SCRIPTS / "lib" / "raw_protect.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_an_export_gets_what_photoshell_shows(tmp_path):
    processed, originals = tmp_path / "processed", tmp_path / "originals"
    nef = make_nef(originals / "DSC_0001.NEF", {
        "Model": "NIKON Z 9", "IPTC:Caption-Abstract": "Raw caption", "IPTC:Headline": "Raw headline",
        "GPSLatitude": "47.5", "GPSLatitudeRef": "N", "GPSLongitude": "8.7", "GPSLongitudeRef": "E"})
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-XMP-dc:Description=Sidecar caption",
                    str(nef.with_suffix(".xmp"))], check=True)
    _rp().hide(str(nef), "gps", "47.5,8.7", None)
    sha = hashlib.sha256(nef.read_bytes()).hexdigest()
    make_jpeg(processed / "DSC_0001-Edit.jpg")
    proc = run_script("sync_exif_and_rename.sh", [processed, "--orig-dir", originals], cwd=tmp_path,
                      env={"PHOTOSHELL_RAW_PROTECT": "1"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    export = next(processed.glob("*.jpg"))
    assert read_tag(export, "Model") == "NIKON Z 9"
    assert read_tag(export, "IPTC:Caption-Abstract") == "Sidecar caption"
    assert read_tag(export, "XMP-dc:Description") == "Sidecar caption"
    assert read_tag(export, "IPTC:Headline") == "Raw headline"                  # (the sidecar has none)
    assert read_tag(export, "GPSLatitude") == "" and read_tag(export, "XMP:GPSLatitude") == ""
    assert hashlib.sha256(nef.read_bytes()).hexdigest() == sha
