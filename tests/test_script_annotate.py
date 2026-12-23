"""annotate_photos_with_ollama.sh: the model must actually receive the image.

The stub applies the ollama CLI's own image-path pattern to the prompt the
CLI builds (the words after the flags, joined by spaces) and attaches the
first match. If that match is not an existing jpg/jpeg/png/webp file, the
model would never see the photo, so the stub fails instead of inventing a
caption.
"""

import subprocess

import app as app_module
from script_helpers import make_jpeg, needs_tools, read_tag, run_script, write_stub

pytestmark = needs_tools("convert", "exiftool")

OLLAMA_STUB_PY = r'''
import os, re, sys
args = sys.argv[1:]
log = os.environ.get("OLLAMA_ARGS_LOG")
if log:
    with open(log, "a") as fh:
        fh.write(" ".join(args) + "\n")
# "ollama run MODEL --nowordwrap PROMPT IMAGE" -> prompt text = words after the flags
text = " ".join(args[3:])
m = re.search(r"(?:[a-zA-Z]:)?(?:\./|/|\\)[\S\\ ]+?\.(?i:jpg|jpeg|png|webp)\b", text)
if not m or not os.path.isfile(m.group(0)):
    sys.exit(1)
print(os.environ.get("OLLAMA_REPLY", "A red square"))
'''
OLLAMA_STUB = 'exec python3 "$(dirname "$0")/ollama_stub.py" "$@"'


def _install_ollama_stub(bin_dir):
    write_stub(bin_dir, "ollama", OLLAMA_STUB)
    (bin_dir / "ollama_stub.py").write_text(OLLAMA_STUB_PY)
    return bin_dir


def _run(tmp_path, cwd, args, reply=None):
    bin_dir = _install_ollama_stub(tmp_path / "bin")
    log = tmp_path / "ollama_args.log"
    env = {"OLLAMA_ARGS_LOG": str(log)}
    if reply is not None:
        env["OLLAMA_REPLY"] = reply
    proc = run_script("annotate_photos_with_ollama.sh", args, cwd=cwd, stub_dir=bin_dir, env=env)
    calls = log.read_text().splitlines() if log.exists() else []
    return proc, calls


