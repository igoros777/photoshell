#!/usr/bin/env python3
"""Cloud vision models for PhotoShell: Anthropic (Claude), OpenAI and Google (Gemini).

The provider layer (standard library HTTP): ask(), list_models(), scrub(),
price_on(), and the curated models in cloud_models.json. A cloud model's id
is ``cloud:<provider>/<model>`` (Ollama model names never start with
``cloud:``).

Every request carries its images inline (JPEG, base64); a key goes in a
header, never in a URL, and no error message or exception carries it
(scrub()). Base URLs come from ``PHOTOSHELL_AI_BASE_<PROVIDER>`` when set (the
tests' stub server).
"""

import base64
import json
import os
import socket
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


def _load_models():
    with open(os.path.join(HERE, "cloud_models.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    return {m["id"]: m for m in data["models"]}


MODELS = _load_models()


class CloudError(Exception):
    """A request that failed: ``status`` (HTTP, or None), ``retryable``. The message has no key in it."""

    def __init__(self, message, status=None, retryable=False):
        super().__init__(message)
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
    answer = _call(_base("anthropic") + "/v1/messages",
                   {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}, key, body)
    if answer.get("stop_reason") == "refusal":
        raise CloudError("The model declined to describe this photo")
    out = "".join(c.get("text", "") for c in answer.get("content") or [] if c.get("type") == "text")
    usage = answer.get("usage") or {}
    tokens_in = (usage.get("input_tokens") or 0) + (usage.get("cache_read_input_tokens") or 0) + \
        (usage.get("cache_creation_input_tokens") or 0)
    return out, {"input": tokens_in, "output": usage.get("output_tokens") or 0}


def _openai(model, key, images, text, schema, max_tokens, params, purpose):
    content = []
    for label, data in _parts(images):
        if label:
            content.append({"type": "text", "text": label})
        content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + _b64(data)}})
    content.append({"type": "text", "text": text})
    body = {"model": model, "max_completion_tokens": max_tokens, "messages": [{"role": "user", "content": content}]}
    if purpose != "rank" and params.get("reasoning_effort"):
        body["reasoning_effort"] = params["reasoning_effort"]
    if schema:
        body["response_format"] = {"type": "json_schema",
                                   "json_schema": {"name": "photoshell", "schema": schema, "strict": True}}
    answer = _call(_base("openai") + "/v1/chat/completions", {"Authorization": "Bearer " + key}, key, body)
    choice = (answer.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    if message.get("refusal"):
        raise CloudError("The model declined: %s" % str(message["refusal"])[:200])
    usage = answer.get("usage") or {}
    return message.get("content") or "", {"input": usage.get("prompt_tokens") or 0,
                                          "output": usage.get("completion_tokens") or 0}


def _google(model, key, images, text, schema, max_tokens, params, purpose):
    parts = []
    for label, data in _parts(images):
        if label:
            parts.append({"text": label})
        parts.append({"inline_data": {"mime_type": "image/jpeg", "data": _b64(data)}})
    parts.append({"text": text})
    config = {"maxOutputTokens": max_tokens,
              "mediaResolution": params.get("media_resolution", "MEDIA_RESOLUTION_MEDIUM")}
    if purpose != "rank" and params.get("thinking_level"):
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
    if not out and candidate.get("finishReason") not in (None, "STOP"):
        raise CloudError("The model stopped without an answer (%s)" % candidate.get("finishReason"))
    usage = answer.get("usageMetadata") or {}
    return out, {"input": usage.get("promptTokenCount") or 0,
                 "output": (usage.get("candidatesTokenCount") or 0) + (usage.get("thoughtsTokenCount") or 0)}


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
    model's reasoning low; "rank" leaves it to the provider.
    Returns {"text", "json", "usage": {"input", "output"}}; raises CloudError."""
    provider, model = parse_id(model_id)
    if not key:
        raise CloudError("No %s key: add one in Settings \u203a AI" % PROVIDER_LABELS[provider])
    params = (MODELS.get(model_id) or {}).get("params") or {}
    out, usage = _ASK[provider](model, key, images, text, schema, max_tokens, params, purpose)
    return {"text": out, "json": _json_of(out) if schema else None, "usage": usage}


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
