"""scripts/move_rejects.sh and the Cull's "Move rejects": each rejected shot (RAW,
JPG and sidecar) moves whole to <shoot>/_rejects/<the same path>, or not at all,
in one run that Runs › Undo moves back."""

import json
import os
import time

import pytest

import app as app_module
from script_helpers import make_jpeg, make_nef, needs_tools, run_script, write_stub
from test_edit_metadata import _snapshot

pytestmark = needs_tools("convert", "exiftool")

PHOTOS = "originals/photo_cameras/Z9/photos"


@pytest.fixture
def shoot(tmp_path):
    root = tmp_path / "lib" / "2026-10-10 Winterthur"
    (root / "processed").mkdir(parents=True)
    for n in (1, 2, 3):
        make_jpeg(root / PHOTOS / "jpg" / ("DSC_%d.JPG" % n), {"Rating": -1})
        make_nef(root / PHOTOS / "raw" / ("DSC_%d.NEF" % n))
    (root / PHOTOS / "raw" / "DSC_1.xmp").write_text('<x:xmpmeta xmlns:x="adobe:ns:meta/"></x:xmpmeta>')
    return root


def _pair(root, n):
    return [root / PHOTOS / "jpg" / ("DSC_%d.JPG" % n), root / PHOTOS / "raw" / ("DSC_%d.NEF" % n)]


def _shots(tmp_path, shots):
    path = tmp_path / "shots.tsv"
    path.write_text("".join("\t".join(str(f) for f in shot) + "\n" for shot in shots))
    return path


def _run(root, shots_file, *extra, stub_dir=None):
    return run_script("move_rejects.sh", ["--root", root, "--shots-from", shots_file, *extra], cwd=root,
                      stub_dir=stub_dir, env={"PHOTOSHELL_PROGRESS": "1"})


def _renames(stdout):
    return [json.loads(line.split(" ", 1)[1]) for line in stdout.splitlines() if line.startswith("@@rename ")]


def _rel(root, path):
    return os.path.relpath(path, root)


def _rejected(root, path):
    return root / "_rejects" / os.path.relpath(path, root)


def test_move_rejects_moves_pairs_and_sidecars(shoot, tmp_path):
    one, two = _pair(shoot, 1), _pair(shoot, 2)
    proc = _run(shoot, _shots(tmp_path, [one, [two[1]]]))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    side = shoot / PHOTOS / "raw" / "DSC_1.xmp"
    for path in one + [two[1], side]:
        assert not path.exists() and _rejected(shoot, path).is_file(), path
    assert two[0].exists()                                  # not listed: stays
    moved = {(_rel(shoot, r["from"]), _rel(shoot, r["to"])) for r in _renames(proc.stdout)}
    assert moved == {(_rel(shoot, p), _rel(shoot, _rejected(shoot, p))) for p in one + [two[1], side]}


def test_move_dry_run_moves_nothing(shoot, tmp_path):
    one = _pair(shoot, 1)
    proc = _run(shoot, _shots(tmp_path, [one]), "-n")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert all(p.exists() for p in one) and not (shoot / "_rejects").exists()
    assert len(_renames(proc.stdout)) == 3                  # JPG, NEF, sidecar


def test_move_keeps_a_pair_together_on_a_clash(shoot, tmp_path):
    one, two = _pair(shoot, 1), _pair(shoot, 2)
    taken = _rejected(shoot, one[0])
    make_jpeg(taken)                                          # a JPG of that name is already in _rejects
    three = _pair(shoot, 3)
    side_taken = _rejected(shoot, shoot / PHOTOS / "raw" / "DSC_3.xmp")
    (shoot / PHOTOS / "raw" / "DSC_3.xmp").write_text("<x/>")
    side_taken.parent.mkdir(parents=True, exist_ok=True)
    side_taken.write_text("someone's")                         # the sidecar's name is taken
    proc = _run(shoot, _shots(tmp_path, [one, two, three]))
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert all(p.exists() for p in one + three), "a shot with a taken name stays whole"
    assert (shoot / PHOTOS / "raw" / "DSC_1.xmp").exists()
    assert all(not p.exists() and _rejected(shoot, p).exists() for p in two)
    assert "DSC_1.JPG" in proc.stdout + proc.stderr and "DSC_3.xmp" in proc.stdout + proc.stderr
    assert side_taken.read_text() == "someone's"


