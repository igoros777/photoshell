"""The portfolio review: the final review's findings, each pinned by a test."""

import json
import os
import random
import time

import pytest
from PIL import Image

import app as app_module
import critics
import critics_run
import critics_shots
import cull
import nearly
import nearly_run
import portfolio
import portfolio_run
import portfolio_store
from cloud_stub import wrap
from portfolio_helpers import CAMERA, kinds, library, make_shoot, portfolio_stub
from script_helpers import needs_tools
from test_critics_run import _post, _wait, keyed  # noqa: F401

pytestmark = needs_tools("convert", "exiftool")


def _body(lib, **extra):
    return dict({"path": str(lib), "uses": ["fine_art", "stock"], "gap": 5, "bits": 10}, **extra)


def _run(client, lib, status="done", **extra):
    r = _post(client, "/api/portfolio/start", _body(lib, **extra))
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"], timeout=180)
    assert job["status"] == status, app_module.job_manager.log_text(job["id"])
    return job


def _review(client, lib, job):
    return client.get("/api/portfolio/review", query_string={"path": str(lib), "id": job["result"]["review"]}).get_json()


# --- Important 1: the estimate at the real library's scale ---

def test_an_unscored_folder_is_counted_without_reading_exif(keyed, tmp_path, monkeypatch):  # noqa: F811
    lib, _ = library(tmp_path, scored=False)
    monkeypatch.setattr(cull, "_records", lambda paths: (_ for _ in ()).throw(AssertionError("EXIF read")))
    est = _post(keyed, "/api/portfolio/estimate", _body(lib)).get_json()
    assert est["unscored"] == 15


def test_exports_find_their_originals_with_one_walk_per_shoot(tmp_path, monkeypatch):
    shoot = make_shoot(tmp_path, "s", [(n, 39 + n, 0, n) for n in range(1, 6)], exports=(1, 3, 5))
    originals = os.path.join(str(shoot), "originals")
    walks, real = [], critics_shots._tree
    monkeypatch.setattr(critics_shots, "_tree", lambda folder: walks.append(folder) or real(folder))
    assert len(nearly.picks_of(str(shoot))["picks"]) == 3
    assert walks.count(originals) == 1


def test_ticks_reuse_the_shoots_facts(keyed, tmp_path, monkeypatch):  # noqa: F811
    lib, shoots = library(tmp_path)
    calls, real = [], portfolio.bursts_of
    monkeypatch.setattr(portfolio, "bursts_of", lambda shoot, *a, **k: calls.append(shoot) or real(shoot, *a, **k))
    first = _post(keyed, "/api/portfolio/estimate", _body(lib)).get_json()
    n = len(calls)
    second = _post(keyed, "/api/portfolio/estimate", _body(lib, uses=["stock"])).get_json()
    third = _post(keyed, "/api/portfolio/estimate", _body(lib, shoots=[str(shoots[0])])).get_json()
    assert len(calls) == n == 3 and second["bursts"] == first["bursts"] and third["bursts"] == 6
    r = _post(keyed, "/api/portfolio/prepare", _body(lib))
    _wait(r.get_json()["job_id"])
    _post(keyed, "/api/portfolio/estimate", _body(lib))
    assert len(calls) == 6                                              # (scoring may change them: asked afresh)


# --- Important 2: shoots with nothing kept aren't measured ---

