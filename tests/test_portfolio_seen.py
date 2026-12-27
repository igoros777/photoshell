"""The portfolio review: what has to be seen — one inexpensive look per burst, blind, cached by picture."""

import base64
import io
import json

from PIL import Image

import critics_run
import portfolio
import portfolio_run
import portfolio_store
from cloud_stub import wrap
from nearly_helpers import frame
from script_helpers import make_nef, needs_tools
from test_critics_run import keyed  # noqa: F401

pytestmark = needs_tools("convert", "exiftool")
SEEN = {"horizon": "lower_third", "subject_scale": "small", "foreground_anchor": True, "weather": "clear",
        "people": "none", "negative_space": "some", "symmetry": "balanced"}


def seeing(answer=SEEN):
    def reply(req, n):
        if req["method"] != "POST":
            return None
        return 200, wrap(req["path"], json.dumps(answer)), {}
    return reply


def _budget(cap=5.0):
    return critics_run.Budget(cap, lambda: False)


def _measure(path, folder, **kw):
    return portfolio_run.measure(str(path), str(folder), critics_run.settings(), kw.pop("budget", _budget()), **kw)


def test_the_seen_request_is_blind(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = seeing()
    photo = frame(tmp_path / "jpg" / "DSC_0001.JPG", 1, {"Model": "NIKON Z 9", "Caption-Abstract": "Secret"},
                  size=(2000, 1300))
    got = _measure(photo, tmp_path)
    assert got["seen"] == SEEN and set(got["local"]) == set(portfolio.LOCAL_TRAITS) and got["cost"] > 0
    req, = cloud_stub.posts()
    parts = req["body"]["messages"][0]["content"]
    images = [base64.b64decode(p["source"]["data"]) for p in parts if p["type"] == "image"]
    text = " ".join(p["text"] for p in parts if p["type"] == "text")
    assert len(images) == 1 and max(Image.open(io.BytesIO(images[0])).size) == 768
    assert b"Exif" not in images[0] and b"ICC_PROFILE" not in images[0]
    for word in ("DSC", "NIKON", "camera", "pick", "kept", "export", "Secret"):
        assert word not in text, word


def test_measurements_are_cached_by_picture(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = seeing()
    photo = frame(tmp_path / "jpg" / "a.JPG", 1)
    first = _measure(photo, tmp_path)
    again = _measure(photo, tmp_path)
    assert len(cloud_stub.posts()) == 1 and again["cached"] is True and again["cost"] == 0
    assert portfolio_store.traits_cached(str(tmp_path), first["hash"])["seen"] == SEEN
    frame(photo, 2)                                                     # (another picture under the same name)
    _measure(photo, tmp_path)
    assert len(cloud_stub.posts()) == 2


def test_an_invalid_answer_leaves_the_seen_traits_missing(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = seeing(dict(SEEN, horizon="diagonal"))
    got = _measure(frame(tmp_path / "jpg" / "a.JPG", 1), tmp_path)
    assert got["seen"] is None and got["error"] and got["local"] is not None
    thumb = make_nef(tmp_path / "raw" / "b.NEF")
    got = _measure(thumb, tmp_path)
    assert got["local"] is None and got["seen"] is None and "no usable preview" in got["error"]


def test_the_cap_stops_the_seen_request(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = seeing()
    got = _measure(frame(tmp_path / "jpg" / "a.JPG", 1), tmp_path, budget=_budget(0.00001))
    assert got["seen"] is None and "cap" in got["error"] and cloud_stub.posts() == []
    again = _measure(frame(tmp_path / "jpg" / "a.JPG", 1), tmp_path)        # (not cached: asked next time)
    assert again["seen"] == SEEN


def test_the_portfolio_column_is_seen_only(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = seeing()
    got = _measure(frame(tmp_path / "best.jpg", 4), tmp_path, local=False)
    assert got["local"] is None and got["seen"] == SEEN
