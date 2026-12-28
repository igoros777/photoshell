#!/usr/bin/env python3
"""Cloud vision models for PhotoShell: Anthropic (Claude), OpenAI and Google (Gemini).

The provider layer (standard library HTTP): ask(), list_models(), scrub(),
price_on(), and the curated models in cloud_models.json. A cloud model's id
is ``cloud:<provider>/<model>`` (Ollama model names never start with
``cloud:``).

What a photo is sent as: prepare_image() (upright, at most 1,568 px on its
long side, JPEG without metadata; a RAW's embedded preview, never the RAW),
with photo_context() as text (date and time of day, camera, lens, exposure,
the folder, and the place from place_for(): the photo summary's place, else
the shared reverse geocoder for its GPS, else the Location Fallback).

Every request carries its images inline (JPEG, base64); a key goes in a
header, never in a URL, and no error message or exception carries it
(scrub()). Base URLs come from ``PHOTOSHELL_AI_BASE_<PROVIDER>`` when set (the
tests' stub server).
"""

import base64
import hashlib
import importlib.util
import io
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))

API_BASES = {
    "anthropic": "https://api.anthropic.com",
    "openai": "https://api.openai.com",
    "google": "https://generativelanguage.googleapis.com",
}
PROVIDER_LABELS = {"anthropic": "Anthropic", "openai": "OpenAI", "google": "Google"}
ANTHROPIC_VERSION = "2026-10-21"
RETRYABLE = {429, 500, 502, 503, 504, 529}
TRIES = 4
TIMEOUT = 120
BACKOFF = (2, 4, 8)
# The critics (purpose "critics"): the same for the three providers, so a difference between them comes
# from the model: high image detail and each provider's middle reasoning setting
CRITICS_REASONING = "medium"
CRITICS_IMAGE_DETAIL = "high"            # (OpenAI's image detail; Google's media resolution)
CRITICS_MAX_TOKENS = 16000


