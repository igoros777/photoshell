"""AI search on a cloud model (Settings › AI › "AI search uses"): only the query is sent."""

import json

from cloud_stub import wrap
from script_helpers import needs_tools
from test_query_api import library  # noqa: F401  (fixture: a small catalogued library)

pytestmark = needs_tools("convert", "exiftool", "sqlite3")
MODEL = "cloud:openai/gpt-5.4-nano"


def _ai(client, status=200, **body):
    base = {"query": "water show", "model": "gemma3:27b"}
    base.update(body)
    r = client.post("/api/ai_search", data=json.dumps(base), content_type="application/json")
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _use_cloud(client, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, "OLLAMA_BASE_URL", "http://127.0.0.1:9")    # (never the local Ollama)
    r = client.post("/api/user_settings", data=json.dumps({"ai_search_model": MODEL}), content_type="application/json")
    assert r.status_code == 200, r.get_json()


def test_ai_search_on_a_cloud_model_sends_only_the_query(client, library, cloud_stub, monkeypatch):  # noqa: F811
    client.put("/api/ai/keys/openai", data=json.dumps({"key": "sk-search-1234"}), content_type="application/json")
    _use_cloud(client, monkeypatch)
    cloud_stub.reply = lambda req, n: (200, wrap(req["path"], '["fountain", "water"]'), {})
    data = _ai(client, scope="library", library=str(library))
    assert sorted(i["name"] for i in data["items"]) == ["b1.jpg", "l1.jpg"]
    assert "fountain" in data["keywords"]
    (req,) = cloud_stub.posts()
    assert req["path"] == "/v1/chat/completions" and req["body"]["model"] == "gpt-5.4-nano"
    content = req["body"]["messages"][0]["content"]
    assert all(c["type"] == "text" for c in content)                        # no photo goes anywhere
    assert "User is searching for: water show" in content[-1]["text"]


def test_a_cloud_search_model_without_its_key_falls_back_to_the_local_model(client, library, cloud_stub,  # noqa: F811
                                                                            monkeypatch):
    """Final review I6: the key removed, Settings showed the local model while every search failed."""
    _use_cloud(client, monkeypatch)

    class Reply:
        def read(self):
            return json.dumps({"response": '["fountain"]'}).encode()
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: Reply())
    data = _ai(client, scope="library", library=str(library))
    assert "fountain" in data["keywords"] and not cloud_stub.posts()


def test_a_cloud_model_asked_for_explicitly_needs_its_key(client, library, cloud_stub, monkeypatch):  # noqa: F811
    data = _ai(client, status=400, scope="library", library=str(library), model=MODEL)
    assert "OpenAI" in data["error"] and "Settings" in data["error"]
    assert not cloud_stub.posts()
