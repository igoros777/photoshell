"""The cloud vision models' provider layer (scripts/lib/cloud_ai.py), against a stub server."""

import base64
import importlib.util
import io
import json
from datetime import date

import pytest
from PIL import Image

from script_helpers import SCRIPTS

LIB = SCRIPTS / "lib" / "cloud_ai.py"


def _mod():
    spec = importlib.util.spec_from_file_location("cloud_ai_mod", LIB)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _jpeg(size=(64, 48)):
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 40, 40)).save(buf, "JPEG")
    return buf.getvalue()


SCHEMA = {"type": "object", "properties": {"caption": {"type": "string"},
                                           "keywords": {"type": "array", "items": {"type": "string"}}},
          "required": ["caption", "keywords"], "additionalProperties": False}


def test_anthropic_request_shape(cloud_stub):
    ai = _mod()
    out = ai.ask("cloud:anthropic/claude-haiku-5-5", "k-ant", [_jpeg()], "Describe it.", schema=SCHEMA,
                 max_tokens=500, purpose="annotate")
    req = cloud_stub.posts()[0]
    assert req["path"] == "/v1/messages"
    assert req["headers"]["x-api-key"] == "k-ant"
    assert req["headers"]["anthropic-version"] == "2026-10-21"
    body = req["body"]
    assert body["model"] == "claude-haiku-5-5" and body["max_tokens"] == 500
    content = body["messages"][0]["content"]
    assert [c["type"] for c in content] == ["image", "text"]          # images before the text
    assert content[0]["source"]["media_type"] == "image/jpeg"
    assert base64.b64decode(content[0]["source"]["data"]) == _jpeg()
    assert body["output_config"]["format"] == {"type": "json_schema", "schema": SCHEMA}
    assert "temperature" not in body and "top_p" not in body
    assert out["json"] == {"caption": "Stub caption", "keywords": ["stub", "keyword"]}
    assert out["usage"] == {"input": 1000, "output": 100}


def test_openai_request_shape(cloud_stub):
    ai = _mod()
    ai.ask("cloud:openai/gpt-5.4-mini", "k-oai", [_jpeg()], "Describe it.", schema=SCHEMA, max_tokens=400,
           purpose="annotate")
    ai.ask("cloud:openai/gpt-5.5", "k-oai", [("Photo A:", _jpeg()), ("Photo B:", _jpeg())], "Rank them.",
           schema=SCHEMA, max_tokens=4000, purpose="rank")
    first, second = cloud_stub.posts()
    assert first["path"] == "/v1/chat/completions"
    assert first["headers"]["authorization"] == "Bearer k-oai"
    body = first["body"]
    content = body["messages"][0]["content"]
    assert content[0]["type"] == "image_url" and content[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert content[-1] == {"type": "text", "text": "Describe it."}
    assert body["reasoning_effort"] == "none"
    assert body["max_completion_tokens"] == 400
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    # ranking: the provider's own reasoning, each photo after its label
    assert "reasoning_effort" not in second["body"]
    kinds = [(c["type"], c.get("text")) for c in second["body"]["messages"][0]["content"]]
    assert kinds == [("text", "Photo A:"), ("image_url", None), ("text", "Photo B:"), ("image_url", None),
                     ("text", "Rank them.")]


def test_google_request_shape(cloud_stub):
    ai = _mod()
    ai.ask("cloud:google/gemini-3.8-flash", "k-goo", [_jpeg()], "Describe it.", schema=SCHEMA, max_tokens=500,
           purpose="annotate")
    ai.ask("cloud:google/gemini-3.1-flash-lite", "k-goo", [_jpeg()], "Describe it.", schema=SCHEMA, max_tokens=500,
           purpose="annotate")
    first, second = cloud_stub.posts()
    assert first["path"] == "/v1beta/models/gemini-3.8-flash:generateContent"
    assert first["headers"]["x-goog-api-key"] == "k-goo"
    assert "key=" not in first["path"]                                     # never in the URL
    parts = first["body"]["contents"][0]["parts"]
    assert parts[0]["inline_data"]["mime_type"] == "image/jpeg" and parts[-1] == {"text": "Describe it."}
    config = first["body"]["generationConfig"]
    assert config["thinkingConfig"] == {"thinkingLevel": "low"}
    assert config["mediaResolution"] == "MEDIA_RESOLUTION_MEDIUM"
    assert config["responseMimeType"] == "application/json" and config["responseJsonSchema"] == SCHEMA
    assert second["body"]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "minimal"}


