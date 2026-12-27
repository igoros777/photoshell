"""Settings › AI › Critics on the server (user_settings) and the outcome buttons' endpoint."""

import json

import pytest

import critics_store
import user_settings


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


DEFAULTS = {"critics_models": {"anthropic": "", "openai": "", "google": ""}, "critics_threshold": 3,
            "critics_cap": 5.0, "critics_consent": False, "critics_uses": ["fine_art", "stock"],
            "critics_briefs": [], "critics_rubric": {}}
BRIEF = {"name": "Book cover, Lake Zurich guide", "audience": "Visitors", "placement": "Front cover",
         "aspect": "2:3", "must": "Space for the title"}


def test_defaults_and_validation(client):
    got = client.get("/api/user_settings").get_json()
    assert {k: got[k] for k in DEFAULTS} == DEFAULTS
    good = {"critics_models": {"anthropic": "cloud:anthropic/claude-sonnet-5-6", "openai": "", "google": ""},
            "critics_threshold": 4, "critics_cap": 2.5, "critics_consent": True, "critics_uses": ["travel", "stock"],
            "critics_briefs": [BRIEF], "critics_rubric": {"fine_art": {"examine": "Only the light."}}}
    r = _post(client, "/api/user_settings", good)
    assert r.status_code == 200, r.get_json()
    assert {k: user_settings.load()[k] for k in good} == good
    for bad in ({"critics_models": {"anthropic": "cloud:openai/gpt-5.5"}},        # (another provider's model)
                {"critics_models": {"mistral": ""}},
                {"critics_threshold": 0}, {"critics_threshold": 10}, {"critics_threshold": True},
                {"critics_cap": 0}, {"critics_cap": 101}, {"critics_cap": "5"},
                {"critics_consent": "yes"},
                {"critics_uses": ["fine_art", "sculpture"]}, {"critics_uses": ["portfolio"]},
                {"critics_briefs": [BRIEF, dict(BRIEF, audience="Others")]},          # (a duplicate name)
                {"critics_briefs": [dict(BRIEF, aspect="7:3")]}, {"critics_briefs": [dict(BRIEF, name="")]},
                {"critics_briefs": [dict(BRIEF, must="x" * 401)]}, {"critics_briefs": [BRIEF] * 21},
                {"critics_rubric": {"sculpture": {"examine": "x"}}},
                {"critics_rubric": {"fine_art": {"examine": "x" * 1001}}},
                {"critics_rubric": {"fine_art": {"weight": "x"}}}):
        r = _post(client, "/api/user_settings", bad)
        assert r.status_code == 400, bad
    assert {k: user_settings.load()[k] for k in good} == good                  # (nothing changed by a refusal)


def test_a_partial_models_setting_keeps_the_others_default(client):
    _post(client, "/api/user_settings", {"critics_models": {"google": "cloud:google/gemini-3.8-flash"}})
    assert user_settings.load()["critics_models"] == {"anthropic": "", "openai": "",
                                                      "google": "cloud:google/gemini-3.8-flash"}


def test_a_hand_edited_file_is_read_with_its_bad_parts_dropped(tmp_path):
    folder = tmp_path / "photoshell-data"
    folder.mkdir(exist_ok=True)
    (folder / "settings.json").write_text(json.dumps({
        "critics_threshold": 99, "critics_cap": 3, "critics_uses": ["stock", "nope"],
        "critics_briefs": [BRIEF, {"name": 5}], "critics_rubric": {"fine_art": {"examine": "Mine"}, "x": {}}}))
    got = user_settings.load()
    assert got["critics_threshold"] == 3 and got["critics_cap"] == 3.0 and got["critics_uses"] == ["stock"]
    assert got["critics_briefs"] == [BRIEF] and got["critics_rubric"] == {"fine_art": {"examine": "Mine"}}


def _review(tmp_path):
    return critics_store.add_review(str(tmp_path), {
        "shot": {"key": "k", "show": "a.jpg", "files": ["a.jpg"]}, "rendition": {"hash": "h"}, "brief_hash": "b",
        "prompt_version": "critics-1", "critics": []})


def test_outcomes_toggle_through_the_api(client, tmp_path):
    review = _review(tmp_path)
    photo = str(tmp_path / "a.jpg")
    r = _post(client, "/api/ai/critics/outcome", {"review_id": review["id"], "file": photo, "kind": "another_use",
                                                  "on": True})
    assert r.status_code == 200 and [o["kind"] for o in r.get_json()["outcomes"]] == ["another_use"]
    assert r.get_json()["tally"]["another_use"] == 1
    r = _post(client, "/api/ai/critics/outcome", {"review_id": review["id"], "file": photo, "kind": "disagree",
                                                  "on": True, "note": "The sky is the subject"})
    assert [(o["kind"], o["note"]) for o in r.get_json()["outcomes"]] == [("another_use", None),
                                                                         ("disagree", "The sky is the subject")]
    r = _post(client, "/api/ai/critics/outcome", {"review_id": review["id"], "file": photo, "kind": "another_use",
                                                  "on": False})
    assert r.get_json()["tally"] == {"reviews": 1, "changed_pick": 0, "new_edit": 0, "another_use": 0, "disagree": 1}


@pytest.mark.parametrize("body,status", [({"kind": "liked_it", "on": True}, 400),
                                         ({"kind": "new_edit", "on": "yes"}, 400),
                                         ({"kind": "new_edit", "on": True, "review_id": "nope"}, 404)])
def test_a_bad_outcome_is_refused(client, tmp_path, body, status):
    review = _review(tmp_path)
    r = _post(client, "/api/ai/critics/outcome", dict({"review_id": review["id"], "file": str(tmp_path / "a.jpg")},
                                                      **body))
    assert r.status_code == status


def test_the_uses_and_models_for_the_settings_page(client):
    got = client.get("/api/ai/critics/uses").get_json()
    ids = [u["id"] for u in got["uses"]]
    assert ids[:2] == ["fine_art", "stock"] and ids[-1] == "portfolio" and len(ids) == 10
    stock = got["uses"][1]
    assert stock["examine"].startswith("Immediately readable concept") and stock["enabled"] is True
    assert got["aspects"][0] == "free" and "4:5" in got["aspects"]
    assert got["defaults"]["anthropic"] == {"id": "cloud:anthropic/claude-opus-5-6", "label": "Claude Opus 5.6"}
    providers = {m["provider"] for m in got["models"]}
    assert providers == {"anthropic", "openai", "google"}                       # (with or without a key)
    assert {"id", "label", "provider", "tier"} <= set(got["models"][0])
