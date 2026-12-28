"""One frame I nearly missed: the 2.8.0 final review's minors (server side), each pinned by a test."""

import json

import app as app_module
import critics_run
import cull
import nearly
from nearly_helpers import shoot
from script_helpers import needs_tools
from test_critics_run import _post, keyed  # noqa: F401
from test_nearly_shortlist import _names, _pair, _shot

pytestmark = needs_tools("convert", "exiftool")


def test_a_burst_of_look_alikes_widens():
    pick = _shot("p", 1000)
    look_alikes = [_shot(n, 1000 + i, h=_pair(0, 1)) for i, n in enumerate(("a", "b", "c"), 1)]
    shots = [pick] + look_alikes + [_shot("later", 1240, h=_pair(2, 3)), _shot("earlier", 760, h=_pair(4, 5))]
    out = _names(nearly.shortlist(pick, shots, {pick["show"]}))
    assert out[0] == "a" and set(out[1:]) == {"later", "earlier"}        # (not a shortlist of one)


def test_a_library_under_a_panoramas_folder_isnt_excluded():
    base = "/x/panoramas/lib/2026-11-20 s/originals"
    pick = _shot("p", 100, folder=base + "/Z9/photos/jpg")
    other = _shot("o", 101, h=_pair(0, 1), folder=base + "/Z9/photos/jpg")
    pano = _shot("pan", 102, h=_pair(2, 3), folder=base + "/iPhone/photos/panoramas")
    rejected = _shot("rej", 103, h=_pair(4, 5), folder="/x/panoramas/lib/2026-11-20 s/_rejects/Z9/photos/jpg")
    assert _names(nearly.shortlist(pick, [pick, other, pano, rejected], {pick["show"]})) == ["o"]


def test_an_unscored_pick_says_so(keyed, tmp_path, monkeypatch):  # noqa: F811
    root, frames, _ = shoot(tmp_path, picks=(1,))
    real = cull.shots

    def unscored_pick(folder, items, library=None):
        shots, prepared = real(folder, items, library)
        for s in shots:
            if s["show"] == str(frames[1]):
                s["hash"] = None
        return shots, prepared
    monkeypatch.setattr(cull, "shots", unscored_pick)
    r = _post(keyed, "/api/nearly/start", {"path": str(root), "use": "fine_art", "rounds": 10, "gap": 5, "bits": 10})
    from test_critics_run import _wait
    job = _wait(r.get_json()["job_id"], timeout=120)
    assert any(x["reason"] == "its frames couldn't be scored" for x in job["result"]["skipped"]), job["result"]


def test_the_social_estimate_includes_the_feed_copy(keyed, tmp_path, monkeypatch):  # noqa: F811
    root, _, _ = shoot(tmp_path, picks=(1,))
    asked, real = [], critics_run.request_estimate
    monkeypatch.setattr(critics_run, "request_estimate",
                        lambda model, prompt, uses, social, shoot=None: asked.append(social) or real(model, prompt, uses,
                                                                                                    social, shoot))
    _post(keyed, "/api/nearly/estimate", {"path": str(root), "use": "social", "rounds": 10, "gap": 5, "bits": 10})
    assert asked and all(asked)


def test_bad_bodies_are_400(keyed, tmp_path):  # noqa: F811
    root, _, _ = shoot(tmp_path, picks=(1,))
    body = {"path": str(root), "use": "fine_art", "rounds": 10, "gap": 5, "bits": 10}
    for bad in (dict(body, selection=5), dict(body, selection={"a": 1})):
        assert _post(keyed, "/api/nearly/estimate", bad).status_code == 400, bad
    for url, bad in (("/api/nearly/round", {"path": 5, "session": "s", "round": 1}),
                     ("/api/nearly/round", {"path": str(root), "session": "s", "round": "one"}),
                     ("/api/nearly/vote", {"path": str(root), "session": "s", "round": None, "vote": "a"}),
                     ("/api/nearly/vote", ["not", "an", "object"])):
        r = keyed.post(url, data=json.dumps(bad), content_type="application/json")
        assert r.status_code == 400 and r.get_json()["error"], (url, bad, r.status_code)


def test_numbered_merges_are_recognised():
    for name in ("DSC_1-Pano2.jpg", "DSC_1 Panorama1.jpg", "DSC_1-HDR3.jpg", "DSC_1-pano.jpg"):
        assert nearly.merge_marked("/p/" + name), name
    for name in ("DSC_1-2.jpg", "DSC_1.jpg", "panorama_of_the_bay_edit.jpg".replace("panorama", "panoramic")):
        assert not nearly.merge_marked("/p/" + name), name
