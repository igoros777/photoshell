"""extract_photo_summary.sh: readable values, wall-clock time, no bogus geocoding."""

import subprocess

import pytest

from script_helpers import make_jpeg, needs_tools, read_tag, run_script, write_stub

pytestmark = needs_tools("convert", "exiftool", "jq")

CURL_STUB = r'''
echo "$*" >> "${CURL_LOG:-/dev/null}"
printf '%s' "$CURL_REPLY"
'''

LEWES_REPLY = '{"results":[{"formatted_address":"Lewes, DE 19958"}]}'

GPS = {"GPSLatitude": "38.77", "GPSLatitudeRef": "N",
       "GPSLongitude": "75.14", "GPSLongitudeRef": "W"}


def _summarize(tmp_path, tags, key="", args=None, timeout=60):
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg", tags)
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "curl", CURL_STUB)
    log = tmp_path / "curl.log"
    env = {"TZ": "America/New_York", "GEOCODIO_API_KEY": key, "CURL_LOG": str(log),
           "CURL_REPLY": LEWES_REPLY}
    proc = run_script("extract_photo_summary.sh", (args or []) + [jpg], cwd=photos,
                      stub_dir=bin_dir, env=env, timeout=timeout)
    calls = log.read_text().splitlines() if log.exists() else []
    return proc, read_tag(jpg, "ImageDescription"), calls


def test_summary_formats_values(tmp_path):
    tags = {"ExposureTime#": "0.004761904762", "FNumber#": "8", "FocalLength#": "49.4",
            "WhiteBalance#": "0", "MeteringMode#": "5", "Flash#": "0", "ISO": "160",
            "Model": "X-T3"}
    proc, desc, _ = _summarize(tmp_path, tags)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for expected in ("X-T3", "1/210", "f/8.0", "49.4 mm", "ISO: 160", "WB: Auto",
                     "Metering: Multi-segment", "Flash: No Flash"):
        assert expected in desc, (expected, desc)
    assert "0.0047" not in desc


def test_summary_keeps_wall_clock_time(tmp_path):
    tags = {"DateTimeOriginal": "2024:04:30 07:00:00", "OffsetTimeOriginal": "+09:00"}
    proc, desc, _ = _summarize(tmp_path, tags)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Apr 30, 2024, early Tue morning" in desc, desc


def test_summary_no_gps_no_api_call(tmp_path):
    proc, desc, calls = _summarize(tmp_path, {"Model": "X-T3"}, key="k")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert calls == []
    assert desc.endswith("Unknown Location"), desc


def test_summary_unset_key_no_api_call(tmp_path):
    proc, desc, calls = _summarize(tmp_path, dict(GPS), key="")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert calls == []


def test_summary_geocodes_with_key(tmp_path):
    proc, desc, calls = _summarize(tmp_path, dict(GPS), key="k")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Lewes, DE 19958" in desc
    assert calls and "--max-time" in calls[0]
    assert " -k " not in " %s " % calls[0]


def test_summary_location_flag_without_value(tmp_path):
    photos = tmp_path / "photos"
    photos.mkdir()
    try:
        proc = run_script("extract_photo_summary.sh", ["--location"], cwd=photos, timeout=5)
    except subprocess.TimeoutExpired:
        pytest.fail("--location without a value loops forever")
    assert proc.returncode == 1
