"""The portfolio review: the 2.9.0 final review's minors (server side), each pinned by a test."""

import random

import app as app_module
import critics_run
import nearly_run
import portfolio
import user_settings
from portfolio_helpers import kinds, library, make_shoot, portfolio_stub
from script_helpers import needs_tools
from test_critics_run import _post, _wait, keyed  # noqa: F401
from test_portfolio_exercise import _shoot as _exports_shoot

pytestmark = needs_tools("convert", "exiftool")


def _h(seed):
    return "%016x" % random.Random(seed).getrandbits(64)


def _burst(shoot, n, hashes, sharp, kept=False):
    rep = "/%s/DSC_%04d.JPG" % (shoot, n)
    return {"shoot": "/" + shoot, "folder": "/" + shoot, "frames": [rep], "rep": rep, "kept": kept, "rejects": False,
            "sharpness": sharp, "time": float(n * 60), "hash": hashes[0], "hashes": hashes}


def test_near_duplicates_of_any_kept_frame_are_left_out():
    candidate = _h(5)
    near = "%016x" % (int(candidate, 16) ^ 0b11)                       # (2 bits from the candidate)
    kept = _burst("a", 1, [_h(1), _h(2), near], 0.9, kept=True)          # (its third frame, not its rep)
    bursts = [kept, _burst("a", 2, [candidate], 0.8), _burst("a", 3, [_h(9)], 0.8)]
    out = [c["rep"] for c in portfolio.shortlist(bursts, {}, [], "social")]
    assert "/a/DSC_0002.JPG" not in out and "/a/DSC_0003.JPG" in out


def test_every_burst_carries_its_frames_hashes(tmp_path):
    shoot = make_shoot(tmp_path, "s", [(1, 40, 0, 1), (2, 40, 1, 1), (3, 40, 2, 1), (4, 45, 0, 7)])
    for b in portfolio.bursts_of(str(shoot)):
        assert len(b["hashes"]) == len(b["frames"]) and b["hash"] in b["hashes"]


def test_destination_folders_match_as_words(tmp_path):
    def usual(name, where):
        return portfolio.usual_use([_exports_shoot(tmp_path, name, [1, 2], {where: [1, 2]})])["use"]
    assert usual("a", "blueprints") == "fine_art"
    assert usual("b", "sprint/2026") == "fine_art"
    assert usual("c", "Adobe Stock/submitted") == "stock"
    assert usual("d", "prints/lab") == "large_print"


def test_pixel_measures_are_kept_at_the_cap(keyed, tmp_path, cloud_stub, monkeypatch):  # noqa: F811
    cloud_stub.reply = portfolio_stub()
    monkeypatch.setattr(nearly_run, "_chooser_estimate", lambda model, n: 0.01)
    monkeypatch.setattr(critics_run, "actual_cost", lambda model, usage: 0.01)
    lib, _ = library(tmp_path)
    user_settings.save({"portfolio_cap": 0.05})
    job = _wait(_post(keyed, "/api/portfolio/start", {"path": str(lib), "uses": ["fine_art", "stock"]})
                .get_json()["job_id"], timeout=180)
    assert job["status"] == "done"
    looked = kinds(cloud_stub.posts())["seen"]
    assert looked < 12
    user_settings.save({"portfolio_cap": 15.0})
    computed, real = [], portfolio.local_traits
    monkeypatch.setattr(portfolio, "local_traits", lambda jpeg: computed.append(1) or real(jpeg))
    job = _wait(_post(keyed, "/api/portfolio/start", {"path": str(lib), "uses": ["fine_art", "stock"]})
                .get_json()["job_id"], timeout=180)
    assert job["status"] == "done"
    assert computed == []                                               # (every burst's pixels were measured once)
    assert kinds(cloud_stub.posts())["seen"] == 12                     # (the looks the cap stopped, asked now)


def test_example_pairs_take_each_shoot_in_turn():
    bursts, traits = [], {}
    for shoot in ("a", "b"):
        for n in range(30):
            rep = "/%s/%d.JPG" % (shoot, n)
            kept = n < 10
            bursts.append({"shoot": "/" + shoot, "folder": "/" + shoot, "frames": [rep], "rep": rep, "kept": kept,
                           "rejects": False, "sharpness": 0.5, "time": float(n * 60), "hash": "%016x" % n})
            seen = {t: v[0] for t, v in portfolio.SEEN.items()}
            seen["horizon"] = "lower_third" if kept else "none"
            traits[rep] = {"local": None, "seen": seen}
    row = next(r for r in portfolio.pattern(bursts, traits)["rows"] if r["value"] == "lower_third")
    assert row["flag"] == "kept"
    assert {p["kept"].split("/")[1] for p in row["pairs"]} == {"a", "b"}


def test_a_review_holds_only_its_shoots(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = portfolio_stub(seen_delay=0.3)
    lib, shoots = library(tmp_path)
    r = _post(keyed, "/api/portfolio/start", {"path": str(lib), "shoots": [str(shoots[0])], "uses": ["fine_art"]})
    job_id = r.get_json()["job_id"]
    assert app_module.job_manager.get(job_id)["folder"] == str(shoots[0])
    other = app_module.job_manager.create("rename", ["Rename"], folder=str(shoots[1]), lock="exclusive")
    app_module.job_manager.finish(other, "done")
    keyed.post("/api/cancel/%s" % job_id)
    _wait(job_id)