def test_retry_honours_retry_after(cloud_stub):
    ai = _mod()
    cloud_stub.reply = lambda req, n: (429, {"error": {"message": "slow down"}}, {"Retry-After": "0"}) if n <= 2 else None
    out = ai.ask("cloud:anthropic/claude-haiku-5-5", "k", [_jpeg()], "x", schema=SCHEMA, max_tokens=100,
                 purpose="annotate")
    assert out["json"]["caption"] == "Stub caption"
    assert len(cloud_stub.posts()) == 3
    cloud_stub.requests.clear()
    cloud_stub.reply = lambda req, n: (400, {"error": {"message": "bad image"}}, {})
    with pytest.raises(ai.CloudError) as err:
        ai.ask("cloud:anthropic/claude-haiku-5-5", "k", [_jpeg()], "x", schema=SCHEMA, max_tokens=100,
               purpose="annotate")
    assert "bad image" in str(err.value) and err.value.status == 400
    assert len(cloud_stub.posts()) == 1


def test_errors_never_carry_the_key(cloud_stub):
    ai = _mod()
    key = "sk-proj-abcdefghijklmnopqrstuvwxyz"
    cloud_stub.reply = lambda req, n: (
        401, {"error": {"message": "Incorrect API key provided: sk-proj-abcdefgh********wxyz. You can find..."}}, {})
    with pytest.raises(ai.CloudError) as err:
        ai.ask("cloud:openai/gpt-5.4-mini", key, [_jpeg()], "x", schema=SCHEMA, max_tokens=100, purpose="annotate")
    text = str(err.value) + repr(err.value)
    assert key not in text and "abcdefgh" not in text
    assert err.value.__suppress_context__                   # (a traceback doesn't show the raw HTTP error)
    with pytest.raises(ai.CloudError) as err:
        ai.list_models("openai", key)
    assert "abcdefgh" not in str(err.value)


def test_list_models(cloud_stub):
    ai = _mod()
    assert ai.list_models("anthropic", "k") == ["claude-haiku-5-5", "gpt-5.4-mini"]
    assert ai.list_models("google", "k") == ["gemini-3.8-flash"]
    paths = [r["path"] for r in cloud_stub.requests]
    assert paths[0].startswith("/v1/models") and paths[1].startswith("/v1beta/models")


def test_price_on_a_date():
    ai = _mod()
    assert ai.price_on("cloud:google/gemini-3.8-flash", date(2026, 12, 31)) == (0.75, 3.75)
    assert ai.price_on("cloud:google/gemini-3.8-flash", date(2027, 1, 1)) == (1.5, 7.5)
    assert ai.price_on("cloud:anthropic/claude-haiku-5-5", date(2026, 12, 25)) == (0.10, 0.50)


def test_the_curated_models():
    ai = _mod()
    ids = sorted(ai.MODELS)
    assert ids == sorted([
        "cloud:anthropic/claude-haiku-5-5", "cloud:anthropic/claude-sonnet-5-6", "cloud:anthropic/claude-opus-5-6",
        "cloud:openai/gpt-5.4-nano", "cloud:openai/gpt-5.4-mini", "cloud:openai/gpt-5.5",
        "cloud:google/gemini-3.1-flash-lite", "cloud:google/gemini-3.8-flash", "cloud:google/gemini-3.1-pro-preview"])
    assert ai.parse_id("cloud:google/gemini-3.8-flash") == ("google", "gemini-3.8-flash")
    for bad in ("gemma3:27b", "cloud:nobody/x", "cloud:openai/"):
        with pytest.raises(ValueError):
            ai.parse_id(bad)


# ---- Task 3: the image sent and its context ----

import subprocess  # noqa: E402

from script_helpers import make_jpeg, make_nef, needs_tools, write_tags  # noqa: E402


