"""POST /api/query and GET /api/query/folders against a real catalog (and the exiftool fallback)."""

import json
import os
import shutil
import sqlite3

import pytest

from script_helpers import make_jpeg, needs_tools, run_script

pytestmark = needs_tools("convert", "exiftool", "sqlite3")

GPS = {"GPSLatitude": "39.87", "GPSLatitudeRef": "N", "GPSLongitude": "75.67", "GPSLongitudeRef": "W"}


def _build(lib):
    proc = run_script("catalog_build.sh", ["-d", lib / ".photoshell" / "catalog.db", lib], cwd=lib)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.fixture
def library(tmp_path):
    lib = tmp_path / "Photos"
    make_jpeg(lib / "2024-07 Acadia" / "a1.jpg", {
        "IPTC:Caption-Abstract": "Sunrise on Cadillac", "IPTC:Keywords": ["acadia", "sunrise"],
        "Model": "X-T3", "ISO": "200", "FNumber": "8", "DateTimeOriginal": "2024:07:10 05:30:00"})
    make_jpeg(lib / "2025-05 Longwood Gardens" / "l1.jpg", dict(GPS, **{
        "IPTC:Caption-Abstract": "Main fountain show", "IPTC:Keywords": ["fountain", "garden"],
        "Model": "X-T3", "ISO": "6400", "FNumber": "2.8", "DateTimeOriginal": "2025:05:18 21:10:00",
        "XMP-xmp:Rating": "4"}))
    make_jpeg(lib / "2025-05 Longwood Gardens" / "l2.jpg", {
        "IPTC:Caption-Abstract": "Orchid house", "IPTC:Keywords": ["orchid"], "Model": "iPhone 15",
        "ISO": "400", "FNumber": "1.8", "DateTimeOriginal": "2025:05:18 14:00:00", "XMP-xmp:Rating": "-1"})
    make_jpeg(lib / "2025-05 Longwood Gardens" / "l3.jpg", {"Model": "X-T3", "ISO": "800"})
    make_jpeg(lib / "2025-06 Beach" / "processed" / "exports" / "b1.jpg", {
        "IPTC:Caption-Abstract": "Beach fountain", "IPTC:Keywords": ["beach"], "Model": "X-T3",
        "ISO": "100", "FNumber": "11", "DateTimeOriginal": "2025:06:02 10:00:00"})
    make_jpeg(lib / "2025-06 Beach" / "analyzed" / "0001_b1.jpg", {"IPTC:Caption-Abstract": "Beach fountain"})
    _build(lib)
    return lib


def _query(client, status=200, **body):
    base = {"in": [], "text": [], "regex": [], "filters": [], "has": [], "missing": [], "type": None,
            "tags": [], "is": [], "groups": {"exif": [], "iptc": []}}
    base.update(body)
    r = client.post("/api/query", data=json.dumps(base), content_type="application/json")
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _names(data):
    return [i["name"] for i in data["items"]]


def test_query_library_in_terms_and_text(client, library):
    data = _query(client, scope="library", library=str(library), **{"in": ["2025", "longwood"]}, text=["fountain"])
    assert data["engine"] == "catalog"
    assert _names(data) == ["l1.jpg"]
    item = data["items"][0]
    assert item["folder"] == "2025-05 Longwood Gardens"
    assert item["path"] == str(library / "2025-05 Longwood Gardens" / "l1.jpg")
    assert item["missing"] is False and item["ext"] == ".jpg"
    assert item["badges"] == {"gps": True, "caption": True, "keywords": 2, "raw": False, "video": False,
                              "rating": 4, "pick": False}
    # without in: terms, every fountain in the library (never Blur's analyzed/ copy)
    data = _query(client, scope="library", library=str(library), text=["fountain"])
    assert _names(data) == ["l1.jpg", "b1.jpg"] and data["total"] == 2
    assert data["items"][1]["folder"] == "2025-06 Beach/processed/exports"


def test_query_in_terms_are_literal(client, tmp_path):
    lib = tmp_path / "lib"
    for folder in ("50% off", "5 off", "a_b", "axb", "Zoë's Trip"):
        make_jpeg(lib / folder / "p.jpg")
    _build(lib)

    def folders(term):
        data = _query(client, scope="library", library=str(lib), **{"in": [term]})
        return [i["folder"] for i in data["items"]]

    assert folders("50%") == ["50% off"]
    assert folders("a_b") == ["a_b"]
    assert folders("zoë's") == ["Zoë's Trip"]


