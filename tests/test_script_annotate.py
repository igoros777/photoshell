"""annotate_photos_with_ollama.sh: the model must actually receive the image.

The stub mimics the ollama CLI's image detection: it attaches the last
argument only when it looks like ``./x.jpg`` or ``/abs/x.png`` (no spaces,
jpg/jpeg/png/webp). Anything else means the model never saw the photo, so
the stub fails instead of inventing a caption.
"""

import subprocess

import app as app_module
from script_helpers import make_jpeg, needs_tools, read_tag, run_script, write_stub

pytestmark = needs_tools("convert", "exiftool")

OLLAMA_STUB = r'''
echo "$*" >> "${OLLAMA_ARGS_LOG:-/dev/null}"
last="${@: -1}"
if [[ "$last" =~ ^(\./|/)[^\ ]+\.([Jj][Pp][Ee]?[Gg]|[Pp][Nn][Gg]|[Ww][Ee][Bb][Pp])$ && -f "$last" ]]; then
  printf '%s\n' "${OLLAMA_REPLY:-A red square}"
else
  exit 1
fi
'''


def _run(tmp_path, cwd, args, reply=None):
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "ollama", OLLAMA_STUB)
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
