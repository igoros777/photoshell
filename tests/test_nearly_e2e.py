"""One frame I nearly missed, end to end through the API with the stub providers: named and renamed exports, a pano
export, a frame rated as a reject, bursts of different looks."""

import hashlib
import os

import nearly_store
from nearly_helpers import frame, shoot, when
from script_helpers import needs_tools, write_tags
from test_critics_run import _post, _wait, keyed  # noqa: F401
from test_nearly_rounds import _critics_done, _reveal, _round, _vote, both
from test_nearly_start import _body

pytestmark = needs_tools("convert", "exiftool")


def _files(root):
    out = {}
    for d, _, names in os.walk(root):
        for n in names:
            p = os.path.join(d, n)
            out[p] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return out


def test_one_frame_i_nearly_missed_end_to_end(keyed, tmp_path, cloud_stub):  # noqa: F811
    cloud_stub.reply = both({"anthropic": 8, "openai": 6, "google": 7})
    root, frames, exports = shoot(tmp_path, picks=(1, 7))
    renamed = frame(root / "processed" / "photos" / "exports" / "full" / "2026-11-20_longwood_0004.jpg", seed=4,
                    tags=when(45, 0, 4))
    frame(root / "processed" / "photos" / "exports" / "full" / "DSC_0008-Pano.jpg", seed=8, tags=when(50, 1, 8))
    write_tags(frames[2], {"XMP:Rating": -1})
    frame(root / "_rejects" / "photo_cameras" / "Z9" / "photos" / "jpg" / "DSC_0010.JPG", seed=10, tags=when(40, 1, 10))
    before = _files(root)

    est = _post(keyed, "/api/nearly/estimate", _body(root)).get_json()
    assert est["picks"] == 3 and [s["reason"] for s in est["skipped"]] == ["made from several frames"]
    job = _wait(_post(keyed, "/api/nearly/start", _body(root)).get_json()["job_id"], timeout=120)
    assert job["status"] == "done" and job["result"]["rounds"] == 3
    sid = job["result"]["session"]

    shown = _round(keyed, root, sid, 1)
    for side in ("a", "b"):
        r = keyed.get("/api/nearly/picture", query_string={"path": str(root), "session": sid, "round": 1, "side": side})
        assert r.status_code == 200 and b"Exif" not in r.data
    _critics_done(shown)
    reveal = _vote(keyed, root, sid, 1, vote="a", why="the quiet one")
    assert reveal["pick"]["name"] in ("DSC_0001.JPG", "DSC_0004.JPG", "DSC_0007.JPG")
    assert reveal["critics"]["state"] == "done" and reveal["critics"]["pick"] and reveal["critics"]["challenger"]
    assert _post(keyed, "/api/nearly/outcome", {"path": str(root), "session": sid, "round": 1, "kind": "another_use",
                                                "on": True}).status_code == 200
    _critics_done(_round(keyed, root, sid, 2))
    _vote(keyed, root, sid, 2, vote="same")
    _critics_done(_round(keyed, root, sid, 3))
    _reveal(keyed, root, sid, 3, status=409)                             # (stopped before voting round 3)

    view = keyed.get("/api/nearly/session", query_string={"path": str(root), "session": sid}).get_json()
    assert view["tally"]["rounds"] == 2 and view["tally"]["same"] == 1
    challengers = [r["challenger"] for r in nearly_store.session(str(root), sid)["rounds"]]
    assert all(c and not c.endswith("DSC_0002.JPG") and "_rejects" not in c for c in challengers)

    after = _files(root)
    for path, digest in before.items():
        assert after.get(path) == digest, path                           # (no photo changed)
    added = sorted(os.path.relpath(p, root) for p in set(after) - set(before))
    assert added == [".photoshell/critics.json", ".photoshell/nearly_missed.json",
                     "originals/photo_cameras/Z9/photos/.photoshell/cull.json"], added
    assert renamed.exists()