def test_annotate_tiff_is_staged_as_jpeg(tmp_path):
    photos = tmp_path / "photos"
    photos.mkdir()
    tif = photos / "x.tif"
    subprocess.run(["convert", "-size", "64x48", "xc:red", str(tif)], check=True)
    proc, calls = _run(tmp_path, photos, ["--description"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(tif, "Caption-Abstract") == "A red square"
    assert len(calls) == 1 and calls[0].endswith(".jpg") and "x.tif" not in calls[0]


def test_annotate_skips_existing_caption(tmp_path):
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg", {"Caption-Abstract": "Hand written"})
    proc, calls = _run(tmp_path, photos, ["--description"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(jpg, "Caption-Abstract") == "Hand written"
    assert calls == []
    proc, calls = _run(tmp_path, photos, ["--description", "--overwrite"])
    assert proc.returncode == 0
    assert read_tag(jpg, "Caption-Abstract") == "A red square"


def test_annotate_utf8_caption(tmp_path):
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg")
    proc, _ = _run(tmp_path, photos, ["--description"], reply="Закат над Пловдивом")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(jpg, "Caption-Abstract") == "Закат над Пловдивом"


def test_annotate_utf8_keywords(tmp_path):
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg")
    proc, _ = _run(tmp_path, photos, ["--keywords"], reply="закат, море")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(jpg, "Keywords") == "закат, море"


def test_annotate_path_with_space_and_unicode(tmp_path):
    photos = tmp_path / "Summer Trip" / "Été"
    jpg = make_jpeg(photos / "a b.jpg")
    proc, _ = _run(tmp_path, photos, ["--description"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(jpg, "Caption-Abstract") == "A red square"


def test_annotate_single_file_relative_path(tmp_path):
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg")
    proc, _ = _run(tmp_path, photos, ["--description", "--file", "a.jpg"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(jpg, "Caption-Abstract") == "A red square"


def test_annotate_model_failure_exit_3(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "ollama", "exit 1")
    proc = run_script("annotate_photos_with_ollama.sh", ["--description"], cwd=photos, stub_dir=bin_dir)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "failed=1" in proc.stdout + proc.stderr


def test_build_pipeline_desc_overwrite(tmp_path):
    step = app_module._build_step("enable_annotate_desc",
                                  {"enable_annotate_desc": True, "desc_overwrite": True,
                                   "photo_dir": str(tmp_path)})
    assert "--overwrite" in step["cmd"]
    step = app_module._build_step("enable_annotate_desc",
                                  {"enable_annotate_desc": True, "photo_dir": str(tmp_path)})
    assert "--overwrite" not in step["cmd"]


def test_raw_advisory_says_previews_are_used(tmp_path):
    from functions.advisory_checks import check_raw_files_for_ai
    (tmp_path / "a.NEF").write_bytes(b"x")
    (tmp_path / "b.jpg").write_bytes(b"x")
    adv = check_raw_files_for_ai(str(tmp_path), {"enable_annotate_desc"})
    assert adv["level"] == "info"
    assert "embedded JPEG preview" in adv["detail"]
    assert "hallucinate" not in adv["title"]


def test_annotate_keeps_existing_latin1_text(tmp_path):
    from script_helpers import write_tags_latin1
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg")
    write_tags_latin1(jpg, {"IPTC:CopyrightNotice": "© 2025 Zoë", "IPTC:Keywords": "café"})
    for args, reply in ((["--description"], "Закат"), (["--keywords", "--overwrite"], "море, закат"),
                        (["--headline"], "Café au lait")):
        proc, _ = _run(tmp_path, photos, args, reply=reply)
        assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(jpg, "IPTC:CopyrightNotice") == "© 2025 Zoë"
    assert read_tag(jpg, "Caption-Abstract") == "Закат"
    assert read_tag(jpg, "Keywords") == "море, закат"
    assert read_tag(jpg, "Headline") == "Café au lait"


# ---- Phase 0.5: dry run, -n, --files-from, progress, slash-safe location ----

def test_annotate_dry_run_makes_no_model_calls_and_no_writes(tmp_path):
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg")
    proc, calls = _run(tmp_path, photos, ["--description", "--dry-run"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert calls == []
    assert read_tag(jpg, "Caption-Abstract") == ""
    assert "PLAN  a.jpg: would write IPTC Caption-Abstract" in proc.stdout


def test_annotate_n_announces_dry_run(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    proc, calls = _run(tmp_path, photos, ["--keywords", "-n"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Dry run: no model calls, nothing written" in proc.stdout
    assert calls == []


def test_annotate_dry_run_works_without_ollama_installed(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    env = {"PATH": "/usr/bin:/bin"}
    proc = run_script("annotate_photos_with_ollama.sh", ["--description", "-n"], cwd=photos, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_annotate_files_from(tmp_path):
    photos = tmp_path / "photos"
    a = make_jpeg(photos / "a.jpg")
    b = make_jpeg(photos / "b.jpg")
    (photos / "pick.txt").write_text("b.jpg\n")
    proc, _ = _run(tmp_path, photos, ["--description", "--files-from", photos / "pick.txt"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(b, "Caption-Abstract") == "A red square"
    assert read_tag(a, "Caption-Abstract") == ""


def test_annotate_list_missing_file_exit_3(tmp_path):
    photos = tmp_path / "photos"
    b = make_jpeg(photos / "b.jpg")
    (photos / "pick.txt").write_text("b.jpg\nmissing.jpg\n")
    proc, _ = _run(tmp_path, photos, ["--description", "-l", photos / "pick.txt"])
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert read_tag(b, "Caption-Abstract") == "A red square"


def test_annotate_progress_lines(tmp_path):
    photos = tmp_path / "photos"
    make_jpeg(photos / "a.jpg")
    make_jpeg(photos / "b.jpg")
    bin_dir = _install_ollama_stub(tmp_path / "bin")
    proc = run_script("annotate_photos_with_ollama.sh", ["--description"], cwd=photos, stub_dir=bin_dir,
                      env={"PHOTOSHELL_PROGRESS": "1"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert [l for l in proc.stdout.splitlines() if l.startswith("@@progress")] == [
        '@@progress {"i":1,"n":2,"file":"a.jpg"}', '@@progress {"i":2,"n":2,"file":"b.jpg"}']


def test_annotate_location_with_slash_still_attaches_image(tmp_path):
    photos = tmp_path / "photos"
    jpg = make_jpeg(photos / "a.jpg", {"EXIF:UserComment": "X-T3 | f/8 | Lewes/Rehoboth, DE"})
    proc, calls = _run(tmp_path, photos, ["--description"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert read_tag(jpg, "Caption-Abstract") == "A red square"
    assert "Lewes - Rehoboth, DE" in calls[0]


# ---- --suggest: the model's text goes to the inbox (@@suggest lines), not the photo ----

import hashlib  # noqa: E402
import os  # noqa: E402
import json  # noqa: E402


def _suggestions(proc):
    return [json.loads(line[len("@@suggest "):]) for line in proc.stdout.splitlines() if line.startswith("@@suggest ")]


def _md5(path):
    return hashlib.md5(path.read_bytes()).hexdigest()


def _suggest(tmp_path, args, reply="A red square"):
    bin_dir = _install_ollama_stub(tmp_path / "bin")
    return run_script("annotate_photos_with_ollama.sh", args, cwd=tmp_path, stub_dir=bin_dir,
                      env={"OLLAMA_REPLY": reply, "PHOTOSHELL_PROGRESS": "1"})


def test_suggest_prints_lines_and_writes_nothing(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    b = make_jpeg(tmp_path / "sub" / "b.jpg")
    before = (_md5(a), _md5(b))
    proc = _suggest(tmp_path, ["--description", "--suggest", "-m", "llava:7b", "--prompt-id", "0", "-r", "."],
                    reply="A grey field")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = _suggestions(proc)
    assert sorted(os.path.basename(s["file"]) for s in lines) == ["a.jpg", "b.jpg"]
    assert all(os.path.isabs(s["file"]) for s in lines)
    assert lines[0]["field"] == "caption" and lines[0]["value"] == "A grey field" and lines[0]["current"] == ""
    assert lines[0]["model"] == "llava:7b" and lines[0]["prompt"] == "0"
    assert (_md5(a), _md5(b)) == before
    assert "suggested" in proc.stdout


def test_suggest_ignores_filled_fields(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg", {"IPTC:Caption-Abstract": "Old caption", "IPTC:Headline": "Old"})
    proc = _suggest(tmp_path, ["--description", "--suggest", "."], reply="New caption")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (line,) = _suggestions(proc)
    assert line["current"] == "Old caption" and line["value"] == "New caption"
    proc = _suggest(tmp_path, ["--headline", "--suggest", "."], reply="New")
    assert [(s["field"], s["current"], s["value"]) for s in _suggestions(proc)] == [("headline", "Old", "New")]
    assert read_tag(a, "IPTC:Caption-Abstract") == "Old caption"


def test_exclude_from_skips_files(tmp_path):
    make_jpeg(tmp_path / "a.jpg")
    b = make_jpeg(tmp_path / "b.jpg")
    skip = tmp_path / "skip.txt"
    skip.write_text(str(b) + "\n")
    proc = _suggest(tmp_path, ["--description", "--suggest", "--exclude-from", skip, "."])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert [os.path.basename(s["file"]) for s in _suggestions(proc)] == ["a.jpg"]
    # and when writing too
    proc = _suggest(tmp_path, ["--description", "--exclude-from", skip, "."])
    assert proc.returncode == 0 and read_tag(b, "IPTC:Caption-Abstract") == ""
    assert read_tag(tmp_path / "a.jpg", "IPTC:Caption-Abstract") == "A red square"


def test_suggest_keywords_line_has_current_list(tmp_path):
    make_jpeg(tmp_path / "a.jpg", {"IPTC:Keywords": ["old", "tree"]})
    proc = _suggest(tmp_path, ["--keywords", "--suggest", "."], reply="Field, Tree, sky")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (line,) = _suggestions(proc)
    assert line["field"] == "keywords" and line["current"] == "old, tree"
    assert [k.strip().lower() for k in line["value"].split(",")] == ["field", "tree", "sky"]
