"""Asking the critics: the estimate, the run (three critics in parallel, cached, capped) and the
endpoints (ui/flask/critics_run.py, /api/ai/critics…), against the stub providers."""

import base64
import hashlib
import json
import threading
import time

import pytest

import ai_keys
import app as app_module
import critics
import critics_run
import user_settings
from cloud_stub import wrap
from script_helpers import make_jpeg, make_nef, needs_tools

pytestmark = needs_tools("convert", "exiftool")
KEYS = {"anthropic": "sk-ant-critic-1234", "openai": "sk-openai-critic-1234", "google": "AIza-critic-1234"}


def _provider(path):
    if path.startswith("/v1/messages"):
        return "anthropic"
    if path.startswith("/v1/chat/completions"):
        return "openai"
    return "google"


def _ids(req):
    body = req["body"]
    schema = {"anthropic": lambda: body["output_config"]["format"]["schema"],
              "openai": lambda: body["response_format"]["json_schema"]["schema"],
              "google": lambda: body["generationConfig"]["responseJsonSchema"]}[_provider(req["path"])]()
    return schema["properties"]["uses"]["items"]["properties"]["purpose"]["enum"]


def use_answer(purpose, score, **extra):
    return dict({"purpose": purpose, "score": score, "abstain_reason": None, "eye_path": ["a", "b"],
                 "evidence": "evidence", "gain": "gain", "cost": "cost", "unconventional": None, "framing": "as_is",
                 "features": [], "experiment": "experiment", "crop": None, "tradeoff": "t", "unknowns": []}, **extra)


def scoring(scores, usage=(1000, 100), delay=None, status=None):
    """A stub reply: each provider's score for every requested use (``scores``: provider → score or a
    reply text); ``delay``: provider → seconds; ``status``: provider → an HTTP error status."""
    def reply(req, n):
        if req["method"] != "POST":
            return None
        provider = _provider(req["path"])
        if delay and provider in delay:
            time.sleep(delay[provider])
        if status and provider in status:
            return status[provider], {"error": {"message": "overloaded"}}, {}
        value = scores.get(provider, 7)
        text = value if isinstance(value, str) else json.dumps({"uses": [use_answer(i, value) for i in _ids(req)]})
        return 200, wrap(req["path"], text, usage), {}
    return reply


