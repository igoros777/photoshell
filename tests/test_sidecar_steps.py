"""Sidecars follow their RAW through renames, and the steps that write a RAW in
place keep its existing sidecar in agreement (never creating one)."""

import json
import os
import subprocess

import pytest

from script_helpers import make_nef, needs_tools, read_tag, run_script
from test_edit_metadata import _post, _snapshot, _wait
from test_geonames import geonames, make_source

import runs

pytestmark = needs_tools("convert", "exiftool", "jq", "python3")

Z9 = {"Make": "NIKON CORPORATION", "Model": "NIKON Z 9", "DateTimeOriginal": "2024:04:30 07:00:00"}
NEAR_LEWES = {"GPSLatitude": "38.78", "GPSLatitudeRef": "N", "GPSLongitude": "75.15", "GPSLongitudeRef": "W"}


def _xmp(path, *assignments):
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-n"] + list(assignments) + [str(path)], check=True)


@pytest.fixture
def places(tmp_path, monkeypatch):
    """Offline places for the geo steps (no key)."""
    monkeypatch.delenv("GEOCODIO_API_KEY", raising=False)
    data = tmp_path / "photoshell-data"
    assert geonames("download", data / "geonames",
                    env={"PHOTOSHELL_GEONAMES_URL": make_source(tmp_path / "src")}).returncode == 0
    return {"PHOTOSHELL_DATA_DIR": str(data)}


def _content(folder):
    """The folder's metadata without block positions (a rewrite of the RAW moves them; not metadata)."""
    import snapshots
    return [{k: v for k, v in rec.items() if k.rpartition(":")[2] not in snapshots.LAYOUT_TAGS}
            for rec in _snapshot(folder)]


def _names(folder):
    return sorted(p.name for p in folder.iterdir() if p.is_file())


def test_geo_rename_moves_the_sidecar(client, tmp_path, places):
    folder = tmp_path / "raw"
    make_nef(folder / "DSC_0001.NEF", dict(Z9, **NEAR_LEWES))
    _xmp(folder / "DSC_0001.xmp", "-XMP-xmp:Rating=3")
    original = _snapshot(folder)
    body = {"photo_dir": str(folder), "enable_geo_rename": True}
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    names = _names(folder)
    assert len(names) == 2 and all("lewes" in n for n in names), names
    side = next(folder / n for n in names if n.endswith(".xmp"))
    assert side.stem == next(folder / n for n in names if n.endswith(".nef")).stem
    assert read_tag(side, "XMP-xmp:Rating") == "3"
    run = runs.list_runs(str(folder))[0]
    u = _post(client, "/api/runs/%s/undo" % run["id"], {"dir": str(folder)})
    assert _wait(u.get_json()["job_id"])["status"] == "done"
    assert _names(folder) == ["DSC_0001.NEF", "DSC_0001.xmp"]
    assert _snapshot(folder) == original


def test_geo_rename_takes_the_position_from_the_sidecar(tmp_path, places):
    folder = tmp_path / "raw"
    make_nef(folder / "DSC_0001.NEF", Z9)                               # no GPS in the RAW
    _xmp(folder / "DSC_0001.xmp", "-XMP-exif:GPSLatitude=38.78", "-XMP-exif:GPSLongitude=-75.15")
    proc = run_script("geo_rename_photos.sh", [], cwd=folder, env=places)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert all("lewes" in n for n in _names(folder)), _names(folder)
    # a sidecar name that's taken: the pair stays together (not renamed)
    other = tmp_path / "raw2"
    make_nef(other / "DSC_0002.NEF", dict(Z9, **NEAR_LEWES))
    _xmp(other / "DSC_0002.xmp", "-XMP-xmp:Rating=1")
    dry = run_script("geo_rename_photos.sh", ["-n"], cwd=other, env=dict(places, PHOTOSHELL_PROGRESS="1"))
    target = [json.loads(l.split(" ", 1)[1])["to"] for l in dry.stdout.splitlines() if l.startswith("@@rename")]
    assert len(target) == 2 and any(t.endswith(".xmp") for t in target)        # the plan names the sidecar too
    taken = next(t for t in target if t.endswith(".xmp"))
    _xmp(taken, "-XMP-xmp:Label=someone else's")
    proc = run_script("geo_rename_photos.sh", [], cwd=other, env=places)
    assert {"DSC_0002.NEF", "DSC_0002.xmp"} <= set(_names(other)) and proc.returncode == 3, proc.stdout
    assert read_tag(taken, "XMP-xmp:Label") == "someone else's"


