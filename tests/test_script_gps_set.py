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


def test_gps_set_files_from_only_listed(tmp_path):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg")
    b = make_jpeg(photos / "b.jpg")
    (photos / "pick.txt").write_text("b.jpg\n")
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "curl", CURL_STUB)
    env = {"GEOCODIO_API_KEY": "k", "CURL_REPLY": REPLY, "CURL_LOG": str(tmp_path / "curl.log")}
    proc = run_script("gps_set_location.sh", ["-l", "Martha's Vineyard", "--files-from", photos / "pick.txt"],
                      cwd=photos, stub_dir=bin_dir, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(b, "GPSLatitude", numeric=True) != ""
    assert read_tag(a, "GPSLatitude", numeric=True) == ""


def test_gps_set_geocode_cached_across_runs(tmp_path):
    for run in range(2):
        proc, _ = _run(tmp_path / ("run%d" % run))
        assert proc.returncode == 0, proc.stdout + proc.stderr
    calls = []
    for run in range(2):
        log = tmp_path / ("run%d" % run) / "curl.log"
        calls += log.read_text().splitlines() if log.exists() else []
    assert len(calls) == 1


def _plan_tags(stdout):
    import json
    return [json.loads(l[len("@@plan "):]) for l in stdout.splitlines() if l.startswith("@@plan ")]


def _dry_run(tmp_path, exiftool_stub=None):
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg", {"Model": "X-T3"})
    before = jpg.read_bytes()
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "curl", CURL_STUB)
    if exiftool_stub:
        write_stub(bin_dir, "exiftool", exiftool_stub)
    env = {"GEOCODIO_API_KEY": "k", "CURL_REPLY": REPLY, "PHOTOSHELL_PROGRESS": "1",
           "REAL_EXIFTOOL": shutil.which("exiftool")}
    proc = run_script("gps_set_location.sh", ["-l", "Somewhere", "-n"], cwd=photos, stub_dir=bin_dir, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert jpg.read_bytes() == before and sorted(p.name for p in photos.iterdir()) == ["a.jpg"]
    return {r["tag"]: r["new"] for r in _plan_tags(proc.stdout)}


def test_set_gps_dry_run_plans_xmp_fallback(tmp_path):
    # EXIF can't be written (as with multi-segment EXIF): the preview shows what the run will write instead
    rows = _dry_run(tmp_path / "multi", EXIFTOOL_NO_EXIF_GPS)
    assert set(rows) == {"XMP:GPSLatitude", "XMP:GPSLongitude"}
    assert float(rows["XMP:GPSLatitude"]) == 41.39 and float(rows["XMP:GPSLongitude"]) == -70.61
    # an ordinary JPEG: the EXIF rows, as before
    rows = _dry_run(tmp_path / "plain")
    assert {"GPSLatitude", "GPSLongitude", "GPSLatitudeRef", "GPSLongitudeRef"} <= set(rows)
    assert rows["GPSLongitudeRef"] == "W"


def test_set_gps_dry_run_writes_no_trial_copy(tmp_path):
    # the preview tries the EXIF write to stdout (-o -), not to a copy of each photo in $TMPDIR
    tmpdir = tmp_path / "tmp"
    tmpdir.mkdir()
    log = tmp_path / "exiftool.log"
    logging_stub = 'printf "%s\\n" "$*" >> "$EXIFTOOL_LOG"\nexec "$REAL_EXIFTOOL" "$@"\n'
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg", {"Model": "X-T3"})
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "curl", CURL_STUB)
    write_stub(bin_dir, "exiftool", logging_stub)
    env = {"GEOCODIO_API_KEY": "k", "CURL_REPLY": REPLY, "PHOTOSHELL_PROGRESS": "1", "TMPDIR": str(tmpdir),
           "REAL_EXIFTOOL": shutil.which("exiftool"), "EXIFTOOL_LOG": str(log)}
    proc = run_script("gps_set_location.sh", ["-l", "Somewhere", "-n"], cwd=photos, stub_dir=bin_dir, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    calls = log.read_text()
    assert "ps-gps-trial" not in calls and " -o - " in calls
    assert list(tmpdir.iterdir()) == []
