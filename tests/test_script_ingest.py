"""ingest_card.sh: a camera card into a shoot (Create Project Folders' layout),
verified, without duplicates or overwrites, and never writing the card."""

import json
import os

import pytest

from script_helpers import make_jpeg, make_nef, needs_tools, run_script

pytestmark = needs_tools("convert", "exiftool", "python3")

Z9 = {"Make": "NIKON CORPORATION", "Model": "NIKON Z 9"}


def _shot(n):
    return dict(Z9, DateTimeOriginal="2026:10:10 10:00:0%d" % n, SubSecTimeOriginal="%d1" % n)


@pytest.fixture
def card(tmp_path):
    """A stand-in Z9 card: three NEF+JPG pairs, a video, the camera's placeholder file."""
    root = tmp_path / "card"
    folder = root / "DCIM" / "100NCZ_9"
    for n in (1, 2, 3):
        make_jpeg(folder / ("DSC_000%d.JPG" % n), _shot(n), color="gray%d" % (n * 20))
        make_nef(folder / ("DSC_000%d.NEF" % n), _shot(n), color="gray%d" % (n * 20))
    (folder / "DSC_0004.MOV").write_bytes(b"\x00\x00\x00\x14ftypqt  " + b"\x00" * 64)
    (root / "NIKON001.DSC").write_bytes(b"\x00" * 1024)
    (root / "System Volume Information").mkdir()
    (root / "System Volume Information" / "IndexerVolumeGuid").write_bytes(b"x")
    return root


def ingest(card, *args, cwd=None, env=None, stub_dir=None, timeout=120):
    run_env = {"PHOTOSHELL_PROGRESS": "1"}
    run_env.update(env or {})
    return run_script("ingest_card.sh", [str(card)] + [str(a) for a in args], cwd=cwd or card.parent,
                      env=run_env, stub_dir=stub_dir, timeout=timeout)


def lines(proc, kind):
    out = []
    for line in proc.stdout.splitlines():
        if line.startswith("@@%s " % kind):
            out.append(json.loads(line.split(" ", 1)[1]))
    return out


def by_name(proc):
    return {os.path.basename(e["src"]): e for e in lines(proc, "ingest")}


def tree(root):
    """Every path below ``root`` with its size and mtime."""
    out = {}
    for folder, dirs, files in os.walk(root):
        for name in dirs + files:
            p = os.path.join(folder, name)
            st = os.lstat(p)
            out[os.path.relpath(p, root)] = (st.st_size if name in files else None, st.st_mtime_ns)
    return out


def test_plan_routes_by_camera_and_type(tmp_path, card):
    lib = tmp_path / "lib"
    lib.mkdir()
    proc = ingest(card, "--library", lib, "--name", "Winterthur", "-n")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    files = by_name(proc)
    shoot = lib / "2026-10-10 Winterthur"
    z9 = shoot / "originals" / "photo_cameras" / "Z9"
    nef, jpg, mov = files["DSC_0001.NEF"], files["DSC_0001.JPG"], files["DSC_0004.MOV"]
    assert nef["dest"] == str(z9 / "photos" / "raw" / "DSC_0001.NEF") and nef["kind"] == "raw"
    assert jpg["dest"] == str(z9 / "photos" / "jpg" / "DSC_0001.JPG") and jpg["kind"] == "jpg"
    assert mov["dest"] == str(z9 / "videos" / "original" / "DSC_0004.MOV") and mov["kind"] == "video"
    for e in (nef, jpg, mov):
        assert e["action"] == "copy" and e["camera"] == "NIKON Z 9" and e["equipment"] == "photo_cameras/Z9"
        assert e["size"] == os.path.getsize(e["src"]) and e["id"]
    other = files["NIKON001.DSC"]
    assert other["action"] == "other" and other["dest"] is None and other["kind"] == "other"
    assert "IndexerVolumeGuid" not in files
    summary = lines(proc, "ingest-summary")[0]
    assert summary["shoot"] == str(shoot) and summary["date"] == "2026-10-10"
    assert (summary["copy"], summary["skip"], summary["other"]) == (7, 0, 1)
    assert summary["bytes"] == sum(e["size"] for e in files.values() if e["action"] == "copy")
    assert summary["free"] > 0
    cam = summary["cameras"]["NIKON Z 9"]
    assert (cam["equipment"], cam["raw"], cam["jpg"], cam["video"]) == ("photo_cameras/Z9", 3, 3, 1)
    assert cam["unknown"] is False


