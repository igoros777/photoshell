"""functions/query.py: a parsed query -> SQL over the catalog's columns (pure)."""

import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ui", "flask"))

from functions import query as Q  # noqa: E402

LIB = "/lib"


def _q(**parts):
    base = {"in": [], "text": [], "regex": [], "filters": [], "has": [], "missing": [], "type": None,
            "tags": [], "is": [], "groups": {"exif": [], "iptc": []}}
    base.update(parts)
    return Q.normalize(base)


def _where(**parts):
    sql, params, notes = Q.compile_query(_q(**parts), in_root=LIB, scope_dir=LIB, tag_columns=Q.TAG_COLUMNS)
    return sql, params, notes


def _db(rows):
    conn = sqlite3.connect(":memory:")
    Q.create_table(conn)
    Q.register_functions(conn)
    for row in rows:
        cols = ", ".join(row)
        conn.execute("INSERT INTO photos (%s) VALUES (%s)" % (cols, ",".join("?" * len(row))), list(row.values()))
    return conn


def _match(rows, **parts):
    conn = _db(rows)
    sql, params, notes = _where(**parts)
    return [r[0] for r in conn.execute("SELECT file_name FROM photos WHERE %s ORDER BY file_name" % sql, params)]


def _row(path, **cols):
    return dict(file_path=path, file_name=os.path.basename(path), **cols)


def test_scope_and_default_media_type():
    sql, params, notes = _where()
    assert sql == "substr(file_path, 1, ?) = ? AND ps_visible(file_path, ?, ?) AND ps_kind(file_name) = ?"
    assert params == [5, "/lib/", "/lib", 0, "photo"]
    assert notes == []


def test_this_level_only():
    sql, params, _ = Q.compile_query(_q(), in_root=LIB, scope_dir="/lib/a", this_level=True,
                                     tag_columns=Q.TAG_COLUMNS)
    assert sql.startswith("ps_dirname(file_path) = ? AND")
    assert params[0] == "/lib/a"


def test_in_terms_are_literal_case_insensitive_and_relative():
    sql, params, _ = _where(**{"in": ["Longwood"]})
    assert "instr(ps_fold(ps_reldir(file_path, ?)), ?) > 0" in sql
    assert params[-2:] == ["/lib", "longwood"]
    rows = [_row("/lib/50% off/a.jpg"), _row("/lib/5 off/b.jpg"), _row("/lib/a_b/c.jpg"), _row("/lib/axb/d.jpg"),
            _row("/lib/Zoë's Trip/e.jpg"), _row("/lib/#1/f.jpg")]
    assert _match(rows, **{"in": ["50%"]}) == ["a.jpg"]
    assert _match(rows, **{"in": ["a_b"]}) == ["c.jpg"]
    assert _match(rows, **{"in": ["ZOË'S"]}) == ["e.jpg"]
    assert _match(rows, **{"in": ["#1"]}) == ["f.jpg"]
    # the library's own name is not part of the relative path
    assert _match(rows, **{"in": ["lib"]}) == []


def test_in_terms_all_must_appear():
    rows = [_row("/lib/2025/Longwood Gardens/a.jpg"), _row("/lib/2024/Longwood Gardens/b.jpg"),
            _row("/lib/2025/Beach/c.jpg")]
    assert _match(rows, **{"in": ["2025", "longwood"]}) == ["a.jpg"]


def test_free_text_searches_text_columns():
    rows = [_row("/lib/a.jpg", caption="A Fountain at dusk"), _row("/lib/b.jpg", keywords="fountain, park"),
            _row("/lib/c.jpg", headline="Beach"), _row("/lib/fountain.jpg")]
    assert _match(rows, text=["fountain"]) == ["a.jpg", "b.jpg", "fountain.jpg"]
    assert _match(rows, text=["fountain", "park"]) == ["b.jpg"]


def test_text_field_filters():
    rows = [_row("/lib/a.jpg", model="X-T3", lens_model="XF16-55mmF2.8", city="Kennett Square"),
            _row("/lib/b.jpg", model="iPhone 15", country="USA")]
    assert _match(rows, filters=[{"field": "camera", "op": "contains", "value": "x-t"}]) == ["a.jpg"]
    assert _match(rows, filters=[{"field": "lens", "op": "contains", "value": "16-55"}]) == ["a.jpg"]
    assert _match(rows, filters=[{"field": "place", "op": "contains", "value": "usa"}]) == ["b.jpg"]
    assert _match(rows, filters=[{"field": "file", "op": "contains", "value": "B."}]) == ["b.jpg"]


