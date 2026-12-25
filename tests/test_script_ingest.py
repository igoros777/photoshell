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


# ---------------------------------------------------------------------------
# Copying (Task 7)
# ---------------------------------------------------------------------------

import hashlib
import shutil
import signal
import subprocess
import time

from script_helpers import SCRIPTS, write_stub

ZERO = "0" * 64
# Hashes like sha256sum, except the copy of DSC_0002.JPG, which never matches
WRONG_SHA = r'''
"$REAL_SHA" "$@" | sed -E '/\.DSC_0002\.JPG\.ps-ingest$/ s/^[0-9a-f]{64}/%s/'
''' % ZERO
SLOW_SHA = 'sleep 0.6; exec "$REAL_SHA" "$@"'


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def _manifest(shoot):
    path = shoot / ".photoshell" / "ingested.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def _shoot(tmp_path):
    return tmp_path / "lib" / "2026-10-10 Winterthur"


def _run(tmp_path, card, *extra, **kw):
    return ingest(card, "--library", tmp_path / "lib", "--name", "Winterthur", *extra, **kw)


def _media(shoot):
    """The shoot's files (not its .photoshell records), relative to it."""
    out = []
    for folder, dirs, files in os.walk(shoot):
        dirs[:] = [d for d in dirs if d != ".photoshell"]
        out += [os.path.relpath(os.path.join(folder, f), shoot) for f in files]
    return sorted(out)


def _temps(*roots):
    return [os.path.join(f, n) for r in roots for f, _, names in os.walk(r) for n in names if n.endswith(".ps-ingest")]


Z9_DIR = "originals/photo_cameras/Z9"
ALL = sorted([Z9_DIR + "/photos/raw/DSC_000%d.NEF" % n for n in (1, 2, 3)]
             + [Z9_DIR + "/photos/jpg/DSC_000%d.JPG" % n for n in (1, 2, 3)]
             + [Z9_DIR + "/videos/original/DSC_0004.MOV"])


def test_ingest_copies_and_verifies(tmp_path, card):
    proc = _run(tmp_path, card)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    shoot = _shoot(tmp_path)
    assert (shoot / "processed" / "photos" / "exports" / "full").is_dir()      # Create Project Folders' layout
    assert _media(shoot) == ALL
    done = lines(proc, "ingested")
    assert len(done) == 7
    for e in done:
        assert _sha(e["src"]) == _sha(e["dest"]) == e["sha256"]
        assert os.stat(e["src"]).st_mtime_ns == os.stat(e["dest"]).st_mtime_ns
        assert e["size"] == os.path.getsize(e["dest"])
    assert _manifest(shoot) == done
    assert {(e["kind"], bool(e["id"])) for e in done} == {("raw", True), ("jpg", True), ("video", True)}
    assert _temps(shoot) == []


def test_ingest_never_writes_the_card(tmp_path, card):
    marker = tmp_path / "marker"
    before = tree(card)
    time.sleep(0.05)
    marker.write_text("")
    os.utime(marker)
    proc = _run(tmp_path, card)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert tree(card) == before
    newer = subprocess.run(["find", str(card), "-newer", str(marker)], capture_output=True, text=True).stdout.split()
    assert newer == []


