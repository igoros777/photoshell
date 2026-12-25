"""ingest.py with a destination that's too small, up front or mid-copy: the card
and the shoot are left clean (Review Focus: "a full destination")."""

import errno
import importlib.util
import io
import os
import signal

import pytest

from script_helpers import SCRIPTS, needs_tools
from test_script_ingest import card, tree  # noqa: F401  (fixture)

pytestmark = needs_tools("convert", "exiftool", "python3")

CATEGORIES = "photo_cameras\tphoto_cameras\tZ9\tphotos;photos/jpg;photos/raw;videos;videos/original\n"


@pytest.fixture
def engine(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("ingest_engine", SCRIPTS / "lib" / "ingest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    previous = signal.getsignal(signal.SIGTERM)
    yield module
    signal.signal(signal.SIGTERM, previous)


def _main(engine, card, lib, capsys, monkeypatch):  # noqa: F811
    monkeypatch.setattr("sys.stdin", io.StringIO(CATEGORIES))
    rc = engine.main(["--source", str(card), "--library", str(lib), "--name", "Winterthur", "--categories", "-",
                      "--config", str(SCRIPTS / "photofolders.config.sh"),
                      "--photofolders", str(SCRIPTS / "photofolders.sh")])
    return rc, capsys.readouterr()


def _temps(*roots):
    return [os.path.join(f, n) for r in roots for f, _, names in os.walk(r) for n in names if n.endswith(".ps-ingest")]


def test_ingest_refuses_a_destination_without_room(engine, card, tmp_path, capsys, monkeypatch):  # noqa: F811
    lib = tmp_path / "lib"
    lib.mkdir()
    before = tree(card)
    monkeypatch.setattr(engine, "_free", lambda path: 1000)
    rc, out = _main(engine, card, lib, capsys, monkeypatch)
    assert rc == 1 and "not enough space" in out.err
    assert tree(card) == before and os.listdir(lib) == [] and _temps(card, lib) == []


def test_ingest_stops_cleanly_when_the_disk_fills(engine, card, tmp_path, capsys, monkeypatch):  # noqa: F811
    lib = tmp_path / "lib"
    lib.mkdir()
    before = tree(card)
    calls = []
    real = engine._copy_hashing

    def full_after_one(src, tmp, progress=None):
        calls.append(1)
        if len(calls) == 1:
            return real(src, tmp, progress)
        with open(src, "rb") as fi, open(tmp, "wb") as fo:
            fo.write(fi.read(10))                      # a partial copy, then the disk is full
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(engine, "_copy_hashing", full_after_one)
    rc, out = _main(engine, card, lib, capsys, monkeypatch)
    assert rc == 3 and "the destination is full" in out.out
    shoot = lib / "2026-10-10 Winterthur"
    copied = [p for p in shoot.rglob("DSC_*") if p.is_file()]
    assert len(copied) == 1 and _temps(card, shoot) == []
    records = (shoot / ".photoshell" / "ingested.jsonl").read_text().splitlines()
    assert len(records) == 1
    assert tree(card) == before
