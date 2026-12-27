"""One frame I nearly missed: blind rounds, the pictures, the vote, the reveal, the cap, replays and the tally."""

import io
import json
import os

import app as app_module
import nearly_run
import nearly_store
import user_settings
from cloud_stub import wrap
from nearly_helpers import shoot
from PIL import Image
from script_helpers import needs_tools
from test_critics_run import _post, _wait, keyed, scoring  # noqa: F401
from test_nearly_start import _start

pytestmark = needs_tools("convert", "exiftool")


def both(scores=None, choice="Picture 1"):
    """The stub answers the chooser (its schema lists "Picture 1"…) and the critics (scores per provider)."""
    critics_reply = scoring(scores or {})

    def reply(req, n):
        if req["method"] == "POST" and '"Picture 1"' in json.dumps(req["body"]):
            return 200, wrap(req["path"], json.dumps({"choice": choice, "reason": "The quiet one holds the eye."})), {}
        return critics_reply(req, n)
    return reply


def _kinds(posts):
    chooser = [p for p in posts if '"Picture 1"' in json.dumps(p["body"])]
    return len(chooser), len(posts) - len(chooser)


def _session(client, root):
    return _start(client, root)["result"]["session"]


def _round(client, root, sid, n, status=200):
    r = _post(client, "/api/nearly/round", {"path": str(root), "session": sid, "round": n})
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _vote(client, root, sid, n, vote="a", why="the light", status=200):
    r = _post(client, "/api/nearly/vote", {"path": str(root), "session": sid, "round": n, "vote": vote, "why": why})
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _reveal(client, root, sid, n, status=200):
    r = client.get("/api/nearly/reveal", query_string={"path": str(root), "session": sid, "round": n})
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _critics_done(got):
    if got.get("critics_job"):
        _wait(got["critics_job"], timeout=60)