def test_move_rolls_back_when_the_second_file_fails(shoot, tmp_path):
    one = _pair(shoot, 1)
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "mv", 'for a in "$@"; do [[ "$a" == */_rejects/*DSC_1.JPG ]] && exit 1; done\nexec /bin/mv "$@"')
    proc = _run(shoot, _shots(tmp_path, [[one[1], one[0]]]), stub_dir=bin_dir)     # the NEF first, then the JPG
    assert proc.returncode == 3, proc.stdout + proc.stderr
    side = shoot / PHOTOS / "raw" / "DSC_1.xmp"
    assert all(p.exists() for p in one + [side]), proc.stdout + proc.stderr
    assert not any((shoot / "_rejects").rglob("*.*"))
    from snapshots import final_paths
    renames = [(r["from"], r["to"]) for r in _renames(proc.stdout)]
    assert renames and all(final_paths(renames).get(str(p), str(p)) == str(p) for p in one + [side])


def test_move_refuses_files_outside_the_root_or_not_listed(shoot, tmp_path):
    outside = make_jpeg(tmp_path / "elsewhere" / "x.jpg")
    one, two = _pair(shoot, 1), _pair(shoot, 2)
    listed = tmp_path / "files.txt"
    listed.write_text("".join(str(p) + "\n" for p in one + [two[0]]))          # not two's NEF
    proc = _run(shoot, _shots(tmp_path, [[outside], one, two]), "--files-from", listed)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert outside.exists() and all(p.exists() for p in two)
    assert all(not p.exists() for p in one)
    assert _run(shoot, tmp_path / "missing.tsv").returncode == 1
    assert run_script("move_rejects.sh", ["--shots-from", _shots(tmp_path, [one])], cwd=shoot).returncode == 1


# ---- through the page ----

