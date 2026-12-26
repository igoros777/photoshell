"""Shared pytest fixtures for PhotoShell tests."""

import os
import sys
import tempfile

import pytest

# Add Flask app to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ui", "flask"))

from app import app as flask_app


@pytest.fixture
def client():
    """Flask test client."""
    flask_app.config["TESTING"] = True
    with flask_app.test_client() as c:
        yield c


@pytest.fixture
def photo_dir(tmp_path):
    """Temporary directory with a few fake photo files."""
    for name in ["photo1.jpg", "photo2.jpg", "photo3.png"]:
        (tmp_path / name).write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 100)
    return str(tmp_path)


@pytest.fixture
def empty_dir(tmp_path):
    """Temporary empty directory."""
    d = tmp_path / "empty"
    d.mkdir()
    return str(d)


@pytest.fixture(autouse=True)
def _fresh_exiftool_service():
    """Each test gets its own pooled exiftool processes (closed afterwards)."""
    import exiftool_service
    yield
    exiftool_service.reset()


@pytest.fixture(autouse=True)
def _isolated_photoshell_cache(tmp_path, monkeypatch):
    """Scripts cache geocoding results; never let a test touch ~/.cache, nor
    the user's settings and offline places in ~/.local/share."""
    monkeypatch.setenv("PHOTOSHELL_CACHE_DIR", str(tmp_path / "photoshell-cache"))
    monkeypatch.setenv("PHOTOSHELL_DATA_DIR", str(tmp_path / "photoshell-data"))
    monkeypatch.delenv("PHOTOSHELL_PROGRESS", raising=False)
    # cloud models: the key file in scratch, and never a key from the user's shell (a stub test
    # must not be able to make a paid call), nor a real provider URL left over
    monkeypatch.setenv("PHOTOSHELL_CONFIG_DIR", str(tmp_path / "photoshell-config"))
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY",
                 "PHOTOSHELL_AI_BASE_ANTHROPIC", "PHOTOSHELL_AI_BASE_OPENAI", "PHOTOSHELL_AI_BASE_GOOGLE",
                 "PHOTOSHELL_AI_KEY", "PHOTOSHELL_AI_PLAN", "PHOTOSHELL_AI_CACHE"):
        monkeypatch.delenv(name, raising=False)
    # Protect RAW originals (2.6): off unless a test turns it on, so the 2.5.0 tests keep their meaning
    # (with no setting at all the scripts default to on)
    monkeypatch.setenv("PHOTOSHELL_RAW_PROTECT", "0")


@pytest.fixture
def cloud_stub(monkeypatch):
    """A stand-in for the three providers' APIs on localhost (see cloud_stub.py)."""
    from cloud_stub import CloudStub
    stub = CloudStub()
    for provider in ("ANTHROPIC", "OPENAI", "GOOGLE"):
        monkeypatch.setenv("PHOTOSHELL_AI_BASE_" + provider, stub.url)
    yield stub
    stub.close()