@needs_tools("exiftool", "convert")
def test_a_big_photo_goes_up_upright_resized_and_without_its_metadata(tmp_path):
    ai = _mod()
    path = tmp_path / "big.jpg"
    Image.new("RGB", (6000, 4000), (90, 120, 160)).save(path, "JPEG", quality=80)
    write_tags(path, {"Orientation#": 6, "GPSLatitude": 47.5, "GPSLatitudeRef": "N", "GPSLongitude": 8.72,
                      "GPSLongitudeRef": "E", "Model": "NIKON Z 9"})
    data = ai.prepare_image(str(path))
    img = Image.open(io.BytesIO(data))
    assert img.format == "JPEG" and img.size == (1045, 1568)            # turned upright (portrait), long edge 1568
    assert not img.getexif() and "exif" not in img.info and "xmp" not in img.info
    out = tmp_path / "sent.jpg"
    out.write_bytes(data)
    tags = subprocess.run(["exiftool", "-j", "-GPS:all", "-Model", str(out)], capture_output=True, text=True).stdout
    assert "GPSLatitude" not in tags and "NIKON" not in tags


@needs_tools("exiftool", "convert")
def test_a_raw_is_sent_as_its_preview_never_upscaled_and_refused_when_only_a_thumbnail(tmp_path):
    ai = _mod()
    raw = make_nef(tmp_path / "DSC_0001.NEF", size="1200x800")
    img = Image.open(io.BytesIO(ai.prepare_image(str(raw))))
    assert img.size == (1200, 800)
    tiny = make_nef(tmp_path / "DSC_0002.NEF", size="160x120")
    with pytest.raises(ai.ImageUnavailable) as err:
        ai.prepare_image(str(tiny))
    assert "160x120" in str(err.value)


@needs_tools("exiftool", "convert")
def test_the_context_says_where_when_and_with_what(tmp_path):
    ai = _mod()
    shoot = tmp_path / "2026-10-10 Winterthur"
    (shoot / "originals").mkdir(parents=True)
    photo = make_jpeg(shoot / "processed" / "photos" / "exports" / "full" / "DSC_1307.jpg", {
        "DateTimeOriginal": "2026:10:10 18:40:05", "Make": "NIKON CORPORATION", "Model": "NIKON Z 9",
        "LensModel": "NIKKOR Z 24-120mm f/4 S", "FocalLength": 35, "FocalLengthIn35mmFormat": 35, "FNumber": 8,
        "ExposureTime": "1/250", "ISO": 100, "UserComment": "NIKON Z 9 | 35mm | f/8 | Winterthur, Zurich, Switzerland"})
    records = ai.read_records([str(photo)])
    record = records[str(photo)]
    place = ai.place_for(record, "", geocode=lambda lat, lon: "nowhere")
    assert place == "Winterthur, Zurich, Switzerland"                     # the summary's place wins
    text = ai.photo_context(str(photo), record, place)
    for part in ("Place: Winterthur, Zurich, Switzerland", "2026-10-10 18:40 (evening)", "NIKON Z 9",
                 "NIKKOR Z 24-120mm f/4 S", "35 mm", "f/8", "1/250 s", "ISO 100", "Folder: 2026-10-10 Winterthur"):
        assert part in text, (part, text)
    assert ai.photo_context(str(photo), record, None).count("Place: not known") == 1


@needs_tools("exiftool", "convert")
def test_the_place_comes_from_the_geocoder_then_the_fallback(tmp_path):
    ai = _mod()
    gps = make_jpeg(tmp_path / "gps.jpg", {"GPSLatitude": 47.5, "GPSLatitudeRef": "N", "GPSLongitude": 8.72,
                                           "GPSLongitudeRef": "E"})
    bare = make_jpeg(tmp_path / "bare.jpg")
    records = ai.read_records([str(gps), str(bare)])
    asked = []
    geocode = lambda lat, lon: asked.append((round(lat, 2), round(lon, 2))) or "Winterthur, Zurich, Switzerland"
    assert ai.place_for(records[str(gps)], "Longwood Gardens, PA", geocode=geocode) == "Winterthur, Zurich, Switzerland"
    assert asked == [(47.5, 8.72)]
    assert ai.place_for(records[str(bare)], "Longwood Gardens, PA", geocode=geocode) == "Longwood Gardens, PA"
    assert ai.place_for(records[str(bare)], "", geocode=geocode) is None
    assert ai.place_for(records[str(gps)], "", geocode=lambda lat, lon: None) is None