def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _wait(job_id, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            return job
        time.sleep(0.05)
    raise AssertionError("job still running")


def _layout_free(snapshot):
    from snapshots import is_layout
    return [{k: v for k, v in rec.items() if not is_layout(k.split(":", 1)[-1]) and not is_layout(k)}
            for rec in snapshot]


def test_move_rejects_through_the_page_and_undo(client, shoot):
    before = _layout_free(_snapshot(shoot))
    one, two = _pair(shoot, 1), _pair(shoot, 2)
    body = {"enable_move_rejects": True, "photo_dir": str(shoot), "include_originals": True,
            "move_shots": [[str(p) for p in one], [str(p) for p in two]]}
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    import runs
    (run,) = runs.list_runs(str(shoot))
    assert run["kind"] == "run" and run["counts"]["renamed"] == 5            # 2 JPGs, 2 NEFs, a sidecar
    # recorded at the shoot, and listed in the culled folder's Runs too (where its Undo is needed)
    for folder in (shoot / PHOTOS, shoot / PHOTOS / "jpg"):
        listed = client.get("/api/runs", query_string={"dir": str(folder)}).get_json()["runs"]
        assert [x["id"] for x in listed] == [run["id"]], folder
    listed = client.get("/api/photos", query_string={"path": str(shoot / PHOTOS), "recursive": 1}).get_json()
    assert sorted(f["name"] for f in listed["files"]) == ["DSC_3.JPG", "DSC_3.NEF"]
    assert (shoot / "_rejects" / PHOTOS / "raw" / "DSC_1.xmp").is_file()
    u = _post(client, "/api/runs/%s/undo" % run["id"], {"dir": str(shoot)})
    assert u.status_code == 202, u.get_json()
    assert _wait(u.get_json()["job_id"])["status"] == "done"
    assert all(p.exists() for p in one + two) and (shoot / PHOTOS / "raw" / "DSC_1.xmp").is_file()
    assert _layout_free(_snapshot(shoot)) == before


def test_move_request_is_checked(client, shoot, tmp_path):
    one = [str(p) for p in _pair(shoot, 1)]
    base = {"enable_move_rejects": True, "photo_dir": str(shoot), "include_originals": True}
    outside = make_jpeg(tmp_path / "elsewhere.jpg")
    r = _post(client, "/api/run", dict(base, move_shots=[one, [str(outside)]]))
    assert r.status_code == 400 and "outside" in r.get_json()["error"]
    r = _post(client, "/api/run", dict(base, move_shots=[one, [one[0]]]))
    assert r.status_code == 400 and "twice" in r.get_json()["error"]
    assert _post(client, "/api/run", dict(base, move_shots="x")).status_code == 400
    assert _post(client, "/api/run", dict(base, move_shots=[])).status_code == 400
    r = _post(client, "/api/run", dict(base, move_shots=[one], include_originals=False))
    assert r.status_code == 400 and "reference originals" in r.get_json()["error"]
    assert all(os.path.exists(p) for p in one)


def _catalog_paths(lib):
    import sqlite3
    conn = sqlite3.connect(str(lib / ".photoshell" / "catalog.db"))
    try:
        return sorted(r[0] for r in conn.execute("SELECT file_path FROM photos"))
    finally:
        conn.close()


def _catalog_idle(timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline and any(j.get("kind") == "catalog" for j in app_module.job_manager.active_jobs()):
        time.sleep(0.2)
    time.sleep(0.2)
    while time.time() < deadline and any(j.get("kind") == "catalog" for j in app_module.job_manager.active_jobs()):
        time.sleep(0.2)


def test_the_catalog_follows_a_move_and_its_undo(client, shoot):
    lib = shoot.parent
    proc = run_script("catalog_build.sh", ["-d", lib / ".photoshell" / "catalog.db", lib], cwd=lib)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    before = _catalog_paths(lib)
    one = [str(p) for p in _pair(shoot, 1)]
    r = _post(client, "/api/run", {"enable_move_rejects": True, "photo_dir": str(shoot), "include_originals": True,
                                   "library": str(lib), "move_shots": [one]})
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    _catalog_idle()
    moved = _catalog_paths(lib)
    assert not any(p in moved for p in one) and not any("/_rejects/" in p for p in moved)   # 2.4.1: not indexed
    import runs
    (run,) = runs.list_runs(str(shoot))
    u = _post(client, "/api/runs/%s/undo" % run["id"], {"dir": str(shoot), "library": str(lib)})
    assert _wait(u.get_json()["job_id"])["status"] == "done"
    _catalog_idle()
    assert _catalog_paths(lib) == before                 # no stale _rejects rows left behind


def test_the_catalog_leaves_rejects_out(tmp_path):
    lib = tmp_path / "lib"
    make_jpeg(lib / "shoot" / "a.jpg")
    make_jpeg(lib / "shoot" / "_rejects" / "b.jpg")
    make_jpeg(lib / "other" / "_Rejects" / "c.jpg")
    db = lib / ".photoshell" / "catalog.db"
    names = lambda: sorted(os.path.basename(p) for p in _catalog_paths(lib))
    assert run_script("catalog_build.sh", ["-d", db, lib], cwd=lib).returncode == 0
    assert names() == ["a.jpg", "c.jpg"]                  # the exact name (a case-sensitive volume)
    proc = run_script("catalog_build.sh", ["-d", db, lib], cwd=lib, env={"PHOTOSHELL_SKIP_REJECTS": "ci"})
    assert proc.returncode == 0 and names() == ["a.jpg"]  # any spelling where the volume folds case


def test_an_update_drops_rejects_a_2_4_0_catalog_indexed(tmp_path):
    """Final review (2.4.1) I1: 2.4.0 indexed _rejects; an Update must drop those rows (the
    CHANGELOG says so), and an update started inside _rejects mustn't add any."""
    import sqlite3
    lib = tmp_path / "lib"
    make_jpeg(lib / "shoot" / "a.jpg")
    reject = make_jpeg(lib / "shoot" / "_rejects" / "x" / "r.jpg")
    db = lib / ".photoshell" / "catalog.db"
    assert run_script("catalog_build.sh", ["-d", db, lib], cwd=lib).returncode == 0
    conn = sqlite3.connect(str(db))                     # the row 2.4.0's build would have made
    cols = [r[1] for r in conn.execute("PRAGMA table_info(photos)") if r[1] != "id"]
    conn.execute("INSERT INTO photos (%s) SELECT %s FROM photos WHERE file_name = 'a.jpg'" % (
        ", ".join(cols), ", ".join("?" if c == "file_path" else c for c in cols)), (str(reject),))
    conn.commit()
    conn.close()
    assert any("/_rejects/" in p for p in _catalog_paths(lib))
    assert run_script("catalog_build.sh", ["-d", db, "-m", "update", lib], cwd=lib).returncode == 0
    assert [os.path.basename(p) for p in _catalog_paths(lib)] == ["a.jpg"]
    proc = run_script("catalog_build.sh", ["-d", db, "-m", "update", reject.parent], cwd=lib)
    assert proc.returncode == 0 and [os.path.basename(p) for p in _catalog_paths(lib)] == ["a.jpg"]