def test_number_filters():
    rows = [_row("/lib/a.jpg", iso=200, f_number=2.8, focal_length=35.0),
            _row("/lib/b.jpg", iso=6400, f_number=5.6, focal_length=200.0),
            _row("/lib/c.jpg")]
    assert _match(rows, filters=[{"field": "iso", "op": ">", "value": 3200}]) == ["b.jpg"]
    assert _match(rows, filters=[{"field": "iso", "op": "<=", "value": 200}]) == ["a.jpg"]
    assert _match(rows, filters=[{"field": "f", "op": "range", "min": 2.8, "max": 4}]) == ["a.jpg"]
    assert _match(rows, filters=[{"field": "focal", "op": "=", "value": 35}]) == ["a.jpg"]
    sql, params, _ = _where(filters=[{"field": "iso", "op": ">", "value": 3200}])
    assert sql.endswith("AND iso > ?") and params[-1] == 3200


def test_date_filters():
    rows = [_row("/lib/a.jpg", date_time_original="2025:06:01 07:00:00"),
            _row("/lib/b.jpg", date_time_original="2025:06:09 18:30:00"),
            _row("/lib/c.jpg", date_time_original="2025:07:01 08:00:00"),
            _row("/lib/d.jpg", date_time_original="0000:00:00 00:00:00"), _row("/lib/e.jpg")]
    assert _match(rows, filters=[{"field": "date", "op": "prefix", "value": "2025-06"}]) == ["a.jpg", "b.jpg"]
    assert _match(rows, filters=[{"field": "date", "op": "range", "min": "2025-06-02", "max": "2025-07"}]) == [
        "b.jpg", "c.jpg"]
    assert _match(rows, filters=[{"field": "date", "op": "<", "value": "2025-06-09"}]) == ["a.jpg"]
    assert _match(rows, filters=[{"field": "date", "op": "<=", "value": "2025-06"}]) == ["a.jpg", "b.jpg"]


def test_has_and_missing():
    rows = [_row("/lib/a.jpg", gps_latitude=40.1, caption="x"), _row("/lib/b.jpg", caption=""),
            _row("/lib/c.jpg", gps_latitude=0.0)]
    assert _match(rows, has=["gps"]) == ["a.jpg", "c.jpg"]
    assert _match(rows, missing=["caption"]) == ["b.jpg", "c.jpg"]
    assert _match(rows, has=["rating"]) == []


def test_media_type():
    rows = [_row("/lib/a.jpg"), _row("/lib/b.MOV"), _row("/lib/c.nef"), _row("/lib/d.txt")]
    assert _match(rows) == ["a.jpg", "c.nef"]
    assert _match(rows, type="video") == ["b.MOV"]


def test_regex_and_groups():
    rows = [_row("/lib/DSC_0001.jpg", make="FUJIFILM"), _row("/lib/IMG_2.jpg", caption="Fujifilm party"),
            _row("/lib/x.jpg", headline="Wedding")]
    assert _match(rows, regex=["^dsc_\\d+"]) == ["DSC_0001.jpg"]
    assert _match(rows, groups={"exif": ["fujifilm"], "iptc": []}) == ["DSC_0001.jpg"]
    assert _match(rows, groups={"exif": [], "iptc": ["fujifilm"]}) == ["IMG_2.jpg"]
    sql, params, notes = _where(regex=["(unclosed"])
    assert notes == ["/(unclosed/ isn't a valid pattern; ignored"]


def test_tag_tokens_map_to_columns_or_are_noted():
    rows = [_row("/lib/a.jpg", lens_model="XF16-55"), _row("/lib/b.jpg", lens_model="XF23")]
    assert _match(rows, tags=[{"tag": "EXIF:LensModel", "op": "eq", "value": "xf16-55"}]) == ["a.jpg"]
    assert _match(rows, tags=[{"tag": "LensModel", "op": "re", "value": "^XF2"}]) == ["b.jpg"]
    sql, params, notes = _where(tags=[{"tag": "XMP-dc:Rights", "op": "eq", "value": "x"}])
    assert notes == ["tag:XMP-dc:Rights isn't in the library catalog; ignored"]


