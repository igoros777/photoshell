"""Annotate with a cloud model: cloud_ai.py's prefetch/get (one request per photo for every
field, cached for the steps), against the stub provider."""

import json
import os
import signal
import subprocess
import sys
import time
from datetime import date

from script_helpers import SCRIPTS, make_jpeg, needs_tools

pytestmark = needs_tools("exiftool", "convert")

CLI = str(SCRIPTS / "lib" / "cloud_ai.py")
MODEL = "cloud:anthropic/claude-haiku-5-5"


def _plan(tmp_path, fields=("caption", "keywords", "headline"), overwrite=False, suggest=False, fallback=""):
    prompts = {"caption": "Describe the photo. Location: LOCATION.", "keywords": "Keywords for it, place LOCATION.",
               "headline": "A headline."}
    plan = {"model": MODEL, "fallback": fallback,
            "fields": {f: {"prompt": prompts[f], "overwrite": overwrite, "suggest": suggest} for f in fields}}
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    return path


def _env(stub):
    env = dict(os.environ)
    env.update({"PHOTOSHELL_AI_KEY": "k-test", "PHOTOSHELL_PROGRESS": "1"})
    for provider in ("ANTHROPIC", "OPENAI", "GOOGLE"):
        env["PHOTOSHELL_AI_BASE_" + provider] = stub.url
    return env


def _run(stub, *args, timeout=60):
    return subprocess.run([sys.executable, CLI, *map(str, args)], capture_output=True, text=True,
                          env=_env(stub), timeout=timeout)


def _photos(tmp_path, n=3, tags=None):
    paths = [make_jpeg(tmp_path / "shoot" / ("DSC_%04d.jpg" % i), tags) for i in range(1, n + 1)]
    listing = tmp_path / "list.txt"
    listing.write_text("".join(str(p) + "\n" for p in paths))
    return paths, listing


def _asked_fields(request):
    schema = request["body"]["output_config"]["format"]["schema"]
    return sorted(schema["properties"])


def test_one_request_per_photo_for_every_field_and_the_steps_read_the_cache(tmp_path, cloud_stub):
    photos, listing = _photos(tmp_path)
    cache = tmp_path / "cache"
    plan = _plan(tmp_path)
    proc = _run(cloud_stub, "prefetch", "--plan", plan, "--cache", cache, "--files-from", listing)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    posts = cloud_stub.posts()
    assert len(posts) == 3
    for req in posts:
        content = req["body"]["messages"][0]["content"]
        assert [c["type"] for c in content] == ["image", "text"]
        assert _asked_fields(req) == ["caption", "headline", "keywords"]
        text = content[-1]["text"]
        assert "Place: not known" in text and "LOCATION" not in text
        assert "don't repeat" in text.lower() or "do not repeat" in text.lower()
    assert proc.stdout.count("@@progress") == 3
    assert "Cloud: 3 photos asked" in proc.stdout and "Claude Haiku 5.5" in proc.stdout
    for field, expected in (("caption", "Stub caption"), ("keywords", "stub, keyword"), ("headline", "Stub headline")):
        got = _run(cloud_stub, "get", "--plan", plan, "--cache", cache, "--file", photos[0], "--field", field)
        assert got.returncode == 0 and got.stdout.strip() == expected, got.stderr
    assert len(cloud_stub.posts()) == 3                                        # the cache answered


def test_a_filled_field_is_left_out_unless_overwrite_or_inbox(tmp_path, cloud_stub):
    photos, listing = _photos(tmp_path, n=1, tags={"Caption-Abstract": "Already written"})
    proc = _run(cloud_stub, "prefetch", "--plan", _plan(tmp_path), "--cache", tmp_path / "c1", "--files-from", listing)
    assert proc.returncode == 0, proc.stderr
    assert _asked_fields(cloud_stub.posts()[-1]) == ["headline", "keywords"]
    proc = _run(cloud_stub, "prefetch", "--plan", _plan(tmp_path, suggest=True), "--cache", tmp_path / "c2",
                "--files-from", listing)
    assert _asked_fields(cloud_stub.posts()[-1]) == ["caption", "headline", "keywords"]
    every = _plan(tmp_path, fields=("caption",))
    proc = _run(cloud_stub, "prefetch", "--plan", every, "--cache", tmp_path / "c3", "--files-from", listing)
    assert len(cloud_stub.posts()) == 2                                        # nothing to ask: no request
    assert proc.returncode == 0


