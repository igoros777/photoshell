"""scripts/lib/cull_index.py: each shot's sharpness, similarity hash, capture time and
focus point, kept in <folder>/.photoshell/cull.json."""

import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import time

import pytest

from script_helpers import SCRIPTS, make_jpeg, make_nef, needs_tools, write_tags

pytestmark = needs_tools("convert", "exiftool")

ENGINE = SCRIPTS / "lib" / "cull_index.py"


def _mod():
    spec = importlib.util.spec_from_file_location("cull_index_mod", ENGINE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _convert(path, *args):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["convert", *map(str, args), str(path)], check=True)
    return path


def _scene(path, size="512x384"):
    """A photo-like image: a gradient with a light disc and a dark box."""
    return _convert(path, "-size", size, "gradient:gray20-gray80", "-fill", "white", "-draw",
                    "circle 120,120 170,170", "-fill", "black", "-draw", "rectangle 300,200 450,330")


def _run(folder, *args, timeout=120):
    return subprocess.run([sys.executable, str(ENGINE), str(folder), *map(str, args)],
                          capture_output=True, text=True, timeout=timeout)


def _progress(stdout):
    return [json.loads(line.split(" ", 1)[1]) for line in stdout.splitlines() if line.startswith("@@progress ")]


def _index(folder):
    return json.loads((folder / ".photoshell" / "cull.json").read_text())


def test_sharper_scores_higher(tmp_path):
    mod = _mod()
    sharp = _convert(tmp_path / "sharp.jpg", "-size", "512x512", "pattern:checkerboard")
    blurred = _convert(tmp_path / "blurred.jpg", sharp, "-blur", "0x3")
    s, b = mod.sharpness(mod.decode(str(sharp))), mod.sharpness(mod.decode(str(blurred)))
    assert 0 <= b < s <= 1, (s, b)


def test_dhash_ignores_blur_and_size(tmp_path):
    mod = _mod()
    original = _scene(tmp_path / "scene.jpg")
    blurred = _convert(tmp_path / "blurred.jpg", original, "-blur", "0x3")
    smaller = _convert(tmp_path / "smaller.jpg", original, "-resize", "50%")
    noise = _convert(tmp_path / "noise.jpg", "-seed", "7", "-size", "512x384", "xc:", "+noise", "Random")
    h = mod.dhash(mod.decode(str(original)))
    assert len(h) == 16 and int(h, 16) >= 0
    dist = lambda other: bin(int(h, 16) ^ int(mod.dhash(mod.decode(str(other))), 16)).count("1")
    assert dist(blurred) <= 2 and dist(smaller) <= 2
    assert dist(noise) > 20


def test_focus_from_af_orientations():
    mod = _mod()
    fx, fy = mod.focus_from_af(1797, 2752, 8256, 5504, 8)
    assert (round(fx, 4), round(fy, 4)) == (0.5, 0.7823)
    u, v = 1797 / 8256, 2752 / 5504
    assert mod.focus_from_af(1797, 2752, 8256, 5504, 1) == pytest.approx((u, v))
    assert mod.focus_from_af(1797, 2752, 8256, 5504, 3) == pytest.approx((1 - u, 1 - v))
    assert mod.focus_from_af(1797, 2752, 8256, 5504, 6) == pytest.approx((1 - v, u))
    assert mod.focus_from_af(1797, 2752, 0, 5504, 1) is None
    assert mod.focus_from_af(None, 2752, 8256, 5504, 1) is None


def test_sharpest_cell_finds_the_detail(tmp_path):
    mod = _mod()
    img = _convert(tmp_path / "detail.jpg", "-size", "800x800", "xc:gray50", "(", "-size", "100x100",
                   "pattern:checkerboard", ")", "-geometry", "+600+100", "-composite")
    fx, fy = mod.sharpest_cell(mod.decode(str(img)))
    assert 0.75 <= fx <= 0.875 and 0.125 <= fy <= 0.25, (fx, fy)


