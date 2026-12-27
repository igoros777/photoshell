"""The portfolio review as a job: the estimate (after scoring), the run, the cache, the cap, stop, the endpoints."""

import hashlib
import os
import time

import pytest

import app as app_module
import critics_run
import nearly_run
import user_settings
from portfolio_helpers import kinds, library, portfolio_stub
from script_helpers import needs_tools
from test_critics_run import _post, _wait, keyed  # noqa: F401

pytestmark = needs_tools("convert", "exiftool")


def _body(lib, **extra):
    return dict({"path": str(lib), "uses": ["fine_art", "stock"], "gap": 5, "bits": 10, "include_rejects": False},
                **extra)


def _estimate(client, lib, status=200, **extra):
    r = _post(client, "/api/portfolio/estimate", _body(lib, **extra))
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _job(client, url, lib, status="done", **extra):
    r = _post(client, url, _body(lib, **extra))
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"], timeout=180)
    assert job["status"] == status, app_module.job_manager.log_text(job["id"])
    return job


def _review(client, lib, job):
    rid = job["result"]["review"]
    r = client.get("/api/portfolio/review", query_string={"path": str(lib), "id": rid})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _photos(root):
    out = {}
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".photoshell"]
        for f in files:
            with open(os.path.join(dirpath, f), "rb") as fh:
                out[os.path.join(dirpath, f)] = hashlib.sha256(fh.read()).hexdigest()
    return out


def test_the_estimate_waits_for_scores(keyed, tmp_path, cloud_stub):  # noqa: F811
    lib, shoots = library(tmp_path, scored=False)
    est = _estimate(keyed, lib)
    assert [s["name"] for s in est["shoots"]] == ["2026-10-09 A", "2026-10-23 B", "2026-11-07 C"]
    assert [(s["frames"], s["exports"]) for s in est["shoots"]] == [(6, 2), (6, 1), (3, 0)]
    assert est["unscored"] == 15 and est["bursts"] is None and est["measure_cost"] is None
    assert est["usual_use"]["use"] == "fine_art" and est["cap"] == 15.0
    assert est["portfolio"] == {"frames": 2, "years": None}
    r = _post(keyed, "/api/portfolio/start", _body(lib))
    assert r.status_code == 400 and r.get_json()["error"] == "Score the frames first"
    _job(keyed, "/api/portfolio/prepare", lib)
    est = _estimate(keyed, lib)
    assert est["unscored"] == 0 and est["bursts"] == 10 and est["kept"] == 3          # (C, nothing kept: not counted)
    assert est["not_compared"] == ["2026-11-07 C"]
    assert est["measure_cost"] > 0 and est["exceptions_cost"] > 0 and est["chooser"]
    assert cloud_stub.posts() == []


