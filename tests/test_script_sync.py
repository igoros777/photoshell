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
    # Fixed bytes no format matches (random bytes are recognised as MP3 ~1% of the time)
    (originals / "DSCF0002.RAF").write_bytes(bytes([0x8E, 0x13, 0x07, 0x91]) * 512)
    proc = run_script("sync_exif_and_rename.sh", [processed, "--orig-dir", originals], cwd=tmp_path)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert export.exists()
    assert read_tag(export, "Artist") == "Editor"
    assert sorted(os.listdir(processed)) == ["DSCF0002-Edit.jpg"]



def _any_icc():
    import glob
    for pattern in ("/usr/share/color/icc/colord/AdobeRGB1998.icc", "/usr/share/color/icc/colord/*.icc",
                    "/usr/share/color/icc/*.icc", "/usr/share/color/icc/*/*.icc"):
        found = sorted(glob.glob(pattern))
        if found:
            return found[0]
    return None


def test_sync_keeps_export_icc_profile(tmp_path):
    import subprocess
    import pytest
    icc = _any_icc()
    if not icc:
        pytest.skip("no ICC profile installed")
    processed, originals = _layout(tmp_path)
    export = make_jpeg(processed / "DSCF0004-Edit.jpg")
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-ICC_Profile<=" + icc, str(export)],
                   check=True)
    profile = read_tag(export, "ICC_Profile:ProfileDescription")
    assert profile
    make_jpeg(originals / "DSCF0004.jpg", {"Model": "X-T3"})
    proc = run_script("sync_exif_and_rename.sh", [processed, "--orig-dir", originals], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    synced = processed / "DSCF0004.jpg"
    assert read_tag(synced, "ICC_Profile:ProfileDescription") == profile
    assert read_tag(synced, "Model") == "X-T3"


def test_sync_keeps_export_permissions(tmp_path):
    import stat
    processed, originals = _layout(tmp_path)
    export = make_jpeg(processed / "DSCF0005-Edit.jpg")
    export.chmod(0o600)
    make_jpeg(originals / "DSCF0005.jpg", {"Model": "X-T3"})
    proc = run_script("sync_exif_and_rename.sh", [processed, "--orig-dir", originals], cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert stat.S_IMODE((processed / "DSCF0005.jpg").stat().st_mode) == 0o600
