"""scripts/lib/geonames.py: offline places from GeoNames (download, reverse, forward, foreign)."""

import json
import os
import subprocess
import sys
import zipfile

import pytest

from script_helpers import SCRIPTS

GEONAMES = SCRIPTS / "lib" / "geonames.py"

# geonameid, name, ascii, alternates, lat, lon, class, code, country, cc2, admin1, admin2, admin3, admin4,
# population, elevation, dem, timezone, modified
CITIES = [
    (2657896, "Zürich", "Zurich", "", 47.36667, 8.55, "CH", "ZH", 341730),
    (4282757, "Zurich", "Zurich", "", 39.23362, -99.43426, "US", "KS", 1200),
    (4141363, "Lewes", "Lewes", "", 38.7745, -75.1393, "US", "DE", 3300),
    (2988507, "Paris", "Paris", "", 48.85341, 2.3488, "FR", "11", 2138551),
    (4717560, "Paris", "Paris", "", 33.66094, -95.55551, "US", "TX", 25171),
    (4647963, "Paris", "Paris", "", 36.302, -88.32671, "US", "TN", 10156),
    (6167865, "Toronto", "Toronto", "", 43.70011, -79.4163, "CA", "08", 2600000),
    (9000001, "Eastend", "Eastend", "", -16.5, 179.95, "FJ", "03", 1500),
    (9000002, "Polar", "Polar", "", 89.95, 10.0, "NO", "21", 1000),
]
ADMIN1 = ["CH.ZH\tZürich\tZurich\t2657895", "US.KS\tKansas\tKansas\t4273857", "US.DE\tDelaware\tDelaware\t4142224",
          "FR.11\tÎle-de-France\tIle-de-France\t3012874", "US.TX\tTexas\tTexas\t4736286",
          "US.TN\tTennessee\tTennessee\t4662168", "CA.08\tOntario\tOntario\t6093943",
          "FJ.03\tNorthern\tNorthern\t2205405", "NO.21\tSvalbard\tSvalbard\t7535696"]
COUNTRIES = ["CH\tCHE\t756\tSZ\tSwitzerland\tBern", "US\tUSA\t840\tUS\tUnited States\tWashington",
             "FR\tFRA\t250\tFR\tFrance\tParis", "CA\tCAN\t124\tCA\tCanada\tOttawa", "FJ\tFJI\t242\tFJ\tFiji\tSuva",
             "NO\tNOR\t578\tNO\tNorway\tOslo", "DE\tDEU\t276\tGM\tGermany\tBerlin"]


def make_source(folder):
    """A GeoNames download folder in miniature; returns its file:// URL."""
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for gid, name, ascii_name, alt, lat, lon, cc, a1, pop in CITIES:
        rows.append("\t".join(str(v) for v in (gid, name, ascii_name, alt, lat, lon, "P", "PPL", cc, "", a1, "", "",
                                                  "", pop, "", "400", "Europe/Zurich", "2024-01-01")))
    with zipfile.ZipFile(folder / "cities1000.zip", "w") as z:
        z.writestr("cities1000.txt", "\n".join(rows) + "\n")
    (folder / "admin1CodesASCII.txt").write_text("\n".join(ADMIN1) + "\n", encoding="utf-8")
    (folder / "countryInfo.txt").write_text("# GeoNames countryInfo\n#ISO\tISO3\tISO-Numeric\tfips\tCountry\tCapital\n"
                                            + "\n".join(COUNTRIES) + "\n", encoding="utf-8")
    return "file://" + str(folder)


def geonames(*args, env=None):
    run_env = dict(os.environ)
    run_env.update(env or {})
    return subprocess.run([sys.executable, str(GEONAMES)] + [str(a) for a in args], capture_output=True,
                          text=True, env=run_env, timeout=60)


