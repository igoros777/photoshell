"""Recursive photo listing with badges, folder summaries, photo-holding folders."""

import os
import shutil
import time

import pytest

from script_helpers import make_jpeg, needs_tools, run_script, write_tags

EXIF = needs_tools("convert", "exiftool")


def _touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 16)
    return path


def _get(client, url, **params):
    r = client.get(url, query_string=params)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_photos_recursive_lists_subfolders_with_folder_label(client, tmp_path):
    shoot = tmp_path / "shoot"
    _touch(shoot / "originals" / "raw" / "a.jpg")
    _touch(shoot / "processed" / "exports" / "b.jpg")
    _touch(shoot / "top.jpg")
    data = _get(client, "/api/photos", path=str(shoot), recursive=1, originals=1)
    assert [(f["folder"], f["name"]) for f in data["files"]] == [
        ("", "top.jpg"), ("originals/raw", "a.jpg"), ("processed/exports", "b.jpg")]
    assert data["files"][1]["path"] == str(shoot / "originals" / "raw" / "a.jpg")
    # a shoot's reference originals (beside processed/) are left out unless shown (2.2)
    data = _get(client, "/api/photos", path=str(shoot), recursive=1)
    assert [(f["folder"], f["name"]) for f in data["files"]] == [("", "top.jpg"), ("processed/exports", "b.jpg")]
    # without recursive=1 only the top level, as before
    flat = _get(client, "/api/photos", path=str(shoot))
    assert [f["name"] for f in flat["files"]] == ["top.jpg"]
    assert flat["files"][0]["folder"] == ""


def test_photos_excludes_hidden_and_blur_output(client, tmp_path):
    shoot = tmp_path / "shoot"
    _touch(shoot / "a.jpg")
    _touch(shoot / ".photoshell" / "runs" / "x" / "replaced" / "k.jpg")
    _touch(shoot / ".hidden" / "h.jpg")
    _touch(shoot / "analyzed" / "0001_a.jpg")
    _touch(shoot / "scenes" / "scene_0000000001" / "a.jpg")
    _touch(shoot / "selected" / "a.jpg")                   # beside analyzed/: Blur output
    _touch(shoot / "trip" / "selected" / "best.jpg")       # no analyzed/ beside it: a real folder
    data = _get(client, "/api/photos", path=str(shoot), recursive=1)
    assert [(f["folder"], f["name"]) for f in data["files"]] == [
        ("", "a.jpg"), ("trip/selected", "best.jpg")]


@EXIF
def test_photos_badges(client, tmp_path):
    shoot = tmp_path / "shoot"
    make_jpeg(shoot / "a.jpg", {"GPSLatitude": "40.5", "GPSLatitudeRef": "N",
                                "GPSLongitude": "75.1", "GPSLongitudeRef": "W"})
    make_jpeg(shoot / "b.jpg", {"IPTC:Caption-Abstract": "Red barn", "IPTC:Keywords": ["barn", "farm"]})
    make_jpeg(shoot / "c.jpg")
    data = _get(client, "/api/photos", path=str(shoot), badges=1)
    badges = {f["name"]: f["badges"] for f in data["files"]}
    assert badges["a.jpg"] == {"gps": True, "caption": False, "keywords": 0, "raw": False, "video": False, "rating": None, "pick": None}
    assert badges["b.jpg"] == {"gps": False, "caption": True, "keywords": 2, "raw": False, "video": False, "rating": None, "pick": None}
    assert badges["c.jpg"] == {"gps": False, "caption": False, "keywords": 0, "raw": False, "video": False, "rating": None, "pick": None}
    assert "badges" not in _get(client, "/api/photos", path=str(shoot))["files"][0]


def test_photos_recursive_paging_large(client, tmp_path):
    shoot = tmp_path / "big"
    for d in range(30):
        folder = shoot / ("day%02d" % d)
        folder.mkdir(parents=True)
        for i in range(100):
            (folder / ("IMG_%04d.jpg" % i)).write_bytes(b"")
    start = time.time()
    first = _get(client, "/api/photos", path=str(shoot), recursive=1, per_page=200, page=1)
    assert time.time() - start < 2
    assert first["total"] == 3000 and len(first["files"]) == 200 and first["has_more"]
    seen = [f["path"] for f in first["files"]]
    page = 2
    while True:
        data = _get(client, "/api/photos", path=str(shoot), recursive=1, per_page=200, page=page)
        seen += [f["path"] for f in data["files"]]
        if not data["has_more"]:
            break
        page += 1
    assert page == 15
    assert len(seen) == 3000 and len(set(seen)) == 3000
    assert seen[0].endswith("day00/IMG_0000.jpg") and seen[-1].endswith("day29/IMG_0099.jpg")