def test_query_filters_ranges_and_missing(client, library):
    lib = str(library)
    assert _names(_query(client, scope="library", library=lib,
                         filters=[{"field": "iso", "op": ">", "value": 3200}])) == ["l1.jpg"]
    assert _names(_query(client, scope="library", library=lib,
                         filters=[{"field": "f", "op": "range", "min": 1.5, "max": 3}])) == ["l1.jpg", "l2.jpg"]
    assert _names(_query(client, scope="library", library=lib,
                         filters=[{"field": "date", "op": "prefix", "value": "2024-07"}])) == ["a1.jpg"]
    assert _names(_query(client, scope="library", library=lib,
                         filters=[{"field": "camera", "op": "contains", "value": "iphone"}])) == ["l2.jpg"]
    assert _names(_query(client, scope="library", library=lib, has=["gps"])) == ["l1.jpg"]
    assert _names(_query(client, scope="library", library=lib, missing=["caption"])) == ["l3.jpg"]


def test_query_marks_missing_files(client, library):
    os.remove(library / "2025-05 Longwood Gardens" / "l2.jpg")
    data = _query(client, scope="library", library=str(library), text=["orchid"])
    assert _names(data) == ["l2.jpg"] and data["items"][0]["missing"] is True
    every = _query(client, scope="library", library=str(library), paths_only=True,
                   **{"in": ["longwood"]})
    assert every["total"] == 3 and len(every["paths"]) == 3
    assert every["missing"] == [str(library / "2025-05 Longwood Gardens" / "l2.jpg")]


def test_query_paging(client, library):
    first = _query(client, scope="library", library=str(library), per_page=2, page=1)
    second = _query(client, scope="library", library=str(library), per_page=2, page=2)
    assert first["total"] == 5 and first["has_more"] and len(first["items"]) == 2
    assert _names(first) + _names(second) == ["a1.jpg", "l1.jpg", "l2.jpg", "l3.jpg"]


def test_query_folder_scope_uses_catalog_under_library(client, library):
    folder = library / "2025-05 Longwood Gardens"
    data = _query(client, scope="folder", folder=str(folder), library=str(library), text=["fountain"])
    assert data["engine"] == "catalog" and _names(data) == ["l1.jpg"]
    assert data["items"][0]["folder"] == ""
    # folder limits stay relative to the library
    data = _query(client, scope="folder", folder=str(folder), library=str(library), **{"in": ["longwood"]})
    assert data["total"] == 3
    level = _query(client, scope="folder", folder=str(library / "2025-06 Beach"), library=str(library),
                   this_level=True)
    assert level["total"] == 0


QUERIES = [
    {"text": ["fountain"]},
    {"filters": [{"field": "iso", "op": ">", "value": 3200}]},
    {"filters": [{"field": "f", "op": "range", "min": 1.5, "max": 3}]},
    {"filters": [{"field": "date", "op": "prefix", "value": "2025-05-18"}]},
    {"has": ["gps"]},
    {"missing": ["caption"]},
    {"groups": {"exif": ["iphone"], "iptc": []}},
    {"groups": {"exif": [], "iptc": ["orchid"]}},
    {"regex": ["^l[12]\\."]},
    {"tags": [{"tag": "EXIF:Model", "op": "eq", "value": "x-t3"}]},
    {"filters": [{"field": "rating", "op": ">=", "value": 3}]},
    {"is": ["reject"]},
    {"has": ["rating"]},
]


def test_query_folder_scope_falls_back_to_exiftool(client, library, tmp_path):
    inside = library / "2025-05 Longwood Gardens"
    outside = tmp_path / "Elsewhere" / "Longwood copy"
    shutil.copytree(inside, outside)
    for body in QUERIES:
        cat = _query(client, scope="folder", folder=str(inside), library=str(library), **body)
        exif = _query(client, scope="folder", folder=str(outside), library=str(library), **body)
        assert cat["engine"] == "catalog" and exif["engine"] == "exiftool"
        assert _names(cat) == _names(exif), body
        strip = lambda items: [{k: v for k, v in i["badges"].items() if k != "pick"} for i in items]  # noqa: E731
        assert strip(cat["items"]) == strip(exif["items"]), body
        # a pick is known in the library only (the copy is outside it)
        assert {i["badges"]["pick"] for i in cat["items"]} <= {False}
        assert {i["badges"]["pick"] for i in exif["items"]} <= {None}
    # no library at all: exiftool too
    data = _query(client, scope="folder", folder=str(outside), text=["fountain"])
    assert data["engine"] == "exiftool" and _names(data) == ["l1.jpg"]


