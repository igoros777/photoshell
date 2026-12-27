"""Protect RAW originals: scripts/lib/raw_protect.py — the setting, the write rule, the shoot switches,
the "Hidden in PhotoShell" markers and the read rule."""

import importlib.util
import json
import os
import subprocess
import sys
import threading

import pytest

from script_helpers import SCRIPTS

LIB = SCRIPTS / "lib" / "raw_protect.py"


def _mod():
    spec = importlib.util.spec_from_file_location("raw_protect_mod", LIB)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _touch(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_the_setting_env_then_settings_then_on(monkeypatch, tmp_path):
    rp = _mod()
    monkeypatch.delenv("PHOTOSHELL_RAW_PROTECT", raising=False)
    assert rp.protected() is True                                   # no settings at all: the safe default
    data = tmp_path / "photoshell-data"
    _touch(data / "settings.json", json.dumps({"raw_protect": False}))
    assert rp.protected() is False
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "1")
    assert rp.protected() is True
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "0")
    assert rp.protected() is False


def test_the_write_rule(monkeypatch, tmp_path):
    rp = _mod()
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "1")
    older = tmp_path / "2019 Old shoot"
    with_side = _touch(older / "A.NEF")
    _touch(older / "A.xmp", "<x:xmpmeta/>")
    bare = _touch(older / "B.NEF")
    dng = _touch(older / "C.dng")
    jpeg = _touch(older / "D.jpg")
    assert rp.write_target(str(with_side)) == {"kind": "sidecar", "path": str(older / "A.xmp")}
    refused = rp.write_target(str(bare))
    assert refused["kind"] == "refuse" and refused["switch"] == "sidecars"
    assert refused["reason"] == ("An older shoot: Lightroom may already know this RAW, and a new sidecar could reset "
                                 "its develop settings when Lightroom reads it. Allow sidecars for this shoot to edit "
                                 "it here.")
    dng_refused = rp.write_target(str(dng))
    assert dng_refused["kind"] == "refuse" and dng_refused["switch"] == "dng_inside"
    assert dng_refused["reason"].startswith("A DNG keeps its metadata inside the file;")
    assert rp.write_target(str(jpeg)) == {"kind": "file", "path": str(jpeg)}
    monkeypatch.setattr(rp, "ingested", lambda path: True)              # (ingest.py's own rule has its tests)
    assert rp.write_target(str(bare)) == {"kind": "sidecar", "path": str(older / "B.xmp")}
    monkeypatch.setattr(rp, "ingested", lambda path: False)
    rp.set_shoot_policy(str(bare), sidecars=True)
    assert rp.write_target(str(bare)) == {"kind": "sidecar", "path": str(older / "B.xmp")}
    rp.set_shoot_policy(str(dng), dng_inside=True)
    assert rp.write_target(str(dng)) == {"kind": "file", "path": str(dng)}
    assert rp.shoot_policy(str(bare)) == {"sidecars": True, "dng_inside": True}
    # protection off: today's rule (no sidecar, not ingested: the RAW itself)
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "0")
    other = _touch(tmp_path / "elsewhere" / "E.NEF")
    assert rp.write_target(str(other)) == {"kind": "file", "path": str(other)}


def test_the_shoot_is_the_folder_with_originals_and_processed(tmp_path):
    rp = _mod()
    shoot = tmp_path / "2026-10-10 Winterthur"
    (shoot / "processed").mkdir(parents=True)
    raw = _touch(shoot / "originals" / "photo_cameras" / "Z9" / "photos" / "raw" / "DSC_1.NEF")
    assert rp.shoot_of(str(raw)) == str(shoot)
    loose = _touch(tmp_path / "loose" / "X.NEF")
    assert rp.shoot_of(str(loose)) == str(tmp_path / "loose")
    rp.set_shoot_policy(str(raw), sidecars=True)
    assert json.loads((shoot / ".photoshell" / "raw_policy.json").read_text()) == {"sidecars": True, "dng_inside": False}


