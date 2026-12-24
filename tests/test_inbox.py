"""The AI inbox: Annotate's suggestions kept beside the photos until approved."""

import hashlib
import json
import os
import subprocess
import time

import pytest

import app as app_module
import inbox
import runs
from script_helpers import make_jpeg, needs_tools, read_tag, write_stub
from test_script_annotate import _install_ollama_stub
from test_undo import stubs  # noqa: F401  (fixture: ollama + curl stubs on PATH)

pytestmark = needs_tools("convert", "exiftool")

FULL = "processed/photos/exports/full"
# counts the model's calls; fails the OLLAMA_FAIL_CALL-th one
COUNTING_OLLAMA = r'''
n=$(( $(cat "$OLLAMA_COUNT" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$OLLAMA_COUNT"
[ -n "${OLLAMA_FAIL_CALL:-}" ] && [ "$n" -eq "$OLLAMA_FAIL_CALL" ] && exit 1
exec python3 "$(dirname "$0")/ollama_stub.py" "$@"
'''


@pytest.fixture
def counting(tmp_path, monkeypatch, stubs):  # noqa: F811
    write_stub(stubs, "ollama", COUNTING_OLLAMA)
    count = tmp_path / "ollama-count"
    monkeypatch.setenv("OLLAMA_COUNT", str(count))
    monkeypatch.setenv("OLLAMA_REPLY", "A misty field at dawn")
    return lambda: int(count.read_text()) if count.exists() else 0


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _wait(job_id):
    deadline = time.time() + 60
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            return job
        time.sleep(0.1)
    raise AssertionError("still running")


def _run(client, body):
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    return r.get_json(), job


def _md5(path):
    return hashlib.md5(open(path, "rb").read()).hexdigest()


def _inbox(client, path, **params):
    r = client.get("/api/inbox", query_string=dict(path=str(path), **params))
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_suggest_run_fills_the_inbox(client, tmp_path, counting):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg", {"IPTC:Caption-Abstract": "Old caption"})
    b = make_jpeg(photos / "b.jpg")
    before = (_md5(a), _md5(b))
    reply, job = _run(client, {"photo_dir": str(photos), "enable_annotate_desc": True, "desc_inbox": True,
                               "desc_model": "llava:7b"})
    assert (_md5(a), _md5(b)) == before and counting() == 2
    data = _inbox(client, photos)
    assert data["total"] == 2
    item = next(i for i in data["items"] if i["name"] == "a.jpg")
    cap = item["fields"]["caption"]
    assert cap["value"] == "A misty field at dawn" and cap["current"] == "Old caption" and cap["now"] == "Old caption"
    assert cap["changed_since"] is False and cap["model"] == "llava:7b" and item["missing"] is False
    listed = runs.list_runs(str(photos))
    assert listed[0]["steps"] == ["Annotate (Description) \u2192 inbox"] and not listed[0].get("has_changes")
    one = client.get("/api/inbox/photo", query_string={"path": str(b)}).get_json()["item"]
    assert one["fields"]["caption"]["current"] == ""


def test_inbox_changed_since(client, tmp_path):
    a = make_jpeg(tmp_path / "a.jpg", {"IPTC:Caption-Abstract": "Old", "IPTC:Keywords": ["x", "y"]})
    inbox.add(str(a), "caption", "New", "m", "1", "Old")
    inbox.add(str(a), "keywords", "x, y, z", "m", "1", "y, x")
    fields = _inbox(client, tmp_path)["items"][0]["fields"]
    assert fields["caption"]["changed_since"] is False and fields["keywords"]["changed_since"] is False
    assert fields["keywords"]["value"] == ["x", "y", "z"] and fields["keywords"]["current"] == ["y", "x"]
    from script_helpers import write_tags
    write_tags(a, {"IPTC:Caption-Abstract": "Edited by hand"})
    fields = _inbox(client, tmp_path)["items"][0]["fields"]
    assert fields["caption"]["changed_since"] is True and fields["caption"]["now"] == "Edited by hand"


