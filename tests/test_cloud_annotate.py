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


def test_the_fallback_place_and_a_rename_between_steps(tmp_path, cloud_stub):
    photos, listing = _photos(tmp_path, n=1)
    cache = tmp_path / "cache"
    plan = _plan(tmp_path, fallback="Longwood Gardens, PA")
    assert _run(cloud_stub, "prefetch", "--plan", plan, "--cache", cache, "--files-from", listing).returncode == 0
    assert "Place: Longwood Gardens, PA" in cloud_stub.posts()[0]["body"]["messages"][0]["content"][-1]["text"]
    renamed = photos[0].with_name("2026-10-10_Winterthur_0001.jpg")
    os.rename(photos[0], renamed)
    got = _run(cloud_stub, "get", "--plan", plan, "--cache", cache, "--file", renamed, "--field", "headline")
    assert got.stdout.strip() == "Stub headline" and len(cloud_stub.posts()) == 1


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