def test_a_review_end_to_end(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = portfolio_stub()
    lib, shoots = library(tmp_path)
    before = _photos(lib)
    review = _review(keyed, lib, _job(keyed, "/api/portfolio/start", lib))
    assert review["pattern"]["not_compared"] == [str(shoots[2])]
    assert review["pattern"]["bursts"] == {"shot": 10, "kept": 3, "measured": 10, "local": 10}
    row = next(r for r in review["pattern"]["rows"] if r["trait"] == "horizon" and r["value"] == "lower_third")
    assert row["shot"] == [10, 10] and row["kept"] == [3, 3] and row["portfolio"] == [2, 2]
    assert review["portfolio"] == {"frames": 2, "years": None}
    assert 1 <= len(review["exceptions"]) <= 20
    for x in review["exceptions"]:
        assert x["class"] == "other_use" and x["use"] == "stock" and x["better"] and x["offers"]
        assert x["kept_frame"] and x["rep"] and x["review"] and x["scores"]
    assert "exercise" in review and review["usual_use"]["use"] == "fine_art"
    assert review["exceptions_note"] is None and review["spent"] > 0
    after = _photos(lib)
    assert {k: v for k, v in after.items() if k in before} == before
    assert sorted({os.path.basename(k) for k in after if k not in before}) == []
    written = sorted({os.path.basename(os.path.join(d, f)) for d, _, fs in os.walk(lib) for f in fs
                      if ".photoshell" in d})
    assert set(written) <= {"cull.json", "traits.json", "critics.json", "portfolio_reviews.json"}, written
    listed = keyed.get("/api/portfolio/reviews", query_string={"path": str(lib)}).get_json()
    assert [r["id"] for r in listed["reviews"]] == [review["id"]] and listed["shoots"] == 3
    assert keyed.get("/api/portfolio/reviews", query_string={"path": str(shoots[0])}).get_json()["shoots"] == 1


def test_a_second_review_asks_nothing(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = portfolio_stub()
    lib, _ = library(tmp_path)
    first = _review(keyed, lib, _job(keyed, "/api/portfolio/start", lib))
    asked = len(cloud_stub.posts())
    second = _review(keyed, lib, _job(keyed, "/api/portfolio/start", lib))
    assert len(cloud_stub.posts()) == asked and second["spent"] == 0
    assert [x["rep"] for x in second["exceptions"]] == [x["rep"] for x in first["exceptions"]]
    assert _estimate(keyed, lib)["measure_cost"] == 0


def test_the_cap_keeps_a_report_of_what_was_measured(keyed, tmp_path, cloud_stub, monkeypatch):  # noqa: F811
    cloud_stub.reply = portfolio_stub()
    monkeypatch.setattr(nearly_run, "_chooser_estimate", lambda model, n: 0.01)
    monkeypatch.setattr(critics_run, "actual_cost", lambda model, usage: 0.01)
    lib, _ = library(tmp_path)
    est = _estimate(keyed, lib)
    assert est["measure_cost"] == pytest.approx(0.12)                   # (10 bursts and 2 portfolio frames)
    user_settings.save({"portfolio_cap": 0.075})
    review = _review(keyed, lib, _job(keyed, "/api/portfolio/start", lib))
    measured = review["pattern"]["bursts"]["measured"]
    assert 0 < measured < review["pattern"]["bursts"]["shot"] and review["stopped_at_cap"] is True
    for row in review["pattern"]["rows"]:
        if row["trait"] == "horizon":
            assert row["shot"][1] == measured
    assert review["exceptions"] == [] and review["exceptions_note"] == "the exceptions were left out at the cap"
    assert kinds(cloud_stub.posts())["critics"] == 0


def test_stopping_keeps_what_was_measured(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = portfolio_stub(seen_delay=0.3)
    lib, _ = library(tmp_path)
    r = _post(keyed, "/api/portfolio/start", _body(lib))
    job_id = r.get_json()["job_id"]
    deadline = time.time() + 60
    while kinds(cloud_stub.posts())["seen"] < 3 and time.time() < deadline:
        time.sleep(0.05)
    keyed.post("/api/cancel/%s" % job_id)
    job = _wait(job_id, timeout=60)
    assert job["status"] == "cancelled"
    first = kinds(cloud_stub.posts())["seen"]
    assert 3 <= first < 12
    cloud_stub.reply = portfolio_stub()
    _job(keyed, "/api/portfolio/start", lib)
    assert kinds(cloud_stub.posts())["seen"] == 12                     # (each compared burst and portfolio frame, once)


def test_starting_needs_consent_and_a_key(keyed, tmp_path, cloud_stub):  # noqa: F811
    lib, _ = library(tmp_path)
    user_settings.save({"critics_consent": False})
    r = _post(keyed, "/api/portfolio/start", _body(lib))
    assert r.status_code == 400 and "Agree" in r.get_json()["error"]
    user_settings.save({"critics_consent": True})
    for provider in ("anthropic", "openai", "google"):
        keyed.delete("/api/ai/keys/" + provider)
    r = _post(keyed, "/api/portfolio/start", _body(lib))
    assert r.status_code == 400 and "key" in r.get_json()["error"]
    assert _post(keyed, "/api/portfolio/estimate", {"path": str(tmp_path / "nowhere")}).status_code == 400
    empty = tmp_path / "empty"
    empty.mkdir()
    r = _post(keyed, "/api/portfolio/estimate", _body(empty))
    assert r.status_code == 400 and r.get_json()["error"] == "No shoots here (a shoot holds originals/ and processed/)"


def test_the_portfolio_cap_setting(client):
    assert user_settings.load()["portfolio_cap"] == 15.0
    for bad in (0, 101, "5", True):
        r = client.post("/api/user_settings", data='{"portfolio_cap": %s}' % (
            '"5"' if bad == "5" else str(bad).lower()), content_type="application/json")
        assert r.status_code == 400, bad
    assert client.post("/api/user_settings", data='{"portfolio_cap": 20}', content_type="application/json").status_code == 200
    assert user_settings.load()["portfolio_cap"] == 20.0
