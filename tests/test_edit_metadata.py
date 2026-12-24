"""edit_metadata.sh and the hidden Edit metadata step: every edit is a run."""

import hashlib
import json
import os
import subprocess
import time

import app as app_module
import runs
from script_helpers import make_jpeg, needs_tools, read_tag, run_script

pytestmark = needs_tools("convert", "exiftool")


def _md5(path):
    return hashlib.md5(open(path, "rb").read()).hexdigest()


def _edit(*args, cwd, env=None):
    return run_script("edit_metadata.sh", [str(a) for a in args], cwd=cwd, env=env)


def test_edit_sets_pairs(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg", {"ImageDescription": "X-T3 | 23mm | f/8"})
    proc = _edit("--headline", "Sunrise", "--caption", "Red barn", "--keywords", "barn, farm",
                 "--rating", "4", a, cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(a, "IPTC:Headline") == read_tag(a, "XMP-photoshop:Headline") == "Sunrise"
    assert read_tag(a, "IPTC:Caption-Abstract") == read_tag(a, "XMP-dc:Description") == "Red barn"
    assert read_tag(a, "IPTC:Keywords") == read_tag(a, "XMP-dc:Subject") == "barn, farm"
    assert read_tag(a, "XMP-xmp:Rating") == "4"
    assert read_tag(a, "EXIF:ImageDescription") == "X-T3 | 23mm | f/8"     # the technical summary stays


def test_edit_clears_and_sets_pairs(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg", {"IPTC:Caption-Abstract": "old", "XMP-dc:Description": "old",
                                       "IPTC:Keywords": ["x", "y"], "XMP-dc:Subject": ["x", "y"]})
    proc = _edit("--caption", "", "--keywords", "one", "--rating", "-1", a, cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(a, "IPTC:Caption-Abstract") == "" and read_tag(a, "XMP-dc:Description") == ""
    assert read_tag(a, "IPTC:Keywords") == "one" and read_tag(a, "XMP-dc:Subject") == "one"
    assert read_tag(a, "XMP-xmp:Rating") == "-1"
    assert _edit("--rating", "0", a, cwd=tmp_path).returncode == 0
    assert read_tag(a, "XMP-xmp:Rating") == "0"


def test_edit_only_given_fields(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg", {"IPTC:Caption-Abstract": "keep", "IPTC:Headline": "keep too"})
    assert _edit("--rating", "2", a, cwd=tmp_path).returncode == 0
    assert read_tag(a, "IPTC:Caption-Abstract") == "keep" and read_tag(a, "IPTC:Headline") == "keep too"


def test_edit_rejects_bad_values(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    assert _edit("--rating", "6", a, cwd=tmp_path).returncode == 1
    assert _edit("--rating", "two", a, cwd=tmp_path).returncode == 1
    assert _edit("--headline", "x", cwd=tmp_path).returncode == 1          # no files


def test_edit_dry_run_plans(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    before = _md5(a)
    proc = _edit("-n", "--headline", "Sunrise", "--keywords", "a, b", "--rating", "5", a, cwd=tmp_path,
                 env={"PHOTOSHELL_PROGRESS": "1"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    plans = [json.loads(line[len("@@plan "):]) for line in proc.stdout.splitlines() if line.startswith("@@plan ")]
    assert {(p["tag"], p["new"]) for p in plans} >= {("IPTC:Headline", "Sunrise"), ("XMP-photoshop:Headline", "Sunrise"),
                                                     ("IPTC:Keywords", "a"), ("IPTC:Keywords", "b"),
                                                     ("XMP-xmp:Rating", "5")}
    assert _md5(a) == before


def test_edit_webp_writes_xmp_and_reports(tmp_path):
    webp = tmp_path / "a.webp"
    subprocess.run(["convert", "-size", "32x24", "xc:gray", str(webp)], check=True)
    proc = _edit("--headline", "H", webp, cwd=tmp_path)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 3, out
    assert read_tag(webp, "XMP-photoshop:Headline") == "H"
    assert "IPTC:Headline" in out and "not stored" in out
    for ext in ("png", "tif"):
        f = tmp_path / ("b." + ext)
        subprocess.run(["convert", "-size", "32x24", "xc:gray", str(f)], check=True)
        assert _edit("--headline", "H", f, cwd=tmp_path).returncode == 0
        assert read_tag(f, "IPTC:Headline") == "H" == read_tag(f, "XMP-photoshop:Headline")


# ---- through the app ----

def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _wait(job_id, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            return job
        time.sleep(0.1)
    raise AssertionError("job %s still running" % job_id)


def _snapshot(folder):
    # IPTC:CodedCharacterSet stays UTF-8 after an undo by design (Phase 1 ruling): left out, as in snapshots.py
    out = subprocess.run(["exiftool", "-j", "-G1", "-a", "-n", "-r", "--System:all", "--File:all",
                          "-x", "IPTC:CodedCharacterSet", str(folder)],
                         capture_output=True, text=True).stdout
    return sorted(json.loads(out or "[]"), key=lambda r: r["SourceFile"])


def _edit_body(root, paths, fields):
    return {"enable_edit_metadata": True, "edit_fields": fields, "photo_dir": str(root),
            "files": {str(root): [str(p) for p in paths]}}


def test_edit_run_recorded_at_root_for_subfolder_photo(client, tmp_path):
    shoot = tmp_path / "shoot"
    a = make_jpeg(shoot / "day1" / "a.jpg")
    r = _post(client, "/api/run", _edit_body(shoot, [a], {"headline": "Sunrise", "rating": 3}))
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert read_tag(a, "IPTC:Headline") == "Sunrise" and read_tag(a, "XMP-xmp:Rating") == "3"
    listed = runs.list_runs(str(shoot))
    assert [(r["kind"], r["steps"], r["counts"]["changed"]) for r in listed] == [("edit", ["Edit metadata"], 1)]
    assert r.get_json()["run_id"] == listed[0]["id"]          # the viewer's Ctrl+Z undoes it


def test_edit_undo_restores_exactly(client, tmp_path):
    shoot = tmp_path / "shoot"
    a = make_jpeg(shoot / "a.jpg", {"IPTC:Caption-Abstract": "old caption", "IPTC:Keywords": ["x", "y"],
                                    "XMP-dc:Description": "xmp only"})
    b = make_jpeg(shoot / "b.jpg")
    original = _snapshot(shoot)
    r = _post(client, "/api/run", _edit_body(shoot, [a, b], {"caption": "", "keywords": ["one", "two"],
                                                              "headline": "H", "rating": -1}))
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert read_tag(a, "XMP-xmp:Rating") == "-1" and read_tag(b, "IPTC:Keywords") == "one, two"
    run_id = runs.list_runs(str(shoot))[0]["id"]
    u = _post(client, "/api/runs/%s/undo" % run_id, {"dir": str(shoot)})
    assert u.status_code == 202, u.get_json()
    assert _wait(u.get_json()["job_id"])["status"] == "done"
    assert _snapshot(shoot) == original


def test_edit_refuses_without_files(client, tmp_path):
    shoot = tmp_path / "shoot"
    make_jpeg(shoot / "a.jpg")
    r = _post(client, "/api/run", {"enable_edit_metadata": True, "edit_fields": {"rating": 2}, "photo_dir": str(shoot)})
    assert r.status_code == 400 and "photos" in r.get_json()["error"]
    r = _post(client, "/api/run", _edit_body(shoot, [shoot / "a.jpg"], {"rating": 9}))
    assert r.status_code == 400
    r = _post(client, "/api/run", _edit_body(shoot, [shoot / "a.jpg"], {"keywords": "not a list"}))
    assert r.status_code == 400


def test_edit_reindexes_only_the_photos_folder(client, tmp_path, monkeypatch):
    lib = tmp_path / "lib"
    a = make_jpeg(lib / "shoot" / "day1" / "a.jpg")
    (lib / ".photoshell").mkdir()
    (lib / ".photoshell" / "catalog.db").write_bytes(b"")
    queued = []
    monkeypatch.setattr(app_module, "_queue_catalog_update", lambda library, folder: queued.append((library, folder)) or True)
    body = _edit_body(lib, [a], {"rating": 5})
    body["library"] = str(lib)
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    _wait(r.get_json()["job_id"])
    assert queued == [(str(lib), str(lib / "shoot" / "day1"))]


# ---- different values per photo in one run (--values-from / edit_values) ----

def test_values_from_writes_each_file_its_own_values(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg", {"IPTC:Headline": "keep"})
    b = make_jpeg(tmp_path / "b b.jpg")
    values = tmp_path / "values.jsonl"
    values.write_text(json.dumps({"file": str(a), "caption": "First, with a comma", "rating": 4}) + "\n"
                      + json.dumps({"file": "b b.jpg", "caption": "Second\u00e9", "keywords": ["x", "y"],
                                    "gps": [-38.7745, -75.1393]}) + "\n")
    proc = _edit("--values-from", values, cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(a, "IPTC:Caption-Abstract") == "First, with a comma" and read_tag(a, "XMP-xmp:Rating") == "4"
    assert read_tag(a, "IPTC:Headline") == "keep" and read_tag(a, "IPTC:Keywords") == ""
    assert read_tag(b, "XMP-dc:Description") == "Second\u00e9" and read_tag(b, "IPTC:Keywords") == "x, y"
    assert abs(float(read_tag(b, "GPSLatitude", numeric=True)) + 38.7745) < 1e-6
    assert read_tag(b, "XMP-xmp:Rating") == ""
    # the per-field flags and values-from don't mix; a bad entry stops before anything is written
    assert _edit("--values-from", values, "--rating", "2", a, cwd=tmp_path).returncode == 1
    values.write_text(json.dumps({"file": str(a), "rating": 3}) + "\n" + json.dumps({"file": str(b), "rating": 9}) + "\n")
    proc = _edit("--values-from", values, cwd=tmp_path)
    assert proc.returncode == 1 and read_tag(a, "XMP-xmp:Rating") == "4"


def _values_body(root, entries):
    return {"enable_edit_metadata": True, "photo_dir": str(root),
            "edit_values": [{"file": str(p), "fields": f} for p, f in entries]}


def test_edit_values_is_one_run_one_undo(client, tmp_path):
    shoot = tmp_path / "shoot"
    a = make_jpeg(shoot / "full" / "a.jpg", {"IPTC:Caption-Abstract": "old"})
    b = make_jpeg(shoot / "b.jpg")
    original = _snapshot(shoot)
    r = _post(client, "/api/run", _values_body(shoot, [(a, {"caption": "Alpha"}), (b, {"caption": "Beta", "rating": 2})]))
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    assert read_tag(a, "IPTC:Caption-Abstract") == "Alpha" and read_tag(b, "IPTC:Caption-Abstract") == "Beta"
    listed = runs.list_runs(str(shoot))
    assert [(x["kind"], x["counts"]["changed"]) for x in listed] == [("edit", 2)]
    assert os.path.isfile(os.path.join(runs.run_dir(listed[0]), "values.jsonl"))
    u = _post(client, "/api/runs/%s/undo" % listed[0]["id"], {"dir": str(shoot)})
    assert u.status_code == 202, u.get_json()
    assert _wait(u.get_json()["job_id"])["status"] == "done"
    assert _snapshot(shoot) == original


def test_edit_values_rejects_bad_entries(client, tmp_path):
    shoot = tmp_path / "shoot"
    a = make_jpeg(shoot / "a.jpg")
    outside = make_jpeg(tmp_path / "elsewhere.jpg")
    bad = [
        (_values_body(shoot, [(outside, {"caption": "x"})]), "outside"),
        (_values_body(shoot, [(a, {"rating": 9})]), "rating"),
        (_values_body(shoot, [(a, {"colour": "red"})]), "colour"),
        (_values_body(shoot, [(a, {})]), "a.jpg"),
        (_values_body(shoot, [(a, {"caption": "x"}), (a, {"caption": "y"})]), "twice"),
        (dict(_values_body(shoot, [(a, {"caption": "x"})]), edit_fields={"rating": 1}), "not both"),
        (dict(_values_body(shoot, []), edit_values=[]), "edit_values"),
        (dict(_values_body(shoot, []), edit_values=[{"file": str(a)}]), "edit_values"),
    ]
    for body, reason in bad:
        r = _post(client, "/api/run", body)
        assert r.status_code == 400, (body, r.get_json())
        assert reason in r.get_json()["error"], (reason, r.get_json())
    assert read_tag(a, "IPTC:Caption-Abstract") == ""


def test_edit_reports_iptc_length_limits(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    long_headline, long_word = "H" * 300, "k" * 80
    proc = _edit("--headline", long_headline, "--keywords", long_word + ", ok", a, cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "too long for IPTC (kept whole in XMP)" in proc.stdout and "can't hold" not in proc.stdout
    assert read_tag(a, "XMP-photoshop:Headline") == long_headline and read_tag(a, "XMP-dc:Subject") == long_word + ", ok"
    assert len(read_tag(a, "IPTC:Headline")) == 256


def test_edit_headline_dash(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    proc = _edit("--headline", "-", a, cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(a, "IPTC:Headline") == "-" and read_tag(a, "XMP-photoshop:Headline") == "-"


def test_edit_requests_rejected_cleanly(client, tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    base = {"enable_edit_metadata": True, "photo_dir": str(tmp_path), "files": {str(tmp_path): [str(a)]}}
    for url in ("/api/run", "/api/preview"):
        for fields in ("x", ["rating"], {"keywords": ["a\u0000b"]}, {"headline": "a\u0000"}, {"rating": 9}):
            r = _post(client, url, dict(base, edit_fields=fields))
            assert r.status_code == 400, (url, fields, r.status_code, r.get_json())
        r = _post(client, url, dict(base, edit_values=[{"file": str(a), "fields": {"caption": "x\u0000"}}]))
        assert r.status_code == 400, (url, r.get_json())


def test_edit_webp_undo_exact(client, tmp_path):
    shoot = tmp_path / "shoot"
    shoot.mkdir()
    w = shoot / "a.webp"
    subprocess.run(["convert", "-size", "32x24", "xc:gray", str(w)], check=True)
    original = _snapshot(shoot)
    before = _md5(w)
    # stars go to XMP (WebP holds it); the caption's IPTC half can't be stored and is reported
    r = _post(client, "/api/run", _edit_body(shoot, [w], {"rating": 4, "caption": "A WebP"}))
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert read_tag(w, "XMP-xmp:Rating") == "4" and read_tag(w, "XMP-dc:Description") == "A WebP"
    assert "not stored" in app_module.job_manager.log_text(job["id"])
    run_id = runs.list_runs(str(shoot))[0]["id"]
    u = _post(client, "/api/runs/%s/undo" % run_id, {"dir": str(shoot)})
    assert u.status_code == 202, u.get_json()
    assert _wait(u.get_json()["job_id"])["status"] == "done"
    assert _snapshot(shoot) == original
    assert read_tag(w, "XMP-xmp:Rating") == "" and before


def test_iptc_cut_mid_character_is_too_long_not_missing(tmp_path):
    # 255 ASCII + "é" is 257 bytes: IPTC's 256-byte cut lands inside the "é"
    a = make_jpeg(tmp_path / "a.jpg")
    headline = "a" * 255 + "é"
    keyword = "k" * 63 + "é"
    proc = _edit("--headline", headline, "--keywords", keyword + ",short", a, cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "too long for IPTC (kept whole in XMP)" in proc.stdout, proc.stdout
    assert "not stored" not in proc.stdout
    assert read_tag(a, "XMP-photoshop:Headline") == headline
