"""scripts/lib/common.sh: the shared helper sourced by the photo scripts."""

import json
import os
import subprocess

from script_helpers import SCRIPTS

LIB = SCRIPTS / "lib" / "common.sh"


def run_probe(tmp_path, body, env=None, args=(), cwd=None, name="probe.sh"):
    """Run a bash script that sources the library, then executes ``body``."""
    probe = tmp_path / name
    probe.write_text('#!/usr/bin/env bash\nset -euo pipefail\nsource "%s"\n%s\n' % (LIB, body))
    run_env = dict(os.environ)
    run_env.pop("PHOTOSHELL_PROGRESS", None)
    run_env.update(env or {})
    return subprocess.run(["bash", str(probe)] + [str(a) for a in args], cwd=str(cwd or tmp_path),
                          env=run_env, capture_output=True, text=True, timeout=60)


def _touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


DISCOVER = 'ps_discover_files "$1" "$2" "$3" "$4" "${5:-}"; echo "FOUND=$PS_FOUND FAILED=$PS_FAILED SKIPPED=$PS_SKIPPED"'


def test_lib_discovers_by_type_and_recursion(tmp_path):
    photos = tmp_path / "photos"
    for rel in ("a.JPG", "b.png", "c.txt", "sub/d.jpg"):
        _touch(photos / rel)
    out = tmp_path / "list.txt"
    proc = run_probe(tmp_path, DISCOVER, args=(out, photos, "jpg,png", 0))
    assert proc.returncode == 0, proc.stderr
    assert sorted(os.path.relpath(p, photos) for p in out.read_text().splitlines()) == ["a.JPG", "b.png"]
    assert "FOUND=2" in proc.stdout
    proc = run_probe(tmp_path, DISCOVER, args=(out, photos, "jpg,png", 1))
    assert sorted(os.path.relpath(p, photos) for p in out.read_text().splitlines()) == \
        ["a.JPG", "b.png", "sub/d.jpg"]


def test_lib_files_from_resolves_relative_and_reports_missing(tmp_path):
    photos = tmp_path / "photos"
    a = _touch(photos / "a.jpg")
    _touch(photos / "note.txt")
    listing = photos / "selection.txt"
    listing.write_text("a.jpg\n# a comment\n\nmissing.jpg\nnote.txt\n")
    out = tmp_path / "list.txt"
    proc = run_probe(tmp_path, DISCOVER, args=(out, photos, "jpg", 0, listing))
    assert proc.returncode == 0, proc.stderr
    assert out.read_text().splitlines() == [str(a)]
    assert "FOUND=1 FAILED=1 SKIPPED=1" in proc.stdout
    assert "listed file not found: missing.jpg" in proc.stderr


def test_lib_files_from_leading_dash_name(tmp_path):
    photos = tmp_path / "photos"
    _touch(photos / "-n.jpg")
    listing = photos / "selection.txt"
    listing.write_text("-n.jpg\n")
    out = tmp_path / "list.txt"
    proc = run_probe(tmp_path, DISCOVER, args=(out, photos, "jpg", 0, listing))
    assert proc.returncode == 0, proc.stderr
    assert out.read_text().splitlines() == [str(photos / "-n.jpg")]


FLAGS = '''
ALLOWED="${ALLOWED:-recursive types dry_run files_from}"
while [[ $# -gt 0 ]]; do
  if ps_take_common_flag "$ALLOWED" "$@"; then shift "$PS_SHIFT"; else echo "OTHER=$1"; shift; fi
done
echo "R=$PS_RECURSIVE T=$PS_TYPES N=$PS_DRY_RUN F=$PS_FILES_FROM"
'''


def test_lib_common_flags(tmp_path):
    proc = run_probe(tmp_path, FLAGS, args=("-n", "-r", "-t", "jpg,png", "--files-from", "x.txt",
                                            "--location", "y"))
    assert proc.returncode == 0, proc.stderr
    assert "R=1 T=jpg,png N=1 F=x.txt" in proc.stdout
    assert "OTHER=--location" in proc.stdout
    proc = run_probe(tmp_path, FLAGS, args=("--recursive", "--no-recursive", "--dry-run", "--types", "nef"))
    assert "R=0 T=nef N=1 F=" in proc.stdout
    proc = run_probe(tmp_path, FLAGS, args=("--files-from",))
    assert proc.returncode == 1 and "--files-from requires a value" in proc.stderr
    proc = run_probe(tmp_path, FLAGS, args=("-r",), env={"ALLOWED": "dry_run"})
    assert proc.returncode == 1 and "-r is not supported" in proc.stderr


