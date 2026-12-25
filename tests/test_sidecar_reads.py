"""A RAW's XMP sidecar wins wherever PhotoShell reads the RAW's fields (badges,
viewer, both search engines, the catalog, the map, the inbox); a field the
sidecar lacks falls back to the RAW."""

import json
import os
import subprocess
import time

import pytest

import inbox
from script_helpers import make_nef, needs_tools, run_script

pytestmark = needs_tools("convert", "exiftool", "python3")


def _xmp(path, *assignments):
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-n"] + list(assignments) + [str(path)], check=True)


@pytest.fixture
def lib(tmp_path):
    """A library with one shoot: a NEF (rating 0, its own caption and keywords) whose sidecar says ★3,
    caption "S" and a GPS position; and a NEF without a sidecar."""
    root = tmp_path / "Photos"
    folder = root / "2026-10-10 Winterthur" / "raw"
    make_nef(folder / "DSC_0001.NEF", {"Model": "NIKON Z 9", "XMP-xmp:Rating": "0",
                                        "IPTC:Caption-Abstract": "Raw caption", "IPTC:Keywords": "rawkw",
                                        "DateTimeOriginal": "2026:10:10 10:00:01"})
    make_nef(folder / "DSC_0002.NEF", {"Model": "NIKON Z 9", "XMP-xmp:Rating": "1"})
    _xmp(folder / "DSC_0001.xmp", "-XMP-xmp:Rating=3", "-XMP-dc:Description=S",
         "-XMP-exif:GPSLatitude=41.5", "-XMP-exif:GPSLongitude=-70.25")
    return root, folder


def _query(client, **body):
    base = {"in": [], "text": [], "regex": [], "filters": [], "has": [], "missing": [], "type": None,
            "tags": [], "is": [], "groups": {"exif": [], "iptc": []}}
    base.update(body)
    r = client.post("/api/query", data=json.dumps(base), content_type="application/json")
    assert r.status_code == 200, r.get_json()
    return [i["name"] for i in r.get_json()["items"]]


def _build(root, mode="build"):
    proc = run_script("catalog_build.sh", ["-d", root / ".photoshell" / "catalog.db", "-m", mode, root], cwd=root)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _summary(client, path, **extra):
    r = client.get("/api/file_metadata", query_string=dict(path=str(path), group="summary", **extra))
    assert r.status_code == 200
    return r.get_json()["metadata"]


def test_sidecar_values_win_everywhere(client, lib):
    root, folder = lib
    nef = folder / "DSC_0001.NEF"
    # the grid's badges
    files = client.get("/api/photos", query_string={"path": str(folder), "badges": 1}).get_json()["files"]
    badges = {f["name"]: f["badges"] for f in files}
    assert badges["DSC_0001.NEF"]["rating"] == 3 and badges["DSC_0001.NEF"]["gps"] is True
    assert badges["DSC_0001.NEF"]["caption"] is True and badges["DSC_0002.NEF"]["rating"] == 1
    assert "DSC_0001.xmp" not in badges                              # a sidecar isn't a photo
    # the viewer and inspector
    meta = _summary(client, nef)
    assert meta["Rating"] == 3 and meta["Caption-Abstract"] == "S"
    assert meta["GPSLatitude"] == 41.5 and meta["GPSLongitude"] == -70.25
    full = client.get("/api/file_metadata", query_string={"path": str(nef), "group": "all"}).get_json()
    assert full["rating"] == 3 and "Sidecar" in [g["name"] for g in full["groups"]]
    # the search without a catalog
    rated = [{"field": "rating", "op": ">=", "value": 3}]
    assert _query(client, scope="folder", folder=str(folder), filters=rated) == ["DSC_0001.NEF"]
    assert _query(client, scope="folder", folder=str(folder), text=["S"], filters=rated) == ["DSC_0001.NEF"]
    # the catalog
    _build(root)
    assert _query(client, scope="library", library=str(root), filters=rated) == ["DSC_0001.NEF"]
    files = client.get("/api/photos", query_string={"path": str(folder), "badges": 1,
                                                    "library": str(root)}).get_json()["files"]
    assert {f["name"]: f["badges"]["rating"] for f in files}["DSC_0001.NEF"] == 3
    # the map
    r = client.post("/api/map_points", data=json.dumps({"source": {"kind": "folder", "path": str(folder)},
                                                         "library": str(root)}), content_type="application/json")
    points = {os.path.basename(p["path"]): p for p in r.get_json()["points"]}
    assert points["DSC_0001.NEF"]["lat"] == 41.5 and points["DSC_0001.NEF"]["lon"] == -70.25
    # the inbox's "now"
    inbox.add(str(nef), "caption", "Suggested", current="Raw caption")
    items = client.get("/api/inbox", query_string={"path": str(folder)}).get_json()["items"]
    assert items[0]["fields"]["caption"]["now"] == "S" and items[0]["fields"]["caption"]["changed_since"] is True


