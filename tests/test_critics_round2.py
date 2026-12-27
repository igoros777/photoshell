"""Round 2: the critics argue out a flagged use, with the others' answers anonymised and shuffled."""

import json
import random
import time

import pytest

import app as app_module
import critics
import user_settings
from cloud_stub import wrap
from script_helpers import needs_tools
from test_critics_run import _ask, _photo, _post, _provider, _wait, keyed, scoring, use_answer  # noqa: F401

pytestmark = needs_tools("convert", "exiftool")
TEXTS = {"id": "fine_art", "name": "Fine art or exhibition", "examine": "Hierarchy", "decision": "Defend it"}


def _peers():
    return [dict(use_answer("fine_art", 9, evidence="evidence A"), provider="anthropic",
                 model="cloud:anthropic/claude-opus-5-6"),
            dict(use_answer("fine_art", 8, evidence="evidence B"), provider="google",
                 model="cloud:google/gemini-3.1-pro-preview")]


def test_peers_are_anonymised_and_shuffled():
    own = use_answer("fine_art", 3, evidence="my own evidence")
    orders = set()
    for seed in range(1, 12):
        prompt = critics.round2_prompt(TEXTS, own, critics.peer_view(_peers(), random.Random(seed)))
        assert "Reviewer 1" in prompt and "Reviewer 2" in prompt and "my own evidence" in prompt
        for name in ("Claude", "GPT", "Gemini", "anthropic", "openai", "google", "claude-opus", "gemini-3"):
            assert name not in prompt, name
        orders.add(prompt.index("evidence A") < prompt.index("evidence B"))
    assert orders == {True, False}
    assert "Make the strongest case for the opposing interpretation." in prompt


def test_the_peer_hash_ignores_the_order():
    a, b = _peers()
    assert critics.peer_hash([a, b]) == critics.peer_hash([b, a])
    assert critics.peer_hash([a, b]) != critics.peer_hash([a, dict(b, evidence="changed")])
    assert critics.peer_hash(critics.peer_view([a, b], random.Random(1))) == critics.peer_hash([a, b])


def test_round_two_validation():
    good = {"purpose": "fine_art", "opposing_case": " The storm is the subject. ", "would_change_if": "x" * 900,
            "revised_score": None}
    got = critics.validate_round2(good, "fine_art")
    assert got["opposing_case"] == "The storm is the subject." and len(got["would_change_if"]) == 800
    for bad in (dict(good, purpose="stock"), dict(good, revised_score=12), dict(good, opposing_case=None), "text"):
        with pytest.raises(critics.InvalidAnswer):
            critics.validate_round2(bad, "fine_art")
    assert critics.round2_schema("fine_art")["properties"]["purpose"]["enum"] == ["fine_art"]


def arguing(scores):
    """Round 1 by ``scores`` (see scoring); round 2 answers with each provider's opposing case."""
    first = scoring(scores)

    def reply(req, n):
        if req["method"] == "POST" and "opposing_case" in json.dumps(req["body"]):
            schema_text = json.dumps(req["body"])
            purpose = "fine_art" if '"enum": ["fine_art"]' in schema_text else "stock"
            text = json.dumps({"purpose": purpose, "opposing_case": "case of %s" % _provider(req["path"]),
                               "would_change_if": "if the house were brighter", "revised_score": 6})
            return 200, wrap(req["path"], text), {}
        return first(req, n)
    return reply


def _prompt_text(req):
    body = req["body"]
    if "contents" in body:
        return " ".join(p["text"] for p in body["contents"][0]["parts"] if "text" in p)
    return " ".join(p["text"] for p in body["messages"][0]["content"] if p["type"] == "text")


def _review_file(tmp_path):
    return tmp_path / "shoot" / ".photoshell" / "critics.json"


def _argue(client, review_id, photo, purpose="fine_art", status=200):
    r = _post(client, "/api/ai/critics/argue", {"review_id": review_id, "file": str(photo), "purpose": purpose})
    assert r.status_code == status, r.get_json()
    return _wait(r.get_json()["job_id"]) if status == 200 else r.get_json()