def test_ingest_cancel_leaves_no_temp_files(tmp_path, card):
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "sha256sum", SLOW_SHA)
    env = dict(os.environ, PHOTOSHELL_PROGRESS="1", REAL_SHA=shutil.which("sha256sum"),
               PATH=str(bin_dir) + os.pathsep + os.environ["PATH"])
    proc = subprocess.Popen(["bash", str(SCRIPTS / "ingest_card.sh"), str(card), "--library", str(tmp_path / "lib"),
                             "--name", "Winterthur"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            env=env, start_new_session=True)
    seen = []
    for line in proc.stdout:
        seen.append(line)
        if line.startswith("@@ingested "):
            break
    time.sleep(0.3)                                  # inside the next file's check
    os.killpg(proc.pid, signal.SIGTERM)
    proc.wait(timeout=20)
    shoot = _shoot(tmp_path)
    assert _temps(shoot, card) == [], "".join(seen)
    recorded = _manifest(shoot)
    assert 1 <= len(recorded) < 7
    for e in recorded:
        assert os.path.exists(e["dest"]) and _sha(e["dest"]) == e["sha256"]
    again = _run(tmp_path, card)
    assert again.returncode == 0, again.stdout + again.stderr
    assert _media(shoot) == ALL                      # nothing twice, no "(2)"
    assert len(_manifest(shoot)) == 7


def test_ingest_skips_what_is_there(tmp_path, card):
    assert _run(tmp_path, card).returncode == 0
    shoot = _shoot(tmp_path)
    stamps = {p: os.stat(shoot / p).st_mtime_ns for p in ALL}
    proc = _run(tmp_path, card)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert {e["action"] for e in lines(proc, "ingest") if e["kind"] != "other"} == {"skip"}
    assert lines(proc, "ingested") == []
    summary = lines(proc, "ingest-summary")[0]
    assert (summary["copy"], summary["skip"], summary["bytes"]) == (0, 7, 0)
    assert {p: os.stat(shoot / p).st_mtime_ns for p in ALL} == stamps
    assert len(_manifest(shoot)) == 7


def test_ingest_completes_a_half_copied_pair(tmp_path, card):
    assert _run(tmp_path, card).returncode == 0
    shoot = _shoot(tmp_path)
    # an earlier ingest that copied DSC_0001.NEF but stopped before its JPG
    (shoot / Z9_DIR / "photos/jpg/DSC_0001.JPG").unlink()
    kept = [e for e in _manifest(shoot) if not e["dest"].endswith("DSC_0001.JPG")]
    (shoot / ".photoshell" / "ingested.jsonl").write_text("".join(json.dumps(e) + "\n" for e in kept))
    proc = _run(tmp_path, card)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert [os.path.basename(e["dest"]) for e in lines(proc, "ingested")] == ["DSC_0001.JPG"]
    assert _media(shoot) == ALL


def test_ingest_suffixes_both_files_of_a_clashing_pair(tmp_path, card):
    shoot = _shoot(tmp_path)
    other = dict(Z9, DateTimeOriginal="2025:01:01 09:00:00", SubSecTimeOriginal="99")
    make_nef(shoot / Z9_DIR / "photos/raw/DSC_0001.NEF", other)     # another shot, same name (the counter wrapped)
    make_jpeg(shoot / Z9_DIR / "photos/jpg/DSC_0001.JPG", other)
    theirs = {p: _sha(shoot / Z9_DIR / p) for p in ("photos/raw/DSC_0001.NEF", "photos/jpg/DSC_0001.JPG")}
    proc = ingest(card, "--shoot", shoot)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    plan = by_name(proc)
    assert plan["DSC_0001.NEF"]["action"] == "clash" and plan["DSC_0001.JPG"]["action"] == "clash"
    assert plan["DSC_0001.NEF"]["dest"].endswith("/photos/raw/DSC_0001 (2).NEF")
    assert plan["DSC_0001.JPG"]["dest"].endswith("/photos/jpg/DSC_0001 (2).JPG")
    assert {p: _sha(shoot / Z9_DIR / p) for p in theirs} == theirs            # nothing overwritten
    assert _sha(shoot / Z9_DIR / "photos/raw/DSC_0001 (2).NEF") == _sha(card / "DCIM/100NCZ_9/DSC_0001.NEF")
    # one file of a pair clashing: the other is already there under the plain name
    (shoot / Z9_DIR / "photos/jpg/DSC_0002.JPG").unlink()
    make_jpeg(shoot / Z9_DIR / "photos/jpg/DSC_0002.JPG", other)
    (shoot / Z9_DIR / "photos/raw/DSC_0001 (2).NEF").unlink()
    (shoot / ".photoshell" / "ingested.jsonl").unlink()
    proc = ingest(card, "--shoot", shoot)
    plan = by_name(proc)
    assert plan["DSC_0002.NEF"]["action"] == "skip"
    assert plan["DSC_0002.JPG"]["action"] == "clash" and plan["DSC_0002.JPG"]["dest"].endswith("DSC_0002 (2).JPG")
    # DSC_0001.JPG (2) is there (this card's): its NEF takes the same suffix
    assert plan["DSC_0001.JPG"]["action"] == "skip" and plan["DSC_0001.JPG"]["dest"].endswith("DSC_0001 (2).JPG")
    assert plan["DSC_0001.NEF"]["dest"].endswith("DSC_0001 (2).NEF") and plan["DSC_0001.NEF"]["action"] == "clash"


def test_ingest_skips_shots_since_rejected_or_renamed(tmp_path, card):
    assert _run(tmp_path, card).returncode == 0
    shoot = _shoot(tmp_path)
    for name, sub in (("DSC_0002.NEF", "photos/raw"), ("DSC_0002.JPG", "photos/jpg")):
        target = shoot / "_rejects" / Z9_DIR / sub / name
        target.parent.mkdir(parents=True, exist_ok=True)
        os.rename(shoot / Z9_DIR / sub / name, target)
    os.rename(shoot / Z9_DIR / "photos/raw/DSC_0003.NEF", shoot / Z9_DIR / "photos/raw/Winterthur_0003.NEF")
    os.rename(shoot / Z9_DIR / "photos/jpg/DSC_0003.JPG", shoot / Z9_DIR / "photos/jpg/Winterthur_0003.JPG")
    proc = _run(tmp_path, card)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert lines(proc, "ingested") == []
    # without the ingest records, a reject is still recognised in _rejects/
    (shoot / ".photoshell" / "ingested.jsonl").unlink()
    plan = by_name(_run(tmp_path, card, "-n"))
    assert plan["DSC_0002.NEF"]["action"] == "skip" and plan["DSC_0002.JPG"]["action"] == "skip"


def test_ingest_verify_failure_exit_3(tmp_path, card):
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "sha256sum", WRONG_SHA)
    proc = _run(tmp_path, card, stub_dir=bin_dir, env={"REAL_SHA": shutil.which("sha256sum")})
    assert proc.returncode == 3, proc.stdout + proc.stderr
    shoot = _shoot(tmp_path)
    assert Z9_DIR + "/photos/jpg/DSC_0002.JPG" not in _media(shoot)
    assert len(_media(shoot)) == 6 and _temps(shoot) == []
    assert not [e for e in _manifest(shoot) if e["dest"].endswith("DSC_0002.JPG")]
    assert "FAIL" in proc.stdout and "DSC_0002.JPG" in proc.stdout


