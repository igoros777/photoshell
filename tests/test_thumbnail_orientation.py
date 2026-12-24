"""Final review I2: thumbnails are upright. The camera's embedded previews carry no
orientation of their own, so a portrait Z9 frame (Rotate 270 CW) showed sideways in
the grid, the viewer, the map and the Cull."""

import io
import subprocess

from PIL import Image

from script_helpers import make_nef, needs_tools, write_tags

pytestmark = needs_tools("convert", "exiftool")


def _thumb(client, path, size):
    r = client.get("/api/thumbnail", query_string={"path": str(path), "size": size})
    assert r.status_code == 200
    return Image.open(io.BytesIO(r.data))


def test_embedded_thumbnail_is_turned_upright(client, tmp_path):
    photo = tmp_path / "DSC_0001.JPG"
    subprocess.run(["convert", "-size", "640x480", "gradient:", str(photo)], check=True)
    thumb = tmp_path / "t.jpg"
    subprocess.run(["convert", "-size", "160x120", "gradient:", str(thumb)], check=True)
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-ThumbnailImage<=%s" % thumb, str(photo)], check=True)
    write_tags(photo, {"Orientation#": 6})
    assert _thumb(client, photo, 200).size == (120, 160)


def test_pillow_thumbnail_is_turned_upright(client, tmp_path):
    raw = make_nef(tmp_path / "DSC_0002.NEF", size="64x48")
    write_tags(raw, {"Orientation#": 8})
    assert _thumb(client, raw, 200).size == (48, 64)
    upright = make_nef(tmp_path / "DSC_0003.NEF", size="64x48")
    assert _thumb(client, upright, 200).size == (64, 48)
