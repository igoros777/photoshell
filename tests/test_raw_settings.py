"""Protect RAW originals: the setting, the first start and the shoots' switches (2.6.0)."""

import json
import os

import user_settings


def _data(tmp_path):
    return tmp_path / "photoshell-data"


def test_a_new_installation_starts_protected(tmp_path):
    assert not _data(tmp_path).exists()
    user_settings.first_start()
    settings = user_settings.load()
    assert settings["raw_protect"] is True and settings["raw_protect_notice"] is False


def test_an_existing_installation_keeps_its_behaviour_and_gets_the_notice(tmp_path):
    (_data(tmp_path) / "geonames").mkdir(parents=True)
    (_data(tmp_path) / "ai-keys.enc").write_bytes(b"x")
    user_settings.first_start()
    settings = user_settings.load()
    assert settings["raw_protect"] is False and settings["raw_protect_notice"] is True
    user_settings.save({"raw_protect": True, "raw_protect_notice": False})
    user_settings.first_start()                                         # a later start changes nothing
    assert user_settings.load()["raw_protect"] is True


def test_the_steps_get_the_setting(tmp_path, monkeypatch):
    monkeypatch.delenv("PHOTOSHELL_RAW_PROTECT", raising=False)
    assert "PHOTOSHELL_RAW_PROTECT" not in user_settings.script_env()      # (not set: the scripts decide)
    user_settings.save({"raw_protect": True})
    assert user_settings.script_env()["PHOTOSHELL_RAW_PROTECT"] == "1"
    user_settings.save({"raw_protect": False})
    assert user_settings.script_env()["PHOTOSHELL_RAW_PROTECT"] == "0"


def test_the_setting_through_the_api(client):
    r = client.post("/api/user_settings", data=json.dumps({"raw_protect": True}), content_type="application/json")
    assert r.status_code == 200 and r.get_json()["raw_protect"] is True
    r = client.post("/api/user_settings", data=json.dumps({"raw_protect": "yes"}), content_type="application/json")
    assert r.status_code == 400


def test_a_shoots_switches(client, tmp_path):
    shoot = tmp_path / "2019 Old"
    (shoot / "originals").mkdir(parents=True)
    (shoot / "processed").mkdir()
    raw = shoot / "originals" / "A.NEF"
    raw.write_text("x")
    r = client.post("/api/raw/shoots", data=json.dumps({"path": str(raw), "sidecars": True}),
                    content_type="application/json")
    assert r.status_code == 200, r.get_json()
    assert r.get_json() == {"shoot": str(shoot), "sidecars": True, "dng_inside": False}
    listed = client.get("/api/raw/shoots").get_json()["shoots"]
    assert listed == [{"shoot": str(shoot), "sidecars": True, "dng_inside": False}]
    client.post("/api/raw/shoots", data=json.dumps({"path": str(shoot), "sidecars": False}),
                content_type="application/json")
    assert client.get("/api/raw/shoots").get_json()["shoots"] == []        # (nothing allowed: not listed)
    assert client.post("/api/raw/shoots", data=json.dumps({"path": str(shoot), "bogus": True}),
                       content_type="application/json").status_code == 400
