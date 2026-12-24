"""XMP sidecars: where PhotoShell's edit of a proprietary RAW goes (an existing
sidecar; a new one only for RAWs PhotoShell ingested; else inside the RAW), and undo."""

import hashlib
import json
import os
import subprocess

import pytest

from script_helpers import make_jpeg, make_nef, needs_tools, read_tag, run_script
from test_edit_metadata import _post, _snapshot, _wait

import runs
import snapshots

pytestmark = needs_tools("convert", "exiftool", "python3")

Z9 = {"Make": "NIKON CORPORATION", "Model": "NIKON Z 9", "XMP-xmp:CreatorTool": "NIKON Z 9 Ver.05.31"}
RAW_DIR = "originals/photo_cameras/Z9/photos/raw"


def _shot(n):
    return dict(Z9, DateTimeOriginal="2026:10:10 10:00:0%d" % n, SubSecTimeOriginal="%d1" % n)


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def _shoot(root, ingested, names=("DSC_0001.NEF", "DSC_0002.NEF")):
    """A shoot with NEFs; ``ingested``: its ingest records name them."""
    (root / "processed").mkdir(parents=True, exist_ok=True)
    lines = []
    for n, name in enumerate(names, 1):
        path = make_nef(root / RAW_DIR / name, _shot(n)) if name.upper().endswith((".NEF", ".DNG")) \
            else make_jpeg(root / RAW_DIR / name, _shot(n))
        ident = snapshots.snapshot([str(path)])[0][str(path)][snapshots.IDENTITY]
        kind = {".nef": "raw", ".dng": "dng"}.get(path.suffix.lower(), "jpg")
        lines.append({"src": "/card/DCIM/100NCZ_9/" + name, "dest": str(path), "sha256": "0" * 64, "id": ident,
                      "kind": kind, "size": path.stat().st_size})
    if ingested:
        (root / ".photoshell").mkdir(exist_ok=True)
        (root / ".photoshell" / "ingested.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    return root / RAW_DIR


@pytest.fixture
def new_shoot(tmp_path):
    return _shoot(tmp_path / "2026-10-10 Ingested", ingested=True)


@pytest.fixture
def old_shoot(tmp_path):
    return _shoot(tmp_path / "2024-05-01 Older", ingested=False)


def _edit(*args, env=None, cwd=None):
    return run_script("edit_metadata.sh", [str(a) for a in args], cwd=cwd or os.getcwd(), env=env)


def test_ingested_raw_gets_a_new_sidecar(new_shoot):
    nef = new_shoot / "DSC_0001.NEF"
    before = _sha(nef)
    proc = _edit("--rating", "3", nef)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    side = new_shoot / "DSC_0001.xmp"
    assert side.is_file() and read_tag(side, "XMP-xmp:Rating") == "3"
    assert read_tag(side, "XMP-xmp:CreatorTool") == "NIKON Z 9 Ver.05.31"      # started from the NEF's own XMP
    assert _sha(nef) == before
    assert "DSC_0001.xmp" in proc.stdout
    # a renamed ingested RAW is still known by its identity
    os.rename(nef, new_shoot / "Winterthur_0001.NEF")
    os.unlink(side)
    assert _edit("--caption", "C", new_shoot / "Winterthur_0001.NEF").returncode == 0
    assert read_tag(new_shoot / "Winterthur_0001.xmp", "XMP-dc:Description") == "C"


def test_edit_goes_into_an_existing_sidecar(old_shoot):
    nef = old_shoot / "DSC_0001.NEF"
    side = old_shoot / "DSC_0001.xmp"
    subprocess.run(["exiftool", "-q", "-XMP-xmp:Rating=1", str(side)], check=True)
    before = _sha(nef)
    proc = _edit("--caption", "A caption", "--keywords", "tree, sky", "--headline", "H", "--gps", "-38.7745,-75.1393",
                 nef)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _sha(nef) == before
    assert read_tag(side, "XMP-dc:Description") == "A caption" and read_tag(side, "XMP-xmp:Rating") == "1"
    assert read_tag(side, "XMP-dc:Subject") == "tree, sky" and read_tag(side, "XMP-photoshop:Headline") == "H"
    assert abs(float(read_tag(side, "XMP:GPSLatitude", numeric=True)) + 38.7745) < 1e-6
    assert abs(float(read_tag(side, "XMP:GPSLongitude", numeric=True)) + 75.1393) < 1e-6
    assert read_tag(side, "IPTC:Caption-Abstract") == ""
    assert "not stored" not in proc.stdout
    assert _edit("--clear-gps", nef).returncode == 0 and read_tag(side, "XMP:GPSLatitude") == ""


def test_old_shoot_raw_without_sidecar_is_edited_in_place(old_shoot):
    nef = old_shoot / "DSC_0001.NEF"
    proc = _edit("--rating", "3", nef)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(nef, "XMP-xmp:Rating") == "3"
    assert not (old_shoot / "DSC_0001.xmp").exists()


def test_inside_mode_still_uses_an_existing_sidecar(new_shoot):
    env = {"PHOTOSHELL_RAW_EDITS": "inside"}
    assert _edit("--rating", "2", new_shoot / "DSC_0001.NEF", env=env).returncode == 0
    assert read_tag(new_shoot / "DSC_0001.NEF", "XMP-xmp:Rating") == "2"
    assert not (new_shoot / "DSC_0001.xmp").exists()
    side = new_shoot / "DSC_0002.xmp"
    subprocess.run(["exiftool", "-q", "-XMP-xmp:Label=Red", str(side)], check=True)
    before = _sha(new_shoot / "DSC_0002.NEF")
    assert _edit("--rating", "4", new_shoot / "DSC_0002.NEF", env=env).returncode == 0
    assert read_tag(side, "XMP-xmp:Rating") == "4" and _sha(new_shoot / "DSC_0002.NEF") == before


def test_edit_keeps_lightrooms_sidecar_settings(old_shoot):
    side = old_shoot / "DSC_0001.xmp"
    subprocess.run(["exiftool", "-q", "-XMP-crs:Exposure2012=+0.50", "-XMP-crs:WhiteBalance=As Shot",
                    "-XMP-crs:ProcessVersion=11.0", "-XMP-xmp:Rating=2", str(side)], check=True)
    assert _edit("--caption", "From PhotoShell", old_shoot / "DSC_0001.NEF").returncode == 0
    assert read_tag(side, "XMP-crs:Exposure2012") == "+0.50"
    assert read_tag(side, "XMP-crs:WhiteBalance") == "As Shot" and read_tag(side, "XMP-crs:ProcessVersion") == "11.0"
    assert read_tag(side, "XMP-xmp:Rating") == "2" and read_tag(side, "XMP-dc:Description") == "From PhotoShell"


def _api_edit(client, folder, paths, fields):
    body = {"enable_edit_metadata": True, "edit_fields": fields, "photo_dir": str(folder),
            "files": {str(folder): [str(p) for p in paths]}}
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    assert _wait(r.get_json()["job_id"])["status"] == "done"
    return runs.list_runs(str(folder))[0]


def _undo(client, folder, run_id):
    u = _post(client, "/api/runs/%s/undo" % run_id, {"dir": str(folder)})
    assert u.status_code == 202, u.get_json()
    assert _wait(u.get_json()["job_id"])["status"] == "done"
    return runs.list_runs(str(folder))[0]


def test_sidecar_edit_undo_deletes_a_created_sidecar(client, new_shoot):
    nef = new_shoot / "DSC_0001.NEF"
    original = _snapshot(new_shoot)
    run = _api_edit(client, new_shoot, [nef], {"rating": 3, "caption": "Dawn"})
    side = new_shoot / "DSC_0001.xmp"
    assert read_tag(side, "XMP-xmp:Rating") == "3"
    changes = client.get("/api/runs/%s/changes" % run["id"], query_string={"dir": str(new_shoot)}).get_json()["items"]
    created = [c for c in changes if c["path"].endswith("DSC_0001.xmp")]
    assert created and created[0].get("created") is True and created[0]["tags"]["XMP-xmp:Rating"] == [None, "3"]
    assert created[0]["raw"] == str(nef)              # the Changes list names the RAW the sidecar belongs to
    undo = _undo(client, new_shoot, run["id"])
    assert not side.exists() and undo.get("skipped_items") == []
    assert _snapshot(new_shoot) == original
    # undoing the undo brings the sidecar back
    _undo(client, new_shoot, undo["id"])
    assert read_tag(side, "XMP-xmp:Rating") == "3" and read_tag(side, "XMP-dc:Description") == "Dawn"


def test_sidecar_edit_undo_leaves_it_if_changed_since(client, new_shoot):
    nef = new_shoot / "DSC_0001.NEF"
    side = new_shoot / "DSC_0001.xmp"
    # a field added by hand since: the sidecar stays with it; what the run wrote is taken back
    run = _api_edit(client, new_shoot, [nef], {"rating": 3})
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-XMP-xmp:Label=Green", str(side)], check=True)
    undo = _undo(client, new_shoot, run["id"])
    assert side.exists() and read_tag(side, "XMP-xmp:Label") == "Green"
    assert read_tag(side, "XMP-xmp:Rating") == "" and undo["skipped_items"] == []
    # a field the run wrote, changed by hand since: kept, and said so
    os.unlink(side)
    run = _api_edit(client, new_shoot, [new_shoot / "DSC_0002.NEF"], {"rating": 3})
    side2 = new_shoot / "DSC_0002.xmp"
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-XMP-xmp:Rating=5", str(side2)], check=True)
    undo = _undo(client, new_shoot, run["id"])
    assert read_tag(side2, "XMP-xmp:Rating") == "5"
    assert [(s["what"], s["reason"]) for s in undo["skipped_items"]] == [("XMP-xmp:Rating", "changed since")]


def test_undoing_two_edits_newest_first_removes_the_created_sidecar(client, new_shoot):
    nef = new_shoot / "DSC_0001.NEF"
    original = _snapshot(new_shoot)
    first = _api_edit(client, new_shoot, [nef], {"rating": 4})          # makes the sidecar
    second = _api_edit(client, new_shoot, [nef], {"caption": "Fountain at dusk"})
    assert _undo(client, new_shoot, second["id"])["skipped_items"] == []
    undo = _undo(client, new_shoot, first["id"])
    assert undo["skipped_items"] == [] and not (new_shoot / "DSC_0001.xmp").exists()
    assert _snapshot(new_shoot) == original


def test_existing_sidecar_edit_undo_restores_its_tags(client, old_shoot):
    side = old_shoot / "DSC_0001.xmp"
    subprocess.run(["exiftool", "-q", "-XMP-xmp:Rating=1", "-XMP-crs:Exposure2012=+0.50", str(side)], check=True)
    original = _snapshot(old_shoot)
    run = _api_edit(client, old_shoot, [old_shoot / "DSC_0001.NEF"], {"rating": 5})
    assert read_tag(side, "XMP-xmp:Rating") == "5"
    _undo(client, old_shoot, run["id"])
    assert _snapshot(old_shoot) == original


def test_jpg_and_dng_are_always_in_place(tmp_path):
    folder = _shoot(tmp_path / "2026-10-11 Mixed", ingested=True, names=("DSC_0001.JPG", "DSC_0002.DNG"))
    for name in ("DSC_0001.JPG", "DSC_0002.DNG"):
        proc = _edit("--rating", "4", folder / name)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert read_tag(folder / name, "XMP-xmp:Rating") == "4"
    assert not list(folder.glob("*.xmp"))


def test_clearing_a_field_of_a_raw_with_a_sidecar_clears_it_everywhere(client, old_shoot):
    nef = old_shoot / "DSC_0001.NEF"
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-IPTC:Caption-Abstract=Raw caption",
                    "-XMP-dc:Description=Raw caption", "-GPSLatitude=41.5", "-GPSLatitudeRef=N", "-GPSLongitude=70.2",
                    "-GPSLongitudeRef=W", "-IPTC:Headline=Raw headline", str(nef)], check=True)
    side = old_shoot / "DSC_0001.xmp"
    subprocess.run(["exiftool", "-q", "-n", "-XMP-dc:Description=Newer caption", "-XMP-exif:GPSLatitude=47.5",
                    "-XMP-exif:GPSLongitude=8.72", "-XMP-xmp:Rating=2", str(side)], check=True)

    def content():
        return [{k: v for k, v in rec.items() if k.rpartition(":")[2] not in snapshots.LAYOUT_TAGS}
                for rec in _snapshot(old_shoot)]
    original = content()
    proc = _edit("--caption", "", "--clear-gps", nef)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "cleared in the RAW file too" in proc.stdout
    for path in (side, nef):
        assert read_tag(path, "XMP-dc:Description") == "" and read_tag(path, "GPSLatitude") == "", path
    assert read_tag(nef, "IPTC:Caption-Abstract") == ""
    assert read_tag(nef, "IPTC:Headline") == "Raw headline" and read_tag(side, "XMP-xmp:Rating") == "2"
    # through the page: one run, undone on both files
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-IPTC:Caption-Abstract=Raw caption",
                    "-XMP-dc:Description=Raw caption", "-GPSLatitude=41.5", "-GPSLatitudeRef=N", "-GPSLongitude=70.2",
                    "-GPSLongitudeRef=W", str(nef)], check=True)
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-n", "-XMP-dc:Description=Newer caption",
                    "-XMP-exif:GPSLatitude=47.5", "-XMP-exif:GPSLongitude=8.72", str(side)], check=True)
    original = content()
    run = _api_edit(client, old_shoot, [nef], {"caption": "", "gps": None})
    assert read_tag(nef, "IPTC:Caption-Abstract") == "" and read_tag(side, "XMP-dc:Description") == ""
    _undo(client, old_shoot, run["id"])
    assert content() == original