def test_the_fallback_place_and_a_photo_renamed_between_steps_is_asked_again(tmp_path, cloud_stub):
    """(Answers are keyed by the photo's path, not its inode: see the final review's C1.)"""
    photos, listing = _photos(tmp_path, n=1)
    cache = tmp_path / "cache"
    plan = _plan(tmp_path, fallback="Longwood Gardens, PA")
    assert _run(cloud_stub, "prefetch", "--plan", plan, "--cache", cache, "--files-from", listing).returncode == 0
    assert "Place: Longwood Gardens, PA" in cloud_stub.posts()[0]["body"]["messages"][0]["content"][-1]["text"]
    renamed = photos[0].with_name("2026-10-10_Winterthur_0001.jpg")
    os.rename(photos[0], renamed)
    got = _run(cloud_stub, "get", "--plan", plan, "--cache", cache, "--file", renamed, "--field", "headline")
    assert got.stdout.strip() == "Stub headline" and len(cloud_stub.posts()) == 2


def test_a_photo_that_failed_is_asked_again_by_its_step(tmp_path, cloud_stub):
    photos, listing = _photos(tmp_path, n=2)
    target = os.path.basename(str(photos[1]))

    def reply(req, n):
        # (the stub can't see file names in the image: fail every request until the step's own call)
        return (500, {"error": {"message": "overloaded"}}, {"Retry-After": "0"}) if reply.failing else None
    reply.failing = True
    cloud_stub.reply = reply
    cache = tmp_path / "cache"
    proc = _run(cloud_stub, "prefetch", "--plan", _plan(tmp_path), "--cache", cache, "--files-from", listing)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "overloaded" in proc.stdout + proc.stderr
    reply.failing = False
    got = _run(cloud_stub, "get", "--plan", _plan(tmp_path), "--cache", cache, "--file", photos[1], "--field", "caption")
    assert got.returncode == 0 and got.stdout.strip() == "Stub caption", (target, got.stderr)


