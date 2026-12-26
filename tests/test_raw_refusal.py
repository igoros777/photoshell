"""Protect RAW originals, before a run: a run that would change a refused camera file stops before it starts
(409 naming the files, nothing written); "Leave these out and run" (exclude_refused) runs on the rest;
allowing the shoot runs on all. Preview says where each change goes and which files are refused."""

import hashlib
import importlib.util
import subprocess

import pytest

from script_helpers import SCRIPTS, make_nef, needs_tools, read_tag
from test_preview import _post, _preview, _wait

pytestmark = needs_tools("convert", "exiftool", "jq", "python3")


def _rp():
    spec = importlib.util.spec_from_file_location("rp_refusal", SCRIPTS / "lib" / "raw_protect.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _xmp(path, *assignments):
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-n"] + list(assignments) + [str(path)], check=True)


@pytest.fixture
def shoot(tmp_path, monkeypatch):
    """An older shoot: DSC_0001.NEF without a sidecar (refused), DSC_0002/3.NEF with one (allowed)."""
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "1")
    folder = tmp_path / "2019 Old"
    nefs = [make_nef(folder / ("DSC_000%d.NEF" % i), {"Model": "NIKON D850"}) for i in (1, 2, 3)]
    for nef in nefs[1:]:
        _xmp(nef.with_suffix(".xmp"), "-XMP-xmp:Rating=1")
    return folder, nefs


def _run(client, body):
    r = _post(client, "/api/run", body)
    if r.status_code != 200:
        return r
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done", job
    return r


def test_a_run_over_a_refused_raw_stops_before_it_starts(client, shoot):
    folder, nefs = shoot
    before = [_sha(n) for n in nefs]
    body = {"photo_dir": str(folder), "enable_metadata_copyright": True, "mc_author": "Jane"}
    r = _post(client, "/api/run", body)
    assert r.status_code == 409
    data = r.get_json()
    assert [x["file"] for x in data["refused"]] == [str(nefs[0])] and data["refused"][0]["switch"] == "sidecars"
    assert "protected" in data["error"]
    assert [_sha(n) for n in nefs] == before and not nefs[0].with_suffix(".xmp").exists()
    assert read_tag(nefs[1].with_suffix(".xmp"), "XMP-dc:Creator") == ""
    # Leave these out and run
    r = _run(client, dict(body, exclude_refused=[str(nefs[0])]))
    assert r.status_code == 200, r.get_json()
    assert [read_tag(n.with_suffix(".xmp"), "XMP-dc:Creator") for n in nefs[1:]] == ["Jane", "Jane"]
    assert not nefs[0].with_suffix(".xmp").exists() and [_sha(n) for n in nefs] == before
    # a list that doesn't cover what's refused now asks again
    r = _post(client, "/api/run", dict(body, exclude_refused=["/elsewhere.NEF"]))
    assert r.status_code == 409
    # Allow sidecars for this shoot
    r = _post(client, "/api/raw/shoots", {"path": str(nefs[0]), "sidecars": True})
    assert r.status_code == 200
    r = _run(client, dict(body, mc_force=True, mc_author="Joan"))
    assert r.status_code == 200, r.get_json()
    assert [read_tag(n.with_suffix(".xmp"), "XMP-dc:Creator") for n in nefs] == ["Joan"] * 3
    assert [_sha(n) for n in nefs] == before


def test_selection_and_project_runs_are_checked_the_same(client, shoot, tmp_path):
    folder, nefs = shoot
    body = {"photo_dir": str(folder), "enable_metadata_copyright": True, "mc_author": "Jane",
            "files": {str(folder): [str(nefs[0])]}}
    r = _post(client, "/api/run", body)
    assert r.status_code == 409 and [x["file"] for x in r.get_json()["refused"]] == [str(nefs[0])]
    r = _post(client, "/api/run", dict(body, files={str(folder): [str(nefs[1])]}))
    assert r.status_code == 200
    _wait(r.get_json()["job_id"])
    project = {"photo_dir": str(tmp_path), "project_folders": [str(folder)], "enable_metadata_copyright": True,
               "mc_author": "Jane"}
    r = _post(client, "/api/run", project)
    assert r.status_code == 409 and [x["file"] for x in r.get_json()["refused"]] == [str(nefs[0])]


def test_steps_that_change_no_camera_file_are_not_stopped(client, shoot):
    folder, nefs = shoot
    r = _post(client, "/api/run", {"photo_dir": str(folder), "enable_annotate_desc": True, "desc_inbox": True,
                                   "desc_model": "llava"})
    assert r.status_code != 409


def test_preview_says_where_each_change_goes(client, shoot):
    folder, nefs = shoot
    data = _preview(client, {"photo_dir": str(folder), "enable_metadata_copyright": True, "mc_author": "Jane"})
    rows = {(r["file"].rsplit("/", 1)[-1], r["tag"]): r for r in data["rows"]}
    assert rows[("DSC_0002.NEF", "IPTC:By-line")]["to"] == "DSC_0002.xmp"
    assert not any(name == "DSC_0001.NEF" for name, _t in rows)
    section = data["sections"][0]
    assert [x["file"] for x in section["refused"]] == [str(nefs[0])]