@pytest.fixture
def keyed(client, monkeypatch, cloud_stub):
    cloud_stub.reply = scoring({})                 # (valid answers, 7 for every use, unless a test says otherwise)
    for provider, key in KEYS.items():
        client.put("/api/ai/keys/" + provider, data=json.dumps({"key": key}), content_type="application/json")
    user_settings.save({"critics_consent": True})
    monkeypatch.setattr(ai_keys.cloud_lib(), "BACKOFF", (0, 0, 0))
    return client


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _wait(job_id, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            return job
        time.sleep(0.05)
    raise AssertionError("still running")


def _ask(client, photos, status=200, **body):
    r = _post(client, "/api/ai/critics", dict({"files": [str(f) for f in photos], "uses": ["fine_art", "stock"],
                                               "brief": None, "rendition": "camera_preview"}, **body))
    assert r.status_code == status, r.get_json()
    return _wait(r.get_json()["job_id"]) if status == 200 else r.get_json()


def _photo(tmp_path, name="DSC_0001.jpg", **tags):
    """A photo of its own (a different picture per name: an identical picture would be the same question)."""
    shade = int(hashlib.sha256(name.encode()).hexdigest()[:6], 16)
    return make_jpeg(tmp_path / "shoot" / name, tags or None, size="900x600", color="#%06x" % shade)


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def test_the_blind_request(keyed, tmp_path, cloud_stub):
    photo = _photo(tmp_path, **{"Caption-Abstract": "Secret caption", "City": "Lewes", "Rating": 5,
                                "Model": "NIKON Z 9", "DateTimeOriginal": "2026:10:10 17:07:39"})
    job = _ask(keyed, [photo])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    posts = cloud_stub.posts()
    assert len(posts) == 3
    images, texts = [], []
    for req in posts:
        body, provider = req["body"], _provider(req["path"])
        if provider == "anthropic":
            parts = body["messages"][0]["content"]
            images.append([p["source"]["data"] for p in parts if p["type"] == "image"])
            texts.append(" ".join(p["text"] for p in parts if p["type"] == "text"))
        elif provider == "openai":
            parts = body["messages"][0]["content"]
            images.append([p["image_url"]["url"].split(",", 1)[1] for p in parts if p["type"] == "image_url"])
            texts.append(" ".join(p["text"] for p in parts if p["type"] == "text"))
        else:
            parts = body["contents"][0]["parts"]
            images.append([p["inline_data"]["data"] for p in parts if "inline_data" in p])
            texts.append(" ".join(p["text"] for p in parts if "text" in p))
    assert images[0] == images[1] == images[2] and len(images[0]) == 1
    data = base64.b64decode(images[0][0])
    assert b"Exif" not in data and b"http://ns.adobe.com/xap" not in data and b"ICC_PROFILE" not in data
    for text in texts:
        for secret in ("DSC_", "Secret caption", "Lewes", "NIKON", "Rating", "2026:10:10", "rating"):
            assert secret not in text, secret
        assert critics.SHARED_PROMPT in text


def test_a_9_3_8_split_end_to_end(keyed, tmp_path, cloud_stub):
    photo = _photo(tmp_path)
    before = _sha(photo)
    cloud_stub.reply = scoring({"anthropic": 9, "openai": 3, "google": 8})
    job = _ask(keyed, [photo])
    assert job["status"] == "done"
    got = keyed.get("/api/ai/critics", query_string={"path": str(photo)}).get_json()
    review, = got["reviews"]
    use = [u for u in review["comparison"]["uses"] if u["purpose"] == "fine_art"][0]
    assert "split" in use["flags"] and use["dissent"]["provider"] == "openai"
    kept = json.loads((tmp_path / "shoot" / ".photoshell" / "critics.json").read_text())["reviews"][0]
    assert [(c["provider"], c["status"]) for c in kept["critics"]] == [("anthropic", "ok"), ("openai", "ok"),
                                                                       ("google", "ok")]
    assert kept["shot"]["show"] == "DSC_0001.jpg" and kept["rendition"]["kind"] == "camera_preview"
    assert kept["prompt_version"] == "critics-1" and kept["brief"]["purposes"] == ["fine_art", "stock"]
    assert all(c["cost"] > 0 and c["usage"] == {"input": 1000, "output": 100} for c in kept["critics"])
    assert job["result"]["shots"][0]["review"]["id"] == kept["id"] and job["result"]["kept"] is True
    assert got["tally"]["reviews"] == 1
    assert _sha(photo) == before                            # (nothing written to the photo)


def test_the_runner_reads_the_settings(keyed, tmp_path, cloud_stub):
    photo = _photo(tmp_path)
    cloud_stub.reply = scoring({"anthropic": 9, "openai": 5, "google": 8})
    _ask(keyed, [photo])
    flags = lambda: keyed.get("/api/ai/critics", query_string={"path": str(photo)}).get_json()[  # noqa: E731
        "reviews"][0]["comparison"]["uses"][0]["flags"]
    assert "split" in flags()
    user_settings.save({"critics_threshold": 5})
    assert "split" not in flags()


def test_one_provider_unavailable(keyed, tmp_path, cloud_stub):
    photo = _photo(tmp_path)
    keyed.delete("/api/ai/keys/google")
    job = _ask(keyed, [photo])
    assert len(cloud_stub.posts()) == 2
    review = job["result"]["shots"][0]["review"]
    assert review["comparison"]["opinions"] == "two opinions" and review["left_out"] == [
        {"provider": "google", "reason": "no key"}]
    keyed.put("/api/ai/keys/google", data=json.dumps({"key": KEYS["google"]}), content_type="application/json")
    cloud_stub.reply = scoring({}, status={"google": 500})
    photo2 = _photo(tmp_path, "DSC_0002.jpg")
    job = _ask(keyed, [photo2])
    review = job["result"]["shots"][0]["review"]
    google = [c for c in review["critics"] if c["provider"] == "google"][0]
    assert google["status"] == "missing" and "overloaded" in google["error"]
    assert review["comparison"]["opinions"] == "two opinions"
    assert len([p for p in cloud_stub.posts() if ":generateContent" in p["path"]]) == 4      # (retried, then missing)


def test_invalid_json_and_schema_violation_are_missing(keyed, tmp_path, cloud_stub):
    photo = _photo(tmp_path)
    cloud_stub.reply = scoring({"anthropic": "not json at all",
                                "openai": json.dumps({"uses": [use_answer("fine_art", 7)]}), "google": 6})
    job = _ask(keyed, [photo])
    review = job["result"]["shots"][0]["review"]
    status = {c["provider"]: (c["status"], c["error"]) for c in review["critics"]}
    assert status["anthropic"][0] == "missing" and "JSON" in status["anthropic"][1]
    assert status["openai"][0] == "missing" and "stock" in status["openai"][1]
    assert status["google"] == ("ok", None) and review["comparison"]["opinions"] == "single opinion"
    assert all(c["answers"] == [] for c in review["critics"] if c["status"] == "missing")


def test_a_cached_answer_costs_nothing_and_a_changed_rendition_asks_again(keyed, tmp_path, cloud_stub):
    photo = _photo(tmp_path)
    _ask(keyed, [photo])
    assert len(cloud_stub.posts()) == 3
    again = _ask(keyed, [photo])
    assert len(cloud_stub.posts()) == 3 and again["result"]["spent"] == 0
    assert again["result"]["requests"] == {"made": 0, "needed": 0, "cached": 3}
    assert len(keyed.get("/api/ai/critics", query_string={"path": str(photo)}).get_json()["reviews"]) == 1
    make_jpeg(photo, size="900x600", color="red")
    _ask(keyed, [photo])
    assert len(cloud_stub.posts()) == 6
    assert len(keyed.get("/api/ai/critics", query_string={"path": str(photo)}).get_json()["reviews"]) == 2


def test_the_cap_stops_new_requests(keyed, tmp_path, cloud_stub):
    user_settings.save({"critics_cap": 0.30})
    photos = [_photo(tmp_path, "DSC_%04d.jpg" % i) for i in range(1, 4)]
    # answers that cost a little less than estimated (about $0.15 a shot with the default critics): the cap
    # bounds what's started by its estimates, so then the spend stays under it whatever the timing
    cloud_stub.reply = scoring({}, usage=(2000, 2000))
    job = _ask(keyed, photos)
    made = len(cloud_stub.posts())
    assert job["status"] == "done" and job["result"]["stopped_at_cap"] is True
    assert 3 <= made < 9 and job["result"]["spent"] <= 0.30
    assert "stopped at the $0.30 cap: %d of 9 requests made" % made in app_module.job_manager.log_text(job["id"])


def test_a_shot_without_a_picture_is_skipped(keyed, tmp_path, cloud_stub):
    a, b = _photo(tmp_path, "a.jpg"), _photo(tmp_path, "b.jpg")
    thumb = make_nef(tmp_path / "shoot" / "c.NEF")                  # (a RAW with only a thumbnail)
    job = _ask(keyed, [a, thumb, b])
    assert job["status"] == "done"
    shots = job["result"]["shots"]
    assert "no usable preview" in shots[1]["skipped"] and shots[1].get("review") is None
    assert shots[0]["review"] and shots[2]["review"] and len(cloud_stub.posts()) == 6


def test_cancel_keeps_what_arrived(keyed, tmp_path, cloud_stub):
    photos = [_photo(tmp_path, "DSC_%04d.jpg" % i) for i in range(1, 4)]
    cloud_stub.reply = scoring({}, delay={"google": 1.5})
    r = _post(keyed, "/api/ai/critics", {"files": [str(p) for p in photos], "uses": ["fine_art"], "brief": None,
                                          "rendition": "camera_preview"})
    job_id = r.get_json()["job_id"]
    deadline = time.time() + 20
    while len([p for p in cloud_stub.posts() if ":generateContent" not in p["path"]]) < 6 and time.time() < deadline:
        time.sleep(0.05)
    keyed.post("/api/cancel/%s" % job_id)
    asked_at_cancel = len(cloud_stub.posts())
    job = _wait(job_id)
    assert job["status"] == "cancelled"
    assert len(cloud_stub.posts()) == asked_at_cancel                 # (no request started after the cancel)
    google = [p for p in cloud_stub.posts() if ":generateContent" in p["path"]]
    assert len(google) == 2                                           # (two at a time; the third never asked)
    reviews = [s["review"] for s in job["result"]["shots"] if s and s.get("review")]
    assert len(reviews) == 3
    assert sum(c["status"] == "ok" for r in reviews for c in r["critics"]) == 8      # (6 + the 2 in flight)


def test_an_unwritable_shoot_shows_without_keeping(keyed, tmp_path, cloud_stub):
    photo = _photo(tmp_path)
    (tmp_path / "shoot" / ".photoshell").write_text("a file where the folder would be")
    job = _ask(keyed, [photo])
    assert job["status"] == "done"
    assert job["result"]["shots"][0]["review"]["comparison"]["opinions"] == "three opinions"
    assert job["result"]["kept"] is False and "shown, not kept" in app_module.job_manager.log_text(job["id"])


def test_the_estimate(keyed, tmp_path, cloud_stub):
    photos = [_photo(tmp_path, "a.jpg"), _photo(tmp_path, "b.jpg")]
    body = {"files": [str(p) for p in photos], "uses": ["fine_art", "stock"], "brief": None,
            "rendition": "camera_preview"}
    got = _post(keyed, "/api/ai/critics/estimate", body).get_json()
    assert got["requests"] == {"new": 6, "cached": 0} and got["cap"] == 5.0
    assert [s["rendition"] for s in got["shots"]] == ["camera_preview", "camera_preview"]
    assert [p["key"] for p in got["providers"]] == [True, True, True]
    prompt = critics.round1_prompt(critics.rubric(["fine_art", "stock"], {}, None), 900, 600, False)
    each = sum(critics_run.request_estimate(m, prompt, 2, False) for m in critics_run.DEFAULT_MODELS.values())
    assert got["cost"] == pytest.approx(2 * each) and 0.15 < each < 0.22      # (about $0.18 a shot: the design's)
    assert cloud_stub.posts() == []
    _post(keyed, "/api/ai/critics", body)
    deadline = time.time() + 30
    while len(cloud_stub.posts()) < 6 and time.time() < deadline:
        time.sleep(0.05)
    time.sleep(0.5)
    got = _post(keyed, "/api/ai/critics/estimate", body).get_json()
    assert got["requests"] == {"new": 0, "cached": 6} and got["cost"] == 0


def test_a_finished_edit_falls_back_to_the_camera_preview(keyed, tmp_path, cloud_stub):
    photo = _photo(tmp_path)
    job = _ask(keyed, [photo], rendition="finished_edit")
    rendition = job["result"]["shots"][0]["review"]["rendition"]
    assert rendition["kind"] == "camera_preview" and rendition["fallback"] == "no finished edit"


@pytest.mark.parametrize("change,error", [
    ({"files": ["x%d.jpg" % i for i in range(21)]}, "Pick 20 or fewer"),
    ({"uses": ["fine_art", "sculpture"]}, "Unknown use"),
    ({"uses": ["portfolio"]}, "neighbouring frames"),
    ({"uses": []}, "Choose at least one use"),
    ({"brief": "No such brief"}, "No saved brief"),
    ({"rendition": "polaroid"}, "camera_preview or finished_edit"),
])
def test_a_bad_request_is_refused(keyed, tmp_path, change, error):
    photo = _photo(tmp_path)
    if "files" in change:
        change = {"files": [str(_photo(tmp_path, n)) for n in change["files"]]}
    got = _ask(keyed, [photo], status=400, **change)
    assert error in got["error"]


def test_without_consent_or_keys_nothing_is_sent(client, tmp_path, cloud_stub):
    photo = _photo(tmp_path)
    client.put("/api/ai/keys/openai", data=json.dumps({"key": KEYS["openai"]}), content_type="application/json")
    assert "Agree to send pictures" in _ask(client, [photo], status=400)["error"]
    user_settings.save({"critics_consent": True})
    client.delete("/api/ai/keys/openai")
    assert "Add a key in Settings" in _ask(client, [photo], status=400)["error"]
    assert cloud_stub.posts() == []
