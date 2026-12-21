"""gps_set_location.sh: safe location encoding, signed XMP fallback, honest failures."""

import shutil

from script_helpers import make_jpeg, needs_tools, read_tag, run_script, write_stub

pytestmark = needs_tools("convert", "exiftool", "python3")

CURL_STUB = 'echo "$*" >> "${CURL_LOG:-/dev/null}"; printf "%s" "$CURL_REPLY"'
REPLY = '{"results":[{"location":{"lat":41.39,"lng":-70.61},"accuracy_type":"place"}]}'

# Fails EXIF GPS writes (they carry a Ref tag), passes everything else through.
EXIFTOOL_NO_EXIF_GPS = r'''
for a in "$@"; do [[ "$a" == -GPSLatitudeRef=* ]] && exit 1; done
exec "$REAL_EXIFTOOL" "$@"
'''
# Fails every GPS write (EXIF and XMP), passes reads through.
EXIFTOOL_NO_GPS_WRITES = r'''
for a in "$@"; do [[ "$a" == *GPSLatitude=* ]] && exit 1; done
exec "$REAL_EXIFTOOL" "$@"
'''


def _run(tmp_path, exiftool_stub=None, location="Martha's Vineyard"):
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg", {"Model": "X-T3"})
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "curl", CURL_STUB)
    if exiftool_stub:
        write_stub(bin_dir, "exiftool", exiftool_stub)
    env = {"GEOCODIO_API_KEY": "k", "CURL_REPLY": REPLY, "CURL_LOG": str(tmp_path / "curl.log"),
           "REAL_EXIFTOOL": shutil.which("exiftool")}
    proc = run_script("gps_set_location.sh", ["-l", location], cwd=photos, stub_dir=bin_dir, env=env)
    return proc, jpg


def test_gps_set_location_with_apostrophe(tmp_path):
    proc, jpg = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert abs(float(read_tag(jpg, "GPSLongitude", numeric=True)) + 70.61) < 1e-6
    assert abs(float(read_tag(jpg, "GPSLatitude", numeric=True)) - 41.39) < 1e-6
    call = (tmp_path / "curl.log").read_text()
    assert "Martha%27s%20Vineyard" in call and "--max-time" in call


def test_gps_set_xmp_fallback_keeps_sign(tmp_path):
    proc, jpg = _run(tmp_path, exiftool_stub=EXIFTOOL_NO_EXIF_GPS)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert abs(float(read_tag(jpg, "XMP:GPSLongitude", numeric=True)) + 70.61) < 1e-6
    assert abs(float(read_tag(jpg, "XMP:GPSLatitude", numeric=True)) - 41.39) < 1e-6


def test_gps_set_write_failure_exit_3(tmp_path):
    proc, _ = _run(tmp_path, exiftool_stub=EXIFTOOL_NO_GPS_WRITES)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "FAIL" in proc.stdout
