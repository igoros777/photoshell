"""Exact paths for destructive endpoints; search_meta and structured-search input checks."""

import json

from script_helpers import make_jpeg, needs_tools, read_tag


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def test_catalog_remove_requires_exact_path(client, tmp_path):
    db = tmp_path / "2024-wedding" / ".photoshell" / "catalog.db"
    db.parent.mkdir(parents=True)
    db.write_bytes(b"sqlite")
    r = _post(client, "/api/catalog/remove", {"path": str(tmp_path / "2024")})
    assert 400 <= r.status_code < 500
    assert db.exists()


def test_validate_folder_still_prefix_matches(client, tmp_path):
    (tmp_path / "2024-wedding").mkdir()
    r = client.get("/api/validate_folder", query_string={"path": str(tmp_path / "2024")})
    assert "2024-wedding" in json.dumps(r.get_json())


@needs_tools("convert", "exiftool")
def test_search_meta_numeric_keywords(client, tmp_path):
    jpg = make_jpeg(tmp_path / "a.jpg", {"Keywords": ["2017", "USA"]})
    r = _post(client, "/api/search_meta", {"files": [str(jpg)]})
    assert r.status_code == 200
    assert r.get_json()["results"][0]["keywords"] == "2017, USA"


def test_search_meta_rejects_newline_paths(client):
    r = _post(client, "/api/search_meta", {"files": ["/tmp/x.jpg\n-if\n1"]})
    assert r.status_code == 200
    assert r.get_json()["results"] == []


@needs_tools("convert", "exiftool")
def test_search_meta_newline_cannot_inject_writes(client, tmp_path):
    jpg = make_jpeg(tmp_path / "a.jpg", {"Keywords": "orig"})
    _post(client, "/api/search_meta", {"files": [str(jpg) + "\n-Keywords=PWNED"]})
    assert read_tag(jpg, "Keywords") == "orig"
    assert not (tmp_path / "a.jpg_original").exists()


def test_field_name_validation():
    from functions.structured_search import is_valid_field_name
    for ok in ("FNumber", "Caption-Abstract", "EXIF:FNumber", "XMP-dc:Subject", "GPSLatitude"):
        assert is_valid_field_name(ok), ok
    for bad in ("Keywords=", "-Keywords", "a b", "", "All:*", "x\n-if"):
        assert not is_valid_field_name(bad), bad


def test_structured_rejects_assignment_field(client, tmp_path):
    r = _post(client, "/api/search/structured",
              {"path": str(tmp_path), "filters": [{"field": "Keywords=", "op": "contains",
                                                   "value": "x"}]})
    assert r.status_code == 400
    assert r.get_json() == {"error": "Invalid field name: Keywords="}


def test_field_name_rejects_trailing_newline():
    from functions.structured_search import is_valid_field_name
    assert not is_valid_field_name("FNumber\n")
