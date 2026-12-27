"""The portfolio review end to end: a library of three shoots (one with nothing exported), a portfolio folder, a frame
moved to _rejects/; the estimate, scoring, the estimate again, the review (a habit the look can see, the pattern, the
portfolio column, the exceptions, the exercise), a second review that asks nothing, and nothing else written."""

import base64
import hashlib
import io
import json
import os
import shutil

from PIL import Image

import app as app_module
from cloud_stub import wrap
from nearly_helpers import frame, when
from portfolio_helpers import CAMERA, SEEN, kinds
from script_helpers import needs_tools, write_tags
from test_critics_run import _post, _wait, keyed, scoring  # noqa: F401

pytestmark = needs_tools("convert", "exiftool")


def tinted(path, seed, tags, bright):
    """A frame of its own look (``seed``), drawn bright (kept) or dark (not exported): the look tells them apart."""
    frame(path, seed)
    img = Image.open(path).convert("RGB")
    over = Image.new("RGB", img.size, (255, 255, 255) if bright else (0, 0, 0))
    Image.blend(img, over, 0.55).save(path, "JPEG", quality=90)
    write_tags(path, tags)
    return path


def make(lib, name, frames, kept):
    """``frames`` [(n, minute, second, seed)]; ``kept`` the n exported (drawn bright)."""
    shoot = lib / name
    jpg = shoot / CAMERA / "jpg"
    (shoot / CAMERA / "raw").mkdir(parents=True, exist_ok=True)
    full = shoot / "processed" / "photos" / "exports" / "full"
    full.mkdir(parents=True, exist_ok=True)
    for n, minute, second, seed in frames:
        path = tinted(jpg / ("DSC_%04d.JPG" % n), seed, when(minute, second, n), n in kept)
        if n in kept:
            shutil.copy2(path, full / ("DSC_%04d.jpg" % n))
    return shoot


def bright_is_lower_third(scores=None):
    """The look: a bright picture has its horizon in the lower third, a dark one none; the critics and the contrast."""
    critics_reply = scoring(scores or {})

    def reply(req, n):
        if req["method"] != "POST":
            return None
        body = json.dumps(req["body"])
        if '"horizon"' in body:
            parts = req["body"]["messages"][0]["content"]
            data = next(base64.b64decode(p["source"]["data"]) for p in parts if p["type"] == "image")
            gray = Image.open(io.BytesIO(data)).convert("L")
            mean = sum(i * c for i, c in enumerate(gray.histogram())) / (gray.width * gray.height)
            return 200, wrap(req["path"], json.dumps(dict(SEEN, horizon="lower_third" if mean > 128 else "none"))), {}
        if '"a_does_better"' in body:
            return 200, wrap(req["path"], json.dumps({"a_does_better": "Brighter.", "b_offers": "Moodier."})), {}
        return critics_reply(req, n)
    return reply


def _files(root):
    out = {}
    for d, _, fs in os.walk(root):
        for f in fs:
            with open(os.path.join(d, f), "rb") as fh:
                out[os.path.join(d, f)] = hashlib.sha256(fh.read()).hexdigest()
    return out


def _body(lib, **extra):
    return dict({"path": str(lib), "uses": ["fine_art", "stock"], "gap": 5, "bits": 10, "include_rejects": True},
                **extra)


def _job(client, url, lib):
    r = _post(client, url, _body(lib))
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"], timeout=300)
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    return job


def test_a_portfolio_review_end_to_end(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = bright_is_lower_third()
    lib = tmp_path / "Photography"
    a = make(lib, "2026-10-09 A", [(n, n, 0, n) for n in range(1, 17)], kept=set(range(1, 9)))
    b = make(lib, "2026-10-23 B", [(n, n, 0, 100 + n) for n in range(1, 17)] + [(17, 30, 0, 117), (18, 30, 1, 117)],
             kept=set(range(1, 9)))
    c = make(lib, "2026-11-07 C", [(n, n, 0, 200 + n) for n in range(1, 5)], kept=set())
    rejected = a / "_rejects" / "photo_cameras" / "Z9" / "photos" / "jpg" / "DSC_0099.JPG"
    tinted(rejected, 199, when(59, 0, 99), False)
    (rejected.parent.parent / "raw").mkdir(exist_ok=True)
    for n, seed in ((1, 301), (2, 302)):
        frame(lib / "portfolio" / ("best_%d.jpg" % n), seed)
    frame(lib / "portfolio" / "contact_sheet.jpg", 303)
    before = _files(lib)

    est = _post(keyed, "/api/portfolio/estimate", _body(lib)).get_json()
    assert est["unscored"] == 16 + 18 + 4 + 1 and est["bursts"] is None
    assert est["portfolio"]["frames"] == 2
    _job(keyed, "/api/portfolio/prepare", lib)
    est = _post(keyed, "/api/portfolio/estimate", _body(lib)).get_json()
    assert est["unscored"] == 0 and est["bursts"] == 16 + 1 + 17 and est["kept"] == 16   # (B's 17 and 18: one burst)
    assert est["not_compared"] == ["2026-11-07 C"]                             # (C's bursts: not measured)
    assert _post(keyed, "/api/portfolio/estimate", _body(lib, include_rejects=False)).get_json()["bursts"] == 33
    assert cloud_stub.posts() == []

    job = _job(keyed, "/api/portfolio/start", lib)
    review = keyed.get("/api/portfolio/review", query_string={"path": str(lib), "id": job["result"]["review"]}).get_json()
    assert review["pattern"]["not_compared"] == [str(c)]
    assert review["pattern"]["bursts"]["shot"] == 34 and review["pattern"]["bursts"]["kept"] == 16
    rows = {(r["trait"], r["value"]): r for r in review["pattern"]["rows"]}
    lower, none = rows[("horizon", "lower_third")], rows[("horizon", "none")]
    assert lower["kept"] == [16, 16] and lower["shot"] == [16, 34] and lower["flag"] == "kept"
    assert none["flag"] == "frequent" and none["kept"] == [0, 16]
    assert 1 <= len(lower["pairs"]) <= 3
    for pair in lower["pairs"]:
        assert os.path.dirname(os.path.dirname(pair["kept"])) == os.path.dirname(os.path.dirname(pair["other"]))
    assert lower["portfolio"][1] == 2                                            # (the portfolio's two frames)
    assert all(r["portfolio"] is None for r in review["pattern"]["rows"] if r["trait"] in ("saturation", "shadows"))
    assert 1 <= len(review["exceptions"]) <= 20
    for x in review["exceptions"]:
        assert x["class"] and x["better"] and x["offers"] and x["kept_frame"] and x["shoot"] in (str(a), str(b))
    assert review["exercise"]["text"] == (
        "Wide views with the horizon in the lower third are kept 2.1\u00d7 as often as they're shot. Revisit "
        "2026-10-09 A and make a second composition of the same subject without the horizon. Keep the first version "
        "for comparison.")
    assert "rejected" not in json.dumps(review)
    asked = kinds(cloud_stub.posts())
    assert asked["seen"] == 34 + 2 and asked["contrast"] == len(review["exceptions"])

    total = len(cloud_stub.posts())
    _job(keyed, "/api/portfolio/start", lib)
    assert len(cloud_stub.posts()) == total                                      # (a second review asks nothing)

    after = _files(lib)
    assert {k: v for k, v in after.items() if k in before} == before             # (every photo as it was)
    new = sorted(os.path.basename(k) for k in after if k not in before)
    assert set(new) <= {"cull.json", "traits.json", "critics.json", "portfolio_reviews.json"}, new
    assert all(".photoshell" in k for k in after if k not in before)