def test_catalog_update_reindexes_on_a_sidecar_change(client, lib):
    root, folder = lib
    _build(root)
    rated5 = [{"field": "rating", "op": ">=", "value": 5}]
    assert _query(client, scope="library", library=str(root), filters=rated5) == []
    time.sleep(0.05)
    _xmp(folder / "DSC_0001.xmp", "-XMP-xmp:Rating=5")              # only the sidecar changes
    _build(root, "update")
    assert _query(client, scope="library", library=str(root), filters=rated5) == ["DSC_0001.NEF"]
    # the grid with the library: the catalog row is fresh again, and says 5
    files = client.get("/api/photos", query_string={"path": str(folder), "badges": 1,
                                                    "library": str(root)}).get_json()["files"]
    assert {f["name"]: f["badges"]["rating"] for f in files}["DSC_0001.NEF"] == 5
    # a sidecar edited after the catalog's last look: the row is stale, the file is read
    time.sleep(0.05)
    _xmp(folder / "DSC_0001.xmp", "-XMP-xmp:Rating=2")
    files = client.get("/api/photos", query_string={"path": str(folder), "badges": 1,
                                                    "library": str(root)}).get_json()["files"]
    assert {f["name"]: f["badges"]["rating"] for f in files}["DSC_0001.NEF"] == 2


def test_field_missing_from_the_sidecar_falls_back_to_the_raw(client, lib):
    root, folder = lib
    meta = _summary(client, folder / "DSC_0001.NEF")
    assert meta["Keywords"] == "rawkw" and meta["Model"] == "NIKON Z 9"
    _build(root)
    assert _query(client, scope="library", library=str(root), text=["rawkw"]) == ["DSC_0001.NEF"]
    assert _query(client, scope="folder", folder=str(folder), text=["rawkw"]) == ["DSC_0001.NEF"]
    # and the parity of the two copies of the field map (the catalog's script and the app)
    import importlib.util
    import sidecars
    from script_helpers import SCRIPTS
    spec = importlib.util.spec_from_file_location("sidecar_fields", SCRIPTS / "lib" / "sidecar_fields.py")
    fields = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fields)
    assert fields.MAPPING == sidecars.MAPPING and fields.READ_ARGS == sidecars.READ_ARGS


def test_search_meta_overlays_sidecars(client, lib):
    root, folder = lib
    r = client.post("/api/search_meta", data=json.dumps({"files": [str(folder / "DSC_0001.NEF")]}),
                    content_type="application/json")
    result = r.get_json()["results"][0]
    assert result["caption"] == "S" and result["keywords"] == "rawkw"


def test_advisory_checks_read_a_raws_sidecar(tmp_path):
    """2.4.1: the pre-run checks read a NEF's sidecar (here: its caption counts as already described)."""
    from functions.advisory_checks import run_advisory_checks
    from script_helpers import make_nef as _nef
    folder = tmp_path / "raw"
    _nef(folder / "DSC_0001.NEF")
    keys = [a["key"] for a in run_advisory_checks(str(folder), {"enable_annotate_desc"})]
    assert "desc_exists" not in keys, keys
    (folder / "DSC_0001.xmp").write_text(
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:description><rdf:Alt>'
        '<rdf:li xml:lang="x-default">A red tram crosses the old town square at dusk</rdf:li>'
        '</rdf:Alt></dc:description></rdf:Description></rdf:RDF></x:xmpmeta>')
    keys = [a["key"] for a in run_advisory_checks(str(folder), {"enable_annotate_desc"})]
    assert "desc_exists" in keys, keys


def test_the_sampled_gps_advisory_is_gone(tmp_path):
    """2.4.3: the GPS note above Run (gpsnote.js) replaces it: photos without GPS give no advisory."""
    from functions.advisory_checks import run_advisory_checks
    from script_helpers import make_nef as _nef
    folder = tmp_path / "raw"
    _nef(folder / "DSC_0001.NEF")
    keys = [a["key"] for a in run_advisory_checks(str(folder), {"enable_annotate_desc", "enable_geo_rename"})]
    assert "gps_missing" not in keys, keys


def test_the_folder_counts_take_a_raws_gps_from_its_sidecar(client, lib):
    """2.4.3: the GPS note above Run counts from the folder summary: a NEF whose sidecar has GPS has GPS."""
    root, folder = lib
    r = client.get("/api/folder_summary", query_string={"path": str(folder), "recursive": "1", "scope": "folder"})
    assert r.status_code == 200, r.get_json()
    summary = r.get_json()
    assert (summary["total"], summary["gps"]) == (2, 1), summary
