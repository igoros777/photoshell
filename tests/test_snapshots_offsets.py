"""File-layout offsets (where a RAW keeps its embedded previews) aren't metadata changes."""

import os
import shutil

import pytest

from script_helpers import make_jpeg, needs_tools, read_tag
from test_edit_metadata import _post, _wait

import runs
import snapshots

# A real camera RAW to copy (never edited in place): PHOTOSHELL_TEST_NEF names one.
TEST_NEF = os.environ.get("PHOTOSHELL_TEST_NEF", "")


def test_snapshot_drops_layout_tags():
    record = {"SourceFile": "/x/DSC_0001.NEF", "SubIFD:JpgFromRawStart": 1390592,
              "SubIFD2:OtherImageStart": 348672, "IFD0:PreviewImageStart": 5, "MPF0:MPImageStart": 9,
              "IFD0:ThumbnailOffset": 239484, "SubIFD1:StripOffsets": 7075328, "IFD0:TileOffsets": 1,
              "XMP-xmp:Rating": 3}
    tags = snapshots._record_tags(record)
    assert "XMP-xmp:Rating" in tags
    for name in snapshots.LAYOUT_TAGS:
        assert not [t for t in tags if t.endswith(":" + name)], name
    assert {"JpgFromRawStart", "OtherImageStart", "PreviewImageStart", "MPImageStart", "ThumbnailOffset",
            "StripOffsets", "TileOffsets"} <= snapshots.LAYOUT_TAGS


@needs_tools("convert", "exiftool")
def test_undo_ignores_layout_tags_in_old_records(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg", {"XMP-xmp:Rating": 4})
    # An older record (before 2.3) kept the block positions as changes
    changes = [{"path": str(a), "new_path": None, "state": snapshots.file_state(str(a)), "kept": False,
                "tags": {"SubIFD:JpgFromRawStart": ["1390592", "200040"], "XMP-xmp:Rating": ["1", "4"]}}]
    result = snapshots.undo_changes(changes)
    assert result["skipped"] == []
    assert read_tag(a, "XMP-xmp:Rating") == "1"


@needs_tools("exiftool")
@pytest.mark.skipif(not os.path.isfile(TEST_NEF), reason="set PHOTOSHELL_TEST_NEF to a camera NEF to copy")
def test_older_nef_edit_undoes_after_a_newer_one(client, tmp_path):
    shoot = tmp_path / "shoot"
    shoot.mkdir()
    nef = shoot / "DSC_0001.NEF"
    shutil.copyfile(TEST_NEF, nef)
    os.chmod(nef, 0o644)

    def edit(fields):
        body = {"enable_edit_metadata": True, "edit_fields": fields, "photo_dir": str(shoot),
                "files": {str(shoot): [str(nef)]}}
        r = _post(client, "/api/run", body)
        assert r.status_code == 200, r.get_json()
        assert _wait(r.get_json()["job_id"], timeout=120)["status"] == "done"
        return runs.list_runs(str(shoot))[0]["id"]

    older = edit({"rating": 3})
    edit({"caption": "Later caption"})
    changes = snapshots.read_changes(os.path.join(runs.run_dir(runs.load_run(str(shoot), older)),
                                                  "changes.json.gz"))
    recorded = [t for c in changes for t in c["tags"]]
    assert recorded and not [t for t in recorded if t.split(":", 1)[1] in snapshots.LAYOUT_TAGS], recorded
    u = _post(client, "/api/runs/%s/undo" % older, {"dir": str(shoot)})
    assert u.status_code == 202, u.get_json()
    assert _wait(u.get_json()["job_id"], timeout=120)["status"] == "done"
    undo = runs.list_runs(str(shoot))[0]
    assert undo.get("skipped_items") == [], undo.get("skipped_items")
    assert read_tag(nef, "XMP-xmp:Rating") in ("", "0")
    assert read_tag(nef, "XMP-dc:Description") == "Later caption"