# Hashes like sha256sum, except the copy of DJI_0002.JPG, which never matches
WRONG_SHA_DJI = r'''
"$REAL_SHA" "$@" | sed -E '/\.DJI_0002\.JPG\.ps-ingest$/ s/^[0-9a-f]{64}/%s/'
''' % ZERO


def test_rerun_after_a_failed_copy_copies_a_burst_sibling(tmp_path):
    # a burst in one second, without sub-seconds: three shots with the same identity
    card = tmp_path / "dji"
    shot = {"Make": "DJI", "Model": "FC3582", "DateTimeOriginal": "2026:10:10 12:00:00"}
    for n in (1, 2, 3):
        make_jpeg(card / "DCIM" / "100MEDIA" / ("DJI_000%d.JPG" % n), shot)
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "sha256sum", WRONG_SHA_DJI)
    lib = tmp_path / "lib"
    first = ingest(card, "--library", lib, "--name", "Drone", stub_dir=bin_dir, env={"REAL_SHA": shutil.which("sha256sum")})
    assert first.returncode == 3, first.stdout + first.stderr
    again = ingest(card, "--library", lib, "--name", "Drone")
    assert again.returncode == 0, again.stdout + again.stderr
    assert [os.path.basename(e["dest"]) for e in lines(again, "ingested")] == ["DJI_0002.JPG"]
    shoot = lib / "2026-10-10 Drone"
    assert sorted(p.name for p in shoot.rglob("DJI_*.JPG")) == ["DJI_0001.JPG", "DJI_0002.JPG", "DJI_0003.JPG"]


def test_ingest_refuses_a_shoot_on_the_card(tmp_path, card):
    (card / "myshoot").mkdir()
    before = tree(card)
    for args in (["--shoot", card / "myshoot"], ["--library", card, "--name", "Oops"],
                 ["--library", card / "DCIM", "--name", "Oops", "-n"]):
        proc = ingest(card, *args)
        assert proc.returncode == 1 and "card" in proc.stderr, (args, proc.stdout + proc.stderr)
        assert tree(card) == before
    # nor the card folder inside the shoot (copying a shoot into itself)
    shoot = tmp_path / "shoot"
    (shoot / "inbox").mkdir(parents=True)
    proc = ingest(shoot / "inbox", "--shoot", shoot)
    assert proc.returncode == 1


