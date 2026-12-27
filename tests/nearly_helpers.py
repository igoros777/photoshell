"""Fixtures for the nearly-missed tests: a shoot whose frames really differ (the Cull's look hash and sharpness)."""

import random

from PIL import Image, ImageDraw

from script_helpers import make_jpeg, write_tags


def when(minute, second, sub=0):
    return {"DateTimeOriginal": "2026:11:20 17:%02d:%02d" % (minute, second), "SubSecTimeOriginal": "%02d" % sub,
            "Model": "NIKON Z 9"}


def frame(path, seed, tags=None, size=(480, 320)):
    """A JPEG of random rectangles: a different ``seed`` is a different look; the same seed the same picture."""
    rng = random.Random(seed)
    img = Image.new("RGB", size, tuple(rng.randrange(256) for _ in range(3)))
    draw = ImageDraw.Draw(img)
    for _ in range(14):
        x, y = rng.randrange(size[0]), rng.randrange(size[1])
        draw.rectangle([x, y, x + rng.randrange(40, 200), y + rng.randrange(30, 160)],
                       fill=tuple(rng.randrange(256) for _ in range(3)))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "JPEG", quality=90)
    if tags:
        write_tags(path, tags)
    return path


def shoot(tmp_path, picks=(1, 4, 7), layout=None):
    """A shoot: Z9 frames DSC_0001..DSC_0009 in three bursts (minutes 40, 45, 50; 1 s apart), each its own look;
    ``picks``: the frames with a full export (named after the original)."""
    root = tmp_path / "2026-11-20 Longwood Gardens"
    jpg = root / "originals" / "photo_cameras" / "Z9" / "photos" / "jpg"
    (root / "originals" / "photo_cameras" / "Z9" / "photos" / "raw").mkdir(parents=True, exist_ok=True)
    layout = layout or {n: (40 + 5 * ((n - 1) // 3), (n - 1) % 3) for n in range(1, 10)}
    frames = {}
    for n, (minute, second) in layout.items():
        frames[n] = frame(jpg / ("DSC_%04d.JPG" % n), seed=n, tags=when(minute, second, n))
    exports = {}
    for n in picks:
        minute, second = layout[n]
        exports[n] = frame(root / "processed" / "photos" / "exports" / "full" / ("DSC_%04d.jpg" % n), seed=n,
                           tags=when(minute, second, n))
    (root / "processed").mkdir(parents=True, exist_ok=True)
    return root, frames, exports


__all__ = ["frame", "shoot", "when", "make_jpeg"]