def test_lib_progress_only_when_enabled(tmp_path):
    body = 'ps_progress 2 5 "x/a \\"b\\".jpg"'
    assert run_probe(tmp_path, body).stdout == ""
    proc = run_probe(tmp_path, body, env={"PHOTOSHELL_PROGRESS": "1"})
    line = proc.stdout.strip()
    assert line.startswith("@@progress ")
    assert json.loads(line[len("@@progress "):]) == {"i": 2, "n": 5, "file": 'a "b".jpg'}


def test_lib_progress_escapes_backslash_and_unicode(tmp_path):
    proc = run_probe(tmp_path, 'ps_progress 1 1 "dir/Été\\\\x.jpg"', env={"PHOTOSHELL_PROGRESS": "1"})
    assert json.loads(proc.stdout.strip()[len("@@progress "):])["file"] == "Été\\x.jpg"


def test_lib_exit_status(tmp_path):
    assert run_probe(tmp_path, "ps_ok; ps_skip; ps_exit_status").returncode == 0
    assert run_probe(tmp_path, "ps_ok; ps_fail; ps_exit_status").returncode == 3


def test_lib_check_env_rejects_old_bash(tmp_path):
    proc = run_probe(tmp_path, "if ps_check_env 3 2; then echo OK; else echo REJECTED; fi")
    assert "REJECTED" in proc.stdout
    assert "brew install bash coreutils gawk" in proc.stderr
    assert "OK" in run_probe(tmp_path, "ps_check_env 5 2 && echo OK").stdout


def test_lib_messages(tmp_path):
    proc = run_probe(tmp_path, 'ps_log "hello"; ps_warn "careful"; ps_die "boom"')
    assert proc.returncode == 1
    assert proc.stdout == "hello\n"
    assert "Warning: careful" in proc.stderr and "Error: boom" in proc.stderr


def test_lib_found_via_symlinked_script(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "lib").symlink_to(SCRIPTS / "lib")
    script = real / "tool.sh"
    script.write_text('#!/usr/bin/env bash\nset -euo pipefail\n'
                      'source "$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)/lib/common.sh"\n'
                      'ps_log "loaded $PS_PHOTO_TYPES"\n')
    other = tmp_path / "other"
    other.mkdir()
    (other / "link.sh").symlink_to(script)
    third = tmp_path / "third"
    third.mkdir()
    proc = subprocess.run(["bash", str(other / "link.sh")], cwd=str(third), capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("loaded jpg,jpeg,jpe,png,")


# ---- Task 2: metadata and geocoding helpers ----

import pytest  # noqa: E402

from script_helpers import make_jpeg, needs_tools, read_tag, write_stub, write_tags_latin1  # noqa: E402

CURL_STUB = 'echo "$*" >> "$CURL_LOG"; [[ -n "${CURL_FAIL:-}" ]] && exit 22; printf "%s" "$CURL_REPLY"'
LEWES = '{"results":[{"formatted_address":"Lewes, DE 19958"}]}'
NOTHING = '{"results":[]}'
VINEYARD = '{"results":[{"location":{"lat":41.39,"lng":-70.61},"accuracy_type":"place"}]}'


def geo_env(tmp_path, reply=LEWES, key="k", fail=False):
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "curl", CURL_STUB)
    env = {"PATH": "%s:%s" % (bin_dir, os.environ["PATH"]), "CURL_LOG": str(tmp_path / "curl.log"),
           "CURL_REPLY": reply, "GEOCODIO_API_KEY": key, "PHOTOSHELL_CACHE_DIR": str(tmp_path / "cache")}
    if fail:
        env["CURL_FAIL"] = "1"
    return env


def curl_calls(tmp_path):
    log = tmp_path / "curl.log"
    return log.read_text().splitlines() if log.exists() else []


REVERSE = 'rc=0; out="$(ps_geocode_reverse "$1" "$2")" || rc=$?; echo "rc=$rc out=$out"'


@needs_tools("convert", "exiftool")
def test_iptc_utf8_recodes_latin1(tmp_path):
    jpg = make_jpeg(tmp_path / "a.jpg")
    write_tags_latin1(jpg, {"IPTC:CopyrightNotice": "© 2025 Zoë"})
    proc = run_probe(tmp_path, 'ps_exiftool_write "$1" "-IPTC:Credit=Ж" && echo WROTE', args=(jpg,))
    assert "WROTE" in proc.stdout, proc.stderr
    assert read_tag(jpg, "IPTC:CopyrightNotice") == "© 2025 Zoë"
    assert read_tag(jpg, "IPTC:Credit") == "Ж"


@needs_tools("jq")
def test_geocode_reverse_caches_hits(tmp_path):
    env = geo_env(tmp_path)
    for lat, lon in (("38.77001", "-75.14001"), ("38.77004", "-75.14004")):
        proc = run_probe(tmp_path, REVERSE, env=env, args=(lat, lon))
        assert "rc=0 out=Lewes, DE 19958" in proc.stdout, proc.stderr
    calls = curl_calls(tmp_path)
    assert len(calls) == 1
    assert "--max-time" in calls[0] and " -k " not in " %s " % calls[0]