def test_ingest_from_a_folder_inside_the_library_is_fine(tmp_path, card):
    # a card dumped into the library first, then ingested into a shoot beside it
    lib = tmp_path / "lib"
    dump = lib / "card dump"
    shutil.copytree(card, dump)
    proc = ingest(dump, "--library", lib, "--name", "Winterthur", "-n")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert lines(proc, "ingest-summary")[0]["shoot"] == str(lib / "2026-10-10 Winterthur")


def test_ingest_sweeps_stale_temp_files(tmp_path, card):
    assert _run(tmp_path, card).returncode == 0
    shoot = _shoot(tmp_path)
    stale = shoot / Z9_DIR / "photos/raw/.DSC_0001.NEF.ps-ingest"
    stale.write_bytes(b"half a copy")                       # left by a run killed mid-copy
    proc = _run(tmp_path, card)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not stale.exists() and _temps(shoot) == []


def test_ingest_reads_the_card_once_per_file(tmp_path, card):
    """2.4.1: the card's file is hashed while it's copied; sha256sum reads only the copy back."""
    import shutil
    from script_helpers import write_stub
    bin_dir = tmp_path / "bin"
    log = tmp_path / "sha.log"
    write_stub(bin_dir, "sha256sum", 'echo "$@" >> "$SHA_LOG"; exec "$REAL_SHA" "$@"')
    proc = _run(tmp_path, card, stub_dir=bin_dir, env={"REAL_SHA": shutil.which("sha256sum"), "SHA_LOG": str(log)})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    calls = log.read_text().splitlines()
    assert calls and not any(str(card) in c for c in calls), calls          # never the card's files
    assert all(".ps-ingest" in c for c in calls)
    assert _media(_shoot(tmp_path)) == ALL


def test_ingest_reports_progress_inside_a_large_file(tmp_path):
    root = tmp_path / "card"
    folder = root / "DCIM" / "100NCZ_9"
    make_jpeg(folder / "DSC_0001.JPG", _shot(1))
    big = folder / "DSC_0002.MOV"
    big.write_bytes(os.urandom(40 << 20))
    proc = ingest(root, "--library", tmp_path / "lib", "--name", "Big", "--date", "2026-10-10")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    inside = [p for p in lines(proc, "progress") if p.get("file") == "DSC_0002.MOV" and "bytes" in p]
    assert len(inside) >= 2, lines(proc, "progress")
    done = [p["bytes"] for p in inside]
    assert done == sorted(done) and done[-1] <= os.path.getsize(folder / "DSC_0001.JPG") + (40 << 20)


def test_a_skip_from_the_records_keeps_its_suffix_for_the_partner(tmp_path, card):
    """2.4.1: the JPG went in as "DSC_0001 (2).JPG" (a clash); its NEF, copied later, takes (2) too."""
    shoot = _shoot(tmp_path)
    other = dict(Z9, DateTimeOriginal="2025:01:01 09:00:00", SubSecTimeOriginal="99")
    make_jpeg(shoot / Z9_DIR / "photos/jpg/DSC_0001.JPG", other)            # another shot's JPG of that name
    assert ingest(card, "--shoot", shoot).returncode == 0
    nef = shoot / Z9_DIR / "photos/raw/DSC_0001 (2).NEF"
    assert nef.exists()
    # the NEF never made it (an ingest stopped before it): gone, and not in the records
    nef.unlink()
    kept = [e for e in _manifest(shoot) if not e["dest"].endswith("DSC_0001 (2).NEF")]
    (shoot / ".photoshell" / "ingested.jsonl").write_text("".join(json.dumps(e) + "\n" for e in kept))
    proc = ingest(card, "--shoot", shoot)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    plan = by_name(proc)
    assert plan["DSC_0001.JPG"]["action"] == "skip"
    assert plan["DSC_0001.NEF"]["dest"].endswith("/photos/raw/DSC_0001 (2).NEF"), plan["DSC_0001.NEF"]