def test_index_written_and_reused(tmp_path):
    folder = tmp_path / "shoot"
    a = _scene(folder / "jpg" / "DSC_0001.JPG")
    write_tags(a, {"DateTimeOriginal": "2026:10:10 16:30:47", "SubSecTimeOriginal": "07", "Model": "NIKON Z 9"})
    _scene(folder / "jpg" / "DSC_0002.JPG")
    proc = _run(folder)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(_progress(proc.stdout)) == 2
    entries = _index(folder)["entries"]
    assert sorted(entries) == ["jpg/DSC_0001.JPG", "jpg/DSC_0002.JPG"]
    e = entries["jpg/DSC_0001.JPG"]
    assert e["dto"] == "2026:10:10 16:30:47" and e["model"] == "NIKON Z 9"
    import calendar
    assert e["time"] == pytest.approx(calendar.timegm((2026, 10, 10, 16, 30, 47)) + 0.07)
    assert 0 <= e["sharpness"] <= 1 and len(e["hash"]) == 16 and len(e["focus"]) == 2
    assert entries["jpg/DSC_0002.JPG"]["time"] is None
    assert _progress(_run(folder).stdout) == []                      # all valid: nothing to do
    os.utime(a, (time.time() + 100, time.time() + 100))               # touched only
    assert _progress(_run(folder).stdout) == []
    write_tags(a, {"Rating": 3})                                       # a star written into the file
    assert _progress(_run(folder).stdout) == []
    assert _index(folder)["entries"]["jpg/DSC_0001.JPG"]["size"] == a.stat().st_size
    write_tags(a, {"DateTimeOriginal": "2026:10:10 16:31:00"})        # another photo now
    assert [p["file"] for p in _progress(_run(folder).stdout)] == ["jpg/DSC_0001.JPG"]


def test_files_from_and_skipped_folders(tmp_path):
    folder = tmp_path / "shoot"
    for rel in ("a/DSC_1.JPG", "_rejects/a/DSC_2.JPG", ".hidden/DSC_3.JPG", "a/clip.mov"):
        _scene(folder / rel) if rel.endswith(".JPG") else (folder / rel).write_bytes(b"x")
    assert _run(folder).returncode == 0
    assert sorted(_index(folder)["entries"]) == ["a/DSC_1.JPG"]
    listed = tmp_path / "list.txt"
    listed.write_text(str(folder / "_rejects/a/DSC_2.JPG") + "\n")
    assert _run(folder, "--files-from", listed).returncode == 0
    assert sorted(_index(folder)["entries"]) == ["_rejects/a/DSC_2.JPG", "a/DSC_1.JPG"]
    assert _run(folder, "--workers", "x").returncode == 1
    assert _run(tmp_path / "missing").returncode == 1


def test_raw_only_shot_is_scored(tmp_path):
    folder = tmp_path / "shoot"
    make_nef(folder / "raw" / "DSC_0001.NEF", {"DateTimeOriginal": "2026:10:10 16:30:47", "Model": "NIKON Z 9"},
             size="1200x800", color="gray")          # (a RAW read by Pillow must be more than a thumbnail)
    proc = _run(folder)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    e = _index(folder)["entries"]["raw/DSC_0001.NEF"]
    assert "error" not in e and len(e["hash"]) == 16 and e["model"] == "NIKON Z 9"


def test_unreadable_file_is_reported(tmp_path):
    folder = tmp_path / "shoot"
    _scene(folder / "DSC_0001.JPG")
    (folder / "DSC_0002.JPG").write_text("not a photo")
    proc = _run(folder)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    entries = _index(folder)["entries"]
    assert entries["DSC_0002.JPG"]["error"] and "hash" not in entries["DSC_0002.JPG"]
    assert len(entries["DSC_0001.JPG"]["hash"]) == 16
    assert _progress(_run(folder).stdout) == []                         # not retried while unchanged


def test_cancel_keeps_finished_entries(tmp_path):
    folder = tmp_path / "shoot"
    big = _convert(tmp_path / "big.jpg", "-seed", "3", "-size", "3000x2000", "xc:", "+noise", "Random")
    folder.mkdir()
    for i in range(30):
        shutil.copy(big, folder / ("DSC_%04d.JPG" % i))
    proc = subprocess.Popen([sys.executable, str(ENGINE), str(folder), "--workers", "1"],
                            stdout=subprocess.PIPE, text=True)
    seen = 0
    for line in proc.stdout:
        if line.startswith("@@progress "):
            seen += 1
            proc.send_signal(signal.SIGTERM)
            break
    rest = proc.stdout.read()
    assert proc.wait(timeout=60) == 143
    seen += rest.count("@@progress ")
    entries = _index(folder)["entries"]
    assert seen <= len(entries) < 30
    second = _run(folder, "--workers", "1", timeout=300)
    assert second.returncode == 0 and len(_progress(second.stdout)) == 30 - len(entries)
    assert len(_index(folder)["entries"]) == 30


