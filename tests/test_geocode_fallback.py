"""The geo steps fall back to the offline places: no key, no network, no
Geocod.io answer (outside the US and Canada); a foreign query goes offline first."""

import json
import os
import shutil

import pytest

from script_helpers import make_jpeg, needs_tools, read_tag, run_script, write_stub
from test_common_lib import run_probe
from test_geonames import geonames, make_source

pytestmark = needs_tools("convert", "exiftool", "jq", "python3")

CURL = 'echo "$*" >> "$CURL_LOG"; printf "%s" "$CURL_REPLY"'
KS = json.dumps({"results": [{"location": {"lat": 39.23362, "lng": -99.43426}, "accuracy_type": "place",
                              "formatted_address": "Zurich, KS 67663"}]})
NONE = json.dumps({"results": []})


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """Offline places in the test's data folder, a curl stub that logs its calls."""
    data = tmp_path / "photoshell-data"
    proc = geonames("download", data / "geonames", env={"PHOTOSHELL_GEONAMES_URL": make_source(tmp_path / "src")})
    assert proc.returncode == 0, proc.stderr
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "curl", CURL)
    log = tmp_path / "curl.log"
    env = {"PHOTOSHELL_DATA_DIR": str(data), "CURL_LOG": str(log),
           "PATH": "%s:%s" % (bin_dir, os.environ["PATH"])}
    monkeypatch.delenv("GEOCODIO_API_KEY", raising=False)

    def calls():
        return log.read_text().splitlines() if log.exists() else []
    return env, calls, bin_dir


def _cache(tmp_path):
    folder = tmp_path / "photoshell-cache"
    return "".join(p.read_text() for p in folder.glob("geocode-*.tsv")) if folder.exists() else ""


def test_reverse_without_a_key_uses_offline(tmp_path, setup):
    env, calls, _ = setup
    proc = run_probe(tmp_path, 'ps_geocode_reverse 38.78 -75.15', env=env)
    assert proc.returncode == 0 and proc.stdout.strip() == "Lewes, DE, USA", proc.stderr
    assert calls() == [] and "Lewes" not in _cache(tmp_path)
    # nothing near, no key: "nothing there"
    assert run_probe(tmp_path, 'ps_geocode_reverse 30 -40', env=env).returncode == 1
    # no key and no offline places: "no key" as before
    bare = dict(env, PHOTOSHELL_DATA_DIR=str(tmp_path / "empty"))
    assert run_probe(tmp_path, 'ps_geocode_reverse 38.78 -75.15', env=bare).returncode == 3


def test_reverse_falls_back_when_geocodio_finds_nothing(tmp_path, setup):
    env, calls, _ = setup
    env = dict(env, GEOCODIO_API_KEY="k", CURL_REPLY=NONE)
    proc = run_probe(tmp_path, 'ps_geocode_reverse 47.37 8.54', env=env)
    assert proc.returncode == 0 and proc.stdout.strip() == "Zürich, Zürich, Switzerland", proc.stderr
    assert calls()                                                  # Geocod.io was asked first
    assert "Zürich" not in _cache(tmp_path)                         # offline answers aren't cached
    # the request failed (no network): offline too
    down = dict(env, CURL_REPLY="")
    write_stub(setup[2], "curl", 'echo "$*" >> "$CURL_LOG"; exit 7')
    assert run_probe(tmp_path, 'ps_geocode_reverse 38.78 -75.15', env=down).stdout.strip() == "Lewes, DE, USA"
    # offline only: Geocod.io is never asked
    before = len(calls())
    only = dict(env, PHOTOSHELL_PLACES="offline")
    assert run_probe(tmp_path, 'ps_geocode_reverse 38.78 -75.15', env=only).stdout.strip() == "Lewes, DE, USA"
    assert len(calls()) == before