def test_inbox_discard(client, tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    b = make_jpeg(tmp_path / "b.jpg")
    for p in (a, b):
        inbox.add(str(p), "caption", "C", "m", "1", "")
        inbox.add(str(p), "headline", "H", "m", "1", "")
    r = _post(client, "/api/inbox/discard", {"items": [{"path": str(a), "fields": ["caption"]}, {"path": str(b)}]})
    assert r.status_code == 200 and r.get_json()["discarded"] == 3
    assert set(inbox.for_photo(str(a))) == {"headline"} and inbox.for_photo(str(b)) == {}
    inbox.discard(str(a))
    assert not (tmp_path / ".photoshell" / "inbox.json").exists()
    assert _post(client, "/api/inbox/discard", {"items": "x"}).status_code == 400


def test_inbox_follows_renames(client, tmp_path, stubs):  # noqa: F811
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg", {"DateTimeOriginal": "2024:04:30 07:00:00", "Model": "X-T3"})
    inbox.add(str(a), "caption", "Suggested", "m", "1", "")
    _run(client, {"photo_dir": str(photos), "enable_geo_rename": True})
    (renamed,) = [p for p in os.listdir(photos) if p.endswith(".jpg")]
    assert renamed != "a.jpg"
    assert inbox.for_photo(str(photos / renamed))["caption"]["value"] == "Suggested"
    assert inbox.for_photo(str(a)) == {}
    run_id = runs.list_runs(str(photos))[0]["id"]
    u = _post(client, "/api/runs/%s/undo" % run_id, {"dir": str(photos)})
    assert _wait(u.get_json()["job_id"])["status"] == "done"
    assert inbox.for_photo(str(a))["caption"]["value"] == "Suggested"


@pytest.fixture
def shoot(tmp_path):
    root = tmp_path / "2026-10-10 Winterthur"
    (root / "originals" / "photo_cameras").mkdir(parents=True)
    for rel in (FULL + "/a.jpg", FULL + "/b.jpg", "processed/social/instagram/a.jpg",
                "processed/social/instagram/b.jpg", "processed/social/instagram/solo.jpg"):
        make_jpeg(root / rel)
    return root


def test_suggest_run_asks_once_per_full_export(client, shoot, counting):
    folders = [f["path"] for f in client.get("/api/photo_folders", query_string={"path": str(shoot)}).get_json()["folders"]]
    _run(client, {"photo_dir": str(shoot), "project_folders": folders, "enable_annotate_kw": True, "kw_inbox": True})
    assert counting() == 3                                  # a, b (full exports) and solo; not the copies
    names = sorted(i["folder"] + "/" + i["name"] for i in _inbox(client, shoot, recursive=1)["items"])
    assert names == [FULL + "/a.jpg", FULL + "/b.jpg", "processed/social/instagram/solo.jpg"]
    # a selection is acted on exactly: a copy selected on its own is asked about
    copy = str(shoot / "processed/social/instagram/a.jpg")
    insta = str(shoot / "processed/social/instagram")
    _run(client, {"photo_dir": insta, "files": {insta: [copy]}, "enable_annotate_kw": True, "kw_inbox": True})
    assert counting() == 4 and "keywords" in inbox.for_photo(copy)


def test_suggest_run_keeps_partial_results(client, tmp_path, counting, monkeypatch):
    photos = tmp_path / "photos"
    for n in ("a", "b", "c"):
        make_jpeg(photos / ("%s.jpg" % n))
    monkeypatch.setenv("OLLAMA_FAIL_CALL", "2")
    reply, job = _run(client, {"photo_dir": str(photos), "enable_annotate_hl": True, "hl_inbox": True})
    assert job.get("warnings")
    assert sorted(i["name"] for i in _inbox(client, photos)["items"]) == ["a.jpg", "c.jpg"]


def test_inbox_listing_covers_subfolders_without_originals(client, shoot):
    orig = shoot / "originals" / "photo_cameras" / "DSC_1.JPG"
    make_jpeg(orig)
    inbox.add(str(orig), "caption", "x", "m", "1", "")
    inbox.add(str(shoot / FULL / "a.jpg"), "caption", "y", "m", "1", "")
    gone = shoot / FULL / "gone.jpg"
    inbox.add(str(gone), "headline", "z", "m", "1", "")
    items = _inbox(client, shoot, recursive=1)["items"]
    assert sorted((i["name"], i["missing"]) for i in items) == [("a.jpg", False), ("gone.jpg", True)]
    items = _inbox(client, shoot, recursive=1, originals=1)["items"]
    assert "DSC_1.JPG" in [i["name"] for i in items]
    assert [i["name"] for i in _inbox(client, shoot / FULL)["items"]] == ["a.jpg", "gone.jpg"]
    assert _inbox(client, shoot)["total"] == 0                # not recursive: the shoot's own level


def test_discard_keeps_suggestions_that_were_not_written(client, tmp_path):
    # an approval that partly failed (a photo open elsewhere) must not drop what it didn't write
    a = make_jpeg(tmp_path / "a.jpg", {"IPTC:Caption-Abstract": "Written", "IPTC:Keywords": ["x", "y"]})
    b = make_jpeg(tmp_path / "b.jpg", {"IPTC:Caption-Abstract": "Old"})
    for p in (a, b):
        inbox.add(str(p), "caption", "Written", "m", "1", "")
        inbox.add(str(p), "keywords", "x, y", "m", "1", "")
    r = _post(client, "/api/inbox/discard", {"items": [
        {"path": str(a), "fields": ["caption", "keywords"], "written": {"caption": "Written", "keywords": ["y", "x"]}},
        {"path": str(b), "fields": ["caption", "keywords"], "written": {"caption": "Written", "keywords": ["x", "y"]}}]})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["discarded"] == 2 and r.get_json()["kept"] == 2
    assert inbox.for_photo(str(a)) == {} and set(inbox.for_photo(str(b))) == {"caption", "keywords"}


def test_suggest_exclude_list_is_removed(client, shoot, counting):
    import glob
    import tempfile
    pattern = os.path.join(tempfile.gettempdir(), "photoshell-files-*.txt")
    before = set(glob.glob(pattern))
    _run(client, {"photo_dir": str(shoot), "enable_annotate_kw": True, "kw_inbox": True, "kw_recursive": True})
    assert counting() == 3                                  # the copies were left out (the list was used)
    assert set(glob.glob(pattern)) - before == set()


def test_approval_skips_fields_changed_since_the_page_looked(client, tmp_path):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg", {"IPTC:Caption-Abstract": "Old caption", "IPTC:Headline": "Old headline"})
    inbox.add(str(a), "caption", "Suggested caption", current="Old caption")
    inbox.add(str(a), "headline", "Suggested headline", current="Old headline")
    item = _inbox(client, photos)["items"][0]
    expect = {f: item["fields"][f]["now"] for f in ("caption", "headline")}
    # someone edits the caption after the page loaded the inbox
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-IPTC:Caption-Abstract=Hand edit", str(a)], check=True)
    body = {"enable_edit_metadata": True, "photo_dir": str(photos),
            "edit_values": [{"file": str(a), "fields": {"caption": "Suggested caption", "headline": "Suggested headline"},
                             "expect": expect}]}
    reply, job = _run(client, body)
    assert reply["changed_since"] == [{"file": str(a), "fields": ["caption"]}]
    assert read_tag(a, "IPTC:Caption-Abstract") == "Hand edit"
    assert read_tag(a, "IPTC:Headline") == "Suggested headline"
    # nothing left to write: no run at all
    body["edit_values"][0]["fields"] = {"caption": "Suggested caption"}
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["job_id"] is None and r.get_json()["changed_since"] == [{"file": str(a), "fields": ["caption"]}]
    assert "caption" in inbox.for_photo(str(a))           # the suggestion stays in the inbox
    bad = dict(body, edit_values=[{"file": str(a), "fields": {"caption": "x"}, "expect": ["caption"]}])
    assert _post(client, "/api/run", bad).status_code == 400