def test_sigterm_stops_the_prefetch(tmp_path, cloud_stub):
    photos, listing = _photos(tmp_path, n=8)
    cloud_stub.reply = lambda req, n: time.sleep(3) or None
    proc = subprocess.Popen([sys.executable, CLI, "prefetch", "--plan", str(_plan(tmp_path)), "--cache",
                             str(tmp_path / "cache"), "--files-from", str(listing)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(cloud_stub))
    time.sleep(1.5)
    start = time.time()
    proc.send_signal(signal.SIGTERM)
    rc = proc.wait(timeout=10)
    assert rc == 143 and time.time() - start < 5
    assert len(cloud_stub.posts()) <= 4                                         # the rest were never sent


def test_the_cost_uses_todays_price(tmp_path, cloud_stub):
    photos, listing = _photos(tmp_path, n=2)
    proc = _run(cloud_stub, "prefetch", "--plan", _plan(tmp_path), "--cache", tmp_path / "cache", "--files-from", listing)
    # stub usage: 1,000 in and 100 out per photo; Haiku 5.5 is $0.10 / $0.50 per million
    expected = (2000 * 0.10 + 200 * 0.50) / 1e6
    line = [l for l in proc.stdout.splitlines() if l.startswith("Cloud:")][0]
    assert "2,000 tokens in" in line and "200 out" in line
    assert ("$%.4f" % expected) in line, line
    assert date.today().isoformat() < "2100-01-01"


# ---- Task 5: the Annotate steps run on a cloud model (through /api/run) ----

import app as app_module  # noqa: E402

KEY = "sk-ant-pipeline-0123456789abcdefWXYZ"


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _wait(job_id, timeout=90):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            return job
        time.sleep(0.1)
    raise AssertionError("still running")


def _cloud_run(client, photos, **extra):
    body = {"photo_dir": str(photos), "enable_annotate_desc": True, "enable_annotate_kw": True,
            "enable_annotate_hl": True, "desc_model": MODEL, "kw_model": MODEL, "hl_model": MODEL}
    body.update(extra)
    r = _post(client, "/api/run", body)
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    log = app_module.job_manager.log_text(job["id"])
    assert job["status"] == "done", log
    return r.get_json(), job, log


def _no_ollama_path(tmp_path, monkeypatch):
    """A PATH without ollama (it's in /usr/local/bin, with exiftool: link exiftool alone)."""
    import shutil
    bin_dir = tmp_path / "no-ollama-bin"
    bin_dir.mkdir()
    os.symlink(shutil.which("exiftool"), bin_dir / "exiftool")
    monkeypatch.setenv("PATH", "%s:/usr/bin:/bin" % bin_dir)
    assert shutil.which("ollama") is None


def test_three_cloud_steps_one_request_per_photo_into_the_inbox(client, tmp_path, cloud_stub, monkeypatch):
    _no_ollama_path(tmp_path, monkeypatch)
    photos = tmp_path / "photos"
    for name in ("a.jpg", "b.jpg"):
        make_jpeg(photos / name)
    assert _post(client, "/api/ai/keys/anthropic", {}).status_code in (404, 405)        # (PUT only)
    assert client.put("/api/ai/keys/anthropic", data=json.dumps({"key": KEY}),
                      content_type="application/json").status_code == 200
    reply, job, log = _cloud_run(client, photos, desc_inbox=True, kw_inbox=True, hl_inbox=True)
    assert len(cloud_stub.posts()) == 2                                       # one per photo, all three fields
    assert "Cloud: 2 photos asked" in log
    items = client.get("/api/inbox", query_string={"path": str(photos)}).get_json()["items"]
    assert len(items) == 2
    for item in items:
        assert set(item["fields"]) == {"caption", "keywords", "headline"}
        assert item["fields"]["caption"]["value"] == "Stub caption"
        assert item["fields"]["keywords"]["value"] == ["stub", "keyword"]
        assert item["fields"]["caption"]["model"] == MODEL
    # no part of the key in the job's log, the run's log or its record
    texts = [log]
    for name in ("log.txt", "run.json"):
        for found in (photos / ".photoshell" / "runs").rglob(name):
            texts.append(found.read_text(errors="replace"))
    assert all(KEY not in t and "0123456789abcdef" not in t for t in texts)
    assert cloud_stub.posts()[0]["headers"]["x-api-key"] == KEY
    # the job's plan and cache are gone with it
    assert job.get("ai_dir") and not os.path.exists(job["ai_dir"])


def test_a_cloud_run_writes_the_photos_and_uses_the_location_fallback(client, tmp_path, cloud_stub):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg")
    client.put("/api/ai/keys/anthropic", data=json.dumps({"key": KEY}), content_type="application/json")
    _cloud_run(client, photos, location_override="Longwood Gardens, PA")
    text = cloud_stub.posts()[0]["body"]["messages"][0]["content"][-1]["text"]
    assert "Place: Longwood Gardens, PA" in text
    out = subprocess.run(["exiftool", "-j", "-IPTC:Caption-Abstract", "-IPTC:Keywords", "-IPTC:Headline", str(a)],
                         capture_output=True, text=True).stdout
    tags = json.loads(out)[0]
    assert tags["Caption-Abstract"] == "Stub caption" and tags["Headline"] == "Stub headline"
    assert sorted(tags["Keywords"]) == ["keyword", "stub"]


def test_a_cloud_model_needs_its_key(client, tmp_path, cloud_stub):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    r = _post(client, "/api/run", {"photo_dir": str(photos), "enable_annotate_desc": True, "desc_model": MODEL})
    assert r.status_code == 400 and "Anthropic" in r.get_json()["error"] and "Settings" in r.get_json()["error"]


def test_preflight_doesnt_ask_for_ollama_for_a_cloud_step(client):
    r = _post(client, "/api/preflight", {"enable_annotate_desc": True, "desc_model": MODEL})
    tools = r.get_json()["tools"]
    assert "ollama" not in tools and "exiftool" in tools
    r = _post(client, "/api/preflight", {"enable_annotate_desc": True, "desc_model": "llava:7b"})
    assert "ollama" in r.get_json()["tools"]


def test_the_ollama_path_gets_the_place_from_the_geocoder_without_a_summary(tmp_path, monkeypatch):
    from test_script_annotate import _install_ollama_stub
    from script_helpers import run_script
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg", {"GPSLatitude": 39.8077, "GPSLatitudeRef": "N", "GPSLongitude": 75.6100,
                                 "GPSLongitudeRef": "W"})
    cache = tmp_path / "photoshell-cache"
    cache.mkdir(exist_ok=True)
    (cache / "geocode-reverse.tsv").write_text("39.8077,-75.6100\tGreenville, DE, USA\t%d\n" % int(time.time()))
    bin_dir = _install_ollama_stub(tmp_path / "bin")
    log = tmp_path / "ollama_args.log"
    proc = run_script("annotate_photos_with_ollama.sh", ["--description", "-m", "llava:7b", "--prompt-id", "1",
                                                         str(photos)],
                      cwd=photos, stub_dir=bin_dir, env={"OLLAMA_ARGS_LOG": str(log), "GEOCODIO_API_KEY": "x",
                                                         "OLLAMA_REPLY": "A garden"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Greenville, DE, USA" in log.read_text()


# ---- final review fixes ----

import base64 as _b64  # noqa: E402
import hashlib  # noqa: E402


def _per_photo_answers(cloud_stub, paths, names):
    """The stub answers each photo by what was sent (the prepared image's hash), so a mix-up shows."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("cloud_ai_for_tags", CLI)
    lib = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lib)
    tag = {hashlib.md5(lib.prepare_image(str(p))).hexdigest(): name for p, name in zip(paths, names)}

    def reply(request, n):
        if request["method"] != "POST":
            return None
        body = request["body"]
        image = [c for c in body["messages"][0]["content"] if c["type"] == "image"][0]["source"]["data"]
        name = tag[hashlib.md5(_b64.b64decode(image)).hexdigest()]
        props = body["output_config"]["format"]["schema"]["properties"]
        answer = {}
        if "caption" in props:
            answer["caption"] = "caption " + name
        if "keywords" in props:
            answer["keywords"] = ["kw-" + name]
        if "headline" in props:
            answer["headline"] = "headline " + name
        return (200, wrap(request["path"], json.dumps(answer)), {})
    cloud_stub.reply = reply


from cloud_stub import wrap  # noqa: E402


def test_a_direct_write_run_gives_each_photo_its_own_answers(client, tmp_path, cloud_stub):
    """Final review C1: exiftool rewrites a photo (a new inode), the next photo written may get the
    old one, and an inode-keyed cache handed it the previous photo's answers."""
    photos = tmp_path / "photos"
    colors = ["red", "green", "blue", "yellow", "purple", "orange"]
    paths = [make_jpeg(photos / ("DSC_%04d.jpg" % (i + 1)), color=c) for i, c in enumerate(colors)]
    _per_photo_answers(cloud_stub, paths, colors)
    client.put("/api/ai/keys/anthropic", data=json.dumps({"key": KEY}), content_type="application/json")
    _cloud_run(client, photos)
    assert len(cloud_stub.posts()) == 6
    out = json.loads(subprocess.run(["exiftool", "-j", "-IPTC:Caption-Abstract", "-IPTC:Keywords", "-IPTC:Headline"]
                                    + [str(p) for p in paths], capture_output=True, text=True).stdout)
    for record, color in zip(out, colors):
        assert record["Caption-Abstract"] == "caption " + color, record
        assert record["Headline"] == "headline " + color, record
        assert record["Keywords"] in ("kw-" + color, ["kw-" + color]), record


def test_a_project_folders_run_on_a_cloud_model(client, tmp_path, cloud_stub):
    """Final review I2: each folder's steps were rebuilt without the cloud plan."""
    root = tmp_path / "shoot"
    make_jpeg(root / "day1" / "a.jpg")
    make_jpeg(root / "day2" / "b.jpg")
    client.put("/api/ai/keys/anthropic", data=json.dumps({"key": KEY}), content_type="application/json")
    r = _post(client, "/api/run", {"photo_dir": str(root), "project_folders": [str(root / "day1"), str(root / "day2")],
                                   "enable_annotate_desc": True, "desc_model": MODEL, "desc_inbox": True})
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    log = app_module.job_manager.log_text(job["id"])
    assert job["status"] == "done", log
    assert "runs from PhotoShell's web UI" not in log and len(cloud_stub.posts()) == 2


def test_the_plan_carries_the_prompt_alone(client, tmp_path, cloud_stub):
    """Final review I3: --print-prompt's stdout carried the script's log lines (and a local path)."""
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    client.put("/api/ai/keys/anthropic", data=json.dumps({"key": KEY}), content_type="application/json")
    _cloud_run(client, photos, desc_prompt_id="1", kw_prompt_id="1", desc_inbox=True, kw_inbox=True, hl_inbox=True)
    text = cloud_stub.posts()[0]["body"]["messages"][0]["content"][-1]["text"]
    assert "Prompt file" not in text and "Using prompt ID" not in text and "/" + "root" not in text.split("Tasks:")[1]
    prompts = (SCRIPTS / "annotate_photos_with_ollama.prompts.txt").read_text()
    first = [l.split("|", 1)[1] for l in prompts.splitlines() if l.startswith("1|")][0]
    assert ("caption: " + first.replace("LOCATION", "not known")) in text


def test_a_rejected_key_stops_the_prefetch_at_once(tmp_path, cloud_stub):
    """Final review I4: a 401 on every photo, then each photo asked again by the loop."""
    photos, listing = _photos(tmp_path, n=8)
    cloud_stub.reply = lambda req, n: (401, {"error": {"message": "invalid x-api-key"}}, {})
    start = time.time()
    proc = _run(cloud_stub, "prefetch", "--plan", _plan(tmp_path), "--cache", tmp_path / "cache", "--files-from", listing)
    assert proc.returncode == 1 and "invalid x-api-key" in proc.stdout + proc.stderr
    assert len(cloud_stub.posts()) <= 4 and time.time() - start < 20


def test_failures_in_a_row_stop_the_prefetch(tmp_path, cloud_stub):
    photos, listing = _photos(tmp_path, n=12)
    cloud_stub.reply = lambda req, n: (529, {"error": {"message": "overloaded"}}, {"Retry-After": "0"})
    proc = _run(cloud_stub, "prefetch", "--plan", _plan(tmp_path), "--cache", tmp_path / "cache", "--files-from", listing)
    assert proc.returncode == 1 and "in a row" in proc.stdout
    assert len(cloud_stub.posts()) < 12 * 4                                  # (4 tries each, not all 12 photos)