def test_markers_round_trip_follow_renames_and_survive_a_crash(tmp_path):
    rp = _mod()
    raw = _touch(tmp_path / "s" / "A.NEF")
    rp.hide(str(raw), "gps", "47.5,8.7", None)
    entry = rp.markers(str(raw))["gps"]
    assert entry["raw"] == rp.fingerprint("47.5,8.7") and entry["sidecar"] is None and entry["at"]
    rp.keep_hidden(str(raw), "gps", "40.0,1.0")
    assert rp.markers(str(raw))["gps"]["sidecar"] == rp.fingerprint("40.0,1.0")
    renamed = tmp_path / "s" / "2026-10-10_Winterthur_0001.NEF"
    rp.rename(str(raw), str(renamed))
    assert rp.markers(str(raw)) == {} and "gps" in rp.markers(str(renamed))
    rp.unhide(str(renamed), "gps")
    assert rp.markers(str(renamed)) == {}
    assert rp.marker_mtime(str(renamed)) and rp.marker_mtime(str(raw))       # (the catalog re-reads both)
    # a crash between staging and committing: the pending change is finished or dropped on the next read
    gone = 2 ** 22 + 1                                           # (no such process: the writer crashed)
    rp.stage(str(renamed), [("hide", "caption", "Raw caption", None)], owner=gone)
    assert (tmp_path / "s" / ".photoshell" / "pending" / (renamed.name + ".json")).exists()
    rp.reconcile(str(tmp_path / "s"), sidecar_has=lambda path, field: False)  # the sidecar lost it: the hide holds
    assert "caption" in rp.markers(str(renamed))
    rp.stage(str(renamed), [("set", "caption")], owner=gone)
    rp.reconcile(str(tmp_path / "s"), sidecar_has=lambda path, field: False)  # the set never reached the sidecar
    assert "caption" in rp.markers(str(renamed))
    assert not list((tmp_path / "s" / ".photoshell" / "pending").glob("*.json"))
    # a writer still at work: its journal waits for its own commit
    rp.stage(str(renamed), [("hide", "headline", "H", None)])
    rp.reconcile(str(tmp_path / "s"), sidecar_has=lambda path, field: True)
    assert "headline" not in rp.markers(str(renamed))
    rp.commit(str(renamed))
    assert "headline" in rp.markers(str(renamed))


def test_two_writers_on_one_folder_keep_both_changes(tmp_path):
    rp = _mod()
    raws = [_touch(tmp_path / "s" / ("P%02d.NEF" % i)) for i in range(20)]
    threads = [threading.Thread(target=rp.hide, args=(str(r), "caption", "c%d" % i, None)) for i, r in enumerate(raws)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all("caption" in rp.markers(str(r)) for r in raws)


def test_the_read_rule(tmp_path):
    rp = _mod()
    raw = _touch(tmp_path / "s" / "A.NEF")
    record = {"SourceFile": str(raw), "Caption-Abstract": "Sidecar caption", "GPSLatitude": 47.5, "GPSLongitude": 8.7,
              "Keywords": ["tree"]}
    out, hidden, conflicts = rp.apply_markers(str(raw), record, {})
    assert out == record and hidden == [] and conflicts == []
    rp.hide(str(raw), "gps", "47.5,8.7", None)
    out, hidden, conflicts = rp.apply_markers(str(raw), record, {})
    assert "GPSLatitude" not in out and "GPSLongitude" not in out and out["Caption-Abstract"] == "Sidecar caption"
    assert hidden == ["gps"] and conflicts == []
    # set outside PhotoShell after it was hidden (Lightroom wrote a position into the sidecar)
    out, hidden, conflicts = rp.apply_markers(str(raw), record, {"GPSLatitude": 40.0, "GPSLongitude": 1.0})
    assert hidden == ["gps"] and conflicts == ["gps"] and "GPSLatitude" not in out


def test_the_check_command_names_the_refused_files(monkeypatch, tmp_path):
    raw = _touch(tmp_path / "old" / "B.NEF")
    jpeg = _touch(tmp_path / "old" / "D.jpg")
    env = dict(os.environ, PHOTOSHELL_RAW_PROTECT="1")
    proc = subprocess.run([sys.executable, str(LIB), "check", str(raw), str(jpeg)], capture_output=True, text=True,
                          env=env)
    assert proc.returncode == 4
    lines = [json.loads(l[len("@@refused "):]) for l in proc.stdout.splitlines() if l.startswith("@@refused ")]
    assert [l["file"] for l in lines] == [str(raw)] and lines[0]["switch"] == "sidecars"
    proc = subprocess.run([sys.executable, str(LIB), "target", str(jpeg)], capture_output=True, text=True, env=env)
    assert proc.returncode == 0 and json.loads(proc.stdout) == {"kind": "file", "path": str(jpeg)}


def test_a_fingerprint_is_sha256():
    """(change detection only, but no weak hash on location or caption values: CodeQL)"""
    import hashlib
    rp = _mod()
    assert rp.fingerprint("47.5,8.7") == hashlib.sha256(b"47.5,8.7").hexdigest()[:12]
    assert rp.fingerprint("") is None and rp.fingerprint(None) is None
