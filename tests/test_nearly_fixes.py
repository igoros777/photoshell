"""One frame I nearly missed: the final review's findings, each pinned."""

import json
import os
import re
import threading
import time

import app as app_module
import nearly_run
import nearly_store
import user_settings
from nearly_helpers import shoot
from script_helpers import needs_tools
from test_critics_run import _post, _wait, keyed, scoring  # noqa: F401
from test_nearly_rounds import _critics_done, _kinds, _round, _vote, both
from test_nearly_start import _body, _start

pytestmark = needs_tools("convert", "exiftool")
REPO = os.path.join(os.path.dirname(__file__), "..")


# I1: with a grid selection, the shoot's other picks are still never challengers
def test_a_selection_never_makes_another_pick_the_challenger(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = both()
    root, frames, exports = shoot(tmp_path, picks=(1, 2))
    job = _start(keyed, root, selection=[str(exports[1])])
    session = nearly_store.session(str(root), job["result"]["session"])
    assert len(session["rounds"]) == 1
    assert not any(s.endswith("DSC_0002.JPG") for s in session["rounds"][0]["shortlist"])


# I3: the cap is the session's even when rounds are shown faster than their critics answer
def test_rounds_shown_quickly_still_keep_the_session_cap(keyed, tmp_path, cloud_stub):  # noqa: F811
    critics_reply = both()

    def slow(req, n):
        if req["method"] == "POST" and '"uses"' in json.dumps(req["body"]):
            time.sleep(1.5)
        return critics_reply(req, n)
    cloud_stub.reply = slow
    root, frames, exports = shoot(tmp_path)
    sid = _start(keyed, root)["result"]["session"]
    user_settings.save({"critics_cap": 0.45})
    first = _round(keyed, root, sid, 1)
    second = _round(keyed, root, sid, 2)                      # (before round 1's critics have answered)
    _critics_done(first)
    _critics_done(second)
    rounds = nearly_store.session(str(root), sid)["rounds"]
    assert rounds[0]["critics_state"] == "done" and rounds[1]["critics_state"] == "stopped_at_cap"
    assert nearly_store.session(str(root), sid)["reserved"] == 0


# I4: showing a round twice at once asks the chooser once and starts one critics job
def test_a_round_shown_twice_at_once_is_one_round(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = both()
    root, frames, exports = shoot(tmp_path, picks=(1,))
    sid = _start(keyed, root)["result"]["session"]
    before = len(cloud_stub.posts())
    got = []

    def show():
        with app_module.app.test_client() as c:
            got.append(_round(c, root, sid, 1))
    threads = [threading.Thread(target=show) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len({g["critics_job"] for g in got}) == 1
    _critics_done(got[0])
    chooser, critic_posts = _kinds(cloud_stub.posts()[before:])
    assert chooser == 1 and critic_posts <= 6


# Re-graded: critics that finish before the round is written, or fail, never leave "still answering…"
def test_critics_that_finish_at_once_are_seen_as_done(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = both()
    root, frames, exports = shoot(tmp_path, picks=(1,))
    sid = _start(keyed, root)["result"]["session"]

    def instant(plan, on_done):
        on_done({"shots": [None, None], "spent": 0, "stopped_at_cap": False})
        return "job-instant"
    nearly_run.show_round(str(root), sid, 1, instant)
    assert nearly_store.session(str(root), sid)["rounds"][0]["critics_state"] == "done"


def test_a_critics_run_that_fails_ends_the_wait(keyed, tmp_path, cloud_stub, monkeypatch):  # noqa: F811
    import critics_run
    cloud_stub.reply = both()
    root, frames, exports = shoot(tmp_path, picks=(1,))
    sid = _start(keyed, root)["result"]["session"]
    monkeypatch.setattr(critics_run, "run", lambda plan, hooks: (_ for _ in ()).throw(RuntimeError("boom")))
    got = _round(keyed, root, sid, 1)
    _critics_done(got)
    time.sleep(0.3)
    assert nearly_store.session(str(root), sid)["rounds"][0]["critics_state"] == "none"


def test_a_missing_review_keeps_its_place(tmp_path):
    store_root = str(tmp_path)
    s = nearly_store.add_session(store_root, {"use": {"id": "fine_art", "name": "x"}, "rounds": [
        {"pick": {"key": "k", "show": "a.jpg"}, "challenger": "b.jpg", "reviews": {}}]})
    nearly_run.critics_done(store_root, s["id"], 1, {"shots": [None, {"review": {"id": "r-challenger"}}]})
    assert nearly_store.session(store_root, s["id"])["rounds"][0]["reviews"] == {"pick": None,
                                                                                "challenger": "r-challenger"}


# I2 (server): the tally says how often the critics leaned the other way; the rounds and earlier sessions listed
def test_the_session_view_lists_rounds_and_what_the_critics_leaned_to(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = both({"anthropic": 8, "openai": 6, "google": 7})
    root, frames, exports = shoot(tmp_path, picks=(1,))
    earlier = _start(keyed, root)["result"]["session"]
    sid = _start(keyed, root)["result"]["session"]
    _critics_done(_round(keyed, root, sid, 1))
    _vote(keyed, root, sid, 1, vote="a")
    view = keyed.get("/api/nearly/session", query_string={"path": str(root), "session": sid}).get_json()
    row = view["rounds"][0]
    assert row["pick_path"].startswith("originals/") and row["challenger_path"].startswith("originals/")
    assert set(row["medians"]) == {"pick", "challenger"}
    assert view["critics_leaned"] == {"other": 0, "of": 1}            # (the stub scores both frames alike)
    assert view["shoot"] == str(root) and [e["id"] for e in view["earlier"]] == [earlier]


# I5: no wording that says an unexported frame was passed over
def test_nothing_says_a_frame_wasnt_kept():
    page = open(os.path.join(REPO, "ui/flask/templates/index.html"), encoding="utf-8").read()
    nearly = page[page.index('id="ps-nearly"'):page.index('id="ps-raw-refusal"')] + "".join(
        re.findall(r'data-action="nearly"[^>]*>|id="ps-cull-nearly"[^>]*>', page))
    help_text = open(os.path.join(REPO, "docs/web_ui_help.md"), encoding="utf-8").read()
    section = help_text[help_text.index("## One frame I nearly missed"):help_text.index("## AI inbox")]
    changelog = open(os.path.join(REPO, "CHANGELOG.md"), encoding="utf-8").read().split("## 2.7.0")[0]
    for text in (nearly, section, changelog):
        for phrase in ("didn't keep", "wasn't kept", "not kept", "you passed", "rejected"):
            assert phrase not in text, phrase


# I6: the session's scoring follows the Cull's own, holds the folder like it, and can be stopped
def test_the_start_waits_for_the_culls_own_scoring(keyed, tmp_path, cloud_stub):  # noqa: F811
    root, frames, exports = shoot(tmp_path)
    cull_folder = str(root / "originals" / "photo_cameras" / "Z9" / "photos")
    busy = app_module.job_manager.create("cull", ["Prepare the cull"], folder=cull_folder, lock="shared")
    job_id = _post(keyed, "/api/nearly/start", _body(root)).get_json()["job_id"]
    deadline = time.time() + 20
    while "Waiting for the Cull" not in app_module.job_manager.log_text(job_id) and time.time() < deadline:
        time.sleep(0.1)
    assert "Waiting for the Cull" in app_module.job_manager.log_text(job_id)
    assert app_module.job_manager.get(job_id)["status"] == "running"
    app_module.job_manager.finish(busy, "done")
    assert _wait(job_id, timeout=120)["status"] == "done"


def test_a_run_changing_the_shoot_holds_the_start_off(keyed, tmp_path, cloud_stub):  # noqa: F811
    root, frames, exports = shoot(tmp_path)
    busy = app_module.job_manager.create("run", ["Pipeline"], folder=str(root), lock="exclusive")
    try:
        r = _post(keyed, "/api/nearly/start", _body(root))
        assert r.status_code == 409
    finally:
        app_module.job_manager.finish(busy, "done")


def test_scoring_can_be_stopped(keyed, tmp_path, cloud_stub, monkeypatch):  # noqa: F811
    import cull
    slow = tmp_path / "slow_engine.py"
    slow.write_text("import time\ntime.sleep(30)\n")
    monkeypatch.setattr(cull, "ENGINE", str(slow))
    root, frames, exports = shoot(tmp_path)
    job_id = _post(keyed, "/api/nearly/start", _body(root)).get_json()["job_id"]
    time.sleep(1.5)
    keyed.post("/api/cancel/%s" % job_id)
    t = time.time()
    job = _wait(job_id, timeout=20)
    assert job["status"] == "cancelled" and time.time() - t < 15
    assert nearly_store.sessions(str(root)) == []
