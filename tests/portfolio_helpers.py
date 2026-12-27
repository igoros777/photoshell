"""Fixtures for the portfolio review tests: shoots of frames that really differ, scored by the Cull's engine."""

import shutil
import subprocess
import sys

from PIL import Image, ImageFilter

import cull
from nearly_helpers import frame, when
from script_helpers import write_tags

CAMERA = "originals/photo_cameras/Z9/photos"


def score(folder):
    subprocess.run([sys.executable, cull.ENGINE, str(folder)], check=True, capture_output=True)


def blurred(path, seed, tags):
    """The frame of ``seed`` softened: the same look (hash), less sharpness."""
    frame(path, seed)
    Image.open(path).filter(ImageFilter.GaussianBlur(2)).save(path, "JPEG", quality=90)
    write_tags(path, tags)
    return path


def make_shoot(root, name, layout, exports=(), soft=()):
    """A shoot: ``layout`` [(n, minute, second, seed)] of Z9 frames DSC_n; ``exports`` the n with a full export;
    ``soft`` the n drawn blurred. Scored."""
    shoot = root / name
    jpg = shoot / CAMERA / "jpg"
    (shoot / CAMERA / "raw").mkdir(parents=True, exist_ok=True)
    for n, minute, second, seed in layout:
        path = jpg / ("DSC_%04d.JPG" % n)
        (blurred if n in soft else frame)(path, seed, when(minute, second, n))
    full = shoot / "processed" / "photos" / "exports" / "full"
    full.mkdir(parents=True, exist_ok=True)
    for n in exports:
        shutil.copy2(jpg / ("DSC_%04d.JPG" % n), full / ("DSC_%04d.jpg" % n))
    score(shoot / CAMERA)
    return shoot