def test_copyright_on_a_raw_updates_its_sidecar(tmp_path):
    folder = tmp_path / "raw"
    nef = make_nef(folder / "DSC_0001.NEF", Z9)
    side = folder / "DSC_0001.xmp"
    _xmp(side, "-XMP-xmp:Rating=2", "-XMP-crs:Exposure2012=+0.50")
    proc = run_script("metadata_copyright.sh", ["-a", "Jane Doe", "-c", "© 2026 Jane Doe", "--credit", "JD", folder],
                      cwd=folder)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(nef, "IPTC:By-line") == "Jane Doe"
    assert read_tag(side, "XMP-dc:Creator") == "Jane Doe" and read_tag(side, "XMP-dc:Rights") == "© 2026 Jane Doe"
    assert read_tag(side, "XMP-photoshop:Credit") == "JD"
    assert read_tag(side, "XMP-xmp:Rating") == "2" and read_tag(side, "XMP-crs:Exposure2012") == "+0.50"


def test_scrub_removes_the_field_from_the_sidecar(tmp_path):
    folder = tmp_path / "raw"
    make_nef(folder / "DSC_0001.NEF", dict(Z9, **{"IPTC:Caption-Abstract": "Raw caption", "IPTC:Keywords": "a"}))
    side = folder / "DSC_0001.xmp"
    _xmp(side, "-XMP-dc:Description=Sidecar caption", "-XMP-dc:Subject=a", "-XMP-xmp:Rating=4",
         "-XMP-photoshop:Headline=Kept")
    proc = run_script("scrub_selected_metadata.sh", [folder], cwd=folder)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(side, "XMP-dc:Description") == "" and read_tag(side, "XMP-dc:Subject") == ""
    assert read_tag(side, "XMP-xmp:Rating") == "4" and read_tag(side, "XMP-photoshop:Headline") == "Kept"


def test_set_gps_keeps_the_sidecar_position_in_agreement(tmp_path, places):
    folder = tmp_path / "raw"
    nef = make_nef(folder / "DSC_0001.NEF", Z9)
    side = folder / "DSC_0001.xmp"
    _xmp(side, "-XMP-exif:GPSLatitude=1", "-XMP-exif:GPSLongitude=1", "-XMP-xmp:Rating=5")
    proc = run_script("gps_set_location.sh", ["-l", "Lewes, DE", "-f", folder], cwd=folder, env=places)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert abs(float(read_tag(nef, "GPSLatitude", numeric=True)) - 38.7745) < 1e-5
    assert abs(float(read_tag(side, "XMP-exif:GPSLatitude", numeric=True)) - 38.7745) < 1e-5
    assert abs(float(read_tag(side, "XMP-exif:GPSLongitude", numeric=True)) + 75.1393) < 1e-5
    assert read_tag(side, "XMP-xmp:Rating") == "5"


def test_steps_never_create_a_sidecar(tmp_path, places):
    folder = tmp_path / "raw"
    make_nef(folder / "DSC_0001.NEF", dict(Z9, **{"IPTC:Caption-Abstract": "c"}))
    (folder / ".photoshell").mkdir()
    for script, args, env in (("metadata_copyright.sh", ["-a", "Jane", folder], None),
                              ("gps_set_location.sh", ["-l", "Lewes, DE", folder], places),
                              ("scrub_selected_metadata.sh", [folder], None)):
        proc = run_script(script, args, cwd=folder, env=env)
        assert proc.returncode == 0, (script, proc.stdout + proc.stderr)
    assert not list(folder.glob("*.xmp")) and not list(folder.glob("*.XMP"))


def test_in_place_step_undo_restores_the_sidecar(client, tmp_path):
    folder = tmp_path / "raw"
    make_nef(folder / "DSC_0001.NEF", Z9)
    _xmp(folder / "DSC_0001.xmp", "-XMP-xmp:Rating=2", "-XMP-dc:Creator=Somebody")
    original = _content(folder)
    for body in ({"photo_dir": str(folder), "enable_metadata_copyright": True, "mc_author": "Jane", "mc_force": True},
                 {"photo_dir": str(folder), "enable_metadata_copyright": True, "mc_author": "Jane", "mc_force": True,
                  "files": {str(folder): [str(folder / "DSC_0001.NEF")]}}):
        r = _post(client, "/api/run", body)
        assert r.status_code == 200, r.get_json()
        assert _wait(r.get_json()["job_id"])["status"] == "done"
        assert read_tag(folder / "DSC_0001.xmp", "XMP-dc:Creator") == "Jane"
        run = runs.list_runs(str(folder))[0]
        u = _post(client, "/api/runs/%s/undo" % run["id"], {"dir": str(folder)})
        assert _wait(u.get_json()["job_id"])["status"] == "done"
        assert _content(folder) == original, body


