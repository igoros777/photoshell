"""One frame I nearly missed: one inexpensive critic chooses the challenger, blind, never seeing the pick."""

import base64
import hashlib
import io
import json

import pytest
from PIL import Image

import ai_keys
import critics
import critics_run
import nearly
import nearly_run
from cloud_stub import wrap
from script_helpers import make_jpeg, needs_tools
from test_critics_run import _provider, keyed  # noqa: F401

pytestmark = needs_tools("convert", "exiftool")
TEXTS = critics.rubric(["fine_art"], {}, None)[0]


def choosing(choice="Picture 2", status=None):
    def reply(req, n):
        if req["method"] != "POST":
            return None
        if status:
            return status, {"error": {"message": "overloaded"}}, {}
        return 200, wrap(req["path"], json.dumps({"choice": choice, "reason": "The quiet one holds the eye."})), {}
    return reply


def _candidates(tmp_path, n):
    colours = ["#336699", "#996633", "#669933", "#993366"]
    return [str(make_jpeg(tmp_path / "jpg" / ("DSC_%04d.JPG" % i), {"Model": "NIKON Z 9"}, size="2000x1300",
                          color=colours[i % 4])) for i in range(n)]


def _images_and_text(req):
    body = req["body"]
    parts = body["messages"][0]["content"]
    images = [base64.b64decode(p["source"]["data"]) for p in parts if p["type"] == "image"]
    texts = [p["text"] for p in parts if p["type"] == "text"]
    return images, texts


def _budget():
    return critics_run.Budget(5.0, lambda: False)


def test_the_chooser_is_blind(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = choosing("Picture 2")
    cands = _candidates(tmp_path, 3)
    got = nearly_run.choose(cands, TEXTS, critics_run.settings(), _budget())
    assert got["index"] == 1 and got["model"] == "cloud:anthropic/claude-haiku-5-5"
    assert got["reason"] == "The quiet one holds the eye." and got["cost"] > 0
    req, = cloud_stub.posts()
    images, texts = _images_and_text(req)
    assert len(images) == 3 and texts[:3] == ["Picture 1:", "Picture 2:", "Picture 3:"]
    for data in images:
        assert max(Image.open(io.BytesIO(data)).size) == nearly.CHOOSER_EDGE
        assert b"Exif" not in data and b"http://ns.adobe.com/xap" not in data and b"ICC_PROFILE" not in data
    prompt = texts[-1]
    assert TEXTS["examine"] in prompt and "Which one makes the strongest case for this use?" in prompt
    for word in ("DSC_", "pick", "rating", "camera", "NIKON"):
        assert word not in prompt, word


def test_the_chooser_sees_only_its_candidates(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = choosing("Picture 1")
    cands = _candidates(tmp_path, 2)
    nearly_run.choose(cands, TEXTS, critics_run.settings(), _budget())
    images, _ = _images_and_text(cloud_stub.posts()[0])
    lib = ai_keys.cloud_lib()
    want = [hashlib.sha256(lib.prepare_image(c, max_edge=nearly.CHOOSER_EDGE)).hexdigest() for c in cands]
    assert [hashlib.sha256(d).hexdigest() for d in images] == want


@pytest.mark.parametrize("reply", [choosing("Picture 9"), choosing(status=500)])
def test_an_invalid_choice_or_a_failure_falls_back_to_the_first(keyed, tmp_path, cloud_stub, reply):  # noqa: F811
    cloud_stub.reply = reply
    got = nearly_run.choose(_candidates(tmp_path, 3), TEXTS, critics_run.settings(), _budget())
    assert got["index"] == 0 and got["fallback"]


def test_one_candidate_needs_no_request(keyed, tmp_path, cloud_stub):  # noqa: F811
    got = nearly_run.choose(_candidates(tmp_path, 1), TEXTS, critics_run.settings(), _budget())
    assert got == {"index": 0, "fallback": "only one candidate"} and cloud_stub.posts() == []


def test_the_default_chooser_is_the_first_fast_model_with_a_key(keyed, cloud_stub):  # noqa: F811
    assert nearly_run.chooser_model({}) == "cloud:anthropic/claude-haiku-5-5"
    keyed.delete("/api/ai/keys/anthropic")
    assert nearly_run.chooser_model({}) == "cloud:openai/gpt-5.4-mini"
    assert nearly_run.chooser_model({"critics_chooser": "cloud:google/gemini-3.8-flash"}) == "cloud:google/gemini-3.8-flash"
    for p in ("openai", "google"):
        keyed.delete("/api/ai/keys/" + p)
    assert nearly_run.chooser_model({}) is None


def test_the_cap_stops_the_chooser(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = choosing("Picture 2")
    got = nearly_run.choose(_candidates(tmp_path, 3), TEXTS, critics_run.settings(), critics_run.Budget(0.0001, lambda: False))
    assert got["index"] == 0 and "cap" in got["fallback"] and cloud_stub.posts() == []
