"""Protect RAW originals: the final review's findings, each pinned (C1-C3, I1-I4, I6, I7 and Copy without
location's ContentLocation)."""

import hashlib
import importlib.util
import json
import os
import subprocess

import pytest

import runs
from script_helpers import SCRIPTS, make_jpeg, make_nef, needs_tools, read_tag, run_script, write_stub
from test_preview import _post, _wait

pytestmark = needs_tools("convert", "exiftool", "jq", "python3")


def _rp():
    spec = importlib.util.spec_from_file_location("rp_fixes", SCRIPTS / "lib" / "raw_protect.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _xmp(path, *assignments):
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-n"] + list(assignments) + [str(path)], check=True)


PROTECT = {"PHOTOSHELL_RAW_PROTECT": "1"}


# C1: "leave these out" matches the refused files however their paths are spelled
def test_leave_out_matches_any_spelling_of_the_path(tmp_path):
    folder = tmp_path / "shoot"
    nef = make_nef(folder / "DSC_0001.NEF", {"IPTC:Caption-Abstract": "c", "IPTC:Keywords": "k"})
    _xmp(nef.with_suffix(".xmp"), "-XMP-xmp:Rating=1")
    dng = make_nef(folder / "DJI_0001.DNG", {"IPTC:Caption-Abstract": "d"})
    shas = [_sha(nef), _sha(dng)]
    listing = tmp_path / "list.txt"
    listing.write_text("%s//DSC_0001.NEF\n" % folder)
    env = dict(PROTECT, PHOTOSHELL_RAW_LEAVE_OUT="1")
    proc = run_script("scrub_selected_metadata.sh", ["--files-from", listing, folder], cwd=folder, env=env)
    assert "Scrubbed" not in proc.stdout, proc.stdout
    proc = run_script("edit_metadata.sh", ["--caption", "new", "%s//DJI_0001.DNG" % folder], cwd=folder, env=env)
    assert "OK    DJI_0001.DNG" not in proc.stdout, proc.stdout
    assert [_sha(nef), _sha(dng)] == shas


# C2: Replace on a protected RAW keeps non-Latin text, doesn't duplicate keywords, previews what it does,
# reports a failed commit and maps every field it can
@pytest.fixture
def replace_nef(tmp_path):
    folder = tmp_path / "shoot"
    nef = make_nef(folder / "DSC_0001.NEF", {"Model": "NIKON Z 9"})
    _xmp(nef.with_suffix(".xmp"), "-XMP-dc:Description=Привет world", "-XMP-dc:Subject=alps",
         "-XMP-dc:Subject=world", "-XMP-dc:Creator=world person", "-XMP-crs:Exposure2012=0.5")
    return folder, nef


def test_replace_keeps_text_and_keywords_whole(tmp_path, replace_nef):
    folder, nef = replace_nef
    sha = _sha(nef)
    proc = run_script("metadata_replace.sh", ["-s", "world", "-R", "planet", folder], cwd=folder, env=PROTECT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    side = nef.with_suffix(".xmp")
    assert read_tag(side, "XMP-dc:Description") == "Привет planet"
    assert read_tag(side, "XMP-dc:Subject") == "alps, planet"
    assert read_tag(side, "XMP-dc:Creator") == "planet person"
    assert _sha(nef) == sha


def test_replace_previews_what_it_does(tmp_path, replace_nef):
    folder, nef = replace_nef
    proc = run_script("metadata_replace.sh", ["-n", "-s", "world", "-R", "planet", folder], cwd=folder,
                      env=dict(PROTECT, PHOTOSHELL_PROGRESS="1"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    plans = [json.loads(l[len("@@plan "):]) for l in proc.stdout.splitlines() if l.startswith("@@plan ")]
    assert plans and all(p["file"] == str(nef) for p in plans), plans
    assert "1 files with matches" in proc.stdout.replace("1 file with matches", "1 files with matches")


def test_replace_reports_a_failed_sidecar_write(tmp_path, replace_nef):
    folder, nef = replace_nef
    real = subprocess.run(["bash", "-c", "command -v exiftool"], capture_output=True, text=True).stdout.strip()
    # (an exiftool that can't write the sidecar: the last argument is the file written)
    write_stub(tmp_path / "bin", "exiftool",
               'last="${!#}"; [[ "$last" == *.xmp && " $* " == *" -overwrite_original "* ]] && exit 1\n'
               'exec "%s" "$@"' % real)
    proc = run_script("metadata_replace.sh", ["-s", "world", "-R", "planet", folder], cwd=folder, env=PROTECT,
                      stub_dir=tmp_path / "bin")
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "FAIL" in proc.stdout


def test_replace_maps_every_field_it_can(tmp_path):
    folder = tmp_path / "shoot"
    nef = make_nef(folder / "DSC_0001.NEF", {"IPTC:By-line": "old world", "IPTC:ObjectName": "world title",
                                             "EXIF:UserComment": "old world"})
    _xmp(nef.with_suffix(".xmp"), "-XMP-xmp:Rating=1")
    proc = run_script("metadata_replace.sh", ["-s", "world", "-R", "planet", "-F", "By-line,ObjectName,UserComment",
                                              folder], cwd=folder, env=PROTECT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    side = nef.with_suffix(".xmp")
    assert read_tag(side, "XMP-dc:Creator") == "old planet" and read_tag(side, "XMP-dc:Title") == "planet title"
    assert "UserComment has no place in a RAW's sidecar" in proc.stdout, proc.stdout


# C3: undoing a folder run removes the sidecars it made
def test_undo_of_a_folder_run_removes_the_sidecars_it_made(client, tmp_path, monkeypatch):
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "1")
    folder = tmp_path / "2019 Old"
    nef = make_nef(folder / "DSC_0001.NEF", {"Model": "NIKON D850"})
    _rp().set_shoot_policy(str(nef), sidecars=True)
    r = _post(client, "/api/run", {"photo_dir": str(folder), "enable_metadata_copyright": True, "mc_author": "Jane"})
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert read_tag(nef.with_suffix(".xmp"), "XMP-dc:Creator") == "Jane"
    u = _post(client, "/api/runs/%s/undo" % r.get_json()["run_id"], {"dir": str(folder)})
    assert _wait(u.get_json()["job_id"])["status"] == "done"
    assert not nef.with_suffix(".xmp").exists()


# I1: a selection run with a whole-folder step (Consistency --fix) is checked over the whole folder
def test_a_whole_folder_step_checks_the_whole_folder(client, tmp_path, monkeypatch):
    import app as app_module
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "1")
    # (Consistency needs Ollama to run; this checks what happens before the run, so the tools don't matter)
    monkeypatch.setattr(app_module, "run_preflight", lambda enabled, cloud_steps=(): {"ok": True, "missing": []})
    folder = tmp_path / "2019 Old"
    older = make_nef(folder / "DSC_0001.NEF", {"Model": "NIKON D850"})
    allowed = make_nef(folder / "DSC_0002.NEF", {"Model": "NIKON D850"})
    _xmp(allowed.with_suffix(".xmp"), "-XMP-xmp:Rating=1")
    r = _post(client, "/api/run", {"photo_dir": str(folder), "enable_metadata_copyright": True, "mc_author": "Jane",
                                   "enable_metadata_consistency": True, "mcon_fix": True, "whole_folder_ok": True,
                                   "files": {str(folder): [str(allowed)]}})
    assert r.status_code == 409, r.get_json()
    assert [x["file"] for x in r.get_json()["refused"]] == [str(older)]
    assert read_tag(allowed.with_suffix(".xmp"), "XMP-dc:Creator") == ""


# I2: markers follow a shot moved to _rejects
def test_markers_follow_a_move_to_rejects(tmp_path):
    shoot = tmp_path / "2026-10-10 Winterthur"
    (shoot / "processed").mkdir(parents=True)
    raw = shoot / "originals" / "raw"
    nef = make_nef(raw / "DSC_0001.NEF", {"Model": "NIKON Z 9"})
    _rp().hide(str(nef), "gps", "47.5,8.7", None)
    shots = tmp_path / "shots.json"
    shots.write_text("%s\n" % nef)                        # (one shot per line, its files TAB-separated)
    proc = run_script("move_rejects.sh", ["--root", shoot, "--shots-from", shots], cwd=shoot)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    moved = next(shoot.joinpath("_rejects").rglob("DSC_0001.NEF"))
    assert "gps" in _rp().markers(str(moved)) and _rp().markers(str(nef)) == {}


# I3: a rename into a folder with markers of its own leaves those markers to the folder
def test_a_rename_destinations_own_markers_are_not_the_runs(tmp_path):
    import run_recorder
    rp = _rp()
    a, b = tmp_path / "A", tmp_path / "B"
    x = make_nef(a / "x.NEF", {"Model": "Z"})
    other = make_nef(b / "other.NEF", {"Model": "Z"})
    rp.hide(str(x), "caption", "c", None)
    rp.hide(str(other), "caption", "o", None)
    run = runs.create_run(str(a), "run", ["Rename"], [[]])
    with open(os.path.join(runs.run_dir(run), "markers_before.json"), "w") as fh:
        json.dump(rp.folders_state([str(a)]), fh)
    new = b / "new.NEF"
    os.rename(x, new)
    rp.rename(str(x), str(new))
    changes = run_recorder._marker_changes(run, {str(x): str(new)})
    assert sorted((c["name"], c["field"]) for c in changes) == [("new.NEF", "caption"), ("x.NEF", "caption")]
    rp.undo_markers(changes)
    assert "caption" in rp.markers(str(other))


# I4: local Annotate doesn't look up a hidden position's place
def test_annotate_leaves_a_hidden_position_out_of_the_prompt(tmp_path):
    from test_geonames import geonames, make_source
    from test_script_annotate import _install_ollama_stub
    data = tmp_path / "photoshell-data"
    assert geonames("download", data / "geonames",
                    env={"PHOTOSHELL_GEONAMES_URL": make_source(tmp_path / "src")}).returncode == 0
    folder = tmp_path / "shoot"
    near_lewes = {"GPSLatitude": "38.78", "GPSLatitudeRef": "N", "GPSLongitude": "75.15", "GPSLongitudeRef": "W"}
    # (JPEGs: the read path is the same for any photo, and the stub model needs an image it can read)
    shown = make_jpeg(folder / "DSC_0001.jpg", near_lewes)
    hidden = make_jpeg(folder / "DSC_0002.jpg", near_lewes)
    _rp().hide(str(hidden), "gps", "38.78,-75.15", None)
    bin_dir = _install_ollama_stub(tmp_path / "bin")
    prompts = []
    for nef in (shown, hidden):
        log = tmp_path / ("ollama-%s.log" % nef.stem)
        env = dict(PROTECT, PHOTOSHELL_DATA_DIR=str(data), PHOTOSHELL_PLACES="offline", GEOCODIO_API_KEY="",
                   OLLAMA_ARGS_LOG=str(log), OLLAMA_REPLY="tree, river")
        proc = run_script("annotate_photos_with_ollama.sh", ["--keywords", "--suggest", "--file", nef],
                          cwd=folder, stub_dir=bin_dir, env=env)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        prompts.append(log.read_text())
    assert "Lewes" in prompts[0] and "Lewes" not in prompts[1]


# I6: whether RAWs came in through Ingest is read once for a batch, not once per RAW
def test_the_ingest_check_is_batched(tmp_path, monkeypatch):
    rp = _rp()
    folder = tmp_path / "shoot"
    paths = [str(make_nef(folder / ("DSC_%04d.NEF" % i), {"Model": "Z"})) for i in range(12)]
    (folder / ".photoshell").mkdir()
    (folder / ".photoshell" / "ingested.jsonl").write_text(json.dumps({"id": "another shot", "kind": "raw"}) + "\n")
    rp.ingested("x")                      # (loads the ingest module)
    calls = []
    real = rp._ingest.read_exif
    monkeypatch.setattr(rp._ingest, "read_exif", lambda ps: calls.append(len(ps)) or real(ps))
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "1")
    assert len(rp.refused(paths)) == 12
    assert calls == [12]


# I7: no pending folder left behind; a broken journal doesn't break a read
def test_the_journal_folder_goes_and_a_broken_one_is_harmless(tmp_path):
    rp = _rp()
    nef = make_nef(tmp_path / "s" / "A.NEF", {"Model": "Z"})
    rp.hide(str(nef), "caption", "c", None)
    assert not (tmp_path / "s" / ".photoshell" / "pending").exists()
    pending = tmp_path / "s" / ".photoshell" / "pending"
    pending.mkdir()
    (pending / "A.NEF.json").write_text("{not json")
    out = rp.resolve_all({str(nef): {"Caption-Abstract": "c"}})
    assert out[str(nef)]["_hidden"] == ["caption"]


# Copy without location: IPTC's ContentLocation goes too
def test_copy_without_location_drops_the_content_location(client, tmp_path):
    from test_copy_files import _wait as wait_copy
    jpg = make_jpeg(tmp_path / "src" / "a.jpg", {"IPTC:ContentLocationName": "Winterthur Old Town",
                                                 "IPTC:ContentLocationCode": "CHE"})
    dest = tmp_path / "share"
    dest.mkdir()
    r = client.post("/api/copy_files", data=json.dumps({"files": [str(jpg)], "dest": str(dest),
                                                       "without_location": True}), content_type="application/json")
    job = wait_copy(r.get_json()["job_id"])
    assert job["result"]["still_located"] == []
    assert read_tag(dest / "a.jpg", "IPTC:ContentLocationName") == ""
