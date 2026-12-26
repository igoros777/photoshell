"""Rank with AI (ui/flask/ranking.py and /api/ai/rank), against the stub provider."""

import json
import time

import pytest

import app as app_module
from cloud_stub import wrap
from script_helpers import make_jpeg, needs_tools

pytestmark = needs_tools("convert", "exiftool")
MODEL = "cloud:anthropic/claude-opus-5-6"


def _photos(tmp_path, n):
    return [make_jpeg(tmp_path / "scene" / ("DSC_%04d.jpg" % i), size="320x240") for i in range(1, n + 1)]


def _labels(req):
    return [c["text"] for c in req["body"]["messages"][0]["content"] if c["type"] == "text"][:-1]


def _answer(order, reasons=None):
    """A model's ranking: ``order`` the labels best first."""
    photos = [{"label": label, "composition": 9 - i, "light": 8 - i, "moment": 7, "technical": 6, "overall": 9 - i,
               "reason": (reasons or {}).get(label, "Reason for %s" % label)} for i, label in enumerate(order)]
    return json.dumps({"photos": photos, "ranking": list(order), "summary": "%s wins on composition." % order[0]})


def _wait(job_id, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("still running")


def _rank(client, body, status=200):
    r = client.post("/api/ai/rank", data=json.dumps(body), content_type="application/json")
    assert r.status_code == status, r.get_json()
    if status != 200:
        return r.get_json()
    job = _wait(r.get_json()["job_id"])
    return job


@pytest.fixture
def keyed(client):
    client.put("/api/ai/keys/anthropic", data=json.dumps({"key": "sk-ant-rank-1234"}), content_type="application/json")
    return client


def test_three_photos_one_request_and_the_models_order(keyed, tmp_path, cloud_stub):
    photos = _photos(tmp_path, 3)
    cloud_stub.reply = lambda req, n: (200, wrap(req["path"], _answer(["B", "A", "C"])), {})
    job = _rank(keyed, {"paths": [str(p) for p in photos], "model": MODEL})
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    (req,) = cloud_stub.posts()
    assert _labels(req) == ["Photo A (DSC_0001.jpg):", "Photo B (DSC_0002.jpg):", "Photo C (DSC_0003.jpg):"]
    assert [c["type"] for c in req["body"]["messages"][0]["content"]].count("image") == 3
    schema = req["body"]["output_config"]["format"]["schema"]
    item = schema["properties"]["photos"]["items"]["properties"]
    assert set(item) == {"label", "composition", "light", "moment", "technical", "overall", "reason"}
    result = job["result"]
    assert result["order"] == [str(photos[1]), str(photos[0]), str(photos[2])]
    best = result["photos"][str(photos[1])]
    assert best["label"] == "B" and best["scores"] == {"composition": 9, "light": 8, "moment": 7, "technical": 6}
    assert best["overall"] == 9 and best["reason"] == "Reason for B"
    assert result["summary"] == "B wins on composition." and result["model"] == MODEL
    assert result["model_label"] == "Claude Opus 5.6"


def test_too_many_or_too_few(keyed, tmp_path, cloud_stub):
    photos = _photos(tmp_path, 11)
    data = _rank(keyed, {"paths": [str(p) for p in photos], "model": MODEL}, status=400)
    assert data["error"] == "Pick 10 or fewer"
    data = _rank(keyed, {"paths": [str(photos[0])], "model": MODEL}, status=400)
    assert "2" in data["error"]
    assert not cloud_stub.posts()


def test_the_cull_ranks_its_10_sharpest_shots_that_arent_rejected():
    import ranking
    shots = [{"show": "/s/%02d.jpg" % i, "sharpness": i / 100, "rating": 0} for i in range(10)]
    shots += [{"show": "/s/r1.jpg", "sharpness": 0.99, "rating": -1}, {"show": "/s/r2.jpg", "sharpness": 0.98, "rating": -1}]
    shots += [{"show": "/s/u%d.jpg" % i, "sharpness": None, "rating": 0} for i in range(3)]
    chosen, left_out = ranking.pick_for_cull(shots)
    assert chosen == ["/s/%02d.jpg" % i for i in range(9, -1, -1)]          # sharpest first, the rejected not at all
    assert left_out == ["/s/u0.jpg", "/s/u1.jpg", "/s/u2.jpg"]


def test_a_cull_request_sends_its_scores_and_names_what_was_left_out(keyed, tmp_path, cloud_stub):
    photos = _photos(tmp_path, 12)
    shots = [{"show": str(p), "sharpness": 0.1 + i / 100, "rating": 0} for i, p in enumerate(photos)]
    cloud_stub.reply = lambda req, n: (200, wrap(req["path"], _answer(list("ABCDEFGHIJ"))), {})
    job = _rank(keyed, {"shots": shots, "model": MODEL})
    result = job["result"]
    assert len(result["order"]) == 10 and result["left_out"] == [str(photos[1]), str(photos[0])]
    text = cloud_stub.posts()[0]["body"]["messages"][0]["content"][-1]["text"]
    assert "sharpness" in text.lower() and "0.21" in text                   # the sharpest's measured score


def test_a_result_is_kept_and_found_in_any_order(keyed, tmp_path, cloud_stub):
    photos = _photos(tmp_path, 3)
    cloud_stub.reply = lambda req, n: (200, wrap(req["path"], _answer(["C", "B", "A"])), {})
    _rank(keyed, {"paths": [str(p) for p in photos], "model": MODEL})
    r = keyed.get("/api/ai/rankings", query_string=[("paths", str(p)) for p in reversed(photos)])
    found = r.get_json()["result"]
    assert found["order"][0] == str(photos[2]) and found["at"]
    r = keyed.get("/api/ai/rankings", query_string=[("paths", str(p)) for p in photos[:2]])
    assert r.get_json()["result"] is None


def test_an_answer_naming_an_unknown_photo_is_an_error_and_nothing_is_kept(keyed, tmp_path, cloud_stub):
    photos = _photos(tmp_path, 2)
    cloud_stub.reply = lambda req, n: (200, wrap(req["path"], _answer(["A", "Z"])), {})
    job = _rank(keyed, {"paths": [str(p) for p in photos], "model": MODEL})
    assert job["status"] == "failed"
    assert "Z" in app_module.job_manager.log_text(job["id"])
    r = keyed.get("/api/ai/rankings", query_string=[("paths", str(p)) for p in photos])
    assert r.get_json()["result"] is None


def test_ranking_needs_a_key(client, tmp_path, cloud_stub):
    photos = _photos(tmp_path, 2)
    data = _rank(client, {"paths": [str(p) for p in photos], "model": MODEL}, status=400)
    assert "Anthropic" in data["error"] and "Settings" in data["error"]


def test_the_page_may_send_the_chosen_photos_their_sharpness_and_whats_left_out(keyed, tmp_path, cloud_stub):
    photos = _photos(tmp_path, 3)
    cloud_stub.reply = lambda req, n: (200, wrap(req["path"], _answer(["A", "B"])), {})
    job = _rank(keyed, {"paths": [str(photos[0]), str(photos[1])], "model": MODEL,
                        "sharpness": {str(photos[0]): 0.42, str(photos[1]): 0.40}, "left_out": [str(photos[2])]})
    assert job["result"]["left_out"] == [str(photos[2])]
    text = cloud_stub.posts()[0]["body"]["messages"][0]["content"][-1]["text"]
    assert "0.42" in text


def test_labels_written_out_in_full_are_understood(keyed, tmp_path, cloud_stub):
    """Live: GPT-5.5 and Gemini 3.1 Pro answered "Photo D (DSC_1313.JPG)" where Claude answered "D"."""
    photos = _photos(tmp_path, 2)
    answer = json.loads(_answer(["B", "A"]))
    answer["ranking"] = ["Photo B (DSC_0002.jpg)", "Photo A (DSC_0001.jpg)"]
    for item in answer["photos"]:
        item["label"] = "Photo %s" % item["label"]
    cloud_stub.reply = lambda req, n: (200, wrap(req["path"], json.dumps(answer)), {})
    job = _rank(keyed, {"paths": [str(p) for p in photos], "model": MODEL})
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    assert job["result"]["order"] == [str(photos[1]), str(photos[0])]
    assert job["result"]["photos"][str(photos[1])]["label"] == "B"
    text = cloud_stub.posts()[0]["body"]["messages"][0]["content"][-1]["text"]
    assert "letter" in text.lower()


def test_without_measured_sharpness_the_model_is_told_so(keyed, tmp_path, cloud_stub):
    """Live: Gemini 3.1 Pro cited "the highest measured sharpness" when none had been sent."""
    photos = _photos(tmp_path, 2)
    cloud_stub.reply = lambda req, n: (200, wrap(req["path"], _answer(["A", "B"])), {})
    _rank(keyed, {"paths": [str(p) for p in photos], "model": MODEL})
    text = cloud_stub.posts()[0]["body"]["messages"][0]["content"][-1]["text"]
    assert "No measured sharpness" in text and "judge sharpness from the photos" in text


def test_a_ranking_isnt_lost_when_its_folder_cant_be_written(keyed, tmp_path, cloud_stub, monkeypatch):
    """Final review I5: keep() failing (a read-only card) crashed the job after the model was paid."""
    import ranking

    def read_only(result):
        raise PermissionError(13, "Read-only file system")
    monkeypatch.setattr(ranking, "keep", read_only)
    photos = _photos(tmp_path, 2)
    cloud_stub.reply = lambda req, n: (200, wrap(req["path"], _answer(["B", "A"])), {})
    job = _rank(keyed, {"paths": [str(p) for p in photos], "model": MODEL})
    assert job["status"] == "done" and job["result"]["order"][0] == str(photos[1])
    assert "couldn't be kept" in app_module.job_manager.log_text(job["id"])


def test_a_rank_model_without_its_key_falls_back_to_one_with_a_key(keyed, tmp_path, cloud_stub):
    """Final review I6: Settings' model is OpenAI's but only an Anthropic key is saved."""
    keyed.post("/api/user_settings", data=json.dumps({"ai_rank_model": "cloud:openai/gpt-5.5"}),
               content_type="application/json")
    photos = _photos(tmp_path, 2)
    cloud_stub.reply = lambda req, n: (200, wrap(req["path"], _answer(["A", "B"])), {})
    job = _rank(keyed, {"paths": [str(p) for p in photos]})
    assert job["status"] == "done" and job["result"]["model"] == "cloud:anthropic/claude-opus-5-6"
    assert cloud_stub.posts()[0]["path"] == "/v1/messages"
