"""Network exposure: Host allowlist and the photofolders config writer."""

import json
import socket
import subprocess

import app as app_module


def test_foreign_host_rejected(client):
    r = client.get("/", headers={"Host": "evil.example"})
    assert r.status_code == 403
    assert r.get_json() == {"error": "Host not allowed"}


def test_foreign_host_with_port_rejected(client):
    r = client.post("/api/presets", data="{}", content_type="application/json",
                    headers={"Host": "evil.example:5050", "Origin": "http://evil.example:5050"})
    assert r.status_code == 403


def test_localhost_host_allowed(client):
    assert client.get("/", headers={"Host": "localhost:5050"}).status_code == 200
    assert client.get("/", headers={"Host": "127.0.0.1:5050"}).status_code == 200


def test_configure_allowed_hosts_wildcard(monkeypatch):
    monkeypatch.setattr(app_module, "ALLOWED_HOSTS", set(app_module.ALLOWED_HOSTS))
    hosts = app_module.configure_allowed_hosts("0.0.0.0", "photos.lan, nas.local")
    assert {"127.0.0.1", "localhost", "photos.lan", "nas.local", socket.gethostname()} <= hosts
    assert app_module.ALLOWED_HOSTS == hosts


def test_configure_allowed_hosts_specific_ip(monkeypatch):
    monkeypatch.setattr(app_module, "ALLOWED_HOSTS", set(app_module.ALLOWED_HOSTS))
    hosts = app_module.configure_allowed_hosts("192.168.1.20")
    assert "192.168.1.20" in hosts
    assert "localhost" in hosts


def _save_config(client, config_path, categories, processed="Edited;Exports"):
    body = {"config_path": str(config_path), "categories": categories,
            "processed_subfolders": processed}
    return client.post("/api/photofolders/config/save", data=json.dumps(body),
                       content_type="application/json")


def test_config_values_are_shell_quoted(client, tmp_path):
    cfg = tmp_path / ".photoshell" / "pf.config.sh"
    nasty = "x$(touch PWNED)`touch PWNED2`"
    r = _save_config(client, cfg, [{"id": "drone", "path": nasty, "equipment": 'a"b',
                                    "subfolders": "raw;jpg"}])
    assert r.status_code == 200
    out = subprocess.run(
        ["bash", "-c", 'source "$1"; printf "%s|%s|%s" "$CFG_CATEGORY_PATH_drone" '
                       '"$CFG_CATEGORY_EQUIPMENT_drone" "$CFG_PROCESSED_SUBFOLDERS"', "_", str(cfg)],
        cwd=tmp_path, capture_output=True, text=True, check=True).stdout
    assert out == nasty + '|a"b|Edited;Exports'
    assert not (tmp_path / "PWNED").exists() and not (tmp_path / "PWNED2").exists()
    parsed = app_module._parse_photofolders_config(str(cfg))
    assert parsed["categories"][0] == {"id": "drone", "path": nasty, "equipment": 'a"b',
                                       "subfolders": "raw;jpg"}
    assert parsed["processed_subfolders"] == "Edited;Exports"


def test_config_parser_reads_legacy_double_quoted(tmp_path):
    cfg = tmp_path / "old.config.sh"
    cfg.write_text('CFG_CATEGORY_IDS="cam"\nCFG_CATEGORY_PATH_cam="Camera"\n'
                   'CFG_CATEGORY_EQUIPMENT_cam="X-T3"\nCFG_CATEGORY_SUBFOLDERS_cam="RAW;JPG"\n'
                   'CFG_PROCESSED_SUBFOLDERS="Edited"\n')
    parsed = app_module._parse_photofolders_config(str(cfg))
    assert parsed["categories"] == [{"id": "cam", "path": "Camera", "equipment": "X-T3",
                                     "subfolders": "RAW;JPG"}]


def test_config_rejects_bad_category_id(client, tmp_path):
    cfg = tmp_path / ".photoshell" / "pf.config.sh"
    r = _save_config(client, cfg, [{"id": "a;b", "path": "p", "equipment": "", "subfolders": ""}])
    assert r.status_code == 400
    assert not cfg.exists()


def test_config_path_must_end_config_sh(client, tmp_path):
    target = tmp_path / ".photoshell" / "evil.txt"
    r = _save_config(client, target, [{"id": "cam", "path": "p", "equipment": "", "subfolders": ""}])
    assert r.status_code == 400
    assert not target.exists()


def test_category_id_rejects_trailing_newline(client, tmp_path):
    cfg = tmp_path / ".photoshell" / "pf.config.sh"
    r = _save_config(client, cfg, [{"id": "drone\n", "path": "p", "equipment": "", "subfolders": ""}])
    assert r.status_code == 400
    assert not cfg.exists()


def test_config_writer_emits_shellcheck_directive(client, tmp_path):
    cfg = tmp_path / ".photoshell" / "pf.config.sh"
    r = _save_config(client, cfg, [{"id": "cam", "path": "Camera", "equipment": "", "subfolders": ""}])
    assert r.status_code == 200
    assert cfg.read_text().splitlines()[0].startswith("# shellcheck shell=bash")