def test_only_compared_shoots_are_measured(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = portfolio_stub()
    lib, shoots = library(tmp_path)
    est = _post(keyed, "/api/portfolio/estimate", _body(lib)).get_json()
    assert est["bursts"] == 10 and est["not_compared"] == ["2026-11-07 C"]
    review = _review(keyed, lib, _run(keyed, lib))
    assert kinds(cloud_stub.posts())["seen"] == 10 + 2                   # (C's three bursts: never looked at)
    assert review["pattern"]["not_compared"] == [str(shoots[2])]
    only_c = _post(keyed, "/api/portfolio/estimate", _body(lib, shoots=[str(shoots[2])])).get_json()
    assert only_c["bursts"] == 0 and only_c["measure_cost"] == 0


# --- Important 3: one failure doesn't lose the review ---

def test_one_bad_picture_doesnt_stop_the_review(keyed, tmp_path, cloud_stub, monkeypatch):  # noqa: F811
    cloud_stub.reply = portfolio_stub()
    lib, _ = library(tmp_path)
    seen, real = [], portfolio.local_traits

    def flaky(jpeg):
        seen.append(1)
        if len(seen) == 2:
            raise RuntimeError("a broken colour profile")
        return real(jpeg)
    monkeypatch.setattr(portfolio, "local_traits", flaky)
    review = _review(keyed, lib, _run(keyed, lib))
    assert review["pattern"]["bursts"]["measured"] == 9 and review["pattern"]["bursts"]["shot"] == 10


def test_a_failed_write_is_kept_later(keyed, tmp_path, cloud_stub, monkeypatch):  # noqa: F811
    cloud_stub.reply = portfolio_stub()
    lib, _ = library(tmp_path)
    monkeypatch.setattr(portfolio_run, "FLUSH_EVERY", 3)
    failed, real = [], portfolio_store.keep_traits

    def once(folder, records):
        if not failed:
            failed.append(folder)
            raise portfolio_store.StoreError(13, "held by another program")
        return real(folder, records)
    monkeypatch.setattr(portfolio_store, "keep_traits", once)
    _run(keyed, lib)
    asked = kinds(cloud_stub.posts())["seen"]
    _run(keyed, lib)
    assert failed and kinds(cloud_stub.posts())["seen"] == asked           # (nothing was lost: nothing asked again)


def test_a_contrast_failure_is_a_fallback(keyed, tmp_path, cloud_stub, monkeypatch):  # noqa: F811
    cloud_stub.reply = portfolio_stub()
    lib, _ = library(tmp_path)
    monkeypatch.setattr(portfolio_run, "contrast", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    review = _review(keyed, lib, _run(keyed, lib))
    assert review["exceptions"] and all(x["fallback"] and not x.get("better") for x in review["exceptions"])


def test_contrast_survives_an_unreadable_frame(keyed, tmp_path, monkeypatch):  # noqa: F811
    from nearly_helpers import frame
    kept, other = frame(tmp_path / "jpg" / "a.JPG", 1), frame(tmp_path / "jpg" / "b.JPG", 2)
    monkeypatch.setattr(critics_shots, "rendition", lambda *a, **k: (_ for _ in ()).throw(OSError(5, "I/O error")))
    got = portfolio_run.contrast(str(kept), str(other), critics.rubric(["stock"], {}, None), critics_run.settings(),
                                 critics_run.Budget(5.0, lambda: False))
    assert "fallback" in got


# --- Important 4: one review at a time per folder ---

def test_a_second_review_on_the_folder_is_refused(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = portfolio_stub(seen_delay=0.3)
    lib, _ = library(tmp_path)
    first = _post(keyed, "/api/portfolio/start", _body(lib)).get_json()["job_id"]
    second = _post(keyed, "/api/portfolio/start", _body(lib))
    assert second.status_code == 409 and second.get_json()["job_id"] == first
    assert _post(keyed, "/api/portfolio/prepare", _body(lib)).status_code == 409
    listed = keyed.get("/api/portfolio/reviews", query_string={"path": str(lib)}).get_json()
    assert listed["running"] == first
    keyed.post("/api/cancel/%s" % first)
    _wait(first)
    assert keyed.get("/api/portfolio/reviews", query_string={"path": str(lib)}).get_json()["running"] is None


# --- Important 5: the contrast is attributed and names no letters ---

def test_the_contrast_names_no_letters(keyed, tmp_path, cloud_stub):  # noqa: F811
    from nearly_helpers import frame
    kept, other = frame(tmp_path / "jpg" / "a.JPG", 1), frame(tmp_path / "jpg" / "b.JPG", 2)
    cloud_stub.reply = lambda req, n: (200, wrap(req["path"], json.dumps(
        {"a_does_better": "Picture A keeps the light; picture B is softer.", "b_offers": "Picture B leaves room."})),
        {}) if req["method"] == "POST" else None
    outs = set()
    for seed in range(10):
        got = portfolio_run.contrast(str(kept), str(other), critics.rubric(["stock"], {}, None), critics_run.settings(),
                                     critics_run.Budget(5.0, lambda: False), rng=random.Random(seed))
        outs.add((got["better"], got["offers"]))
        assert got["label"] == "Claude Opus 5.6"
    assert outs == {("Your usual pick keeps the light; this frame is softer.", "This frame leaves room."),
                    ("Your usual pick leaves room.", "This frame keeps the light; your usual pick is softer.")}
    text = json.dumps(cloud_stub.posts()[0]["body"])
    assert "by letter" in text


# --- the dates, the hints, the errors, the cap wording ---

def test_the_dates_are_the_wall_clock_day(monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        after_midnight = 1795134600.0             # (2026-11-20 00:30 on the camera's clock, read as UTC)
        assert portfolio_run._dates([{"time": after_midnight}]) == ["2026-11-20", "2026-11-20"]
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()


def test_hints_only_for_the_asked_uses():
    def burst(n, sharp):
        rep = "/a/%d.JPG" % n
        return {"shoot": "/a", "folder": "/a", "frames": [rep], "rep": rep, "kept": n == 0, "rejects": False,
                "sharpness": sharp, "time": float(n * 60), "hash": "%016x" % random.Random(n).getrandbits(64)}
    bursts = [burst(0, 0.9)] + [burst(n, 0.8 - n / 100) for n in range(1, 6)]
    traits = {b["rep"]: {"local": {}, "seen": {"people": "none", "negative_space": "little"}} for b in bursts}
    traits["/a/5.JPG"]["seen"]["people"] = "prominent"                  # (editorial, travel: not asked)
    traits["/a/4.JPG"]["seen"]["negative_space"] = "much"               # (stock: asked)
    out = portfolio.shortlist(bursts, traits, [], "social", uses=["fine_art", "stock"])
    why = {c["rep"]: c["why"] for c in out}
    assert why.get("/a/4.JPG") == "other_use" and why.get("/a/5.JPG") != "other_use"
    out = portfolio.shortlist(bursts, traits, [], "stock", uses=["fine_art", "stock"])
    assert {c["rep"]: c["why"] for c in out}.get("/a/4.JPG") != "other_use"   # (stock is the usual use)


def test_errors_come_back_as_json(keyed, tmp_path, monkeypatch):  # noqa: F811
    lib, _ = library(tmp_path)
    monkeypatch.setattr(portfolio_run, "estimate_review", lambda plan: (_ for _ in ()).throw(RuntimeError("exiftool")))
    r = _post(keyed, "/api/portfolio/estimate", _body(lib))
    assert r.status_code == 500 and "exiftool" in r.get_json()["error"]


def test_the_review_says_which_stage_stopped_at_the_cap(keyed, tmp_path, cloud_stub, monkeypatch):  # noqa: F811
    cloud_stub.reply = portfolio_stub()
    monkeypatch.setattr(nearly_run, "_chooser_estimate", lambda model, n: 0.01)
    monkeypatch.setattr(critics_run, "actual_cost", lambda model, usage: 0.01)
    lib, _ = library(tmp_path)
    import user_settings
    user_settings.save({"portfolio_cap": 0.05})
    review = _review(keyed, lib, _run(keyed, lib))
    assert review["measuring_stopped"] is True and review["stopped_at_cap"] is True


def test_camera_folders_are_found_once_per_folder(tmp_path, monkeypatch):
    shoot = make_shoot(tmp_path, "s", [(n, 39 + n, 0, n) for n in range(1, 7)], scored=False)
    asked, real = [], cull.cull_folder
    monkeypatch.setattr(cull, "cull_folder", lambda folder: asked.append(folder) or real(folder))
    groups = portfolio.camera_groups(str(shoot))
    assert sum(len(items) for _, items, _ in groups) == 6 and len(asked) == len(set(asked)) == 1


def test_frames_count_shots_not_files(keyed, tmp_path):  # noqa: F811
    from script_helpers import make_nef
    shoot = make_shoot(tmp_path / "lib", "2026-10-09 A", [(n, 39 + n, 0, n) for n in range(1, 5)], exports=(1,))
    for n in (1, 2):
        make_nef(shoot / CAMERA / "raw" / ("DSC_%04d.NEF" % n))
    est = _post(keyed, "/api/portfolio/estimate", _body(tmp_path / "lib")).get_json()
    assert est["shoots"][0]["frames"] == 4                              # (a NEF beside its JPG is the same frame)


def test_a_shoot_scored_meanwhile_is_seen_at_once(keyed, tmp_path):  # noqa: F811
    from portfolio_helpers import score
    lib, shoots = library(tmp_path, scored=False)
    assert _post(keyed, "/api/portfolio/estimate", _body(lib)).get_json()["unscored"] == 15
    for shoot in shoots:
        score(shoot / CAMERA)                                           # (the Cull, not the review, scored them)
    est = _post(keyed, "/api/portfolio/estimate", _body(lib)).get_json()
    assert est["unscored"] == 0 and est["bursts"] == 10


def test_a_shoots_exports_are_read_in_batches(tmp_path, monkeypatch):
    shoot = make_shoot(tmp_path, "s", [(n, 39 + n, 0, n) for n in range(1, 9)], exports=(1, 3, 5, 7))
    from exiftool_service import get_service
    service = get_service()
    batches, real = [], service.json
    monkeypatch.setattr(service, "json", lambda files, args, *a, **k: batches.append(len(list(files))) or real(files, args, *a, **k))
    critics_shots._RECORDS.clear() if hasattr(critics_shots, "_RECORDS") else None
    assert len(nearly.picks_of(str(shoot))["picks"]) == 4
    assert len(batches) <= 4, batches                                   # (not one exiftool call per export)


def test_a_large_library_is_counted_by_a_job(keyed, tmp_path, monkeypatch):  # noqa: F811
    lib, _ = library(tmp_path)
    monkeypatch.setattr(portfolio_run, "COUNT_INLINE", 0)
    est = _post(keyed, "/api/portfolio/estimate", _body(lib)).get_json()
    assert est["bursts"] is None and est["counting"]
    again = _post(keyed, "/api/portfolio/estimate", _body(lib)).get_json()
    assert again["counting"] in (est["counting"], None)                 # (the same job, never a second one)
    job = _wait(est["counting"])
    assert job["status"] == "done"
    est = _post(keyed, "/api/portfolio/estimate", _body(lib)).get_json()
    assert est["bursts"] == 10 and not est.get("counting")