def test_replace_on_a_raw_updates_its_sidecar(tmp_path):
    folder = tmp_path / "raw"
    nef = make_nef(folder / "DSC_0001.NEF", dict(Z9, **{"IPTC:Caption-Abstract": "Old Town square",
                                                          "IPTC:Headline": "Old Town"}))
    side = folder / "DSC_0001.xmp"
    _xmp(side, "-XMP-dc:Description=Old Town square", "-XMP-xmp:Rating=2", "-XMP-photoshop:Headline=Old Town")
    proc = run_script("metadata_replace.sh", ["-s", "Old Town", "-R", "Altstadt", "-F", "Caption-Abstract", folder],
                      cwd=folder)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "\x1e" not in proc.stdout
    assert read_tag(nef, "IPTC:Caption-Abstract") == "Altstadt square"
    assert read_tag(side, "XMP-dc:Description") == "Altstadt square"
    assert read_tag(side, "XMP-photoshop:Headline") == "Old Town" and read_tag(side, "XMP-xmp:Rating") == "2"


# ---------------------------------------------------------------------------
# A value that lives only in the sidecar counts: the steps' "already has it" checks
# ---------------------------------------------------------------------------

def test_gap_fill_keeps_a_sidecar_position_and_lends_it(tmp_path):
    from script_helpers import make_jpeg
    folder = tmp_path / "raw"
    make_jpeg(folder / "a_donor.jpg", {"Model": "X-T3", "DateTimeOriginal": "2024:04:30 10:00:00",
                                       "GPSLatitude": 40, "GPSLatitudeRef": "N", "GPSLongitude": 74,
                                       "GPSLongitudeRef": "W"})
    nef = make_nef(folder / "b_DSC_0001.NEF", dict(Z9, DateTimeOriginal="2024:04:30 10:00:10"))
    _xmp(folder / "b_DSC_0001.xmp", "-XMP-exif:GPSLatitude=47.5", "-XMP-exif:GPSLongitude=8.72")
    late = make_jpeg(folder / "c_late.jpg", {"Model": "X-T3", "DateTimeOriginal": "2024:04:30 10:00:20"})
    proc = run_script("gps_gap_fill.sh", [folder], cwd=folder)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    side = folder / "b_DSC_0001.xmp"
    assert float(read_tag(side, "XMP-exif:GPSLatitude", numeric=True)) == 47.5      # the placement stays
    assert read_tag(nef, "EXIF:GPSLatitude") == ""
    assert float(read_tag(late, "GPSLatitude", numeric=True)) == 47.5              # the nearest position lent


def test_set_gps_skips_a_raw_whose_sidecar_has_a_position(tmp_path, places):
    folder = tmp_path / "raw"
    nef = make_nef(folder / "DSC_0001.NEF", Z9)
    side = folder / "DSC_0001.xmp"
    _xmp(side, "-XMP-exif:GPSLatitude=47.5", "-XMP-exif:GPSLongitude=8.72")
    proc = run_script("gps_set_location.sh", ["-l", "Lewes, DE", folder], cwd=folder, env=places)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert float(read_tag(side, "XMP-exif:GPSLatitude", numeric=True)) == 47.5
    assert read_tag(nef, "EXIF:GPSLatitude") == ""


def test_copyright_keeps_a_creator_the_sidecar_has(tmp_path):
    folder = tmp_path / "raw"
    nef = make_nef(folder / "DSC_0001.NEF", Z9)
    side = folder / "DSC_0001.xmp"
    _xmp(side, "-XMP-dc:Creator=Lightroom Person", "-XMP-dc:Rights=© Lightroom Person")
    proc = run_script("metadata_copyright.sh", ["-a", "Jane", "-c", "© Jane", folder], cwd=folder)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(side, "XMP-dc:Creator") == "Lightroom Person" and read_tag(side, "XMP-dc:Rights") == "© Lightroom Person"
    assert read_tag(nef, "IPTC:By-line") == ""


def test_annotate_fill_empty_counts_the_sidecar(tmp_path):
    from test_script_annotate import _run
    folder = tmp_path / "raw"
    nef = make_nef(folder / "DSC_0001.NEF", Z9)
    side = folder / "DSC_0001.xmp"
    _xmp(side, "-XMP-photoshop:Headline=Mine")
    proc, calls = _run(tmp_path, folder, ["--headline"], reply="From the model")
    assert read_tag(side, "XMP-photoshop:Headline") == "Mine" and read_tag(nef, "IPTC:Headline") == ""
    assert calls == []
