"""sync_exif_and_rename.sh: copy tags atomically; never leave an export stripped."""

import os

from script_helpers import make_jpeg, needs_tools, read_tag, run_script

pytestmark = needs_tools("convert", "exiftool")


def _layout(tmp_path):
    processed = tmp_path / "processed"
    originals = tmp_path / "originals"
    processed.mkdir()
    originals.mkdir()
    return processed, originals


def test_sync_copies_source_tags_keeps_orientation(tmp_path):
    processed, originals = _layout(tmp_path)
    make_jpeg(processed / "DSCF0001-Edit.jpg", {"Orientation#": "6", "Artist": "Editor"})
    make_jpeg(originals / "DSCF0001.jpg", {"Orientation#": "1", "Artist": "Camera",
                                           "Model": "X-T3", "Copyright": "© 2021 Igor"})
    proc = run_script("sync_exif_and_rename.sh", [processed, "--orig-dir", originals], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    synced = processed / "DSCF0001.jpg"
    assert synced.exists() and not (processed / "DSCF0001-Edit.jpg").exists()
    assert read_tag(synced, "Model") == "X-T3"
    assert read_tag(synced, "Artist") == "Camera"
    assert read_tag(synced, "Copyright") == "© 2021 Igor"
    assert read_tag(synced, "Orientation", numeric=True) == "6"
    assert sorted(os.listdir(processed)) == ["DSCF0001.jpg"]


def test_sync_failed_copy_keeps_metadata(tmp_path):
    processed, originals = _layout(tmp_path)
    export = make_jpeg(processed / "DSCF0002-Edit.jpg", {"Artist": "Editor"})
    (originals / "DSCF0002.RAF").write_bytes(os.urandom(2048))
    proc = run_script("sync_exif_and_rename.sh", [processed, "--orig-dir", originals], cwd=tmp_path)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert export.exists()
    assert read_tag(export, "Artist") == "Editor"
    assert sorted(os.listdir(processed)) == ["DSCF0002-Edit.jpg"]