def test_query_exiftool_reads_any_tag(client, library, tmp_path):
    outside = tmp_path / "other"
    make_jpeg(outside / "r.jpg", {"XMP-dc:Rights": "CC0"})
    make_jpeg(outside / "s.jpg")
    tag = [{"tag": "XMP-dc:Rights", "op": "eq", "value": "cc0"}]
    data = _query(client, scope="folder", folder=str(outside), tags=tag)
    assert _names(data) == ["r.jpg"] and data["notes"] == []
    data = _query(client, scope="library", library=str(library), tags=tag)
    assert data["notes"] == ["tag:XMP-dc:Rights isn't in the library catalog; ignored"]


def test_query_library_without_catalog(client, tmp_path):
    lib = tmp_path / "nocat"
    make_jpeg(lib / "a.jpg")
    data = _query(client, scope="library", library=str(lib), text=["x"])
    assert data["engine"] == "none" and data["items"] == [] and data["total"] == 0
    assert data["notes"] == ["library catalog not built"]


def test_query_folders_suggestions(client, library):
    r = client.get("/api/query/folders", query_string={"library": str(library), "prefix": "LONG"})
    assert r.status_code == 200
    assert r.get_json()["folders"] == ["2025-05 Longwood Gardens"]
    every = client.get("/api/query/folders", query_string={"library": str(library), "prefix": ""}).get_json()
    assert every["folders"] == ["2024-07 Acadia", "2025-05 Longwood Gardens", "2025-06 Beach", "exports", "processed"]


def test_query_rejects_paths_outside_library(client, library, tmp_path):
    db = library / ".photoshell" / "catalog.db"
    outside = tmp_path / "secret" / "s.jpg"
    make_jpeg(outside, {"IPTC:Caption-Abstract": "fountain"})
    conn = sqlite3.connect(str(db))
    conn.execute("INSERT INTO photos (file_path, file_name, caption) VALUES (?, ?, ?)",
                 (str(outside), "s.jpg", "fountain"))
    conn.commit()
    conn.close()
    data = _query(client, scope="library", library=str(library), text=["fountain"])
    assert str(outside) not in [i["path"] for i in data["items"]]
    _query(client, 400, scope="library", library="relative/folder")
    _query(client, 400, scope="library", library=str(tmp_path / "missing"))
    _query(client, 400, scope="folder", folder=str(tmp_path / "missing"))
    _query(client, 400, scope="folder")
    _query(client, 400, scope="everywhere", library=str(library))
    _query(client, 400, scope="library", library=str(library), filters=[{"field": "bogus", "op": "contains",
                                                                          "value": "x"}])
    r = client.get("/api/query/folders", query_string={"library": str(tmp_path / "missing")})
    assert r.status_code == 400


class _FakeResponse:
    def __init__(self, body):
        self._body = json.dumps(body).encode("utf-8")

    def read(self):
        return self._body


def _ai(client, status=200, **body):
    base = {"query": "water show", "model": "stub"}
    base.update(body)
    r = client.post("/api/ai_search", data=json.dumps(base), content_type="application/json")
    assert r.status_code == status, r.get_json()
    return r.get_json()


def test_ai_search_respects_folder_limits(client, library, monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen",
                        lambda req, timeout=None: _FakeResponse({"response": '["fountain", "water"]'}))
    data = _ai(client, scope="library", library=str(library), **{"in": ["longwood"]})
    assert [i["name"] for i in data["items"]] == ["l1.jpg"]
    assert data["items"][0]["folder"] == "2025-05 Longwood Gardens" and data["items"][0]["relevance"] >= 1
    assert "fountain" in data["keywords"]
    everywhere = _ai(client, scope="library", library=str(library))
    assert sorted(i["name"] for i in everywhere["items"]) == ["b1.jpg", "l1.jpg"]
    folder = _ai(client, scope="folder", folder=str(library / "2025-06 Beach"), library=str(library))
    assert [i["name"] for i in folder["items"]] == ["b1.jpg"] and folder["items"][0]["folder"] == "processed/exports"
    # the old panel's request (path, no scope) still gets the old answer
    old = _ai(client, path=str(library))
    assert sorted(r["file"] for r in old["results"]) == ["0001_b1.jpg", "b1.jpg", "l1.jpg"]