@needs_tools("jq")
def test_geocode_reverse_failure_not_cached(tmp_path):
    proc = run_probe(tmp_path, REVERSE, env=geo_env(tmp_path, fail=True), args=("38.77", "-75.14"))
    assert "rc=2 out=" in proc.stdout
    proc = run_probe(tmp_path, REVERSE, env=geo_env(tmp_path), args=("38.77", "-75.14"))
    assert "rc=0 out=Lewes" in proc.stdout
    assert len(curl_calls(tmp_path)) == 2


@needs_tools("jq")
def test_geocode_reverse_no_address_cached(tmp_path):
    env = geo_env(tmp_path, reply=NOTHING)
    assert "rc=1 out=" in run_probe(tmp_path, REVERSE, env=env, args=("0.5", "-30.5")).stdout
    first = len(curl_calls(tmp_path))
    assert "rc=1 out=" in run_probe(tmp_path, REVERSE, env=env, args=("0.5", "-30.5")).stdout
    assert len(curl_calls(tmp_path)) == first


@pytest.mark.parametrize("key", ["", "Get your API key from https://www.geocod.io"])
def test_geocode_no_key_or_placeholder(tmp_path, key):
    proc = run_probe(tmp_path, REVERSE, env=geo_env(tmp_path, key=key), args=("38.77", "-75.14"))
    assert "rc=3 out=" in proc.stdout
    assert curl_calls(tmp_path) == []


@needs_tools("jq")
def test_geocode_cache_ignores_malformed_lines(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "geocode-reverse.tsv").write_bytes(b"38.7700\n\xff\xfe\x00garbage\n38.7700,-75.14\n")
    proc = run_probe(tmp_path, REVERSE, env=geo_env(tmp_path), args=("38.77", "-75.14"))
    assert "rc=0 out=Lewes, DE 19958" in proc.stdout
    assert len(curl_calls(tmp_path)) == 1


def test_geocode_forward_cached_and_encoded(tmp_path):
    body = 'rc=0; out="$(ps_geocode_forward "$1")" || rc=$?; echo "rc=$rc out=$out"'
    env = geo_env(tmp_path, reply=VINEYARD)
    for _ in range(2):
        proc = run_probe(tmp_path, body, env=env, args=("Martha's Vineyard",))
        assert "rc=0 out=41.39 -70.61 place" in proc.stdout, proc.stderr
    calls = curl_calls(tmp_path)
    assert len(calls) == 1 and "Martha%27s%20Vineyard" in calls[0]


def test_lib_files_from_trims_whitespace(tmp_path):
    photos = tmp_path / "photos"
    b = _touch(photos / "b.jpg")
    listing = photos / "selection.txt"
    listing.write_text("   b.jpg  \r\n")
    out = tmp_path / "list.txt"
    proc = run_probe(tmp_path, DISCOVER, args=(out, photos, "jpg", 0, listing))
    assert out.read_text().splitlines() == [str(b)], proc.stderr


# ---- Phase 1, Task 1: @@plan / @@rename helpers, list and geocode fixes ----

import time  # noqa: E402

PROG = {"PHOTOSHELL_PROGRESS": "1"}


def _at_lines(stdout, kind):
    prefix = "@@%s " % kind
    return [json.loads(line[len(prefix):]) for line in stdout.splitlines() if line.startswith(prefix)]


def test_lib_plan_and_rename_lines(tmp_path):
    body = ('ps_plan "a b.jpg" IPTC:Caption-Abstract \'x "y"\'\n'
            'ps_plan_delete "a b.jpg" EXIF:Artist\n'
            'ps_plan_ai sub/c.jpg IPTC:Headline\n'
            'ps_plan_note c.jpg "metadata copied from C.NEF"\n'
            'ps_renamed old.jpg new.jpg\n')
    (tmp_path / "sub").mkdir()
    proc = run_probe(tmp_path, body, env=PROG)
    assert proc.returncode == 0, proc.stderr
    d = str(tmp_path)
    assert _at_lines(proc.stdout, "plan") == [
        {"file": d + "/a b.jpg", "tag": "IPTC:Caption-Abstract", "new": 'x "y"'},
        {"file": d + "/a b.jpg", "tag": "EXIF:Artist", "new": None},
        {"file": d + "/sub/c.jpg", "tag": "IPTC:Headline", "new": None, "ai": True},
        {"file": d + "/c.jpg", "tag": "*", "new": None, "note": "metadata copied from C.NEF"},
    ]
    assert _at_lines(proc.stdout, "rename") == [{"from": d + "/old.jpg", "to": d + "/new.jpg"}]
    quiet = run_probe(tmp_path, body)
    assert quiet.returncode == 0 and quiet.stdout == ""


