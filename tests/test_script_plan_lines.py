"""Dry runs describe each planned write as @@plan lines (and change nothing)."""

import hashlib
import json
import shutil

from script_helpers import make_jpeg, needs_tools, run_script, write_stub
from test_script_annotate import _install_ollama_stub

pytestmark = needs_tools("convert", "exiftool")

UI = {"PHOTOSHELL_PROGRESS": "1", "GEOCODIO_API_KEY": ""}


def _plans(stdout):
    prefix = "@@plan "
    return [json.loads(l[len(prefix):]) for l in stdout.splitlines() if l.startswith(prefix)]


def _digest(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*")) if p.is_file()}


def _dry(script, args, cwd, env=None, stub_dir=None, folder=None):
    folder = folder or cwd
    before = _digest(folder)
    proc = run_script(script, args, cwd=cwd, env=dict(UI, **(env or {})), stub_dir=stub_dir)
    assert _digest(folder) == before, "dry run changed files"
    return proc


def test_plan_copyright(tmp_path):
    jpg = make_jpeg(tmp_path / "a.jpg")
    proc = _dry("metadata_copyright.sh", ["-a", "Jane Doe", "-n", tmp_path], tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    rows = _plans(proc.stdout)
    assert {"file": str(jpg), "tag": "EXIF:Artist", "new": "Jane Doe"} in rows
    assert {"file": str(jpg), "tag": "IPTC:By-line", "new": "Jane Doe"} in rows
    assert not [r for r in rows if "codedcharacterset" in r["tag"].lower()]


def test_real_run_prints_no_plan_lines(tmp_path):
    make_jpeg(tmp_path / "a.jpg")
    proc = run_script("metadata_copyright.sh", ["-a", "Jane Doe", tmp_path], cwd=tmp_path, env=UI)
    assert proc.returncode == 0 and _plans(proc.stdout) == []


def test_plan_replace(tmp_path):
    hit = make_jpeg(tmp_path / "a.jpg", {"IPTC:Caption-Abstract": "old text", "IPTC:Keywords": ["old", "keep"]})
    make_jpeg(tmp_path / "b.jpg", {"IPTC:Caption-Abstract": "nothing here"})
    proc = _dry("metadata_replace.sh", ["-s", "old", "-R", "new", "-n", tmp_path], tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    rows = _plans(proc.stdout)
    assert {"file": str(hit), "tag": "Caption-Abstract", "new": "new text"} in rows
    assert {"file": str(hit), "tag": "Keywords", "new": ["new", "keep"]} in rows
    assert {r["file"] for r in rows} == {str(hit)}


def test_plan_scrub_deletes(tmp_path):
    jpg = make_jpeg(tmp_path / "a.jpg", {"IPTC:Keywords": ["k"], "IPTC:Caption-Abstract": "c"})
    proc = _dry("scrub_selected_metadata.sh", ["-n", "--iptc", "Keywords,Caption-Abstract"], tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    rows = _plans(proc.stdout)
    assert {"file": str(jpg), "tag": "IPTC:Keywords", "new": None} in rows
    assert {"file": str(jpg), "tag": "IPTC:Caption-Abstract", "new": None} in rows


def test_plan_set_gps(tmp_path):
    jpg = make_jpeg(tmp_path / "photos" / "a.jpg")
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "curl", 'printf "%s" "$CURL_REPLY"')
    reply = '{"results":[{"location":{"lat":40.5,"lng":-75.25},"accuracy_type":"place"}]}'
    proc = _dry("gps_set_location.sh", ["-l", "Somewhere", "-n"], tmp_path / "photos",
                env={"GEOCODIO_API_KEY": "k", "CURL_REPLY": reply}, stub_dir=bin_dir)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    rows = {r["tag"]: r["new"] for r in _plans(proc.stdout) if r["file"] == str(jpg)}
    assert float(rows["GPSLatitude"]) == 40.5 and float(rows["GPSLongitude"]) == 75.25
    assert rows["GPSLatitudeRef"] == "N" and rows["GPSLongitudeRef"] == "W"


def test_plan_gap_fill(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg", {"DateTimeOriginal": "2024:04:30 07:00:00", "GPSLatitude": "38.77",
                                 "GPSLatitudeRef": "N", "GPSLongitude": "75.14", "GPSLongitudeRef": "W"})
    b = make_jpeg(photos / "b.jpg", {"DateTimeOriginal": "2024:04:30 07:10:00"})
    proc = _dry("gps_gap_fill.sh", ["-n"], photos)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    rows = {r["tag"]: r["new"] for r in _plans(proc.stdout)}
    assert {r["file"] for r in _plans(proc.stdout)} == {str(b)}
    assert float(rows["GPSLatitude"]) == 38.77 and rows["GPSLongitudeRef"] == "W"


def test_plan_summary(tmp_path):
    jpg = make_jpeg(tmp_path / "a.jpg", {"Model": "TestCam"})
    proc = _dry("extract_photo_summary.sh", ["-n", "."], tmp_path, env={"TZ": "America/New_York"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    rows = {r["tag"]: r for r in _plans(proc.stdout)}
    assert rows["EXIF:UserComment"]["file"] == str(jpg)
    assert rows["EXIF:UserComment"]["new"].startswith("TestCam | ")
    assert rows["EXIF:ImageDescription"]["new"] == rows["EXIF:UserComment"]["new"]


def test_plan_annotate_ai_no_model_call(tmp_path):
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg")
    bin_dir = _install_ollama_stub(tmp_path / "bin")
    log = tmp_path / "ollama.log"
    proc = _dry("annotate_photos_with_ollama.sh", ["--headline", "-n"], photos,
                env={"OLLAMA_ARGS_LOG": str(log)}, stub_dir=bin_dir)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _plans(proc.stdout) == [{"file": str(jpg), "tag": "IPTC:Headline", "new": None, "ai": True}]
    assert not log.exists()


def test_plan_sync_note(tmp_path):
    processed, originals = tmp_path / "processed", tmp_path / "originals"
    export = make_jpeg(processed / "DSCF0001-Edit.jpg")
    make_jpeg(originals / "DSCF0001.jpg", {"Model": "X-T3"})
    proc = _dry("sync_exif_and_rename.sh", [processed, "--orig-dir", originals, "-n"], tmp_path,
                folder=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _plans(proc.stdout) == [{"file": str(export), "tag": "*", "new": None,
                                    "note": "metadata copied from DSCF0001.jpg"}]
