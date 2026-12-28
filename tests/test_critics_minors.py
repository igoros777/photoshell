"""Ask the critics: the 2.7.0 final review's minors (server side), each pinned by a test."""

import base64
import io
import json

from PIL import Image

import app as app_module
import critics
import critics_run
import critics_shots
import critics_store
import shoot_store
from cloud_stub import wrap
from script_helpers import needs_tools
from test_critics_e2e import _shoot
from test_critics_round2 import _argue, arguing
from test_critics_run import _ask, _photo, _post, _provider, keyed, scoring  # noqa: F401

pytestmark = needs_tools("convert", "exiftool")


def test_the_estimate_remembers_the_shoots_processed_tree(keyed, tmp_path, monkeypatch):  # noqa: F811
    shoot, asked, _, _ = _shoot(tmp_path)
    walks, real = [], critics_shots._tree
    monkeypatch.setattr(critics_shots, "_tree", lambda folder, *a: walks.append(folder) or real(folder, *a))
    body = {"files": [str(p) for p in asked], "uses": ["fine_art"], "brief": None, "rendition": "finished_edit"}
    first = _post(keyed, "/api/ai/critics/estimate", body).get_json()
    second = _post(keyed, "/api/ai/critics/estimate", body).get_json()
    assert first["shots"] == second["shots"]
    assert walks.count(str(shoot / "processed")) == 1


def test_critics_json_is_read_once_per_change(keyed, tmp_path, cloud_stub, monkeypatch):  # noqa: F811
    photo = _photo(tmp_path)
    _ask(keyed, [photo])
    shoot = str(tmp_path / "shoot")
    reads, real = [], shoot_store.read
    monkeypatch.setattr(shoot_store, "read", lambda *a, **k: reads.append(a[0]) or real(*a, **k))
    for model in ("m1", "m2", "m3") * 3:
        critics_store.cached(shoot, "h", "b", model, "critics-1")
    assert len(reads) <= 1
    critics_store.add_review(shoot, {"critics": [], "shots": []})
    n = len(reads)
    critics_store.cached(shoot, "h", "b", "m1", "critics-1")
    assert len(reads) == n + 1                                          # (changed: read again)


def test_unreadable_capture_details_are_reported(keyed, tmp_path, monkeypatch):  # noqa: F811
    photos = [_photo(tmp_path, "DSC_0001.jpg"), _photo(tmp_path, "DSC_0002.jpg")]
    monkeypatch.setattr(critics_shots, "_records", lambda paths: {})
    body = {"files": [str(p) for p in photos], "uses": ["fine_art"], "brief": None, "rendition": "camera_preview"}
    est = _post(keyed, "/api/ai/critics/estimate", body).get_json()
    assert est["unread"] == 2


def test_round2_retries_only_the_critic_that_missed(keyed, tmp_path, cloud_stub):  # noqa: F811
    photo = _photo(tmp_path)
    good = arguing({"anthropic": 9, "openai": 3, "google": 8})
    state = {"fail": True}

    def reply(req, n):
        if (state["fail"] and req["method"] == "POST" and "opposing_case" in json.dumps(req["body"])
                and _provider(req["path"]) == "openai"):
            return 503, {"error": {"message": "overloaded"}}, {}
        return good(req, n)
    cloud_stub.reply = reply
    review_id = _ask(keyed, [photo])["result"]["shots"][0]["review"]["id"]
    _argue(keyed, review_id, photo)
    kept = critics_store.review(str(tmp_path / "shoot"), review_id)
    assert [c["status"] for c in kept["round2"][0]["critics"]] == ["ok", "missing", "ok"]
    state["fail"] = False
    before = len(cloud_stub.posts())
    _argue(keyed, review_id, photo)
    again = cloud_stub.posts()[before:]
    assert [_provider(p["path"]) for p in again] == ["openai"]
    kept = critics_store.review(str(tmp_path / "shoot"), review_id)
    assert [c["status"] for c in kept["round2"][0]["critics"]] == ["ok", "ok", "ok"]


def test_the_prompt_says_the_pictures_size():
    text = critics.round1_prompt(critics.rubric(["fine_art"], {}, None), 1000, 800, False)
    assert "The picture's size in pixels: 1000 \u00d7 800" in text and "original's" not in text


