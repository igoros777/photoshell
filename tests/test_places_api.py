"""Settings › Places: download the offline places (a job), see their state, remove them, pick the source."""

import json
import os
import time

import app as app_module
from test_geonames import make_source


def _wait(job_id, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app_module.job_manager.get(job_id)
        if job["status"] != "running" and not job.get("active"):
            return job
        time.sleep(0.1)
    raise AssertionError("job %s still running" % job_id)


def _places(client):
    r = client.get("/api/places")
    assert r.status_code == 200
    return r.get_json()


def _download(client, tmp_path, monkeypatch):
    monkeypatch.setenv("PHOTOSHELL_GEONAMES_URL", make_source(tmp_path / "src"))
    r = client.post("/api/places/download")
    assert r.status_code == 200, r.get_json()
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "done", app_module.job_manager.log_text(job["id"])
    return job


def test_places_download_job(client, tmp_path, monkeypatch):
    monkeypatch.delenv("GEOCODIO_API_KEY", raising=False)
    info = _places(client)
    assert info["installed"] is False and info["count"] is None and info["mode"] == "auto"
    assert info["key"] is False and info["places_source"] == ""
    job = _download(client, tmp_path, monkeypatch)
    assert job["kind"] == "places"
    info = _places(client)
    assert info["installed"] is True and info["count"] == 9 and info["date"] and info["source"].startswith("file://")
    assert info["places_source"] == "offline places"
    assert os.path.isfile(tmp_path / "photoshell-data" / "geonames" / "places.tsv")
    # one download at a time
    monkeypatch.setenv("PHOTOSHELL_GEONAMES_URL", "file://" + str(tmp_path / "src"))
    busy = app_module.job_manager.create("places", ["Download offline places"])
    try:
        assert client.post("/api/places/download").status_code == 409
        assert client.delete("/api/places").status_code == 409
    finally:
        app_module.job_manager.finish(busy, "done")


def test_places_download_failure_keeps_the_old_table(client, tmp_path, monkeypatch):
    _download(client, tmp_path, monkeypatch)
    monkeypatch.setenv("PHOTOSHELL_GEONAMES_URL", "file:///no/such/mirror")
    r = client.post("/api/places/download")
    job = _wait(r.get_json()["job_id"])
    assert job["status"] == "failed"
    assert _places(client)["installed"] is True and _places(client)["count"] == 9


def test_places_remove(client, tmp_path, monkeypatch):
    _download(client, tmp_path, monkeypatch)
    r = client.delete("/api/places")
    assert r.status_code == 200 and r.get_json()["installed"] is False
    assert not os.path.exists(tmp_path / "photoshell-data" / "geonames")
    assert client.delete("/api/places").status_code == 200           # nothing to remove: fine


def test_places_mode_saved(client, tmp_path, monkeypatch):
    monkeypatch.setenv("GEOCODIO_API_KEY", "k")
    _download(client, tmp_path, monkeypatch)
    assert _places(client)["places_source"] == "Geocod.io, offline as a fallback"
    r = client.post("/api/user_settings", data=json.dumps({"places": "offline"}), content_type="application/json")
    assert r.status_code == 200
    info = _places(client)
    assert info["mode"] == "offline" and info["places_source"] == "offline places" and info["key"] is True