def test_forward_order(tmp_path, setup):
    env, calls, _ = setup
    env = dict(env, GEOCODIO_API_KEY="k", CURL_REPLY=KS)
    proc = run_probe(tmp_path, 'ps_geocode_forward "Zurich"', env=env)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.splitlines() == ["39.23362 -99.43426 place", "Zurich, KS 67663 (Geocod.io)"]
    assert len(calls()) == 1
    proc = run_probe(tmp_path, 'ps_geocode_forward "Zurich, Switzerland"', env=env)
    assert proc.stdout.splitlines() == ["47.36667 8.55 city", "Zürich, Zürich, Switzerland (offline places)"]
    assert len(calls()) == 1                                         # not asked
    only = dict(env, PHOTOSHELL_PLACES="offline")
    proc = run_probe(tmp_path, 'ps_geocode_forward "Lewes, DE"', env=only)
    assert proc.stdout.splitlines()[0] == "38.7745 -75.1393 city" and len(calls()) == 1
    assert run_probe(tmp_path, 'ps_geocode_forward "Atlantis"', env=only).returncode == 1
    # a cached Geocod.io answer from before 2.3 (no address) still reads
    cache = tmp_path / "photoshell-cache" / "geocode-forward.tsv"
    cache.write_text("old place\t40.1 -75.2 place\t%d\n" % 2000000000)
    assert run_probe(tmp_path, 'ps_geocode_forward "Old Place"', env=env).stdout.splitlines() == ["40.1 -75.2 place"]
    # the Set GPS step names the place it found, and where from
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg", {"Model": "X-T3"})
    proc = run_script("gps_set_location.sh", ["-l", "Zurich, Switzerland"], cwd=photos, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Zürich, Zürich, Switzerland (offline places)" in proc.stdout
    assert abs(float(read_tag(jpg, "GPSLatitude", numeric=True)) - 47.36667) < 1e-5
    assert len(calls()) == 1


def test_geo_rename_names_by_offline_place(tmp_path, setup):
    env, calls, _ = setup
    photos = tmp_path / "photos"
    make_jpeg(photos / "DSCF0001.jpg", {"DateTimeOriginal": "2024:04:30 07:00:00", "Model": "X-T3",
                                        "GPSLatitude": "38.78", "GPSLatitudeRef": "N", "GPSLongitude": "75.15",
                                        "GPSLongitudeRef": "W"})
    proc = run_script("geo_rename_photos.sh", [], cwd=photos, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    names = sorted(p.name for p in photos.rglob("*.jpg"))
    assert len(names) == 1 and "lewes" in names[0], names
    assert calls() == []


def test_env_check_reports_offline_places(client, tmp_path, monkeypatch):
    monkeypatch.delenv("GEOCODIO_API_KEY", raising=False)
    assert client.get("/api/env_check").get_json() == {"geocodio_api_key": False, "offline_places": False,
                                                       "places_source": ""}
    data = tmp_path / "photoshell-data" / "geonames"
    assert geonames("download", data, env={"PHOTOSHELL_GEONAMES_URL": make_source(tmp_path / "src")}).returncode == 0
    got = client.get("/api/env_check").get_json()
    assert got["offline_places"] is True and got["places_source"] == "offline places"
    monkeypatch.setenv("GEOCODIO_API_KEY", "k")
    assert client.get("/api/env_check").get_json()["places_source"] == "Geocod.io, offline as a fallback"
    client.post("/api/user_settings", data=json.dumps({"places": "offline"}), content_type="application/json")
    assert client.get("/api/env_check").get_json()["places_source"] == "offline places"
    shutil.rmtree(data)
    client.post("/api/user_settings", data=json.dumps({"places": "auto"}), content_type="application/json")
    assert client.get("/api/env_check").get_json()["places_source"] == "Geocod.io"


def test_reverse_keeps_request_failed_when_offline_has_nothing(tmp_path, setup):
    env, calls, bin_dir = setup
    write_stub(bin_dir, "curl", 'echo "$*" >> "$CURL_LOG"; exit 7')          # no network
    env = dict(env, GEOCODIO_API_KEY="k")
    assert run_probe(tmp_path, 'ps_geocode_reverse 30 -40', env=env).returncode == 2   # the open Atlantic
    photos = tmp_path / "photos"
    make_jpeg(photos / "DSCF0001.jpg", {"DateTimeOriginal": "2024:04:30 07:00:00", "Model": "X-T3",
                                        "GPSLatitude": "30", "GPSLatitudeRef": "N", "GPSLongitude": "40",
                                        "GPSLongitudeRef": "W"})
    proc = run_script("geo_rename_photos.sh", [], cwd=photos, env=env)
    assert proc.returncode == 3 and "geocoding failed" in proc.stdout, proc.stdout + proc.stderr
    assert sorted(p.name for p in photos.glob("*.jpg")) == ["DSCF0001.jpg"]
