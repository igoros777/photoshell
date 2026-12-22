"""The browser modules' unit tests (Node's built-in runner) run with the Python suite."""

import glob
import shutil
import subprocess

import pytest

from script_helpers import REPO


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_node_unit_tests_pass():
    files = sorted(glob.glob(str(REPO / "tests" / "js" / "*.test.mjs")))
    assert files, "no JS unit tests found"
    proc = subprocess.run(["node", "--test"] + files, cwd=str(REPO), capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stdout[-4000:] + proc.stderr[-2000:]
