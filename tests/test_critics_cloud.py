"""The critics' picture and request settings in scripts/lib/cloud_ai.py: sRGB, and the same
high image detail and middle reasoning for the three providers."""

import importlib.util
import io

from PIL import Image

from icc_helpers import adobe_rgb_icc
from script_helpers import SCRIPTS

LIB = SCRIPTS / "lib" / "cloud_ai.py"


def _mod():
    spec = importlib.util.spec_from_file_location("cloud_ai_critics", LIB)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cloud_ai = _mod()


def _jpeg_with_profile(path, rgb, icc):
    extra = {"icc_profile": icc} if icc else {}
    Image.new("RGB", (64, 48), rgb).save(path, "JPEG", quality=95, **extra)
    return path


def _centre(data):
    img = Image.open(io.BytesIO(data)).convert("RGB")
    return img.getpixel((img.width // 2, img.height // 2))


def test_the_test_profile_is_readable():
    from PIL import ImageCms
    profile = ImageCms.ImageCmsProfile(io.BytesIO(adobe_rgb_icc()))
    assert "Adobe" in ImageCms.getProfileDescription(profile)


def test_an_adobe_rgb_picture_is_converted_to_srgb(tmp_path):
    # a flat muted green (100,150,100) tagged Adobe RGB: in sRGB numbers it gets more saturated
    path = _jpeg_with_profile(tmp_path / "a.jpg", (100, 150, 100), adobe_rgb_icc())
    r, g, b = _centre(cloud_ai.prepare_image(str(path)))
    assert r < 90 and abs(g - 150) <= 12
    assert b"ICC_PROFILE" not in cloud_ai.prepare_image(str(path))     # (no metadata goes out)


def test_a_picture_without_a_profile_is_unchanged(tmp_path):
    path = _jpeg_with_profile(tmp_path / "b.jpg", (100, 150, 100), None)
    assert all(abs(c - e) <= 4 for c, e in zip(_centre(cloud_ai.prepare_image(str(path))), (100, 150, 100)))


def test_a_profile_pillow_cant_read_leaves_the_picture_as_it_is(tmp_path):
    path = _jpeg_with_profile(tmp_path / "c.jpg", (100, 150, 100), b"not a profile at all" * 8)
    assert all(abs(c - e) <= 4 for c, e in zip(_centre(cloud_ai.prepare_image(str(path))), (100, 150, 100)))


def test_the_critics_settings_per_provider(cloud_stub):
    for model in ("cloud:anthropic/claude-opus-5-6", "cloud:openai/gpt-5.5", "cloud:google/gemini-3.1-pro-preview"):
        cloud_ai.ask(model, "k", [b"\xff\xd8x"], "judge", schema={"type": "object", "properties": {}}, purpose="critics",
                     max_tokens=cloud_ai.CRITICS_MAX_TOKENS)
    a, o, g = [p["body"] for p in cloud_stub.posts()]
    assert a["output_config"]["effort"] == "medium" and a["max_tokens"] == 16000
    assert a["output_config"]["format"]["type"] == "json_schema"            # (the schema stays beside it)
    assert o["reasoning_effort"] == "medium" and o["messages"][0]["content"][0]["image_url"]["detail"] == "high"
    assert o["max_completion_tokens"] == 16000
    assert g["generationConfig"]["mediaResolution"] == "MEDIA_RESOLUTION_HIGH"
    assert g["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "medium"}
    assert g["generationConfig"]["maxOutputTokens"] == 16000


def test_other_purposes_keep_their_settings(cloud_stub):
    cloud_ai.ask("cloud:openai/gpt-5.5", "k", [b"\xff\xd8x"], "caption", schema={"type": "object", "properties": {}})
    cloud_ai.ask("cloud:google/gemini-3.1-pro-preview", "k", [b"\xff\xd8x"], "caption",
                 schema={"type": "object", "properties": {}})
    o, g = [p["body"] for p in cloud_stub.posts()]
    assert o["reasoning_effort"] == "none" and "detail" not in o["messages"][0]["content"][0]["image_url"]
    assert g["generationConfig"]["mediaResolution"] == "MEDIA_RESOLUTION_MEDIUM"