def test_plan_unknown_camera_and_mapping(tmp_path, card):
    make_jpeg(card / "DCIM" / "100CANON" / "IMG_0001.JPG",
              {"Make": "Canon", "Model": "Canon EOS R5", "DateTimeOriginal": "2026:10:10 11:00:00"})
    lib = tmp_path / "lib"
    proc = ingest(card, "--library", lib, "--name", "Winterthur", "-n")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    canon = by_name(proc)["IMG_0001.JPG"]
    assert canon["equipment"] == "photo_cameras/EOSR5" and canon["camera_unknown"] is True
    assert canon["dest"].endswith("/originals/photo_cameras/EOSR5/photos/jpg/IMG_0001.JPG")
    assert lines(proc, "ingest-summary")[0]["cameras"]["Canon EOS R5"]["unknown"] is True
    proc = ingest(card, "--library", lib, "--name", "Winterthur", "--camera", "Canon EOS R5=photo_cameras/R5", "-n")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    canon = by_name(proc)["IMG_0001.JPG"]
    assert canon["equipment"] == "photo_cameras/R5" and not canon.get("camera_unknown")
    assert canon["dest"].endswith("/originals/photo_cameras/R5/photos/jpg/IMG_0001.JPG")
    # a mapping onto a camera the config lists: X-T3 (Fujifilm's model name matches as is)
    make_jpeg(card / "DCIM" / "101_FUJI" / "DSCF0001.JPG", {"Make": "FUJIFILM", "Model": "X-T3"})
    fuji = by_name(ingest(card, "--library", lib, "--name", "W", "-n"))["DSCF0001.JPG"]
    assert fuji["equipment"] == "photo_cameras/X-T3" and not fuji.get("camera_unknown")
    for bad in ("Canon EOS R5", "Canon EOS R5=R5", "Canon EOS R5=a/b/c", "=photo_cameras/R5", "X=../etc"):
        proc = ingest(card, "--library", lib, "--name", "W", "--camera", bad, "-n")
        assert proc.returncode == 1, bad


def test_plan_date_and_shoot_name(tmp_path, card):
    lib = tmp_path / "lib"
    proc = ingest(card, "--library", lib, "--name", "Winterthur", "--date", "2026-11-01", "-n")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    summary = lines(proc, "ingest-summary")[0]
    assert summary["shoot"] == str(lib / "2026-11-01 Winterthur") and summary["date"] == "2026-11-01"
    existing = tmp_path / "shoots" / "2026-10-10 Existing"
    existing.mkdir(parents=True)
    proc = ingest(card, "--shoot", existing, "-n")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert lines(proc, "ingest-summary")[0]["shoot"] == str(existing)
    assert by_name(proc)["DSC_0001.NEF"]["dest"].startswith(str(existing / "originals" / "photo_cameras" / "Z9"))
    for bad in (["--library", lib, "--name", "W", "--date", "2026-13-01"], ["--library", lib, "--name", "a/b"],
                ["--library", lib], ["--shoot", existing, "--library", lib, "--name", "W"], [],
                ["--shoot", tmp_path / "missing"], ["--library", lib, "--name", "W", "--bogus"]):
        proc = ingest(card, *bad, "-n")
        assert proc.returncode == 1, (bad, proc.stdout + proc.stderr)
    proc = ingest(tmp_path / "no-card", "--library", lib, "--name", "W", "-n")
    assert proc.returncode == 1


def test_plan_writes_nothing(tmp_path, card):
    lib = tmp_path / "lib"
    lib.mkdir()
    before = (tree(card), tree(lib))
    proc = ingest(card, "--library", lib, "--name", "Winterthur", "-n")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (tree(card), tree(lib)) == before
    assert not (lib / "2026-10-10 Winterthur").exists()
    # the human summary, without machine lines
    plain = run_script("ingest_card.sh", [str(card), "--library", str(lib), "--name", "Winterthur", "-n"],
                       cwd=tmp_path)
    assert plain.returncode == 0 and "@@" not in plain.stdout
    assert "Dry run" in plain.stdout and "NIKON Z 9" in plain.stdout and "NIKON001.DSC" in plain.stdout


def test_shot_id_matches_the_undo_identity(tmp_path, card):
    import snapshots
    proc = ingest(card, "--library", tmp_path / "lib", "--name", "W", "-n")
    files = by_name(proc)
    for name in ("DSC_0001.JPG", "DSC_0001.NEF"):
        src = files[name]["src"]
        snap = snapshots.snapshot([src])[0][src]
        assert files[name]["id"] == snap[snapshots.IDENTITY], name
