"""2.9.1: the final review's findings, each pinned by a test."""

import io
import json
import random
import subprocess

import pytest
from PIL import Image

import ai_keys
import app as app_module
import critics_run
import critics_shots
import portfolio
from cloud_stub import wrap
from script_helpers import make_nef, needs_tools, write_tags
from test_critics_run import _ask, _photo, _post, keyed  # noqa: F401
from test_portfolio_exercise import _shoot as _exports_shoot

pytestmark = needs_tools("convert", "exiftool")


def _thumb(client, path, size):
    r = client.get("/api/thumbnail", query_string={"path": str(path), "size": size})
    assert r.status_code == 200
    return Image.open(io.BytesIO(r.data))


def test_a_portrait_frame_is_upright_large(client, tmp_path):
    photo = tmp_path / "DSC_0001.JPG"
    rng = random.Random(1)
    img = Image.frombytes("RGB", (3000, 2000), bytes(rng.getrandbits(8) for _ in range(3000 * 2000 * 3)))
    img.save(photo, "JPEG", quality=98)
    assert photo.stat().st_size > 5 * 1024 * 1024                      # (a camera-sized JPEG: not sent as it is)
    write_tags(photo, {"Orientation#": 6})
    large = _thumb(client, photo, 2000)
    assert large.size[1] > large.size[0]                                # (portrait: upright, not sideways)


def test_a_raw_only_frame_shows_its_preview_large(client, tmp_path, monkeypatch):
    raw = make_nef(tmp_path / "DSC_0002.NEF", size="64x48")
    preview = io.BytesIO()
    Image.new("RGB", (1800, 1200), (90, 120, 150)).save(preview, "JPEG")
    real = app_module._thumbnail_bytes
    monkeypatch.setattr(app_module, "_thumbnail_bytes",
                        lambda path, size: preview.getvalue() if size <= 1600 else real(path, size))
    assert _thumb(client, raw, 2000).size == (1800, 1200)              # (its embedded preview, not 64 px)


def test_a_new_processed_folder_is_seen_at_once(tmp_path):
    processed = tmp_path / "shoot" / "processed"
    assert critics_shots._index(None, str(processed)).files == []
    full = processed / "photos" / "exports" / "full"
    full.mkdir(parents=True)
    subprocess.run(["convert", "-size", "64x48", "xc:gray", str(full / "x.jpg")], check=True)
    assert critics_shots._index(None, str(processed)).files == [str(full / "x.jpg")]


def test_stock_agency_folders_count(tmp_path):
    for name, where in (("a", "shutterstock/2026"), ("b", "istock"), ("c", "AdobeStock/submitted")):
        assert portfolio.usual_use([_exports_shoot(tmp_path, name, [1, 2], {where: [1, 2]})])["use"] == "stock", where


def test_the_request_settings_come_from_the_client(monkeypatch):
    lib = ai_keys.cloud_lib()
    assert critics_run.version_of("cloud:anthropic/claude-opus-5-6") == "critics-1"
    monkeypatch.setattr(lib, "CRITICS_REASONING", "high")
    assert critics_run._request()["reasoning"] == "high"
    assert critics_run.version_of("cloud:anthropic/claude-opus-5-6").startswith("critics-1+")
    monkeypatch.setattr(lib, "CRITICS_REASONING", "medium")
    monkeypatch.setattr(lib, "CRITICS_IMAGE_DETAIL", "low")
    assert critics_run.version_of("cloud:anthropic/claude-opus-5-6").startswith("critics-1+")


@pytest.mark.parametrize("model,answer,usage", [
    ("cloud:anthropic/claude-opus-5-6", {"stop_reason": "refusal", "content": [],
                                         "usage": {"input_tokens": 1000, "output_tokens": 10}}, {"input": 1000, "output": 10}),
    ("cloud:openai/gpt-5.5", {"choices": [{"message": {"refusal": "no"}}],
                              "usage": {"prompt_tokens": 900, "completion_tokens": 5}}, {"input": 900, "output": 5}),
    ("cloud:google/gemini-3.1-pro-preview", {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": []}}],
                                             "usageMetadata": {"promptTokenCount": 800, "candidatesTokenCount": 0,
                                                               "thoughtsTokenCount": 400}}, {"input": 800, "output": 400}),
])
def test_billed_non_answers_carry_their_usage(cloud_stub, model, answer, usage):
    lib = ai_keys.cloud_lib()
    cloud_stub.reply = lambda req, n: (200, answer, {}) if req["method"] == "POST" else None
    with pytest.raises(lib.CloudError) as caught:
        lib.ask(model, "k-1234", [b"\xff\xd8\xff"], "text", schema={"type": "object"}, purpose="critics")
    assert caught.value.usage == usage


def test_more_bad_bodies_are_400(keyed, tmp_path):  # noqa: F811
    from nearly_helpers import shoot
    root, _, _ = shoot(tmp_path, picks=(1,))
    r = _post(keyed, "/api/nearly/estimate", {"path": str(root), "use": ["x"], "rounds": 10, "gap": 5, "bits": 10})
    assert r.status_code == 400, r.get_json()
    r = keyed.post("/api/nearly/round", data=json.dumps({"path": str(root), "session": [1], "round": 1}),
                   content_type="application/json")
    assert r.status_code == 400 and r.get_json()["error"]


def test_an_old_sideways_large_thumbnail_isnt_served(client, tmp_path):
    import os

    import thumbs
    photo = tmp_path / "DSC_0003.JPG"
    rng = random.Random(3)
    Image.frombytes("RGB", (3000, 2000), bytes(rng.getrandbits(8) for _ in range(3000 * 2000 * 3))).save(
        photo, "JPEG", quality=98)
    write_tags(photo, {"Orientation#": 6})
    cache = thumbs.default_cache()
    sideways = io.BytesIO()
    Image.new("RGB", (2000, 1333)).save(sideways, "JPEG")
    cache.put(cache.key(str(photo), os.stat(photo), "2000u"), sideways.getvalue())   # (as 2.9.0 cached it)
    large = _thumb(client, photo, 2000)
    assert large.size[1] > large.size[0]