@pytest.fixture
def places(tmp_path):
    url = make_source(tmp_path / "source")
    folder = tmp_path / "data" / "geonames"
    proc = geonames("download", folder, env={"PHOTOSHELL_GEONAMES_URL": url, "PHOTOSHELL_PROGRESS": "1"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return folder


def test_download_builds_the_table(tmp_path, places):
    info = json.loads((places / "info.json").read_text())
    assert info["count"] == len(CITIES) and info["source"].startswith("file://") and info["date"]
    rows = [line.split("\t") for line in (places / "places.tsv").read_text(encoding="utf-8").splitlines()]
    zurich = next(r for r in rows if r[0] == "Zürich")
    assert zurich == ["Zürich", "Zurich", "47.36667", "8.55", "ZH", "Zürich", "CH", "Switzerland", "341730"]
    lewes = next(r for r in rows if r[0] == "Lewes")
    assert (lewes[4], lewes[5], lewes[6], lewes[7]) == ("DE", "Delaware", "US", "United States")
    assert sorted(os.listdir(places)) == ["index.json", "info.json", "places.tsv"]
    # progress lines, and nothing left behind on a failed download
    proc = geonames("download", tmp_path / "other", env={"PHOTOSHELL_GEONAMES_URL": "file:///no/such/folder",
                                                         "PHOTOSHELL_PROGRESS": "1"})
    assert proc.returncode == 2 and "Error" in proc.stderr
    assert not (tmp_path / "other").exists() or os.listdir(tmp_path / "other") == []
    # a second download replaces the table whole
    url = make_source(tmp_path / "source")
    again = geonames("download", places, env={"PHOTOSHELL_GEONAMES_URL": url, "PHOTOSHELL_PROGRESS": "1"})
    assert again.returncode == 0 and "@@progress" in again.stdout
    assert sorted(os.listdir(places)) == ["index.json", "info.json", "places.tsv"]


def test_reverse_nearest_within_25km(places):
    proc = geonames("reverse", places, 38.78, -75.15)              # ~1 km from Lewes
    assert proc.returncode == 0 and proc.stdout.strip() == "Lewes, DE, USA"
    proc = geonames("reverse", places, 47.37, 8.54)
    assert proc.stdout.strip() == "Zürich, Zürich, Switzerland"
    assert geonames("reverse", places, 43.70, -79.42).stdout.strip() == "Toronto, ON, Canada"
    proc = geonames("reverse", places, 38.7745 + 0.2, -75.1393)    # ~22 km north: still Lewes
    assert proc.returncode == 0 and proc.stdout.strip().startswith("Lewes")
    proc = geonames("reverse", places, 38.7745 + 0.25, -75.1393)   # ~28 km: nothing
    assert proc.returncode == 1 and proc.stdout == ""


def test_forward_most_populous_and_narrowing(places):
    proc = geonames("forward", places, "Zurich")
    assert proc.returncode == 0
    coords, label = proc.stdout.rstrip("\n").split("\t")
    assert coords == "47.36667 8.55 city" and label == "Zürich, Zürich, Switzerland"
    assert "of 2 places named Zurich" in proc.stderr
    out = geonames("forward", places, "Zurich, KS").stdout
    assert out.startswith("39.23362 -99.43426 city\t") and out.rstrip().endswith("Zurich, KS, USA")
    assert geonames("forward", places, "Lewes, DE").stdout.startswith("38.7745 -75.1393 city\tLewes, DE, USA")
    assert geonames("forward", places, "paris, texas").stdout.startswith("33.66094 -95.55551 ")
    assert geonames("forward", places, "Paris, United States").stdout.startswith("33.66094 ")
    assert geonames("forward", places, "Paris, France").stdout.startswith("48.85341 2.3488 city\tParis, Île-de-France, France")
    assert "of 3 places named Paris" in geonames("forward", places, "Paris").stderr
    assert geonames("forward", places, "Toronto, Ontario, Canada").stdout.endswith("Toronto, ON, Canada\n")
    nothing = geonames("forward", places, "Atlantis")
    assert nothing.returncode == 1 and nothing.stdout == ""
    assert geonames("forward", places, "Zurich, France").returncode == 1


def test_places_edges(places):
    assert geonames("forward", places, "Zürich").stdout == geonames("forward", places, "ZURICH ").stdout
    assert geonames("forward", places, "  zürich ,  switzerland").stdout.startswith("47.36667 8.55 ")
    assert geonames("reverse", places, 30.0, -40.0).returncode == 1           # the open Atlantic
    across = geonames("reverse", places, -16.5, -179.95)                       # ~10.7 km over the antimeridian
    assert across.returncode == 0 and across.stdout.startswith("Eastend")
    assert geonames("reverse", places, 89.9, -170.0).stdout.startswith("Polar")  # ~17 km across the pole
    for bad in (("reverse", places, "x", "1"), ("reverse", places, 91, 0), ("reverse", places, 0, 181)):
        assert geonames(*bad).returncode == 2
    missing = geonames("reverse", places.parent / "none", 47.37, 8.54)
    assert missing.returncode == 2 and "offline places" in missing.stderr


def test_foreign(places):
    for query, want in (("Zurich, Switzerland", 0), ("Lewes, DE", 1), ("Paris, France", 0), ("Toronto, Canada", 1),
                        ("Zurich", 1), ("Los Angeles, CA", 1), ("Berlin, Germany", 0), ("Somewhere, DEU", 0),
                        ("Austin, TX, USA", 1), ("Bern, CH", 0), ("Seattle, Washington", 1), ("Quebec City, QC", 1)):
        proc = geonames("foreign", query, places)
        assert proc.returncode == want, (query, proc.returncode, proc.stderr)


def test_failed_download_keeps_the_old_places(tmp_path, places, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("geonames_mod", GEONAMES)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setenv("PHOTOSHELL_GEONAMES_URL", make_source(tmp_path / "source"))
    real = os.rename
    calls = []

    def flaky(a, b):
        calls.append((a, b))
        if len(calls) == 2:                   # the new folder into place
            raise OSError(28, "No space left on device")
        return real(a, b)
    monkeypatch.setattr(mod.os, "rename", flaky)
    with pytest.raises(OSError):
        mod.download(str(places))
    monkeypatch.setattr(mod.os, "rename", real)
    assert json.loads((places / "info.json").read_text())["count"] == len(CITIES)
    assert sorted(p.name for p in places.parent.iterdir()) == ["geonames"]


MORE_CITIES = [(2759794, "Amsterdam", "Amsterdam", "", 52.37403, 4.88969, "NL", "07", 741636),
               (6324733, "St. John's", "St. John's", "", 47.56494, -52.70931, "CA", "05", 99182),
               (3936456, "Lima", "Lima", "", -12.04318, -77.02824, "PE", "15", 7737002)]
MORE_ADMIN1 = ["NL.07\tNorth Holland\tNorth Holland\t2749879", "CA.05\tNewfoundland and Labrador\t"
               "Newfoundland and Labrador\t6354959", "PE.15\tLima\tLima\t3936451"]
MORE_COUNTRIES = ["NL\tNLD\t528\tNL\tNetherlands\tAmsterdam", "PE\tPER\t604\tPE\tPeru\tLima"]


def test_foreign_two_letter_codes_shared_with_a_state_or_province(tmp_path, monkeypatch):
    """2.4.1: NL, PE, DE… are Canadian provinces or US states and countries: the place decides."""
    mod = sys.modules[__name__]
    monkeypatch.setattr(mod, "CITIES", CITIES + MORE_CITIES)
    monkeypatch.setattr(mod, "ADMIN1", ADMIN1 + MORE_ADMIN1)
    monkeypatch.setattr(mod, "COUNTRIES", COUNTRIES + MORE_COUNTRIES)
    folder = tmp_path / "data" / "geonames"
    url = make_source(tmp_path / "source")
    assert geonames("download", folder, env={"PHOTOSHELL_GEONAMES_URL": url}).returncode == 0
    for query, want in (("Amsterdam, NL", 0), ("St. John's, NL", 1), ("Lima, PE", 0), ("Lewes, DE", 1),
                        ("Nowhere, NL", 1), ("Berlin, DE", 1), ("Toronto, ON", 1)):
        proc = geonames("foreign", query, folder)
        assert proc.returncode == want, (query, proc.returncode, proc.stderr)


def test_a_new_download_sweeps_what_a_stopped_one_left(tmp_path, places):
    stale = places.parent / ".geonames-abc123"
    (stale / "x").mkdir(parents=True)
    old = places.parent / "geonames.old-999"
    old.mkdir()
    url = make_source(tmp_path / "source2")
    assert geonames("download", places, env={"PHOTOSHELL_GEONAMES_URL": url}).returncode == 0
    assert sorted(p.name for p in places.parent.iterdir()) == ["geonames"]


def test_a_cancelled_download_leaves_no_folder(tmp_path):
    import http.server
    import threading
    import time
    source = tmp_path / "source"
    make_source(source)

    class Slow(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(source), **kw)

        def do_GET(self):
            time.sleep(5)                       # long enough to be stopped mid-download
            return super().do_GET()

        def log_message(self, *a):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        folder = tmp_path / "data" / "geonames"
        env = dict(os.environ, PHOTOSHELL_GEONAMES_URL="http://127.0.0.1:%d" % server.server_address[1])
        proc = subprocess.Popen([sys.executable, str(GEONAMES), "download", str(folder)], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.time() + 10
        while time.time() < deadline and not any(p.name.startswith(".geonames-") for p in folder.parent.glob(".*")):
            time.sleep(0.05)
        assert any(p.name.startswith(".geonames-") for p in folder.parent.glob(".*"))
        proc.send_signal(15)
        proc.wait(timeout=20)
        assert proc.returncode != 0
        assert [p.name for p in folder.parent.iterdir()] == []
    finally:
        server.shutdown()
