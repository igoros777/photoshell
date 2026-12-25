"""The Cull tab's server side: a 100% crop of a shot at its focus point (/api/cull/crop)."""

import io

import pytest
from PIL import Image, ImageOps

from script_helpers import make_nef, needs_tools

pytestmark = needs_tools("convert", "exiftool")


def _gradient(path, size=(4000, 3000), orientation=None):
    """A photo whose colour says where a pixel is: red across, green down (as stored)."""
    w, h = size
    img = Image.merge("RGB", [Image.linear_gradient("L").rotate(90).resize(size),        # red: 255 left -> 0 right
                              Image.linear_gradient("L").resize(size),                   # green: 0 top -> 255 bottom
                              Image.new("L", size, 128)])
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    img.save(path, "JPEG", quality=92, exif=exif.tobytes())
    return path


def _crop(client, path, status=200, **params):
    r = client.get("/api/cull/crop", query_string=dict(path=str(path), **params))
    assert r.status_code == status, r.get_data(as_text=True)[:200]
    return Image.open(io.BytesIO(r.data)) if status == 200 else r


def _mean(img):
    small = img.convert("RGB").resize((1, 1), Image.Resampling.BOX)
    return small.getpixel((0, 0))


def test_crop_is_full_resolution_and_upright(client, tmp_path):
    photo = _gradient(tmp_path / "DSC_0001.JPG", orientation=6)
    upright = ImageOps.exif_transpose(Image.open(photo))
    assert upright.size == (3000, 4000)
    got = _crop(client, photo, x=0.25, y=0.5)
    assert got.format == "JPEG" and got.size == (800, 800)
    want = upright.crop((750 - 400, 2000 - 400, 750 + 400, 2000 + 400))
    assert all(abs(a - b) <= 4 for a, b in zip(_mean(got), _mean(want))), (_mean(got), _mean(want))
    corner = _crop(client, photo, x=1, y=1)                 # kept inside the photo
    assert corner.size == (800, 800)
    want = upright.crop((3000 - 800, 4000 - 800, 3000, 4000))
    assert all(abs(a - b) <= 4 for a, b in zip(_mean(corner), _mean(want)))
    assert _crop(client, photo, x=0.5, y=0.5, size=400).size == (400, 400)


def test_crop_of_a_small_photo_and_a_raw(client, tmp_path):
    small = _gradient(tmp_path / "small.jpg", size=(300, 200))
    assert _crop(client, small, x=0.5, y=0.5).size == (300, 200)
    nef = make_nef(tmp_path / "DSC_0002.NEF", size="1200x900")
    assert _crop(client, nef, x=0.5, y=0.5).size == (800, 800)


def test_crop_refuses_outside_paths(client, tmp_path):
    _crop(client, "\0", status=400)
    _crop(client, tmp_path / "missing.jpg", status=404)
    (tmp_path / "notes.txt").write_text("x")
    _crop(client, tmp_path / "notes.txt", status=400)
    photo = _gradient(tmp_path / "a.jpg", size=(100, 100))
    _crop(client, photo, x="left", status=400)


def test_at_most_two_crops_are_cut_at_once(client, tmp_path, monkeypatch):
    """2.4.1: each crop decodes the whole frame (~300 MB for 45 MP); holding an arrow with Z on
    mustn't start one per key press."""
    import threading
    import time
    import app as app_module
    import cull
    photo = _gradient(tmp_path / "a.jpg", size=(400, 300))
    state = {"now": 0, "most": 0}
    lock = threading.Lock()

    def slow(path, fx, fy, size=800):
        with lock:
            state["now"] += 1
            state["most"] = max(state["most"], state["now"])
        time.sleep(0.3)
        with lock:
            state["now"] -= 1
        return b"\xff\xd8" + b"x" * 10
    monkeypatch.setattr(cull, "crop", slow)
    codes = []

    def get(i):
        r = app_module.app.test_client().get("/api/cull/crop", query_string={"path": str(photo), "x": i / 10, "y": 0.5})
        codes.append(r.status_code)
    threads = [threading.Thread(target=get, args=(i,)) for i in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert codes == [200] * 6 and state["most"] <= 2, (codes, state)