def test_todays_settings_keep_the_prompt_version():
    request = dict(critics_run.REQUEST_SETTINGS, max_tokens=16000)
    assert critics.prompt_version("cloud:google/gemini-3.1-pro-preview", request, "medium") == "critics-1"
    assert critics.prompt_version("cloud:anthropic/claude-opus-5-6", request, None) == "critics-1"
    assert critics.prompt_version("cloud:google/gemini-3.1-pro-preview", request, "high").startswith("critics-1+")
    assert critics.prompt_version("cloud:anthropic/claude-opus-5-6", dict(request, reasoning="high"),
                                  None).startswith("critics-1+")
    assert critics_run.version_of("cloud:anthropic/claude-opus-5-6") == "critics-1"


def test_a_settings_change_asks_afresh(keyed, tmp_path, cloud_stub, monkeypatch):  # noqa: F811
    photo = _photo(tmp_path)
    _ask(keyed, [photo])
    n = len(cloud_stub.posts())
    _ask(keyed, [photo])
    assert len(cloud_stub.posts()) == n                                 # (today's settings: reused)
    monkeypatch.setitem(critics_run.REQUEST_SETTINGS, "reasoning", "high")
    _ask(keyed, [photo])
    assert len(cloud_stub.posts()) == n + 3                             # (changed: asked afresh)


def test_round2_for_social_sends_the_feed_copy(keyed, tmp_path, cloud_stub):  # noqa: F811
    photo = _photo(tmp_path)
    first = scoring({"anthropic": 9, "openai": 3, "google": 8})

    def reply(req, n):
        if req["method"] == "POST" and "opposing_case" in json.dumps(req["body"]):
            return 200, wrap(req["path"], json.dumps({"purpose": "social", "opposing_case": "c",
                                                      "would_change_if": "w", "revised_score": None})), {}
        return first(req, n)
    cloud_stub.reply = reply
    job = _ask(keyed, [photo], uses=["social"])
    review_id = job["result"]["shots"][0]["review"]["id"]
    before = len(cloud_stub.posts())
    _argue(keyed, review_id, photo, purpose="social")
    sent = cloud_stub.posts()[before:]
    assert len(sent) == 3
    for req in sent:
        assert _images(req) == 2, _provider(req["path"])


def _images(req):
    body = req["body"]
    if "contents" in body:
        return sum(1 for p in body["contents"][0]["parts"] if "inline_data" in p or "inlineData" in p)
    return sum(1 for p in body["messages"][0]["content"] if isinstance(p, dict) and p.get("type") in ("image",
                                                                                                     "image_url"))


def test_unhashable_settings_are_400(client):
    for bad in ({"critics_uses": [["x"]]}, {"critics_uses": [{"a": 1}]}, {"critics_rubric": {"fine_art": ["x"]}},
                {"critics_briefs": [{"name": "a", "aspect": []}]}):
        r = client.post("/api/user_settings", data=json.dumps(bad), content_type="application/json")
        assert r.status_code == 400 and r.get_json()["error"], bad


def test_a_billed_unreadable_answer_counts(keyed, tmp_path, cloud_stub):  # noqa: F811
    photo = _photo(tmp_path)
    cloud_stub.reply = lambda req, n: (200, wrap(req["path"], "not json at all", (1000, 100)), {}) \
        if req["method"] == "POST" else None
    job = _ask(keyed, [photo])
    shot = job["result"]["shots"][0]
    assert job["result"]["spent"] > 0
    assert all(c["cost"] > 0 for c in shot["review"]["critics"])


def test_a_billed_unreadable_look_counts(keyed, tmp_path, cloud_stub):  # noqa: F811
    import portfolio_run
    from nearly_helpers import frame
    cloud_stub.reply = lambda req, n: (200, wrap(req["path"], "not json", (1000, 100)), {}) \
        if req["method"] == "POST" else None
    budget = critics_run.Budget(5.0, lambda: False)
    got = portfolio_run.measure(str(frame(tmp_path / "jpg" / "a.JPG", 1)), str(tmp_path), critics_run.settings(),
                                budget)
    assert got["seen"] is None and got["cost"] > 0 and budget.spent > 0
