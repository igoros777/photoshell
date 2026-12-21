"""Smoke tests for the script-test harness in script_helpers.py."""

from script_helpers import make_jpeg, needs_tools, read_tag, run_script, write_stub


@needs_tools("convert", "exiftool")
def test_make_jpeg_roundtrip(tmp_path):
    jpg = make_jpeg(tmp_path / "a.jpg", {"Artist": "Тест", "ExposureTime#": "0.005"})
    assert read_tag(jpg, "Artist") == "Тест"
    assert read_tag(jpg, "ExposureTime") == "1/200"


def test_run_script_uses_stub_dir(tmp_path):
    bin_dir = tmp_path / "bin"
    write_stub(bin_dir, "ollama", 'echo "stub-ollama $*"')
    probe = tmp_path / "probe.sh"
    probe.write_text("#!/usr/bin/env bash\nollama hello\n")
    proc = run_script(str(probe), [], cwd=tmp_path, stub_dir=bin_dir)
    assert proc.returncode == 0
    assert proc.stdout.strip() == "stub-ollama hello"
