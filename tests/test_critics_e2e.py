"""Three critics, end to end through the API with the stub providers: a small varied shoot (a vista, a
RAW+JPEG pair with its finished edit in processed/, a RAW with only a thumbnail)."""

import hashlib
import json
import os

from script_helpers import make_jpeg, make_nef, needs_tools
from test_critics_round2 import arguing
from test_critics_run import _post, _wait, keyed  # noqa: F401

pytestmark = needs_tools("convert", "exiftool")
WHEN = {"DateTimeOriginal": "2026:10:10 17:07:39", "SubSecTimeOriginal": "42", "Model": "NIKON Z 9"}


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def _shoot(tmp_path):
    shoot = tmp_path / "2026-10-10 Lewes"
    cam = shoot / "originals" / "nikon"
    pair_jpg = make_jpeg(cam / "jpg" / "DSC_0001.JPG", WHEN, size="1200x800", color="#4a6b3c")
    pair_nef = make_nef(cam / "raw" / "DSC_0001.NEF", WHEN)
    vista = make_jpeg(cam / "jpg" / "DSC_0002.JPG", dict(WHEN, SubSecTimeOriginal="43"), size="1500x600",
                      color="#7fa6c9")
    thumb = make_nef(cam / "raw" / "DSC_0003.NEF", dict(WHEN, SubSecTimeOriginal="44"))
    export = make_jpeg(shoot / "processed" / "photos" / "exports" / "full" / "2026-10-10_lewes_0001.jpg", WHEN,
                       size="1000x800", color="#5a7b4c")
    return shoot, [pair_jpg, vista, thumb], [pair_jpg, pair_nef, vista, thumb, export], export


def test_a_small_shoot_end_to_end(keyed, tmp_path, cloud_stub):  # noqa: F811
    shoot, asked, every, export = _shoot(tmp_path)
    before = {str(p): _sha(p) for p in every}
    cloud_stub.reply = arguing({"anthropic": 9, "openai": 3, "google": 8})
    body = {"files": [str(p) for p in asked], "uses": ["fine_art", "stock"], "brief": None,
            "rendition": "finished_edit"}

    est = _post(keyed, "/api/ai/critics/estimate", body).get_json()
    assert [s["rendition"] for s in est["shots"]] == ["finished_edit", "camera_preview", None]
    assert "no usable preview" in est["shots"][2]["reason"] and est["requests"] == {"new": 6, "cached": 0}

    job = _wait(_post(keyed, "/api/ai/critics", body).get_json()["job_id"])
    assert job["status"] == "done"
    pair, vista, thumb = job["result"]["shots"]
    assert pair["review"]["rendition"]["kind"] == "finished_edit"
    assert pair["review"]["rendition"]["source"] == "processed/photos/exports/full/2026-10-10_lewes_0001.jpg"
    assert vista["review"]["rendition"]["fallback"] == "no finished edit"
    assert "no usable preview" in thumb["skipped"]
    assert len(cloud_stub.posts()) == 6

    # one history for the original and its export
    from_original = keyed.get("/api/ai/critics", query_string={"path": str(asked[0])}).get_json()
    from_export = keyed.get("/api/ai/critics", query_string={"path": str(export)}).get_json()
    review = from_original["reviews"][0]
    assert [r["id"] for r in from_export["reviews"]] == [review["id"]]
    fine = [u for u in review["comparison"]["uses"] if u["purpose"] == "fine_art"][0]
    assert "split" in fine["flags"] and fine["dissent"]["provider"] == "openai"

    argued = _wait(_post(keyed, "/api/ai/critics/argue", {"review_id": review["id"], "file": str(export),
                                                           "purpose": "fine_art"}).get_json()["job_id"])
    assert argued["status"] == "done"
    assert [c["status"] for c in argued["result"]["review"]["round2"][0]["critics"]] == ["ok", "ok", "ok"]

    got = _post(keyed, "/api/ai/critics/outcome", {"review_id": review["id"], "file": str(asked[0]),
                                                   "kind": "another_use", "on": True}).get_json()
    assert got["tally"] == {"reviews": 2, "changed_pick": 0, "new_edit": 0, "another_use": 1, "disagree": 0}

    assert {str(p): _sha(p) for p in every} == before                    # (no photo changed)
    kept = [os.path.join(d, f) for d, _, files in os.walk(tmp_path) for f in files if f.startswith("critics.json")]
    assert kept == [str(shoot / ".photoshell" / "critics.json")]         # (in the shoot only)
    assert not [f for d, _, files in os.walk(tmp_path) for f in files if f.endswith(".xmp")]
    data = json.loads((shoot / ".photoshell" / "critics.json").read_text())
    assert len(data["reviews"]) == 2 and all(r["prompt_version"] == "critics-1" for r in data["reviews"])