def test_ai_search_scope_needs_a_catalog(client, tmp_path, monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen",
                        lambda req, timeout=None: _FakeResponse({"response": '["x"]'}))
    lib = tmp_path / "nocat"
    make_jpeg(lib / "a.jpg")
    data = _ai(client, scope="library", library=str(lib))
    assert data["items"] == [] and data["notes"] == ["library catalog not built"]


def _md5s(folder):
    import hashlib
    return {p.name: hashlib.md5(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_query_tag_names_can_never_become_exiftool_options(client, tmp_path):
    """tag: names go to exiftool as arguments: an option name must stay a (missing) tag."""
    outside = tmp_path / "shoot"
    make_jpeg(outside / "a.jpg", {"IPTC:Caption-Abstract": "first", "Artist": "Ann"})
    make_jpeg(outside / "b.jpg", {"IPTC:Caption-Abstract": "second"})
    before = _md5s(outside)
    for option in ("tagsfromfile", "TagsFromFile", "restore_original", "execute", "overwrite_original",
                   "delete_original", "geotag", "srcfile"):
        r = client.post("/api/query", data=json.dumps({
            "scope": "folder", "folder": str(outside), "in": [], "text": [], "regex": [], "filters": [],
            "has": [], "missing": [], "type": None, "groups": {"exif": [], "iptc": []},
            "tags": [{"tag": option, "op": "eq", "value": "x"}]}), content_type="application/json")
        assert r.status_code == 200, (option, r.get_json())
        assert r.get_json()["engine"] == "exiftool"
    assert _md5s(outside) == before


def test_structured_search_field_names_can_never_become_exiftool_options(client, tmp_path):
    outside = tmp_path / "shoot"
    make_jpeg(outside / "a.jpg", {"IPTC:Caption-Abstract": "first", "Artist": "Ann"})
    make_jpeg(outside / "b.jpg", {"IPTC:Caption-Abstract": "second"})
    before = _md5s(outside)
    import time
    for option in ("tagsfromfile", "restore_original"):
        r = client.post("/api/search/structured", data=json.dumps({
            "photo_dir": str(outside), "filters": [{"field": option, "op": "contains", "value": "x"},
                                                   {"field": "Artist", "op": "contains", "value": "x"}]}),
            content_type="application/json")
        assert r.status_code in (200, 202, 400), r.get_json()
        job = (r.get_json() or {}).get("job_id")
        deadline = time.time() + 30
        while job and time.time() < deadline:
            if client.get("/api/search/structured/status/" + job).get_json().get("status") != "running":
                break
            time.sleep(0.2)
    assert _md5s(outside) == before


def test_query_skips_names_that_are_not_utf8(client, tmp_path):
    import shutil as _sh
    outside = tmp_path / "shoot"
    a = make_jpeg(outside / "a.jpg", {"IPTC:Caption-Abstract": "fountain"})
    _sh.copy(str(a), os.path.join(os.fsencode(str(outside)), b"caf\xe9.jpg"))
    data = _query(client, scope="folder", folder=str(outside), text=["fountain"])
    assert _names(data) == ["a.jpg"]
    assert any("can't be searched" in n for n in data["notes"])



def test_query_library_ratings(client, library):
    assert _names(_query(client, scope="library", library=str(library),
                         filters=[{"field": "rating", "op": ">=", "value": 3}])) == ["l1.jpg"]
    data = _query(client, scope="library", library=str(library), **{"is": ["reject"]})
    assert _names(data) == ["l2.jpg"]
    assert data["items"][0]["badges"]["rating"] == -1 and data["items"][0]["badges"]["pick"] is False


def test_query_in_hash_term(client, tmp_path):
    lib = tmp_path / "lib"
    make_jpeg(lib / "#1" / "f.jpg")
    make_jpeg(lib / "x1" / "g.jpg")
    _build(lib)
    data = _query(client, scope="library", library=str(lib), **{"in": ["#1"]})
    assert data["engine"] == "catalog" and _names(data) == ["f.jpg"]
    data = _query(client, scope="folder", folder=str(lib), **{"in": ["#1"]})
    assert data["engine"] == "exiftool" and _names(data) == ["f.jpg"]