def test_round_two_is_stored_beside_round_one(keyed, tmp_path, cloud_stub):
    photo = _photo(tmp_path)
    cloud_stub.reply = arguing({"anthropic": 9, "openai": 3, "google": 8})
    review_id = _ask(keyed, [photo])["result"]["shots"][0]["review"]["id"]
    before = json.loads(_review_file(tmp_path).read_text())["reviews"][0]["critics"]
    job = _argue(keyed, review_id, photo)
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    kept = json.loads(_review_file(tmp_path).read_text())["reviews"][0]
    assert kept["critics"] == before                                       # (round 1 never altered)
    entry, = kept["round2"]
    assert entry["purpose"] == "fine_art" and [c["provider"] for c in entry["critics"]] == ["anthropic", "openai",
                                                                                            "google"]
    assert all(c["peer_hash"] and c["round"] == 2 and c["status"] == "ok" for c in entry["critics"])
    assert entry["critics"][1]["answers"][0]["opposing_case"] == "case of openai"
    sent = [p for p in cloud_stub.posts() if "opposing_case" in json.dumps(p["body"])]
    assert len(sent) == 3
    for req in sent:
        text = _prompt_text(req)
        assert "Reviewer 1" in text and "Reviewer 2" in text and "Your first answer:" in text
        for name in ("claude", "gpt-5", "gemini", "anthropic", "openai", "google", "Claude", "GPT", "Gemini"):
            assert name not in text, name
    got = keyed.get("/api/ai/critics", query_string={"path": str(photo)}).get_json()["reviews"][0]
    assert got["round2"][0]["critics"][0]["answers"][0]["revised_score"] == 6


def test_round_two_is_cached_by_peer_hash(keyed, tmp_path, cloud_stub):
    photo = _photo(tmp_path)
    cloud_stub.reply = arguing({"anthropic": 9, "openai": 3, "google": 8})
    review_id = _ask(keyed, [photo])["result"]["shots"][0]["review"]["id"]
    _argue(keyed, review_id, photo)
    count = len(cloud_stub.posts())
    _argue(keyed, review_id, photo)
    assert len(cloud_stub.posts()) == count                                # (the same peers: no new request)
    data = json.loads(_review_file(tmp_path).read_text())
    data["reviews"][0]["critics"][1]["answers"][0]["evidence"] = "a different first answer"
    _review_file(tmp_path).write_text(json.dumps(data))
    _argue(keyed, review_id, photo)
    again = [p for p in cloud_stub.posts()[count:]]
    assert sorted(_provider(p["path"]) for p in again) == ["anthropic", "google"]   # (whose peers changed)


def test_only_a_flagged_use_can_be_argued(keyed, tmp_path, cloud_stub):
    photo = _photo(tmp_path)
    review_id = _ask(keyed, [photo])["result"]["shots"][0]["review"]["id"]       # (7, 7, 7: nothing flagged)
    assert "flagged" in _argue(keyed, review_id, photo, status=400)["error"]
    assert "No such review" in _argue(keyed, "nope", photo, status=404)["error"]


def test_a_changed_picture_cant_be_argued(keyed, tmp_path, cloud_stub):
    from script_helpers import make_jpeg
    photo = _photo(tmp_path)
    cloud_stub.reply = arguing({"anthropic": 9, "openai": 3, "google": 8})
    review_id = _ask(keyed, [photo])["result"]["shots"][0]["review"]["id"]
    make_jpeg(photo, size="900x600", color="white")
    assert "changed" in _argue(keyed, review_id, photo, status=409)["error"]


def test_a_run_can_argue_out_its_flagged_uses(keyed, tmp_path, cloud_stub):
    photos = [_photo(tmp_path, "a.jpg"), _photo(tmp_path, "b.jpg")]
    cloud_stub.reply = arguing({"anthropic": 9, "openai": 3, "google": 8})
    job = _ask(keyed, photos, round2="flagged")
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    for shot in job["result"]["shots"]:
        assert sorted(e["purpose"] for e in shot["review"]["round2"]) == ["fine_art", "stock"]
    assert len([p for p in cloud_stub.posts() if "opposing_case" in json.dumps(p["body"])]) == 12
    got = _post(keyed, "/api/ai/critics/estimate", {"files": [str(p) for p in photos], "uses": ["fine_art"],
                                                    "brief": None, "rendition": "camera_preview",
                                                    "round2": "flagged"}).get_json()
    assert got["round2_max"] > 0


def test_round_two_counts_against_the_cap(keyed, tmp_path, cloud_stub):
    photo = _photo(tmp_path)
    cloud_stub.reply = arguing({"anthropic": 9, "openai": 3, "google": 8})
    review_id = _ask(keyed, [photo])["result"]["shots"][0]["review"]["id"]
    user_settings.save({"critics_cap": 0.05})
    job = _argue(keyed, review_id, photo)
    assert job["result"]["stopped_at_cap"] is True
    assert "stopped at the $0.05 cap" in app_module.job_manager.log_text(job["id"])
