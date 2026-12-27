"""Fixtures for the portfolio review tests: shoots of frames that really differ, scored by the Cull's engine."""

import json
import shutil
import subprocess
import sys
import time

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


def make_shoot(root, name, layout, exports=(), soft=(), scored=True):
    """A shoot: ``layout`` [(n, minute, second, seed)] of Z9 frames DSC_n; ``exports`` the n with a full export;
    ``soft`` the n drawn blurred. Scored by the Cull's engine unless ``scored`` is False."""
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
    if scored:
        score(shoot / CAMERA)
    return shoot


SEEN = {"horizon": "lower_third", "subject_scale": "small", "foreground_anchor": True, "weather": "clear",
        "people": "none", "negative_space": "some", "symmetry": "balanced"}


def library(root, scored=True):
    """Three shoots (A: six single frames, two exported; B: a burst of three near-identical frames, one exported, and
    three single frames; C: three frames, nothing exported) — 13 bursts — and a portfolio folder of two frames and a
    contact sheet."""
    lib = root / "lib"
    shoots = [make_shoot(lib, "2026-10-09 A", [(n, 39 + n, 0, n) for n in range(1, 7)], exports=(1, 3), scored=scored),
              make_shoot(lib, "2026-10-23 B", [(1, 50, 0, 11), (2, 50, 1, 11), (3, 50, 2, 11)]
                         + [(n, 48 + n, 0, 8 + n) for n in range(4, 7)], exports=(2,), scored=scored),
              make_shoot(lib, "2026-11-07 C", [(n, 39 + n, 0, 20 + n) for n in range(1, 4)], scored=scored)]
    for n, seed in ((1, 31), (2, 32)):
        frame(lib / "portfolio" / ("best_%d.jpg" % n), seed)
    frame(lib / "portfolio" / "contact_sheet.jpg", 33)
    return lib, shoots


def _kind(req):
    body = json.dumps(req["body"])
    if '"horizon"' in body:
        return "seen"
    if '"a_does_better"' in body:
        return "contrast"
    return "critics"


def kinds(posts):
    out = {"seen": 0, "contrast": 0, "critics": 0}
    for p in posts:
        out[_kind(p)] += 1
    return out


def portfolio_stub(scores=None, seen_delay=0.0):
    """The stub answers the look (seen traits), the contrast and the critics (``scores``: provider → score)."""
    from cloud_stub import wrap
    from test_critics_run import scoring
    critics_reply = scoring(scores or {})

    def reply(req, n):
        if req["method"] != "POST":
            return None
        kind = _kind(req)
        if kind == "seen":
            if seen_delay:
                time.sleep(seen_delay)
            return 200, wrap(req["path"], json.dumps(SEEN)), {}
        if kind == "contrast":
            return 200, wrap(req["path"], json.dumps({"a_does_better": "It holds the light.",
                                                      "b_offers": "A quieter frame."})), {}
        return critics_reply(req, n)
    return reply
