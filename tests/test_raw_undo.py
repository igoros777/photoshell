"""Protect RAW originals, undo and redo: a run's marker changes are recorded with it and undone with its
sidecar changes (a newer change of the same field is left and reported); undoing a run that wrote into
camera files before protection was on asks first (redo too)."""

import hashlib
import importlib.util
import subprocess

import pytest

import runs
from script_helpers import SCRIPTS, make_nef, needs_tools, read_tag
from test_preview import _post, _wait

pytestmark = needs_tools("convert", "exiftool", "jq", "python3")


def _rp():
    spec = importlib.util.spec_from_file_location("rp_undo", SCRIPTS / "lib" / "raw_protect.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _xmp(path, *assignments):
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-n"] + list(assignments) + [str(path)], check=True)


@pytest.fixture
def nef(tmp_path):
    path = make_nef(tmp_path / "shoot" / "DSC_0001.NEF", {"IPTC:Caption-Abstract": "Raw caption"})
    _xmp(path.with_suffix(".xmp"), "-XMP-dc:Description=Sidecar caption")
    return path


def _edit(client, nef, fields):
    folder = nef.parent
    r = _post(client, "/api/run", {"photo_dir": str(folder), "enable_edit_metadata": True, "edit_fields": fields,
                                   "files": {str(folder): [str(nef)]}})
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    return r.get_json()["run_id"]


def _undo(client, folder, run_id, **extra):
    r = _post(client, "/api/runs/%s/undo" % run_id, dict({"dir": str(folder)}, **extra))
    if r.status_code != 202:
        return r, None
    return r, _wait(r.get_json()["job_id"])


def test_undo_of_a_hide_restores_the_marker_and_the_sidecar(client, nef, monkeypatch):
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "1")
    sha = _sha(nef)
    run_id = _edit(client, nef, {"caption": ""})
    assert "caption" in _rp().markers(str(nef))
    assert read_tag(nef.with_suffix(".xmp"), "XMP-dc:Description") == ""
    r, job = _undo(client, nef.parent, run_id)
    assert job["status"] == "done", r.get_json()
    assert _rp().markers(str(nef)) == {}
    assert read_tag(nef.with_suffix(".xmp"), "XMP-dc:Description") == "Sidecar caption"
    assert _sha(nef) == sha
    # and redo hides it again
    undo_run = runs.list_runs(str(nef.parent))[0]
    r, job = _undo(client, nef.parent, undo_run["id"])
    assert job["status"] == "done" and "caption" in _rp().markers(str(nef))


def test_a_newer_change_of_the_same_field_is_left(client, nef, monkeypatch):
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "1")
    first = _edit(client, nef, {"caption": ""})
    _edit(client, nef, {"restore": "caption"})
    _rp().hide(str(nef), "caption", "Raw caption", "other")           # (changed again since, outside both runs)
    r, job = _undo(client, nef.parent, first)
    assert job["status"] == "done"
    undo_run = runs.list_runs(str(nef.parent))[0]
    assert any(item["what"] == "hidden caption" for item in undo_run.get("skipped_items", []))
    assert _rp().markers(str(nef))["caption"]["sidecar"] == _rp().fingerprint("other")


def test_undo_of_an_older_run_that_wrote_into_a_raw_asks_first(client, nef, monkeypatch):
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "0")
    sha = _sha(nef)
    folder = nef.parent
    r = _post(client, "/api/run", {"photo_dir": str(folder), "enable_metadata_copyright": True, "mc_author": "Jane"})
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    run_id = r.get_json()["run_id"]
    assert read_tag(nef, "IPTC:By-line") == "Jane" and _sha(nef) != sha
    written = _sha(nef)
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "1")
    r, job = _undo(client, folder, run_id)
    assert r.status_code == 409 and job is None
    data = r.get_json()
    assert data["needs_camera_confirm"] is True and data["count"] == 1
    assert data["error"] == ("This undo writes into 1 camera files changed before protection was on: their metadata "
                             "goes back, but their bytes won't match the original exactly. Undo anyway?")
    assert _sha(nef) == written
    r, job = _undo(client, folder, run_id, confirm_camera_writes=True)
    assert job["status"] == "done", r.get_json()
    assert read_tag(nef, "IPTC:By-line") == ""
    # redo asks the same
    undo_run = runs.list_runs(str(folder))[0]
    r, job = _undo(client, folder, undo_run["id"])
    assert r.status_code == 409 and r.get_json()["needs_camera_confirm"] is True
