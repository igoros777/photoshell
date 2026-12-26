"""Protect RAW originals, the editor (edit_metadata.sh: the viewer's and the Inbox's edits): a protected RAW's
edits go to its sidecar; clearing a value the RAW itself holds hides it in PhotoShell (a marker) instead of
changing the RAW; --restore brings the RAW's value back; --conflict settles a value set outside PhotoShell
after hiding; a DNG is refused unless its shoot allows edits inside."""

import hashlib
import importlib.util
import os
import shutil
import subprocess

import pytest

from script_helpers import SCRIPTS, make_nef, needs_tools, read_tag, run_script, write_stub

pytestmark = needs_tools("convert", "exiftool", "jq", "python3")

PROTECT = {"PHOTOSHELL_RAW_PROTECT": "1"}


def _rp():
    spec = importlib.util.spec_from_file_location("rp_editor", SCRIPTS / "lib" / "raw_protect.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _xmp(path, *assignments):
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-n"] + list(assignments) + [str(path)], check=True)


def _edit(folder, *args, env=None, stub_dir=None):
    return run_script("edit_metadata.sh", list(args), cwd=folder, env=dict(PROTECT, **(env or {})),
                      stub_dir=stub_dir)


@pytest.fixture
def nef(tmp_path):
    path = make_nef(tmp_path / "shoot" / "DSC_0001.NEF", {
        "IPTC:Caption-Abstract": "Raw caption", "GPSLatitude": "47.5", "GPSLatitudeRef": "N",
        "GPSLongitude": "8.7", "GPSLongitudeRef": "E"})
    _xmp(path.with_suffix(".xmp"), "-XMP-crs:Exposure2012=0.5")
    return path


def test_a_set_goes_to_the_sidecar(nef):
    sha = _sha(nef)
    proc = _edit(nef.parent, "--caption", "New caption", "--rating", "4", nef)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    side = nef.with_suffix(".xmp")
    assert read_tag(side, "XMP-dc:Description") == "New caption" and read_tag(side, "XMP-xmp:Rating") == "4"
    assert read_tag(side, "XMP-crs:Exposure2012", numeric=True) == "0.5" and _sha(nef) == sha


def test_clearing_hides_and_restore_brings_it_back(nef):
    sha = _sha(nef)
    proc = _edit(nef.parent, "--clear-gps", "--caption", "", nef)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "hidden in PhotoShell" in proc.stdout
    marks = _rp().markers(str(nef))
    assert sorted(marks) == ["caption", "gps"] and _sha(nef) == sha
    assert read_tag(nef, "GPSLatitude", numeric=True) == "47.5"                 # (the NEF keeps its bytes)
    proc = _edit(nef.parent, "--restore", "gps", nef)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert sorted(_rp().markers(str(nef))) == ["caption"] and _sha(nef) == sha
    # a set replaces a marker
    proc = _edit(nef.parent, "--caption", "Mine", nef)
    assert proc.returncode == 0 and _rp().markers(str(nef)) == {}


def test_a_failed_sidecar_write_leaves_no_marker_change(nef, tmp_path):
    real = shutil.which("exiftool")
    write_stub(tmp_path / "bin", "exiftool",
               'for a in "$@"; do [[ "$a" == *.xmp && " $* " == *" -overwrite_original "* ]] && exit 1; done\n'
               'exec "%s" "$@"' % real)
    proc = _edit(nef.parent, "--clear-gps", nef, stub_dir=tmp_path / "bin")
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert _rp().markers(str(nef)) == {}
    assert not list((nef.parent / ".photoshell" / "pending").glob("*.json"))


def test_a_value_set_outside_after_hiding(nef):
    proc = _edit(nef.parent, "--caption", "", nef)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    _xmp(nef.with_suffix(".xmp"), "-XMP-dc:Description=Lightroom's caption")
    rp = _rp()
    record = {"Caption-Abstract": "Lightroom's caption"}
    assert rp.apply_markers(str(nef), record, {"Description": "Lightroom's caption"})[2] == ["caption"]
    proc = _edit(nef.parent, "--conflict", "caption", "keep", nef)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert rp.apply_markers(str(nef), record, {"Description": "Lightroom's caption"})[2] == []
    assert "caption" in rp.markers(str(nef))
    proc = _edit(nef.parent, "--conflict", "caption", "use", nef)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert rp.markers(str(nef)) == {}


def test_a_dng_is_refused_unless_its_shoot_allows_it(tmp_path):
    dng = make_nef(tmp_path / "shoot" / "DJI_0001.DNG", {"IPTC:Caption-Abstract": "Drone"})
    sha = _sha(dng)
    proc = _edit(dng.parent, "--caption", "New", dng)
    assert proc.returncode == 4 and "A DNG keeps its metadata inside the file" in proc.stdout + proc.stderr
    assert _sha(dng) == sha
    _rp().set_shoot_policy(str(dng), dng_inside=True)
    proc = _edit(dng.parent, "--caption", "New", dng)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(dng, "IPTC:Caption-Abstract") == "New"


def test_protection_off_clears_inside_the_raw(nef):
    proc = run_script("edit_metadata.sh", ["--caption", "", nef], cwd=nef.parent,
                      env={"PHOTOSHELL_RAW_PROTECT": "0"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(nef, "IPTC:Caption-Abstract") == "" and _rp().markers(str(nef)) == {}


def test_restore_and_conflict_through_the_web_ui(client, nef, monkeypatch):
    from test_edit_metadata import _post, _wait
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "1")
    folder = nef.parent
    body = {"photo_dir": str(folder), "enable_edit_metadata": True, "edit_fields": {"gps": None},
            "files": {str(folder): [str(nef)]}}
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert "gps" in _rp().markers(str(nef))
    r = _post(client, "/api/run", dict(body, edit_fields={"restore": "gps"}))
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert _rp().markers(str(nef)) == {}
    for bad in ({"restore": "gps", "caption": "x"}, {"restore": "bogus"}, {"conflict": {"field": "gps"}}):
        assert _post(client, "/api/run", dict(body, edit_fields=bad)).status_code == 400