def test_unknown_field_and_bad_values_rejected():
    with pytest.raises(Q.QueryError):
        _q(filters=[{"field": "bogus", "op": "contains", "value": "x"}])
    with pytest.raises(Q.QueryError):
        _q(filters=[{"field": "iso", "op": ">", "value": "lots"}])
    with pytest.raises(Q.QueryError):
        _q(filters=[{"field": "camera", "op": "drop table", "value": "x"}])
    with pytest.raises(Q.QueryError):
        _q(**{"in": "notalist"})
    with pytest.raises(Q.QueryError):
        _q(type="audio")


def test_hidden_and_blur_output_rows_are_not_listed(tmp_path):
    (tmp_path / "shoot" / "analyzed").mkdir(parents=True)
    rows = [_row(str(tmp_path / "shoot" / "a.jpg")), _row(str(tmp_path / "shoot" / "analyzed" / "0001_a.jpg")),
            _row(str(tmp_path / "shoot" / "selected" / "a.jpg")), _row(str(tmp_path / ".hidden" / "h.jpg")),
            _row(str(tmp_path / "trip" / "selected" / "s.jpg"))]
    conn = _db(rows)
    sql, params, _ = Q.compile_query(_q(), in_root=str(tmp_path), scope_dir=str(tmp_path), tag_columns=Q.TAG_COLUMNS)
    names = [r[0] for r in conn.execute("SELECT file_name FROM photos WHERE %s ORDER BY file_name" % sql, params)]
    assert names == ["a.jpg", "s.jpg"]


def test_regex_anchors_apply_to_each_field():
    rows = [_row("/lib/IMG_1.jpg", caption="sunset over the bay"), _row("/lib/b.png", caption="a sunset"),
            _row("/lib/c.tif", headline="Sunrise")]
    assert _match(rows, regex=["\\.jpg$"]) == ["IMG_1.jpg"]
    assert _match(rows, regex=["^sunset"]) == ["IMG_1.jpg"]
    assert _match(rows, regex=["^sun"]) == ["IMG_1.jpg", "c.tif"]



def test_rating_filters_and_flags():
    rows = [_row("/lib/a.jpg", rating=5), _row("/lib/b.jpg", rating=3), _row("/lib/c.jpg", rating=0),
            _row("/lib/d.jpg", rating=-1), _row("/lib/e.jpg")]
    assert _match(rows, filters=[{"field": "rating", "op": ">=", "value": 3}]) == ["a.jpg", "b.jpg"]
    assert _match(rows, filters=[{"field": "rating", "op": "=", "value": 5}]) == ["a.jpg"]
    assert _match(rows, filters=[{"field": "rating", "op": "range", "min": 1, "max": 3}]) == ["b.jpg"]
    assert _match(rows, has=["rating"]) == ["a.jpg", "b.jpg"]
    assert _match(rows, missing=["rating"]) == ["c.jpg", "e.jpg"]
    assert _match(rows, **{"is": ["reject"]}) == ["d.jpg"]
    with pytest.raises(Q.QueryError):
        _q(**{"is": ["blue"]})



def test_in_terms_match_nfd_folder_names():
    rows = [_row("/lib/Zoe\u0308 trip/e.jpg"), _row("/lib/Zoe trip/f.jpg")]
    assert _match(rows, **{"in": ["zo\u00eb"]}) == ["e.jpg"]
    assert Q.fold("Zoe\u0308") == Q.fold("zo\u00eb")


def test_number_filters_reject_non_finite():
    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(Q.QueryError):
            _q(filters=[{"field": "iso", "op": ">=", "value": bad}])


def test_rating_le_and_zero_include_unrated():
    rows = [_row("/lib/a.jpg", rating=5), _row("/lib/b.jpg", rating=2), _row("/lib/c.jpg", rating=0),
            _row("/lib/e.jpg")]
    assert _match(rows, filters=[{"field": "rating", "op": "<=", "value": 2}]) == ["b.jpg", "c.jpg", "e.jpg"]
    assert _match(rows, filters=[{"field": "rating", "op": "=", "value": 0}]) == ["c.jpg", "e.jpg"]
    assert _match(rows, filters=[{"field": "rating", "op": "range", "min": 0, "max": 2}]) == ["b.jpg", "c.jpg", "e.jpg"]
    assert _match(rows, filters=[{"field": "rating", "op": ">=", "value": 1}]) == ["a.jpg", "b.jpg"]
