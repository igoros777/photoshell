"""geo_rename_photos.sh: network failures skip the file instead of renaming it."""

from script_helpers import make_jpeg, needs_tools, run_script, write_stub

pytestmark = needs_tools("convert", "exiftool", "jq")

CURL_OK = 'echo "$*" >> "${CURL_LOG:-/dev/null}"; printf "%s" "$CURL_REPLY"'
CURL_DOWN = 'echo "$*" >> "${CURL_LOG:-/dev/null}"; echo "curl: (22) error" >&2; exit 22'
REPLY = '{"results":[{"formatted_address":"Lewes, DE 19958"}]}'
GPS = {"GPSLatitude": "38.77", "GPSLatitudeRef": "N", "GPSLongitude": "75.14",
       "GPSLongitudeRef": "W"}


def _run(tmp_path, curl_body, tags):
    photos = tmp_path / "photos"
    make_jpeg(photos / "DSCF0001.jpg", dict({"DateTimeOriginal": "2024:04:30 07:00:00",
                                            "Model": "X-T3"}, **tags))
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "curl", curl_body)
    log = tmp_path / "curl.log"
    env = {"GEOCODIO_API_KEY": "k", "CURL_REPLY": REPLY, "CURL_LOG": str(log)}
    proc = run_script("geo_rename_photos.sh", [], cwd=photos, stub_dir=bin_dir, env=env)
    names = sorted(p.name for p in photos.rglob("*.jpg"))
    calls = log.read_text().splitlines() if log.exists() else []
    return proc, names, calls


def test_geo_rename_network_failure_does_not_rename(tmp_path):
    proc, names, _ = _run(tmp_path, CURL_DOWN, GPS)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert names == ["DSCF0001.jpg"]
    assert "geocoding failed" in proc.stdout


def test_geo_rename_success_uses_address(tmp_path):
    proc, names, calls = _run(tmp_path, CURL_OK, GPS)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(names) == 1 and "lewes" in names[0], names
    assert calls and "--max-time" in calls[0]
    assert " -k " not in " %s " % calls[0]


def test_geo_rename_no_gps_still_mystery_town(tmp_path):
    proc, names, calls = _run(tmp_path, CURL_DOWN, {})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(names) == 1 and "mystery_town" in names[0], names
    assert calls == []


def test_gopro_location_flag_without_value(tmp_path):
    import subprocess
    import pytest
    try:
        proc = run_script("gopro_geo_rename.sh", ["--location"], cwd=tmp_path, timeout=5)
    except subprocess.TimeoutExpired:
        pytest.fail("--location without a value loops forever")
    assert proc.returncode == 1


def test_gopro_finds_lowercase_mp4(tmp_path):
    (tmp_path / "GH010135.mp4").write_bytes(b"not really a video")
    proc = run_script("gopro_geo_rename.sh", [], cwd=tmp_path, env={"GEOCODIO_API_KEY": ""},
                      timeout=30)
    assert "Renaming ./GH010135.mp4" in proc.stdout


def test_gopro_without_key_does_not_call_api(tmp_path):
    import shutil
    clip = tmp_path / "GH010136.MP4"
    clip.write_bytes(b"not really a video")
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "curl", CURL_DOWN)
    write_stub(bin_dir, "exiftool",
               'for a in "$@"; do [[ "$a" == -p ]] && { echo "38.77,-75.14"; exit 0; }; done\n'
               'exec "$REAL_EXIFTOOL" "$@"')
    log = tmp_path / "curl.log"
    proc = run_script("gopro_geo_rename.sh", [], cwd=tmp_path, stub_dir=bin_dir,
                      env={"GEOCODIO_API_KEY": "", "CURL_LOG": str(log),
                           "REAL_EXIFTOOL": shutil.which("exiftool")}, timeout=30)
    assert not log.exists()
    assert "geocoding failed" not in proc.stdout


# ---- Phase 0.5: folder argument, -n, shared cached geocoding ----

def test_geo_rename_folder_argument_and_n_alias(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "DSCF0001.jpg", dict({"DateTimeOriginal": "2024:04:30 07:00:00",
                                            "Model": "X-T3"}, **GPS))
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "curl", CURL_OK)
    env = {"GEOCODIO_API_KEY": "k", "CURL_REPLY": REPLY, "CURL_LOG": str(tmp_path / "curl.log")}
    proc = run_script("geo_rename_photos.sh", [photos, "-n"], cwd=tmp_path, stub_dir=bin_dir, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "PLAN" in proc.stdout and "lewes" in proc.stdout
    assert sorted(p.name for p in photos.iterdir()) == ["DSCF0001.jpg"]


def _gopro_setup(tmp_path, key):
    import shutil
    clip = tmp_path / "GH010137.MP4"
    clip.write_bytes(b"not really a video")
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "curl", CURL_OK)
    write_stub(bin_dir, "exiftool",
               'echo "$*" >> "$EXIF_LOG"\n'
               'for a in "$@"; do [[ "$a" == -p ]] && { echo "38.77,-75.14"; exit 0; }; done\n'
               'exec "$REAL_EXIFTOOL" "$@"')
    env = {"GEOCODIO_API_KEY": key, "CURL_REPLY": REPLY, "CURL_LOG": str(tmp_path / "curl.log"),
           "EXIF_LOG": str(tmp_path / "exif.log"), "REAL_EXIFTOOL": shutil.which("exiftool")}
    return bin_dir, env


def test_gopro_dry_run_uses_testname(tmp_path):
    bin_dir, env = _gopro_setup(tmp_path, "k")
    proc = run_script("gopro_geo_rename.sh", [tmp_path, "-n"], cwd=tmp_path, stub_dir=bin_dir, env=env,
                      timeout=30)
    calls = (tmp_path / "exif.log").read_text()
    assert "-testname<" in calls and "-filename<" not in calls, calls + proc.stdout + proc.stderr


def test_gopro_placeholder_key_never_calls_api(tmp_path):
    bin_dir, env = _gopro_setup(tmp_path, "Get your API key from https://www.geocod.io")
    proc = run_script("gopro_geo_rename.sh", [tmp_path], cwd=tmp_path, stub_dir=bin_dir, env=env, timeout=30)
    assert "Renaming ./GH010137.MP4" in proc.stdout, proc.stdout + proc.stderr
    assert "-p" in (tmp_path / "exif.log").read_text()   # GPS was read, so a lookup was due
    assert not (tmp_path / "curl.log").exists()
