"""The user's settings (RAW edits, places, cameras): one small file in the data folder."""

import importlib
import json
import os
import time

import app as app_module
import user_settings


# the critics' defaults (Settings › AI › Critics, 2.7)
CRITICS = {"critics_models": {"anthropic": "", "openai": "", "google": ""}, "critics_threshold": 3,
           "critics_cap": 5.0, "critics_consent": False, "critics_uses": ["fine_art", "stock"], "critics_briefs": [],
           "critics_rubric": {}, "critics_chooser": "", "portfolio_cap": 15.0}


def _post(client, body):
    return client.post("/api/user_settings", data=json.dumps(body), content_type="application/json")


def test_defaults_without_a_file(client):
    assert not os.path.exists(os.path.join(user_settings.data_dir(), "settings.json"))
    assert user_settings.load() == {"raw_edits": "sidecar", "places": "auto", "cameras": {}, "ai_search_model": "", "ai_rank_model": "",
                                    "raw_protect": None, "raw_protect_notice": False, "raw_shoots": [], **CRITICS}
    r = client.get("/api/user_settings")
    assert r.status_code == 200 and r.get_json() == {"raw_edits": "sidecar", "places": "auto", "cameras": {}, "ai_search_model": "", "ai_rank_model": "",
                                    "raw_protect": None, "raw_protect_notice": False, "raw_shoots": [], **CRITICS}


def test_save_validates(client):
    for bad in ({"raw_edits": "xmp"}, {"places": "geocodio"}, {"colour": "red"}, {"cameras": "Z9"},
                {"cameras": {"NIKON Z 9": "photo_cameras"}}, {"cameras": {"NIKON Z 9": "photo_cameras/Z9/raw"}},
                {"cameras": {"NIKON Z 9": "../x/Z9"}}, {"cameras": {"": "photo_cameras/Z9"}}, ["raw_edits"]):
        r = _post(client, bad)
        assert r.status_code == 400, (bad, r.get_json())
        assert r.get_json().get("error")
    assert user_settings.load()["raw_edits"] == "sidecar"
    r = _post(client, {"raw_edits": "inside", "cameras": {"Canon EOS R5": "photo_cameras/R5"}})
    assert r.status_code == 200, r.get_json()
    assert r.get_json() == {"raw_edits": "inside", "places": "auto", "cameras": {"Canon EOS R5": "photo_cameras/R5"},
                            "ai_search_model": "", "ai_rank_model": "",
                                    "raw_protect": None, "raw_protect_notice": False, "raw_shoots": [], **CRITICS}
    # camera mappings add up; null removes one
    _post(client, {"cameras": {"NIKON D750": "photo_cameras/D750"}})
    assert user_settings.load()["cameras"] == {"Canon EOS R5": "photo_cameras/R5", "NIKON D750": "photo_cameras/D750"}
    _post(client, {"cameras": {"Canon EOS R5": None}})
    assert user_settings.load()["cameras"] == {"NIKON D750": "photo_cameras/D750"}


def test_settings_survive_restart():
    user_settings.save({"places": "offline"})
    importlib.reload(user_settings)
    assert user_settings.load()["places"] == "offline"
    with open(os.path.join(user_settings.data_dir(), "settings.json")) as fh:
        assert json.load(fh)["places"] == "offline"


def test_a_broken_settings_file_reads_as_the_defaults():
    os.makedirs(user_settings.data_dir(), exist_ok=True)
    with open(os.path.join(user_settings.data_dir(), "settings.json"), "w") as fh:
        fh.write('{"raw_edits": "nonsense", "places": "offline", "cameras": {"X": 3}')
    assert user_settings.load() == {"raw_edits": "sidecar", "places": "auto", "cameras": {}, "ai_search_model": "", "ai_rank_model": "",
                                    "raw_protect": None, "raw_protect_notice": False, "raw_shoots": [], **CRITICS}
    with open(os.path.join(user_settings.data_dir(), "settings.json"), "w") as fh:
        json.dump({"raw_edits": "nonsense", "places": "offline", "cameras": {"X": 3, "Y": "drones/DJI"}}, fh)
    assert user_settings.load() == {"raw_edits": "sidecar", "places": "offline", "cameras": {"Y": "drones/DJI"},
                                    "ai_search_model": "", "ai_rank_model": "",
                                    "raw_protect": None, "raw_protect_notice": False, "raw_shoots": [], **CRITICS}


def test_steps_get_the_settings_env(tmp_path):
    user_settings.save({"raw_edits": "inside", "places": "offline"})
    job_id = app_module.job_manager.create("pipeline", ["probe"])
    cmd = ["bash", "-c", 'echo "RAW=$PHOTOSHELL_RAW_EDITS PLACES=$PHOTOSHELL_PLACES DATA=$PHOTOSHELL_DATA_DIR"']
    rc = app_module._run_step(job_id, 0, cmd, str(tmp_path))
    app_module.job_manager.finish(job_id, "done")
    assert rc == 0
    log = app_module.job_manager.log_text(job_id)
    assert "RAW=inside PLACES=offline DATA=%s" % user_settings.data_dir() in log


def test_tests_never_touch_the_real_data_dir(tmp_path):
    assert user_settings.data_dir().startswith(str(tmp_path))
    assert os.environ["PHOTOSHELL_DATA_DIR"].startswith(str(tmp_path))


def test_raw_edits_setting_reaches_edits(client, tmp_path):
    from script_helpers import read_tag
    from test_sidecars import _api_edit, _shoot
    folder = _shoot(tmp_path / "2026-10-10 Ingested", ingested=True)
    r = client.post("/api/user_settings", data=json.dumps({"raw_edits": "inside"}), content_type="application/json")
    assert r.status_code == 200
    _api_edit(client, folder, [folder / "DSC_0001.NEF"], {"rating": 4})
    assert read_tag(folder / "DSC_0001.NEF", "XMP-xmp:Rating") == "4" and not (folder / "DSC_0001.xmp").exists()
    client.post("/api/user_settings", data=json.dumps({"raw_edits": "sidecar"}), content_type="application/json")
    _api_edit(client, folder, [folder / "DSC_0002.NEF"], {"rating": 2})
    assert read_tag(folder / "DSC_0002.xmp", "XMP-xmp:Rating") == "2"