def test_a_round_is_blind(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = both()
    root, frames, exports = shoot(tmp_path)
    sid = _session(keyed, root)
    got = _round(keyed, root, sid, 1)
    assert got["round"] == 1 and got["total"] == 3 and got["use"] == "Fine art or exhibition"
    text = json.dumps(got)
    for leak in ("DSC", ".JPG", ".jpg", "originals", "processed", "export", "rating", "edit"):
        assert leak not in text, leak
    for side in ("a", "b"):
        r = keyed.get("/api/nearly/picture", query_string={"path": str(root), "session": sid, "round": 1, "side": side})
        assert r.status_code == 200 and r.mimetype == "image/jpeg"
        data = r.data
        assert b"Exif" not in data and b"http://ns.adobe.com/xap" not in data and b"ICC_PROFILE" not in data
        assert "comment" not in Image.open(io.BytesIO(data)).info
    assert nearly_store.session(str(root), sid)["rounds"][0]["left"] in ("pick", "challenger")
    assert _round(keyed, root, sid, 1)["critics_job"] == got["critics_job"]           # (shown again: the same)
    _critics_done(got)


def test_sides_are_drawn_at_random():
    sides = {nearly_run._side() for _ in range(200)}
    assert sides == {"pick", "challenger"}


def test_the_reveal_comes_only_after_the_vote(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = both()
    root, frames, exports = shoot(tmp_path)
    sid = _session(keyed, root)
    _reveal(keyed, root, sid, 1, status=409)
    _vote(keyed, root, sid, 1, status=409)                                  # (not shown yet)
    got = _round(keyed, root, sid, 1)
    _reveal(keyed, root, sid, 1, status=409)
    first = _vote(keyed, root, sid, 1, vote="b", why="  the reflection carries it  ")
    assert first["vote"] == "b" and first["why"] == "the reflection carries it"
    _vote(keyed, root, sid, 1, vote="a", status=409)
    assert _reveal(keyed, root, sid, 1)["vote"] == "b"
    _critics_done(got)


def test_the_reveal_names_the_pick_and_the_critics_review_both(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = both({"anthropic": 8, "openai": 6, "google": 7})
    root, frames, exports = shoot(tmp_path, picks=(1,))
    seeded = _wait(_post(keyed, "/api/ai/critics", {"files": [str(frames[1])], "uses": ["fine_art"], "brief": None,
                                                     "rendition": "camera_preview"}).get_json()["job_id"])
    assert seeded["status"] == "done"
    sid = _session(keyed, root)
    before = len(cloud_stub.posts())
    got = _round(keyed, root, sid, 1)
    _critics_done(got)
    chooser, critic_posts = _kinds(cloud_stub.posts()[before:])
    assert chooser == 1 and critic_posts == 3                               # (the pick's answers reused)
    left = nearly_store.session(str(root), sid)["rounds"][0]["left"]
    reveal = _vote(keyed, root, sid, 1, vote="a")
    assert reveal["pick_side"] == ("a" if left == "pick" else "b")
    assert reveal["pick"]["name"] == "DSC_0001.JPG" and reveal["pick"]["export"] == "DSC_0001.jpg"
    assert reveal["challenger"]["name"] == "DSC_0002.JPG" and reveal["challenger"]["note"] == "(not exported)"
    assert reveal["challenger"]["relation"] == "1 s later in the same burst"
    assert reveal["chooser"]["reason"] == "The quiet one holds the eye." and reveal["chooser"]["model_label"]
    assert reveal["critics"]["state"] == "done" and reveal["critics"]["use"] == "fine_art"
    for side in ("pick", "challenger"):
        assert reveal["critics"][side]["comparison"]["uses"][0]["purpose"] == "fine_art"
    text = json.dumps(reveal).lower()
    for word in ("reject", "passed over", "discard"):
        assert word not in text


def test_stopping_early_costs_nothing_more(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = both()
    root, frames, exports = shoot(tmp_path)
    sid = _session(keyed, root)
    for n in (1, 2):
        _critics_done(_round(keyed, root, sid, n))
        _vote(keyed, root, sid, n)
    chooser, critic_posts = _kinds(cloud_stub.posts())
    assert chooser == 2 and critic_posts <= 12
    third = nearly_store.session(str(root), sid)["rounds"][2]
    assert third["challenger"] is None and third["chooser"] is None and third["critics_job"] is None


def test_a_missing_file_skips_the_round(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = both()
    root, frames, exports = shoot(tmp_path)
    sid = _session(keyed, root)
    second = nearly_store.session(str(root), sid)["rounds"][1]
    os.remove(root / second["pick"]["show"])
    got = _round(keyed, root, sid, 2)
    assert got["skipped"] == "the pick's file is gone" and got["critics_job"] is None
    _vote(keyed, root, sid, 2, status=409)
    _critics_done(_round(keyed, root, sid, 3))


def test_the_cap_stops_the_critics_not_the_vote(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = both()
    root, frames, exports = shoot(tmp_path, picks=(1,))
    sid = _session(keyed, root)
    user_settings.save({"critics_cap": 0.05})
    _critics_done(_round(keyed, root, sid, 1))
    reveal = _vote(keyed, root, sid, 1, vote="same")
    assert reveal["vote"] == "same" and reveal["critics"]["state"] == "stopped_at_cap"
    assert nearly_store.session(str(root), sid)["stopped_at_cap"] is True


def test_a_replayed_pick_gets_the_next_challenger(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = both()
    root, frames, exports = shoot(tmp_path, picks=(1,))
    first = _session(keyed, root)
    _critics_done(_round(keyed, root, first, 1))
    second = _session(keyed, root)
    _critics_done(_round(keyed, root, second, 1))
    a = nearly_store.session(str(root), first)["rounds"][0]["challenger"]
    b = nearly_store.session(str(root), second)["rounds"][0]["challenger"]
    assert a.endswith("DSC_0002.JPG") and b.endswith("DSC_0003.JPG")


def test_the_tallies(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = both()
    root, frames, exports = shoot(tmp_path)
    sid = _session(keyed, root)
    for n, kind in ((1, "pick"), (2, "challenger"), (3, "same")):
        _critics_done(_round(keyed, root, sid, n))
        left = nearly_store.session(str(root), sid)["rounds"][n - 1]["left"]
        side = "same" if kind == "same" else ("a" if (left == kind) else "b")
        _vote(keyed, root, sid, n, vote=side)
    view = keyed.get("/api/nearly/session", query_string={"path": str(root), "session": sid}).get_json()
    assert view["tally"] == {"rounds": 3, "kept": 1, "other": 1, "same": 1}
    other = _session(keyed, root)
    _critics_done(_round(keyed, root, other, 1))
    _vote(keyed, root, other, 1, vote="same")
    view = keyed.get("/api/nearly/session", query_string={"path": str(root), "session": other}).get_json()
    assert view["tally"] == {"rounds": 1, "kept": 0, "other": 0, "same": 1}
    assert view["shoot_tally"] == {"rounds": 4, "kept": 1, "other": 1, "same": 2}


def test_round_outcomes_toggle(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = both()
    root, frames, exports = shoot(tmp_path, picks=(1,))
    sid = _session(keyed, root)
    _critics_done(_round(keyed, root, sid, 1))
    _vote(keyed, root, sid, 1)
    body = {"path": str(root), "session": sid, "round": 1, "kind": "new_edit", "on": True}
    assert [o["kind"] for o in _post(keyed, "/api/nearly/outcome", body).get_json()["outcomes"]] == ["new_edit"]
    assert _post(keyed, "/api/nearly/outcome", dict(body, on=False)).get_json()["outcomes"] == []
    assert _post(keyed, "/api/nearly/outcome", dict(body, kind="liked")).status_code == 400


def test_the_chooser_setting_is_validated(client):
    assert client.post("/api/user_settings", data=json.dumps({"critics_chooser": "cloud:openai/gpt-9"}),
                       content_type="application/json").status_code == 400
    assert client.post("/api/user_settings", data=json.dumps({"critics_chooser": "cloud:google/gemini-3.8-flash"}),
                       content_type="application/json").status_code == 200
    assert user_settings.load()["critics_chooser"] == "cloud:google/gemini-3.8-flash"