def _load_models():
    with open(os.path.join(HERE, "cloud_models.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    return {m["id"]: m for m in data["models"]}


MODELS = _load_models()


class CloudError(Exception):
    """A request that failed: ``status`` (HTTP, or None), ``retryable``. The message has no key in it."""

    def __init__(self, message, status=None, retryable=False):
        super().__init__(message)
        self.usage = None                   # (an answer that came back, was billed, but wasn't the JSON asked for)
        self.status = status
        self.retryable = retryable


def parse_id(model_id):
    """(provider, model) for ``cloud:<provider>/<model>``; ValueError otherwise."""
    if not isinstance(model_id, str) or not model_id.startswith("cloud:"):
        raise ValueError("not a cloud model: %r" % (model_id,))
    provider, _, model = model_id[len("cloud:"):].partition("/")
    if provider not in API_BASES or not model:
        raise ValueError("not a cloud model: %r" % (model_id,))
    return provider, model


def scrub(text, key, piece=8):
    """``text`` without ``key`` or any run of ``piece`` or more of its characters
    (a provider may echo part of a bad key)."""
    if not text or not key:
        return text
    out = str(text).replace(key, "[key]")
    if len(key) >= piece:
        for i in range(len(key) - piece + 1):
            part = key[i:i + piece]
            if part in out:
                out = out.replace(part, "[key]")
    return out


def price_on(model_id, day=None):
    """(input, output) USD per million tokens in effect on ``day`` (default today)."""
    day = (day or date.today()).isoformat()
    prices = sorted(MODELS[model_id]["prices"], key=lambda p: p["from"])
    current = prices[0]
    for p in prices:
        if p["from"] <= day:
            current = p
    return current["in"], current["out"]


def _base(provider):
    return (os.environ.get("PHOTOSHELL_AI_BASE_" + provider.upper()) or API_BASES[provider]).rstrip("/")


def _error_message(raw):
    try:
        data = json.loads(raw)
    except ValueError:
        return raw.strip()[:300]
    if isinstance(data, list) and data:
        data = data[0]
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict) and err.get("message"):
        return str(err["message"])[:500]
    if isinstance(err, str):
        return err[:500]
    return raw.strip()[:300]


def _wait(headers, attempt):
    try:
        after = float((headers or {}).get("Retry-After"))
        return max(0.0, min(after, 60.0))
    except (TypeError, ValueError):
        return BACKOFF[min(attempt, len(BACKOFF) - 1)]


def _call(url, headers, key, body=None):
    """The provider's JSON answer to a POST (``body``) or GET, with retries."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    send = dict(headers)
    if data is not None:
        send["content-type"] = "application/json"
    for attempt in range(TRIES):
        req = urllib.request.Request(url, data=data, headers=send, method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            message = scrub(_error_message(exc.read().decode("utf-8", "replace")) or "HTTP %d" % exc.code, key)
            retryable = exc.code in RETRYABLE
            if retryable and attempt + 1 < TRIES:
                time.sleep(_wait(exc.headers, attempt))
                continue
            raise CloudError(message, exc.code, retryable) from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
            if attempt + 1 < TRIES:
                time.sleep(_wait(None, attempt))
                continue
            reason = getattr(exc, "reason", exc)
            raise CloudError(scrub("Couldn't reach the provider: %s" % reason, key), None, True) from None
        except ValueError:
            raise CloudError("The provider's answer wasn't JSON", None, True) from None
    raise CloudError("The provider didn't answer", None, True)


def _parts(images):
    """[(label or None, bytes)] from ``images`` (bytes, or (label, bytes) pairs)."""
    out = []
    for item in images:
        if isinstance(item, (tuple, list)):
            out.append((item[0], item[1]))
        else:
            out.append((None, item))
    return out


def _b64(data):
    return base64.b64encode(data).decode("ascii")


def _billed(exc, usage):
    """``exc`` carrying what the request was billed (an answer that came back but isn't one)."""
    exc.usage = usage
    return exc


def _anthropic(model, key, images, text, schema, max_tokens, params, purpose):
    content = []
    for label, data in _parts(images):
        if label:
            content.append({"type": "text", "text": label})
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _b64(data)}})
    content.append({"type": "text", "text": text})
    body = {"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": content}]}
    if schema:
        body["output_config"] = {"format": {"type": "json_schema", "schema": schema}}
    if purpose == "critics":
        body.setdefault("output_config", {})["effort"] = CRITICS_REASONING
    answer = _call(_base("anthropic") + "/v1/messages",
                   {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}, key, body)
    usage = answer.get("usage") or {}
    tokens_in = (usage.get("input_tokens") or 0) + (usage.get("cache_read_input_tokens") or 0) + \
        (usage.get("cache_creation_input_tokens") or 0)
    billed = {"input": tokens_in, "output": usage.get("output_tokens") or 0}
    if answer.get("stop_reason") == "refusal":
        raise _billed(CloudError("The model declined to describe this photo"), billed)
    out = "".join(c.get("text", "") for c in answer.get("content") or [] if c.get("type") == "text")
    return out, billed