@EXIF
def test_folder_summary_scan_and_catalog(client, tmp_path):
    lib = tmp_path / "lib"
    shoot = lib / "2025" / "garden"
    make_jpeg(shoot / "a.jpg", {"GPSLatitude": "40.5", "GPSLatitudeRef": "N", "GPSLongitude": "75.1",
                                "GPSLongitudeRef": "W", "DateTimeOriginal": "2025:06:01 07:00:00",
                                "Model": "X-T3", "IPTC:Headline": "Sunrise"})
    make_jpeg(shoot / "b.jpg", {"IPTC:Caption-Abstract": "Barn", "IPTC:Keywords": ["barn"],
                                "DateTimeOriginal": "2025:06:09 18:30:00", "Model": "X-T3"})
    make_jpeg(shoot / "sub" / "c.jpg", {"DateTimeOriginal": "2025:06:05 12:00:00", "Model": "iPhone 15"})
    _touch(shoot / "analyzed" / "0001_a.jpg")
    expected = {"total": 3, "gps": 1, "caption": 1, "keywords": 1, "headline": 1,
                "date_min": "2025-06-01", "date_max": "2025-06-09", "cameras": {"X-T3": 2, "iPhone 15": 1}}
    scan = _get(client, "/api/folder_summary", path=str(shoot), recursive=1)
    assert scan["source"] == "scan"
    assert {k: scan[k] for k in expected} == expected

    proc = run_script("catalog_build.sh", ["-d", lib / ".photoshell" / "catalog.db", lib], cwd=lib)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    cat = _get(client, "/api/folder_summary", path=str(shoot), recursive=1, library=str(lib))
    assert cat["source"] == "catalog"
    assert {k: cat[k] for k in expected} == expected
    assert cat["indexed"] == 3

    top = _get(client, "/api/folder_summary", path=str(shoot), library=str(lib))
    assert top["total"] == 2 and top["cameras"] == {"X-T3": 2}


def test_folder_summary_catalog_counts_only_files_on_disk(client, tmp_path):
    """A folder the catalog hasn't seen yet: total from disk, ``indexed`` tells how much is covered."""
    if not shutil.which("sqlite3") or not shutil.which("exiftool"):
        pytest.skip("needs sqlite3 and exiftool")
    lib = tmp_path / "lib"
    make_jpeg(lib / "old" / "a.jpg")
    proc = run_script("catalog_build.sh", ["-d", lib / ".photoshell" / "catalog.db", lib], cwd=lib)
    assert proc.returncode == 0
    make_jpeg(lib / "old" / "new.jpg")
    data = _get(client, "/api/folder_summary", path=str(lib / "old"), library=str(lib))
    assert data["source"] == "catalog" and data["total"] == 2 and data["indexed"] == 1


def test_photo_folders_lists_every_photo_holding_folder(client, tmp_path):
    shoot = tmp_path / "shoot"
    _touch(shoot / "a.jpg")
    _touch(shoot / "day1" / "b.jpg")
    _touch(shoot / "day1" / "c.jpg")
    (shoot / "day1" / "empty").mkdir()
    _touch(shoot / "day2" / "raw" / "d.nef")
    _touch(shoot / "day2" / "notes.txt")
    _touch(shoot / "analyzed" / "0001_a.jpg")
    _touch(shoot / ".photoshell" / "k.jpg")
    data = _get(client, "/api/photo_folders", path=str(shoot))
    assert data["folders"] == [
        {"path": str(shoot), "relative": "", "photos": 1},
        {"path": str(shoot / "day1"), "relative": "day1", "photos": 2},
        {"path": str(shoot / "day2" / "raw"), "relative": "day2/raw", "photos": 1},
    ]