def test_index_never_writes_outside_its_folder(tmp_path):
    folder = tmp_path / "shoot"
    _scene(folder / "DSC_0001.JPG")
    before = {p for p in tmp_path.rglob("*")}
    assert _run(folder).returncode == 0
    after = {p for p in tmp_path.rglob("*")}
    assert sorted(str(p.relative_to(tmp_path)) for p in after - before) == ["shoot/.photoshell",
                                                                             "shoot/.photoshell/cull.json"]


def test_saves_prune_gone_files_only_at_the_end(tmp_path, monkeypatch):
    """2.4.1: pruning stats every entry; the saves every 20 files don't, the last one does."""
    mod = _mod()
    folder = tmp_path / "shoot"
    folder.mkdir()
    mod.save(str(folder), {"gone.JPG": {"size": 1, "mtime_ns": 1, "error": "x"}}, prune=False)
    assert "gone.JPG" in _index(folder)["entries"]
    mod.save(str(folder), {"gone.JPG": {"size": 1, "mtime_ns": 1, "error": "x"}}, prune=True)
    assert _index(folder)["entries"] == {}
    for i in range(21):
        _scene(folder / ("DSC_%04d.JPG" % i))
    calls = []
    real = mod.save
    monkeypatch.setattr(mod, "save", lambda f, e, prune=False: (calls.append(prune), real(f, e, prune=prune)))
    files = sorted(str(p) for p in folder.glob("*.JPG"))
    assert mod.run(str(folder), files, 2) == 0
    assert calls == [False, True]


def test_a_stop_during_the_last_save_leaves_no_temp_file(tmp_path):
    """2.4.1: SIGTERM while the final index is written: cull.json stays whole and no temp file is left."""
    folder = tmp_path / "shoot"
    _scene(folder / "DSC_0001.JPG")
    probe = tmp_path / "probe.py"
    probe.write_text("""
import importlib.util, json, os, signal, sys
spec = importlib.util.spec_from_file_location("e", %r)
e = importlib.util.module_from_spec(spec); spec.loader.exec_module(e)
real_dump = json.dump
hit = []
def dump(obj, fh, **kw):          # the final save: stopped half-way through writing (once)
    if not hit:
        hit.append(1)
        fh.write('{"version": 1, "entr')
        os.kill(os.getpid(), signal.SIGTERM)
    real_dump(obj, fh, **kw)
e.json.dump = dump
sys.exit(e.main([%r, "--workers", "1"]))
""" % (str(ENGINE), str(folder)))
    proc = subprocess.run([sys.executable, str(probe)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 143, (proc.returncode, proc.stdout, proc.stderr)
    side = folder / ".photoshell"
    assert [p.name for p in side.iterdir() if p.name != "cull.json"] == [], list(side.iterdir())
    assert "DSC_0001.JPG" in _index(folder)["entries"]             # and the index is whole


def test_a_raw_without_a_preview_is_scored_from_its_largest_image(tmp_path):
    """2.4.1: Pillow's first image of a RAW is often its thumbnail; the largest one is used, and
    a RAW with nothing but a thumbnail is reported, not scored from it."""
    mod = _mod()
    small = _convert(tmp_path / "small.png", "-size", "160x120", "xc:gray50")
    large = _convert(tmp_path / "large.png", "-size", "1200x800", "gradient:")
    nef = tmp_path / "DSC_0001.NEF"
    subprocess.run(["convert", str(small), str(large), "tiff:" + str(nef)], check=True)     # two pages
    assert mod.decode(str(nef)).size == (1200, 800)
    thumb_only = tmp_path / "DSC_0002.NEF"
    subprocess.run(["convert", str(small), "tiff:" + str(thumb_only)], check=True)
    with pytest.raises(ValueError, match="preview"):
        mod.decode(str(thumb_only))


def test_retry_errors_reads_unreadable_files_again(tmp_path):
    """2.4.1: a shot that couldn't be read (a file locked for a moment) can be tried again."""
    folder = tmp_path / "shoot"
    _scene(folder / "DSC_0001.JPG")
    (folder / "DSC_0002.JPG").write_text("not a photo")
    assert _run(folder).returncode == 3
    assert _progress(_run(folder).stdout) == []                     # not retried on its own
    proc = _run(folder, "--retry-errors")
    assert [p["file"] for p in _progress(proc.stdout)] == ["DSC_0002.JPG"] and proc.returncode == 3
