"""The portfolio review: up to twenty frames worth another look, each set against the usual pick."""

import base64
import io
import json
import random
import statistics

from PIL import Image

import critics
import critics_run
import portfolio
import portfolio_run
from cloud_stub import wrap
from test_critics_run import keyed  # noqa: F401

FLAGGED = [("horizon", "lower_third"), ("saturation", "high")]


def _h(seed):
    return "%016x" % random.Random(seed).getrandbits(64)


def _flip(hexhash, bits):
    return "%016x" % (int(hexhash, 16) ^ ((1 << bits) - 1))


def _burst(shoot, n, h, sharp, kept=False):
    rep = "/%s/DSC_%04d.JPG" % (shoot, n)
    return {"shoot": "/" + shoot, "folder": "/" + shoot, "frames": [rep], "rep": rep, "kept": kept,
            "rejects": False, "sharpness": sharp, "time": float(n * 60), "hash": h}


def _traits(bursts, **special):
    out = {}
    for b in bursts:
        seen = {t: v[0] for t, v in portfolio.SEEN.items()}
        seen.update(horizon="lower_third", subject_scale="medium", negative_space="little", symmetry="balanced")
        local = {"saturation": "high", "tonal_range": "wide", "shadows": "open", "sharpness_where": "even"}
        for trait, value in special.get(b["rep"], {}).items():
            (local if trait in portfolio.LOCAL_TRAITS else seen)[trait] = value
        out[b["rep"]] = {"local": local, "seen": seen}
    return out


def test_the_shortlist():
    kept = _burst("a", 1, _h(1), 0.9, kept=True)
    a = [kept] + [_burst("a", n, _h(n), 0.8 - n / 100) for n in range(2, 8)]
    near = _burst("a", 8, _flip(kept["hash"], 3), 0.85)                       # (a near-duplicate of the kept frame)
    soft = _burst("a", 9, _h(9), 0.01)                                         # (below the shoot's 25th percentile)
    b_kept = _burst("b", 1, _h(101), 0.9, kept=True)
    twin1, twin2 = _burst("b", 2, _h(102), 0.7), _burst("b", 3, _flip(_h(102), 2), 0.6)
    bursts = a + [near, soft, b_kept, twin1, twin2]
    departure = a[4]["rep"]
    hint = a[3]["rep"]
    traits = _traits(bursts, **{departure: {"horizon": "none", "saturation": "low"}, hint: {"negative_space": "much"}})
    out = portfolio.shortlist(bursts, traits, FLAGGED, "social")
    reps = [c["rep"] for c in out]
    assert reps[0] == departure and out[0]["why"] == "departure" and out[0]["lacks"] == 2
    assert hint in reps and next(c for c in out if c["rep"] == hint)["why"] == "other_use"
    assert kept["rep"] not in reps and b_kept["rep"] not in reps
    assert near["rep"] not in reps and soft["rep"] not in reps
    assert sum(1 for c in out if c["shoot"] == "/a") == 3
    assert (twin1["rep"] in reps) != (twin2["rep"] in reps)                    # (no two within bits)


def test_the_shortlist_is_at_most_forty():
    bursts = []
    for s in range(20):
        bursts.append(_burst("s%02d" % s, 0, _h(1000 + s), 0.9, kept=True))
        bursts += [_burst("s%02d" % s, n, _h(s * 100 + n), 0.8) for n in range(1, 6)]
    out = portfolio.shortlist(bursts, _traits(bursts), FLAGGED, "social")
    assert len(out) == 40
    assert max(sum(1 for c in out if c["shoot"] == b["shoot"]) for b in out) <= 3


def _cmp(**uses):
    return {"uses": [{"purpose": p, "median": statistics.median(s),
                      "scores": [{"provider": pr, "score": v} for pr, v in zip(critics.PROVIDER_ORDER, s)]}
                     for p, s in uses.items()]}


def test_the_classes():
    assert portfolio.classify(_cmp(stock=[8, 7, 8], social=[5, 5, 5]), "social", 0) == \
        {"class": "other_use", "use": "stock", "median": 8}
    assert portfolio.classify(_cmp(fine_art=[8, 5, 5]), "social", 0)["class"] == "minority"
    assert portfolio.classify(_cmp(fine_art=[5, 5, 6]), "social", 2)["class"] == "departure"
    assert portfolio.classify(_cmp(fine_art=[5, 5, 6]), "social", 1) is None
    assert portfolio.classify(_cmp(fine_art=[4, 4, 4]), "social", 3) is None
    assert portfolio.classify({"uses": []}, "social", 3) is None


def test_at_most_twenty_one_per_burst():
    items = [{"rep": "/a/%d.JPG" % (i % 24), "class": "other_use", "median": i % 10, "lacks": 0} for i in range(30)]
    items.append({"rep": "/a/x.JPG", "class": None, "median": 10, "lacks": 5})
    out = portfolio.pick_exceptions(items)
    assert len(out) == 20 and len({x["rep"] for x in out}) == 20 and "/a/x.JPG" not in [x["rep"] for x in out]
    assert [x["median"] for x in out] == sorted((x["median"] for x in out), reverse=True)


def _solid(path, rgb):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (2000, 1300), rgb).save(path, "JPEG", quality=90)
    return path


def test_the_contrast_is_blind(keyed, tmp_path, cloud_stub):  # noqa: F811
    kept = _solid(tmp_path / "jpg" / "DSC_0001.JPG", (220, 20, 20))
    other = _solid(tmp_path / "jpg" / "DSC_0002.JPG", (20, 20, 220))
    cloud_stub.reply = lambda req, n: (200, wrap(req["path"], json.dumps(
        {"a_does_better": "A-line", "b_offers": "B-line"})), {}) if req["method"] == "POST" else None
    texts = critics.rubric(["stock"], {}, None)
    orders = set()
    for seed in range(12):
        before = len(cloud_stub.posts())
        got = portfolio_run.contrast(str(kept), str(other), texts, critics_run.settings(),
                                     critics_run.Budget(5.0, lambda: False), rng=random.Random(seed))
        assert len(cloud_stub.posts()) == before + 1
        parts = cloud_stub.posts()[-1]["body"]["messages"][0]["content"]
        images = [Image.open(io.BytesIO(base64.b64decode(p["source"]["data"]))).convert("RGB")
                  for p in parts if p["type"] == "image"]
        text = " ".join(p["text"] for p in parts if p["type"] == "text")
        assert len(images) == 2 and "Picture A" in text and "Picture B" in text
        for word in ("DSC", "kept", "export", "pick", "usual"):
            assert word not in text, word
        kept_first = images[0].getpixel((10, 10))[0] > 128
        orders.add(kept_first)
        assert (got["better"], got["offers"]) == (("A-line", "B-line") if kept_first else ("B-line", "A-line"))
        assert got["model"] == "cloud:anthropic/claude-opus-5-6" and got["cost"] > 0
    assert orders == {True, False}


def test_the_contrast_falls_back(keyed, tmp_path, cloud_stub):  # noqa: F811
    kept = _solid(tmp_path / "jpg" / "DSC_0001.JPG", (220, 20, 20))
    other = _solid(tmp_path / "jpg" / "DSC_0002.JPG", (20, 20, 220))
    texts = critics.rubric(["stock"], {}, None)
    got = portfolio_run.contrast(str(kept), str(other), texts, critics_run.settings(),
                                 critics_run.Budget(0.000001, lambda: False))
    assert "cap" in got["fallback"] and cloud_stub.posts() == []
