"""Guards against committing generated or personal files."""

import shutil
import subprocess

import pytest

from script_helpers import REPO

FORBIDDEN_PARTS = ("__pycache__/", ".pyc", ".pytest_cache/", ".gstack/", ".photoshell/authors/",
                   ".photoshell/presets/", ".photoshell/operations.jsonl")


def _tracked_files():
    if shutil.which("git") is None or not (REPO / ".git").exists():
        pytest.skip("not a git checkout")
    out = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True)
    return out.stdout.splitlines()


def test_no_generated_or_personal_files_tracked():
    offenders = [f for f in _tracked_files() if any(p in f for p in FORBIDDEN_PARTS)]
    assert offenders == []


def test_gitignore_covers_runtime_state():
    ignore = (REPO / ".gitignore").read_text()
    for entry in ("__pycache__/", ".gstack/", ".photoshell/authors/", ".photoshell/presets/"):
        assert entry in ignore


def test_shellcheck_clean():
    if shutil.which("shellcheck") is None:
        pytest.skip("shellcheck not installed")
    scripts = sorted(str(p) for p in (REPO / "scripts").glob("*.sh")) + \
        sorted(str(p) for p in (REPO / "scripts" / "lib").glob("*.sh"))
    proc = subprocess.run(["shellcheck", "-S", "warning"] + scripts, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout[:3000]


def test_ci_workflow_runs_tests_and_shellcheck():
    workflow = REPO / ".github" / "workflows" / "tests.yml"
    text = workflow.read_text()
    assert "pytest" in text and "shellcheck -S warning" in text
    try:
        import yaml
    except ImportError:
        return
    data = yaml.safe_load(text)
    assert "jobs" in data


def test_edit_metadata_doc_says_where_raw_edits_go():
    doc = (REPO / "docs" / "edit_metadata.md").read_text(encoding="utf-8")
    assert "## RAW files: XMP sidecars" in doc
    assert "doesn't write yet" not in doc and "RAW files are written in place, like" not in doc