def test_lib_json_str_round_trips_control_chars(tmp_path):
    value = 'tab\there\nnew "q" \\ é\x01'
    proc = run_probe(tmp_path, '_ps_json_str "$1"', args=(value,))
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == value


def test_lib_files_from_strips_bom_and_dedupes(tmp_path):
    photos = tmp_path / "photos"
    a = _touch(photos / "a.jpg")
    listing = photos / "pick.txt"
    listing.write_bytes("\ufeffa.jpg\na.jpg\n%s\n".encode("utf-8") % str(a).encode())
    out = tmp_path / "list.txt"
    proc = run_probe(tmp_path, DISCOVER, args=(out, photos, "jpg", 0, listing))
    assert proc.returncode == 0, proc.stderr
    assert out.read_text().splitlines() == [str(a)]
    assert "FOUND=1 FAILED=0 SKIPPED=0" in proc.stdout


@pytest.mark.parametrize("value", [",", " , "])
def test_lib_rejects_blank_types(tmp_path, value):
    proc = run_probe(tmp_path, 'ps_take_common_flag "types" -t "$1"; echo "TYPES=$PS_TYPES"', args=(value,))
    assert proc.returncode == 1
    assert "needs at least one file type" in proc.stderr


def test_geocode_reverse_rejects_non_numeric(tmp_path):
    for lat, lon in (("", ""), ("38.7", "abc"), ("1e5", "2")):
        proc = run_probe(tmp_path, REVERSE, env=geo_env(tmp_path), args=(lat, lon))
        assert "rc=1 out=" in proc.stdout, (lat, lon, proc.stdout, proc.stderr)
    assert curl_calls(tmp_path) == []
    assert not (tmp_path / "cache" / "geocode-reverse.tsv").exists()


@needs_tools("jq")
def test_geocode_none_entry_expires(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    old = int(time.time()) - 181 * 86400
    very_old = int(time.time()) - 400 * 86400
    (cache / "geocode-reverse.tsv").write_text(
        "0.5000,-30.5000\t\t%d\n38.7700,-75.1400\tLewes, DE 19958\t%d\n" % (old, very_old))
    env = geo_env(tmp_path, reply=NOTHING)
    assert "rc=0 out=Lewes, DE 19958" in run_probe(tmp_path, REVERSE, env=env, args=("38.77", "-75.14")).stdout
    assert curl_calls(tmp_path) == []
    assert "rc=1 out=" in run_probe(tmp_path, REVERSE, env=env, args=("0.5", "-30.5")).stdout
    assert len(curl_calls(tmp_path)) >= 1
    # A fresh "none" entry is honoured again
    n = len(curl_calls(tmp_path))
    assert "rc=1 out=" in run_probe(tmp_path, REVERSE, env=env, args=("0.5", "-30.5")).stdout
    assert len(curl_calls(tmp_path)) == n


@needs_tools("jq")
def test_geocode_old_format_found_entry_still_used(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "geocode-reverse.tsv").write_text("38.7700,-75.1400\tLewes, DE 19958\n")
    proc = run_probe(tmp_path, REVERSE, env=geo_env(tmp_path, reply=NOTHING), args=("38.77", "-75.14"))
    assert "rc=0 out=Lewes, DE 19958" in proc.stdout
    assert curl_calls(tmp_path) == []


def test_geocode_forward_backslash_query_hits_cache(tmp_path):
    body = 'rc=0; out="$(ps_geocode_forward "$1")" || rc=$?; echo "rc=$rc out=$out"'
    env = geo_env(tmp_path, reply=VINEYARD)
    for _ in range(2):
        proc = run_probe(tmp_path, body, env=env, args=(r"Oak Bluffs\Vineyard",))
        assert "rc=0 out=41.39 -70.61 place" in proc.stdout, proc.stderr
    assert len(curl_calls(tmp_path)) == 1


def test_lib_plan_args_turns_assignments_into_rows(tmp_path):
    body = 'ps_plan_args a.jpg -overwrite_original -codedcharacterset=utf8 "-IPTC:By-line=Jane = Doe" -EXIF:Artist= "-Keywords+=x" "-XMP:Title<Headline" -n'
    proc = run_probe(tmp_path, body, env=PROG)
    assert proc.returncode == 0, proc.stderr
    d = str(tmp_path)
    assert _at_lines(proc.stdout, "plan") == [
        {"file": d + "/a.jpg", "tag": "IPTC:By-line", "new": "Jane = Doe"},
        {"file": d + "/a.jpg", "tag": "EXIF:Artist", "new": None},
    ]
