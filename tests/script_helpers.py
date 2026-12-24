"""Helpers for running the bash scripts in scripts/ against throwaway fixtures.

Fixture images are generated on the fly with ImageMagick and tagged with
exiftool, so no binary test data lives in the repo. External services
(ollama, curl) are replaced by stub executables placed first on PATH.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"


def needs_tools(*names):
    """Skip the test when any of the named executables is missing."""
    missing = [n for n in names if shutil.which(n) is None]
    return pytest.mark.skipif(bool(missing), reason="missing tools: %s" % ", ".join(missing))


def make_jpeg(path, tags=None, size="64x48", color="gray"):
    """Create a small JPEG at ``path`` and write ``tags`` with exiftool.

    A key ending in ``#`` (e.g. ``"ExposureTime#"``) is written as a raw
    numeric value. A list value writes one entry per item (e.g. Keywords).
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["convert", "-size", size, "xc:%s" % color, str(path)], check=True)
    if tags:
        write_tags(path, tags)
    return path


def make_nef(path, tags=None, size="64x48", color="gray"):
    """A stand-in camera RAW: a small TIFF saved as ``path`` (e.g. DSC_0001.NEF).

    exiftool reads and writes it as a NEF (TIFF-based); PhotoShell goes by the
    extension. ``tags`` as for make_jpeg.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tif = path.with_name(path.name + ".tif")
    subprocess.run(["convert", "-size", size, "xc:%s" % color, str(tif)], check=True)
    os.replace(tif, path)
    if tags:
        write_tags(path, tags)
    return path


def write_tags(path, tags):
    args = ["exiftool", "-q", "-overwrite_original"]
    values = []
    for key, value in tags.items():
        for item in (value if isinstance(value, (list, tuple)) else [value]):
            args.append("-%s=%s" % (key, item))
            values.append(str(item))
    if any(not v.isascii() for v in values):
        args.append("-codedcharacterset=utf8")
    args.append(str(path))
    subprocess.run(args, check=True, capture_output=True)


def read_tag(path, tag, numeric=False):
    """Return a tag's value as printed by ``exiftool -s3`` (``-n`` if numeric)."""
    cmd = ["exiftool", "-s3"] + (["-n"] if numeric else []) + ["-" + tag, str(path)]
    out = subprocess.run(cmd, check=True, capture_output=True).stdout
    # Invalid UTF-8 (a mis-flagged charset) shows up as U+FFFD, not a crash
    return out.decode("utf-8", errors="replace").strip()


def write_stub(bin_dir, name, body):
    """Write an executable bash stub called ``name`` into ``bin_dir``."""
    bin_dir = Path(bin_dir)
    bin_dir.mkdir(parents=True, exist_ok=True)
    stub = bin_dir / name
    stub.write_text("#!/usr/bin/env bash\n" + body + "\n")
    stub.chmod(0o755)
    return stub


def run_script(name, args, cwd, stub_dir=None, env=None, timeout=120):
    """Run ``scripts/<name>`` (or an absolute script path) with bash.

    ``stub_dir`` is prepended to PATH so stubs shadow real tools.
    """
    script = Path(name) if os.path.isabs(name) else SCRIPTS / name
    run_env = dict(os.environ)
    if env:
        run_env.update(env)
    if stub_dir is not None:
        run_env["PATH"] = str(stub_dir) + os.pathsep + run_env.get("PATH", "")
    return subprocess.run(
        ["bash", str(script)] + [str(a) for a in args],
        cwd=str(cwd), env=run_env, capture_output=True, text=True, timeout=timeout,
    )


def write_tags_latin1(path, tags):
    """Write IPTC tags the way PhotoShell 1.7.0 and many tools did: Latin-1
    bytes with no CodedCharacterSet marker."""
    args = ["exiftool", "-q", "-overwrite_original"]
    args += ["-%s=%s" % (k, v) for k, v in tags.items()]
    subprocess.run(args + [str(path)], check=True, capture_output=True)