def _openai(model, key, images, text, schema, max_tokens, params, purpose):
    content = []
    for label, data in _parts(images):
        if label:
            content.append({"type": "text", "text": label})
        image = {"url": "data:image/jpeg;base64," + _b64(data)}
        if purpose == "critics":
            image["detail"] = CRITICS_IMAGE_DETAIL
        content.append({"type": "image_url", "image_url": image})
    content.append({"type": "text", "text": text})
    body = {"model": model, "max_completion_tokens": max_tokens, "messages": [{"role": "user", "content": content}]}
    if purpose == "critics":
        body["reasoning_effort"] = CRITICS_REASONING
    elif purpose != "rank" and params.get("reasoning_effort"):
        body["reasoning_effort"] = params["reasoning_effort"]
    if schema:
        body["response_format"] = {"type": "json_schema",
                                   "json_schema": {"name": "photoshell", "schema": schema, "strict": True}}
    answer = _call(_base("openai") + "/v1/chat/completions", {"Authorization": "Bearer " + key}, key, body)
    choice = (answer.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    usage = answer.get("usage") or {}
    billed = {"input": usage.get("prompt_tokens") or 0, "output": usage.get("completion_tokens") or 0}
    if message.get("refusal"):
        raise _billed(CloudError("The model declined: %s" % str(message["refusal"])[:200]), billed)
    return message.get("content") or "", billed


def _google(model, key, images, text, schema, max_tokens, params, purpose):
    parts = []
    for label, data in _parts(images):
        if label:
            parts.append({"text": label})
        parts.append({"inline_data": {"mime_type": "image/jpeg", "data": _b64(data)}})
    parts.append({"text": text})
    config = {"maxOutputTokens": max_tokens,
              "mediaResolution": params.get("media_resolution", "MEDIA_RESOLUTION_MEDIUM")}
    if purpose == "critics":
        config["mediaResolution"] = "MEDIA_RESOLUTION_" + CRITICS_IMAGE_DETAIL.upper()
        if params.get("critics_thinking_level"):         # (else the model's own default)
            config["thinkingConfig"] = {"thinkingLevel": params["critics_thinking_level"]}
    elif purpose != "rank" and params.get("thinking_level"):
        config["thinkingConfig"] = {"thinkingLevel": params["thinking_level"]}
    if schema:
        config["responseMimeType"] = "application/json"
        config["responseJsonSchema"] = schema
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": config}
    answer = _call("%s/v1beta/models/%s:generateContent" % (_base("google"), model), {"x-goog-api-key": key},
                   key, body)
    candidate = (answer.get("candidates") or [{}])[0]
    out = "".join(p.get("text", "") for p in (candidate.get("content") or {}).get("parts") or []
                  if not p.get("thought"))
    usage = answer.get("usageMetadata") or {}
    billed = {"input": usage.get("promptTokenCount") or 0,
              "output": (usage.get("candidatesTokenCount") or 0) + (usage.get("thoughtsTokenCount") or 0)}
    if not out and candidate.get("finishReason") not in (None, "STOP"):
        raise _billed(CloudError("The model stopped without an answer (%s)" % candidate.get("finishReason")), billed)
    return out, billed


_ASK = {"anthropic": _anthropic, "openai": _openai, "google": _google}


def _json_of(text):
    body = (text or "").strip()
    if body.startswith("```"):
        body = body.strip("`")
        body = body[body.find("\n") + 1:] if "\n" in body else body
    try:
        return json.loads(body)
    except ValueError:
        raise CloudError("The model's answer wasn't the JSON asked for") from None


def ask(model_id, key, images, text, *, schema=None, max_tokens=1024, purpose="annotate"):
    """Ask ``model_id`` about ``images`` (JPEG bytes, or (label, bytes) pairs, in
    order) and ``text``. ``schema``: the JSON schema of the answer (then
    ``json`` is the parsed object). ``purpose``: "annotate" and "text" keep the
    model's reasoning low; "rank" leaves it to the provider; "critics" asks for high
    image detail and the provider's middle reasoning (the same for the three).
    Returns {"text", "json", "usage": {"input", "output"}}; raises CloudError."""
    provider, model = parse_id(model_id)
    if not key:
        raise CloudError("No %s key: add one in Settings \u203a AI" % PROVIDER_LABELS[provider])
    params = (MODELS.get(model_id) or {}).get("params") or {}
    out, usage = _ASK[provider](model, key, images, text, schema, max_tokens, params, purpose)
    try:
        parsed = _json_of(out) if schema else None
    except CloudError as exc:
        exc.usage = usage                   # (billed all the same: the caller counts it)
        raise
    return {"text": out, "json": parsed, "usage": usage}


def list_models(provider, key):
    """The model ids ``key`` can use (a cheap call that proves the key works)."""
    if provider == "anthropic":
        answer = _call(_base(provider) + "/v1/models?limit=100",
                       {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}, key)
        return [m.get("id") for m in answer.get("data") or [] if m.get("id")]
    if provider == "openai":
        answer = _call(_base(provider) + "/v1/models", {"Authorization": "Bearer " + key}, key)
        return [m.get("id") for m in answer.get("data") or [] if m.get("id")]
    if provider == "google":
        answer = _call(_base(provider) + "/v1beta/models?pageSize=200", {"x-goog-api-key": key}, key)
        return [str(m.get("name", "")).split("/")[-1] for m in answer.get("models") or []
                if "generateContent" in (m.get("supportedGenerationMethods") or [])]
    raise ValueError("unknown provider: %s" % provider)


# ---------------------------------------------------------------------------
# The photo sent, and its context as text
# ---------------------------------------------------------------------------

MAX_EDGE = 1568
JPEG_QUALITY = 85
MIN_RAW_EDGE = 1000          # a RAW whose largest preview is smaller is a thumbnail: not sent
_cull = None


class ImageUnavailable(Exception):
    """Nothing usable to send for this photo (the reason says why)."""


def _cull_index():
    """scripts/lib/cull_index.py (open_upright: RAW previews and orientation, as the Cull reads them)."""
    global _cull
    if _cull is None:
        spec = importlib.util.spec_from_file_location("photoshell_cull_index", os.path.join(HERE, "cull_index.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _cull = mod
    return _cull


def _magick_jpeg(path):
    """A format Pillow can't open (HEIC...) through ImageMagick, as a temporary JPEG's bytes, or None."""
    tool = shutil.which("magick") or shutil.which("convert")
    if not tool:
        return None
    fd, tmp = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    try:
        cmd = [tool, path + "[0]", "-auto-orient", "-resize", "%dx%d>" % (MAX_EDGE, MAX_EDGE), tmp]
        if subprocess.run(cmd, capture_output=True, timeout=120).returncode != 0 or not os.path.getsize(tmp):
            return None
        with open(tmp, "rb") as fh:
            return fh.read()
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _to_srgb(img, icc):
    """``img`` converted from its embedded ICC profile ``icc`` to sRGB; as it is without one,
    or with one Pillow can't read (then its numbers are taken as sRGB)."""
    if not icc:
        return img
    try:
        from PIL import ImageCms
        source = ImageCms.ImageCmsProfile(io.BytesIO(icc))
        return ImageCms.profileToProfile(img, source, ImageCms.createProfile("sRGB"), outputMode="RGB")
    except Exception:                   # noqa: BLE001 - PyCMSError, OSError, ValueError: a broken profile
        return img


def prepare_image(path, max_edge=MAX_EDGE):
    """JPEG bytes to send for ``path``: upright, long edge at most ``max_edge`` (never
    upscaled), in sRGB (converted from its embedded ICC profile; none: taken as sRGB),
    no EXIF, XMP, ICC profile, comment or GPS. A RAW is read from its largest embedded preview
    (never sent itself); one with only a thumbnail raises ImageUnavailable."""
    from PIL import Image
    cull = _cull_index()
    raw = os.path.splitext(path)[1].lower() in cull.RAW_EXTENSIONS
    try:
        img = cull.open_upright(path, reduce=True, mode="RGB")
    except ValueError as exc:
        if raw:
            raise ImageUnavailable(str(exc)) from None
        data = _magick_jpeg(path)
        if data is None:
            raise ImageUnavailable(str(exc)) from None
        img = Image.open(io.BytesIO(data))
    if raw and max(img.size) < MIN_RAW_EDGE:
        raise ImageUnavailable("no usable preview (only a %dx%d thumbnail)" % img.size)
    icc = img.info.get("icc_profile")          # (read before convert: the profile describes these numbers)
    img = img.convert("RGB")
    if max(img.size) > max_edge:
        img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    img = _to_srgb(img, icc)
    img.info = {}                   # (Pillow writes a JPEG comment back from info: nothing of the file goes out)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=JPEG_QUALITY, optimize=True)        # (no exif=, xmp=, icc_profile=)
    return out.getvalue()


RECORD_TAGS = ["-DateTimeOriginal", "-Make", "-Model", "-LensModel", "-LensID", "-Lens", "-FocalLength",
               "-FocalLengthIn35mmFormat", "-FNumber", "-ExposureTime", "-ISO", "-Flash", "-GPSLatitude",
               "-GPSLongitude", "-UserComment", "-Caption-Abstract", "-ImageDescription", "-Description",
               "-Keywords", "-Subject", "-Headline"]
_TEXT_FIELDS = ("Caption-Abstract", "ImageDescription", "Description", "Keywords", "Subject", "Headline",
                "GPSLatitude", "GPSLongitude", "UserComment")


def _sidecar(path):
    stem = os.path.splitext(path)[0]
    for ext in (".xmp", ".XMP"):
        if os.path.isfile(stem + ext):
            return stem + ext
    return None


def read_records(paths):
    """{path: exiftool record} for ``paths`` in one exiftool call (numbers as numbers);
    a RAW's sidecar values win for the text fields and GPS, as everywhere in PhotoShell."""
    paths = list(paths)
    if not paths:
        return {}
    cull = _cull_index()
    sidecars = {p: _sidecar(p) for p in paths if os.path.splitext(p)[1].lower() in cull.RAW_EXTENSIONS}
    sidecars = {p: s for p, s in sidecars.items() if s}
    targets = paths + sorted(set(sidecars.values()))
    fd, listing = tempfile.mkstemp(suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as fh:
        fh.write("".join(t + "\n" for t in targets))
    try:
        proc = subprocess.run(["exiftool", "-j", "-n", "-q", "-q", "-charset", "filename=utf8", "-@", listing]
                              + RECORD_TAGS, capture_output=True, timeout=600)
        data = json.loads(proc.stdout.decode("utf-8", "replace") or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        data = []
    finally:
        os.unlink(listing)
    by_path = {os.path.normpath(r.get("SourceFile", "")): r for r in data if isinstance(r, dict)}
    out = {}
    for p in paths:
        record = dict(by_path.get(os.path.normpath(p)) or {})
        side = by_path.get(os.path.normpath(sidecars.get(p, ""))) if p in sidecars else None
        for field in _TEXT_FIELDS:
            if side and side.get(field) not in (None, "", []):
                record[field] = side[field]
        out[p] = record
    # a field hidden in PhotoShell (Protect RAW originals) isn't sent either
    rp = _raw_protect()
    return {p: {k: v for k, v in r.items() if not k.startswith("_")} for p, r in rp.resolve_all(out).items()}


_rp = None


def _raw_protect():
    global _rp
    if _rp is None:
        spec = importlib.util.spec_from_file_location("photoshell_raw_protect",
                                                      os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                   "raw_protect.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _rp = mod
    return _rp


def summary_place(record):
    """The place Extract Photo Summary wrote (the last "|" part of UserComment), or None."""
    comment = record.get("UserComment")
    if not isinstance(comment, str) or "|" not in comment:
        return None
    place = comment.rsplit("|", 1)[1].strip()
    return place if place and place.lower() not in ("unknown location", "not available") else None


def _geocode_bash(lat, lon):
    """The shared reverse geocoder (common.sh's ps_geocode_reverse: Geocod.io or the offline places)."""
    common = os.path.join(HERE, "common.sh")
    try:
        proc = subprocess.run(["bash", "-c", 'source "$1" >/dev/null 2>&1 && ps_geocode_reverse "$2" "$3"', "_",
                               common, repr(float(lat)), repr(float(lon))], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    text = proc.stdout.decode("utf-8", "replace").strip()
    return text if proc.returncode == 0 and text else None


def place_for(record, fallback, geocode=None):
    """The photo's place: the summary's, else its GPS through the geocoder, else ``fallback``, else None."""
    place = summary_place(record)
    if place:
        return place
    lat, lon = record.get("GPSLatitude"), record.get("GPSLongitude")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
        place = (geocode or _geocode_bash)(lat, lon)
        if place:
            return place
    fallback = (fallback or "").strip()
    return fallback or None


def _time_of_day(hour):
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 21:
        return "evening"
    return "night"


def _number(value):
    return ("%g" % value) if isinstance(value, (int, float)) else str(value)


def _shoot_folder(path):
    """The shoot's folder name (the folder holding originals/ and processed/), else the photo's folder's."""
    folder = os.path.dirname(os.path.abspath(path))
    probe = folder
    while True:
        if os.path.isdir(os.path.join(probe, "originals")) and os.path.isdir(os.path.join(probe, "processed")):
            return os.path.basename(probe)
        parent = os.path.dirname(probe)
        if parent == probe:
            return os.path.basename(folder)
        probe = parent


def photo_context(path, record, place):
    """The photo's context as short lines of text, for the model to use (not to quote)."""
    lines = ["Folder: %s" % _shoot_folder(path)]
    when = record.get("DateTimeOriginal")
    if isinstance(when, str) and len(when) >= 16:
        day, clock = when[:10].replace(":", "-"), when[11:16]
        try:
            lines.append("Taken: %s %s (%s)" % (day, clock, _time_of_day(int(clock[:2]))))
        except ValueError:
            pass
    make, model = str(record.get("Make") or "").strip(), str(record.get("Model") or "").strip()
    camera = model if (not make or make.split()[0].lower() in model.lower()) else ("%s %s" % (make, model)).strip()
    lens = next((str(record[t]).strip() for t in ("LensModel", "LensID", "Lens") if record.get(t)), "")
    if camera or lens:
        lines.append("Camera: %s" % "; ".join(x for x in (camera, ("lens " + lens) if lens else "") if x))
    settings = []
    focal, focal35 = record.get("FocalLength"), record.get("FocalLengthIn35mmFormat")
    if isinstance(focal, (int, float)):
        part = "%s mm" % _number(round(focal, 1))
        if isinstance(focal35, (int, float)) and abs(focal35 - focal) >= 1:
            part += " (%s mm full-frame equivalent)" % _number(round(focal35))
        settings.append(part)
    if isinstance(record.get("FNumber"), (int, float)):
        settings.append("f/%s" % _number(round(record["FNumber"], 1)))
    exposure = record.get("ExposureTime")
    if isinstance(exposure, (int, float)) and exposure > 0:
        settings.append("1/%d s" % round(1 / exposure) if exposure < 1 else "%s s" % _number(round(exposure, 1)))
    if isinstance(record.get("ISO"), (int, float)):
        settings.append("ISO %s" % _number(record["ISO"]))
    if isinstance(record.get("Flash"), int) and record["Flash"] & 1:
        settings.append("flash fired")
    if settings:
        lines.append("Settings: %s" % ", ".join(settings))
    lines.append("Place: %s" % (place or "not known"))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Annotate with a cloud model: one request per photo for every field of the
# run, cached for the Annotate steps (CLI: prefetch, get)
# ---------------------------------------------------------------------------
#
# The plan (written by the server for the job): {"model", "fallback",
# "fields": {"caption"|"keywords"|"headline": {"prompt", "overwrite",
# "suggest"}}}. The key comes in PHOTOSHELL_AI_KEY. The cache folder holds one
# <sha1 of the photo's real path>.json per photo: {"path", "fields", "usage"}.
# (Not its inode: exiftool rewrites a photo it writes, and the freed inode goes
# to the next photo written; a photo renamed between steps is asked again.)

import argparse  # noqa: E402
import queue  # noqa: E402
import signal  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402

ANNOTATE_FIELDS = ("caption", "keywords", "headline")
WORKERS = 4
FAILURES_IN_A_ROW = 5          # the prefetch stops: the provider is down, out of quota, or refusing the key
_FIELD_SCHEMA = {"caption": {"type": "string"}, "keywords": {"type": "array", "items": {"type": "string"}},
                 "headline": {"type": "string"}}
_FIELD_TAGS = {"caption": ("Caption-Abstract", "Description"), "keywords": ("Keywords", "Subject"),
               "headline": ("Headline",)}


def filled(record, field):
    """Whether the photo already has ``field`` (IPTC, else XMP — as the Annotate step reads it)."""
    for tag in _FIELD_TAGS[field]:
        value = record.get(tag)
        if isinstance(value, list) and any(str(v).strip() for v in value):
            return True
        if value not in (None, "", []) and str(value).strip():
            return True
    return False


def fields_needed(plan, record):
    """The plan's fields to ask for this photo: a filled one only with Overwrite or Send to the inbox."""
    out = []
    for field in ANNOTATE_FIELDS:
        cfg = plan["fields"].get(field)
        if cfg and (cfg.get("suggest") or cfg.get("overwrite") or not filled(record, field)):
            out.append(field)
    return out


def annotate_schema(fields):
    return {"type": "object", "properties": {f: _FIELD_SCHEMA[f] for f in fields}, "required": list(fields),
            "additionalProperties": False}


def annotate_text(plan, fields, context, place):
    """The request's text: the photo's details, the rules, and one task per field."""
    where = place or "not known"
    tasks = []
    for field in fields:
        prompt = plan["fields"][field]["prompt"].replace("LOCATION", where)
        if field == "keywords":
            prompt += " (Answer with a list of keywords.)"
        tasks.append("%s: %s" % (field, prompt))
    rules = [
        "Use the details to understand the photo (where and when it was taken, how it was shot); "
        "don't repeat camera settings or the camera's name unless a task asks for them.",
        "The place is %s. Use exactly this place where a task asks for the location; never guess a more "
        "specific place and never give coordinates." % where if place else
        "The place is not known: don't name a place unless it's plainly identifiable in the photo itself.",
        "Answer in JSON with these fields: %s." % ", ".join(fields),
    ]
    return ("You write metadata for a photographer's archive.\n\nThe photo's details:\n%s\n\nRules:\n- %s\n\n"
            "Tasks:\n%s" % (context, "\n- ".join(rules), "\n".join(tasks)))


def _clean_answer(answer, fields):
    out = {}
    for field in fields:
        value = (answer or {}).get(field)
        if field == "keywords":
            words = value if isinstance(value, list) else str(value or "").split(",")
            seen, clean = set(), []
            for w in words:
                w = " ".join(str(w).replace(",", " ").split())
                if w and w.lower() not in seen:
                    seen.add(w.lower())
                    clean.append(w)
            if not clean:
                raise CloudError("The model gave no keywords")
            out[field] = clean
        else:
            text = " ".join(str(value or "").split())
            if not text:
                raise CloudError("The model gave no %s" % field)
            out[field] = text
    return out


def _cache_file(cache, path):
    real = os.path.realpath(path)
    return os.path.join(cache, hashlib.sha1(real.encode("utf-8", "surrogateescape")).hexdigest() + ".json")


def read_cache(cache, path):
    try:
        with open(_cache_file(cache, path), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {"fields": {}}
    except (OSError, ValueError):
        return {"fields": {}}


def write_cache(cache, path, fields, usage):
    os.makedirs(cache, exist_ok=True)
    data = read_cache(cache, path)
    data["path"] = os.path.realpath(path)
    data.setdefault("fields", {}).update(fields)
    used = data.setdefault("usage", {"input": 0, "output": 0})
    used["input"] = used.get("input", 0) + usage.get("input", 0)
    used["output"] = used.get("output", 0) + usage.get("output", 0)
    fd, tmp = tempfile.mkstemp(dir=cache, prefix=".photo-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, _cache_file(cache, path))


def ask_photo(plan, key, path, record, fields):
    """Ask the plan's model about one photo for ``fields``: ({field: value}, usage)."""
    place = place_for(record, plan.get("fallback") or "")
    text = annotate_text(plan, fields, photo_context(path, record, place), place)
    out = ask(plan["model"], key, [prepare_image(path)], text, schema=annotate_schema(fields), max_tokens=2048,
              purpose="annotate")
    return _clean_answer(out["json"], fields), out["usage"]


def _dollars(amount):
    return "$%.4f" % amount if amount < 0.01 else "$%.2f" % amount


def _load_plan(path):
    with open(path, encoding="utf-8") as fh:
        plan = json.load(fh)
    parse_id(plan["model"])
    unknown = set(plan.get("fields") or {}) - set(ANNOTATE_FIELDS)
    if unknown or not plan.get("fields"):
        raise ValueError("the plan's fields are caption, keywords and headline")
    return plan


def _say(line):
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def cmd_prefetch(args):
    plan = _load_plan(args.plan)
    key = os.environ.get("PHOTOSHELL_AI_KEY", "")
    label = (MODELS.get(plan["model"]) or {}).get("label", plan["model"])
    with open(args.files_from, encoding="utf-8", errors="surrogateescape") as fh:
        files = [line.rstrip("\n") for line in fh if line.strip()]
    files = [f for f in files if os.path.isfile(f)]
    records = read_records(files)
    jobs = []
    for path in files:
        cached = read_cache(args.cache, path).get("fields") or {}
        fields = [f for f in fields_needed(plan, records.get(path) or {}) if f not in cached]
        if fields:
            jobs.append((path, fields))
    if not jobs:
        _say("Cloud: nothing new to ask %s (answered already, or nothing to fill in)" % label)
        return 0
    if not key:
        _say("Cloud: no key for %s (Settings \u203a AI)" % label)
        return 1
    _say("Asking %s about %d photo%s (%d at a time)..." % (label, len(jobs), "" if len(jobs) == 1 else "s",
                                                             min(WORKERS, len(jobs))))
    stop = threading.Event()
    todo = queue.Queue()
    for job in jobs:
        todo.put(job)
    done = queue.Queue()

    def work():
        while not stop.is_set():
            try:
                path, fields = todo.get_nowait()
            except queue.Empty:
                return
            try:
                answer, usage = ask_photo(plan, key, path, records.get(path) or {}, fields)
                write_cache(args.cache, path, answer, usage)
                done.put((path, None, usage, None))
            except CloudError as exc:
                done.put((path, scrub(str(exc), key), None, exc.status))
            except (ImageUnavailable, OSError) as exc:
                done.put((path, scrub(str(exc), key), None, None))

    signal.signal(signal.SIGTERM, lambda *a: stop.set())
    for _ in range(min(WORKERS, len(jobs))):
        threading.Thread(target=work, daemon=True).start()
    progress = os.environ.get("PHOTOSHELL_PROGRESS") == "1"
    total, used, failed = len(jobs), {"input": 0, "output": 0}, 0
    finished = 0
    in_a_row = 0
    while finished < total:
        if stop.is_set():
            _say("Stopped")
            return 143
        try:
            path, error, usage, status = done.get(timeout=0.2)
        except queue.Empty:
            continue
        finished += 1
        if error:
            failed += 1
            _say("  FAIL  %s: %s" % (os.path.basename(path), error))
            in_a_row = in_a_row + 1 if status is not None else 0
            if status in (401, 403) or in_a_row >= FAILURES_IN_A_ROW:
                stop.set()
                why = "the key was refused" if status in (401, 403) else "%d failures in a row" % in_a_row
                _say("Cloud: stopped asking %s (%s): %s" % (label, why, error))
                return 1
        else:
            in_a_row = 0
            used["input"] += usage.get("input", 0)
            used["output"] += usage.get("output", 0)
        if progress:
            _say("@@progress %s" % json.dumps({"i": finished, "n": total, "file": os.path.basename(path)}))
    price_in, price_out = price_on(plan["model"]) if plan["model"] in MODELS else (0.0, 0.0)
    cost = used["input"] * price_in / 1e6 + used["output"] * price_out / 1e6
    _say("Cloud: %d photo%s asked, %s tokens in, %s out, \u2248 %s (%s)%s" % (
        total - failed, "" if total - failed == 1 else "s", format(used["input"], ","), format(used["output"], ","),
        _dollars(cost), label, "; %d failed (asked again by the step)" % failed if failed else ""))
    return 3 if failed else 0


def cmd_get(args):
    plan = _load_plan(args.plan)
    if args.field not in plan["fields"]:
        sys.stderr.write("cloud: %s isn't in the plan\n" % args.field)
        return 1
    cached = read_cache(args.cache, args.file).get("fields") or {}
    if args.field not in cached:
        key = os.environ.get("PHOTOSHELL_AI_KEY", "")
        record = read_records([args.file]).get(args.file) or {}
        fields = [f for f in fields_needed(plan, record) if f not in cached]
        if args.field not in fields:
            fields.append(args.field)
        try:
            answer, usage = ask_photo(plan, key, args.file, record, fields)
        except (CloudError, ImageUnavailable) as exc:
            sys.stderr.write("cloud: %s\n" % scrub(str(exc), key))
            return 1
        write_cache(args.cache, args.file, answer, usage)
        cached = answer
    value = cached[args.field]
    _say(", ".join(value) if isinstance(value, list) else str(value))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Cloud vision models for PhotoShell's Annotate steps")
    sub = parser.add_subparsers(dest="command", required=True)
    pre = sub.add_parser("prefetch", help="ask about every photo of a list, a few at a time; answers cached")
    pre.add_argument("--plan", required=True)
    pre.add_argument("--cache", required=True)
    pre.add_argument("--files-from", required=True)
    get = sub.add_parser("get", help="print one photo's field (asking for it when it isn't cached)")
    get.add_argument("--plan", required=True)
    get.add_argument("--cache", required=True)
    get.add_argument("--file", required=True)
    get.add_argument("--field", required=True, choices=ANNOTATE_FIELDS)
    args = parser.parse_args(argv)
    try:
        return cmd_prefetch(args) if args.command == "prefetch" else cmd_get(args)
    except (OSError, ValueError, KeyError) as exc:
        sys.stderr.write("cloud: %s\n" % scrub(str(exc), os.environ.get("PHOTOSHELL_AI_KEY", "")))
        return 1


if __name__ == "__main__":
    sys.exit(main())
