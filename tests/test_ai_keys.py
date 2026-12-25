"""Cloud API keys kept encrypted (ui/flask/ai_keys.py) and Settings › AI's endpoints."""

import json
import os
import stat

import pytest

KEY = "sk-ant-test-0123456789abcdefWXYZ"


def _status(client):
    r = client.get("/api/ai/keys")
    assert r.status_code == 200
    return r.get_json()


def test_a_saved_key_is_encrypted_at_rest(client, tmp_path):
    r = client.put("/api/ai/keys/anthropic", data=json.dumps({"key": KEY}), content_type="application/json")
    assert r.status_code == 200, r.get_json()
    store = tmp_path / "photoshell-data" / "ai-keys.enc"
    assert store.is_file()
    assert KEY.encode() not in store.read_bytes() and b"0123456789abcdef" not in store.read_bytes()
    keyfile = tmp_path / "photoshell-config" / "key"
    assert stat.S_IMODE(keyfile.stat().st_mode) == 0o600
    assert stat.S_IMODE(keyfile.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(store.stat().st_mode) == 0o600
    import ai_keys
    assert ai_keys.get("anthropic") == KEY


def test_the_browser_never_gets_the_key(client):
    client.put("/api/ai/keys/anthropic", data=json.dumps({"key": KEY}), content_type="application/json")
    for r in (client.get("/api/ai/keys"), client.get("/api/ai/models")):
        text = r.get_data(as_text=True)
        assert KEY not in text and "0123456789" not in text
    status = _status(client)
    assert status["anthropic"] == {"set": True, "source": "stored", "hint": "\u2022\u2022\u2022\u2022WXYZ"}
    assert status["openai"] == {"set": False, "source": None, "hint": None}


def test_environment_keys_and_which_wins(client, monkeypatch):
    import ai_keys
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-key-1234")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-env-5678")
    status = _status(client)
    assert status["openai"] == {"set": True, "source": "env", "hint": "\u2022\u2022\u2022\u20221234"}
    assert ai_keys.get("google") == "gem-env-5678"
    client.put("/api/ai/keys/openai", data=json.dumps({"key": "sk-stored-9999"}), content_type="application/json")
    assert ai_keys.get("openai") == "sk-stored-9999"
    assert _status(client)["openai"]["source"] == "stored"
    client.delete("/api/ai/keys/openai")
    assert ai_keys.get("openai") == "sk-env-key-1234"


def test_bad_requests(client):
    r = client.put("/api/ai/keys/nobody", data=json.dumps({"key": "x"}), content_type="application/json")
    assert r.status_code == 400
    for bad in ("", "  ", "two words", "a\nb", 7):
        r = client.put("/api/ai/keys/openai", data=json.dumps({"key": bad}), content_type="application/json")
        assert r.status_code == 400, bad


def test_without_cryptography_saving_says_why_and_env_keys_work(client, monkeypatch):
    import ai_keys
    def unavailable(*a, **k):
        raise ai_keys.KeysUnavailable("Keys can't be stored: the Python package cryptography isn't installed")
    monkeypatch.setattr(ai_keys, "_fernet", unavailable)
    r = client.put("/api/ai/keys/openai", data=json.dumps({"key": "sk-x-1234"}), content_type="application/json")
    assert r.status_code == 503 and "cryptography" in r.get_json()["error"]
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-key-1234")
    assert ai_keys.get("openai") == "sk-env-key-1234"
    assert _status(client)["openai"]["source"] == "env"


def test_the_key_test_endpoint(client, cloud_stub):
    r = client.post("/api/ai/keys/google/test")
    assert r.status_code == 400 and r.get_json()["ok"] is False                 # no key
    client.put("/api/ai/keys/google", data=json.dumps({"key": KEY}), content_type="application/json")
    r = client.post("/api/ai/keys/google/test")
    assert r.get_json() == {"ok": True, "models": 1}
    assert cloud_stub.requests[-1]["headers"]["x-goog-api-key"] == KEY
    cloud_stub.reply = lambda req, n: (401, {"error": {"message": "API key not valid: %s" % KEY[:12]}}, {})
    r = client.post("/api/ai/keys/google/test")
    body = r.get_json()
    assert body["ok"] is False and "not valid" in body["error"] and KEY[:12] not in body["error"]


def test_the_models_endpoint_lists_cloud_models_for_providers_with_a_key(client):
    r = client.get("/api/ai/models")
    assert r.get_json()["cloud"] == [] and r.get_json()["keys"] == {"anthropic": False, "openai": False, "google": False}
    client.put("/api/ai/keys/anthropic", data=json.dumps({"key": KEY}), content_type="application/json")
    data = client.get("/api/ai/models").get_json()
    assert [m["id"] for m in data["cloud"]] == ["cloud:anthropic/claude-haiku-5-5", "cloud:anthropic/claude-sonnet-5-6",
                                                "cloud:anthropic/claude-opus-5-6"]
    haiku = data["cloud"][0]
    assert haiku["label"] == "Claude Haiku 5.5" and haiku["tier"] == "fast" and haiku["image_tokens"] == 2128
    assert haiku["price"] == {"in": 0.10, "out": 0.50}
    assert data["rank_default"] == "cloud:anthropic/claude-opus-5-6"


def test_ai_settings(client):
    r = client.post("/api/user_settings", data=json.dumps({"ai_search_model": "cloud:openai/gpt-5.4-nano",
                                                          "ai_rank_model": "cloud:google/gemini-3.1-pro-preview"}),
                    content_type="application/json")
    assert r.status_code == 200, r.get_json()
    got = client.get("/api/user_settings").get_json()
    assert got["ai_search_model"] == "cloud:openai/gpt-5.4-nano" and got["ai_rank_model"] == "cloud:google/gemini-3.1-pro-preview"
    r = client.post("/api/user_settings", data=json.dumps({"ai_search_model": "rm -rf"}), content_type="application/json")
    assert r.status_code == 400
    assert client.post("/api/user_settings", data=json.dumps({"ai_search_model": ""}),
                       content_type="application/json").status_code == 200