def test_videos_listed_with_media_all(client, tmp_path):
    shoot = tmp_path / "shoot"
    _touch(shoot / "a.jpg")
    _touch(shoot / "clip.MP4")
    _touch(shoot / "sub" / "b.mov")
    assert [f["name"] for f in _get(client, "/api/photos", path=str(shoot), recursive=1)["files"]] == ["a.jpg"]
    files = _get(client, "/api/photos", path=str(shoot), recursive=1, media="all")["files"]
    assert [(f["name"], f.get("video", False)) for f in files] == [
        ("a.jpg", False), ("clip.MP4", True), ("b.mov", True)]
    with_badges = _get(client, "/api/photos", path=str(shoot), media="all", badges=1)["files"]
    assert {f["name"]: f["badges"]["video"] for f in with_badges} == {"a.jpg": False, "clip.MP4": True}


def test_photos_rejects_bad_paging(client, tmp_path):
    _touch(tmp_path / "a.jpg")
    assert client.get("/api/photos", query_string={"path": str(tmp_path), "page": "x"}).status_code == 400
    data = _get(client, "/api/photos", path=str(tmp_path), per_page=500)
    assert data["per_page"] == 200



@EXIF
def test_badges_and_summary_have_ratings(client, tmp_path):
    shoot = tmp_path / "shoot"
    make_jpeg(shoot / "a.jpg", {"XMP-xmp:Rating": "3"})
    make_jpeg(shoot / "b.jpg", {"XMP-xmp:Rating": "-1"})
    make_jpeg(shoot / "c.jpg")
    files = _get(client, "/api/photos", path=str(shoot), badges=1)["files"]
    assert {f["name"]: f["badges"]["rating"] for f in files} == {"a.jpg": 3, "b.jpg": -1, "c.jpg": None}
    summary = _get(client, "/api/folder_summary", path=str(shoot))
    assert summary["rated"] == 1 and summary["rejected"] == 1
    lib = tmp_path
    proc = run_script("catalog_build.sh", ["-d", lib / ".photoshell" / "catalog.db", lib], cwd=lib)
    assert proc.returncode == 0
    cat = _get(client, "/api/folder_summary", path=str(shoot), library=str(lib))
    assert cat["source"] == "catalog" and cat["rated"] == 1 and cat["rejected"] == 1
    files = _get(client, "/api/photos", path=str(shoot), badges=1, library=str(lib))["files"]
    assert {f["name"]: f["badges"]["rating"] for f in files} == {"a.jpg": 3, "b.jpg": -1, "c.jpg": None}


@EXIF
def test_catalog_rows_older_than_the_file_are_read_again(client, tmp_path):
    shoot = tmp_path / "shoot"
    a = make_jpeg(shoot / "a.jpg", {"XMP-xmp:Rating": "3"})
    make_jpeg(shoot / "b.jpg")
    assert run_script("catalog_build.sh", ["-d", tmp_path / ".photoshell" / "catalog.db", tmp_path],
                      cwd=tmp_path).returncode == 0
    write_tags(a, {"XMP-xmp:Rating": "-1"})          # an edit the catalog hasn't seen yet
    st = os.stat(a)
    os.utime(a, (st.st_atime, st.st_mtime + 5))
    summary = _get(client, "/api/folder_summary", path=str(shoot), library=str(tmp_path))
    assert summary["source"] == "catalog" and summary["indexed"] == 2
    assert summary["rated"] == 0 and summary["rejected"] == 1
    files = _get(client, "/api/photos", path=str(shoot), badges=1, library=str(tmp_path))["files"]
    assert {f["name"]: f["badges"]["rating"] for f in files} == {"a.jpg": -1, "b.jpg": None}



@EXIF
def test_summary_uses_cache(client, tmp_path, monkeypatch):
    import search
    shoot = tmp_path / "shoot"
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        make_jpeg(shoot / name, {"IPTC:Caption-Abstract": "x"} if name != "c.jpg" else None)
    reads = []
    real_service = search.get_service

    class Spy:
        def json(self, paths, args, **kw):
            reads.append(len(paths))
            return real_service().json(paths, args, **kw)

    monkeypatch.setattr(search, "get_service", lambda: Spy())
    first = _get(client, "/api/folder_summary", path=str(shoot))
    assert first["total"] == 3 and first["caption"] == 2 and sum(reads) == 3
    again = _get(client, "/api/folder_summary", path=str(shoot))
    assert again["caption"] == 2 and sum(reads) == 3                      # nothing re-read
    write_tags(shoot / "c.jpg", {"IPTC:Caption-Abstract": "now"})
    st = os.stat(shoot / "c.jpg")
    os.utime(shoot / "c.jpg", (st.st_atime, st.st_mtime + 5))
    third = _get(client, "/api/folder_summary", path=str(shoot))
    assert third["caption"] == 3 and sum(reads) == 4                       # only the changed one


