"""One frame I nearly missed: a shoot's picks (ui/flask/nearly.py picks_of)."""

import nearly
from script_helpers import make_jpeg, make_nef, needs_tools

pytestmark = needs_tools("convert", "exiftool")


def _when(n):
    return {"DateTimeOriginal": "2026:11:20 17:%02d:%02d" % (40 + n // 60, n % 60), "SubSecTimeOriginal": "%02d" % n,
            "Model": "NIKON Z 9"}


def _shoot(tmp_path):
    shoot = tmp_path / "2026-11-20 Longwood Gardens"
    cam = shoot / "originals" / "photo_cameras" / "Z9" / "photos"
    for n in range(1, 8):
        make_jpeg(cam / "jpg" / ("DSC_%04d.JPG" % n), _when(n), size="96x64")
        make_nef(cam / "raw" / ("DSC_%04d.NEF" % n), _when(n))
    (shoot / "processed").mkdir(parents=True, exist_ok=True)
    return shoot, cam


def _export(shoot, name, n, folder="photos/exports/full"):
    return make_jpeg(shoot / "processed" / folder / name, _when(n) if n else None, size="96x64")


def _names(picks):
    return sorted(p["show"].rsplit("/", 1)[-1] for p in picks)


def test_a_finished_edit_makes_a_pick(tmp_path):
    shoot, cam = _shoot(tmp_path)
    _export(shoot, "DSC_0001.jpg", 1)
    _export(shoot, "2026-11-20_longwood_0002.jpg", 2)
    _export(shoot, "DSC_0001.jpg", 1, folder="social/instagram")          # (a copy: nothing more)
    got = nearly.picks_of(str(shoot))
    assert _names(got["picks"]) == ["DSC_0001.JPG", "DSC_0002.JPG"] and got["skipped"] == []
    one = [p for p in got["picks"] if p["show"].endswith("DSC_0001.JPG")][0]
    assert one["export"].endswith("processed/photos/exports/full/DSC_0001.jpg")
    assert sorted(f.rsplit("/", 1)[-1] for f in one["files"]) == ["DSC_0001.JPG", "DSC_0001.NEF"]
    assert one["key"] == "2026:11:20 17:40:01|01|NIKON Z 9"


def test_stars_and_flags_make_picks_too(tmp_path):
    from script_helpers import write_tags
    shoot, cam = _shoot(tmp_path)
    write_tags(cam / "jpg" / "DSC_0005.JPG", {"XMP:Rating": 5})
    write_tags(cam / "jpg" / "DSC_0006.JPG", {"XMP:Rating": 4})
    got = nearly.picks_of(str(shoot))
    assert _names(got["picks"]) == ["DSC_0005.JPG"] and got["picks"][0]["export"] is None


def test_a_selection_limits_the_picks(tmp_path):
    shoot, cam = _shoot(tmp_path)
    one = _export(shoot, "DSC_0001.jpg", 1)
    _export(shoot, "DSC_0002.jpg", 2)
    assert _names(nearly.picks_of(str(shoot), selection=[str(one)])["picks"]) == ["DSC_0001.JPG"]
    assert _names(nearly.picks_of(str(shoot), selection=[str(cam / "jpg" / "DSC_0002.JPG")])["picks"]) == [
        "DSC_0002.JPG"]
    assert nearly.picks_of(str(shoot), selection=[str(cam / "jpg" / "DSC_0007.JPG")])["picks"] == []


def test_pano_and_hdr_exports_are_skipped(tmp_path):
    shoot, cam = _shoot(tmp_path)
    _export(shoot, "DSC_0003-Pano.jpg", 3)
    _export(shoot, "DSC_0004_HDR.jpg", 4)
    got = nearly.picks_of(str(shoot))
    assert got["picks"] == []
    assert sorted(s["reason"] for s in got["skipped"]) == ["made from several frames"] * 2
    assert nearly.merge_marked("x-panorama-2.jpg") and not nearly.merge_marked("DSC_0005-Edit.jpg")
    assert not nearly.merge_marked("hdrive_0001.jpg")


def test_an_export_without_its_original_is_skipped(tmp_path):
    shoot, cam = _shoot(tmp_path)
    _export(shoot, "elsewhere_0099.jpg", None)
    got = nearly.picks_of(str(shoot))
    assert got["picks"] == [] and [s["reason"] for s in got["skipped"]] == ["original not found"]