@EXIF
def test_library_summary_without_catalog(client, tmp_path, monkeypatch):
    import search
    lib = tmp_path / "lib"
    make_jpeg(lib / "shoot" / "a.jpg")
    monkeypatch.setattr(search, "get_service", lambda: (_ for _ in ()).throw(AssertionError("read the library")))
    data = _get(client, "/api/folder_summary", path=str(lib), recursive=1, scope="library")
    assert data == {"needs_catalog": True, "path": str(lib)}


@EXIF
def test_user_folder_named_scenes_is_listed(client, tmp_path):
    user = tmp_path / "user"
    make_jpeg(user / "top.jpg")
    make_jpeg(user / "scenes" / "beach.jpg")              # the user's own folders, not Blur's
    make_jpeg(user / "analyzed" / "notes.jpg")
    make_jpeg(user / "selected" / "best.jpg")
    names = sorted(f["name"] for f in _get(client, "/api/photos", path=str(user), recursive=1)["files"])
    assert names == ["beach.jpg", "best.jpg", "notes.jpg", "top.jpg"]
    blur = tmp_path / "blur"
    make_jpeg(blur / "a.jpg")
    make_jpeg(blur / "analyzed" / "0001_a.jpg")           # Blur's output
    make_jpeg(blur / "scenes" / "scene_0000000001" / "a.jpg")
    make_jpeg(blur / "selected" / "a.jpg")
    names = sorted(f["name"] for f in _get(client, "/api/photos", path=str(blur), recursive=1)["files"])
    assert names == ["a.jpg"]


@EXIF
def test_badges_use_the_file_cache(client, tmp_path, monkeypatch):
    import search
    shoot = tmp_path / "shoot"
    for name in ("a.jpg", "b.jpg"):
        make_jpeg(shoot / name, {"XMP-xmp:Rating": "2"})
    reads = []
    real_service = search.get_service

    class Spy:
        def json(self, paths, args, **kw):
            reads.append(len(paths))
            return real_service().json(paths, args, **kw)

    monkeypatch.setattr(search, "get_service", lambda: Spy())
    files = _get(client, "/api/photos", path=str(shoot), badges=1)["files"]
    assert [f["badges"]["rating"] for f in files] == [2, 2] and sum(reads) == 2
    _get(client, "/api/photos", path=str(shoot), badges=1)
    assert sum(reads) == 2                                   # unchanged: not read again


def test_large_reads_are_split_across_the_exiftool_pool(monkeypatch, tmp_path):
    import search
    import threading
    paths = []
    for i in range(120):
        p = tmp_path / ("%03d.jpg" % i)
        p.write_bytes(b"x")
        paths.append(str(p))
    calls = []

    class Fake:
        pool_size = 2

        def json(self, files, args, **kw):
            calls.append((threading.get_ident(), list(files)))
            return [{"SourceFile": f} for f in files]

    monkeypatch.setattr(search, "get_service", lambda: Fake())
    search._cache.clear()
    out = search._read(paths, search._BASE_TAGS, cached=True)
    assert set(out) == set(paths)
    assert len(calls) == 2 and sorted(f for _t, fs in calls for f in fs) == sorted(paths)
    search._cache.clear()


@EXIF
def test_blur_output_survives_stray_system_files(client, tmp_path):
    """Final review (minor 3, re-graded): Windows drops Thumbs.db / desktop.ini into
    folders; one such file must not expose Blur's copies."""
    blur = tmp_path / "blur"
    make_jpeg(blur / "a.jpg")
    make_jpeg(blur / "analyzed" / "0001_a.jpg")
    (blur / "analyzed" / "Thumbs.db").write_bytes(b"x")
    (blur / "analyzed" / "desktop.ini").write_text("[.ShellClassInfo]")
    names = sorted(f["name"] for f in _get(client, "/api/photos", path=str(blur), recursive=1)["files"])
    assert names == ["a.jpg"]
