"""Disk thumbnail cache: hits, ETag/304, invalidation, size cap."""

import os
import subprocess

import app as app_module
from script_helpers import make_jpeg, needs_tools
from thumbs import ThumbCache


def _jpeg_with_thumbnail(tmp_path, name="a.jpg"):
    thumb = make_jpeg(tmp_path / ("thumb-" + name), size="32x24", color="red")
    jpg = make_jpeg(tmp_path / name, size="320x240")
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-ThumbnailImage<=%s" % thumb, str(jpg)],
                   check=True)
    return jpg, thumb.read_bytes()


def _spy_service(monkeypatch):
    calls = []
    real = app_module.get_service()

    class Spy:
        def run(self, args, timeout=30.0):
            calls.append(list(args))
            return real.run(args, timeout)

        def json(self, files, args, timeout=60.0):
            calls.append(["-json"] + list(args))
            return real.json(files, args, timeout)

    monkeypatch.setattr(app_module, "get_service", lambda: Spy())
    return calls


@needs_tools("convert", "exiftool")
def test_thumb_cache_hit_and_etag(client, tmp_path, monkeypatch):
    jpg, thumb_bytes = _jpeg_with_thumbnail(tmp_path)
    calls = _spy_service(monkeypatch)
    q = {"path": str(jpg), "size": 200}
    first = client.get("/api/thumbnail", query_string=q)
    assert first.status_code == 200 and first.data == thumb_bytes
    etag = first.headers["ETag"]
    assert etag
    second = client.get("/api/thumbnail", query_string=q, headers={"If-None-Match": etag})
    assert second.status_code == 304
    third = client.get("/api/thumbnail", query_string=q)
    assert third.status_code == 200 and third.data == thumb_bytes
    assert third.headers["ETag"] == etag
    assert len(calls) == 1


@needs_tools("convert", "exiftool")
def test_thumb_cache_invalidated_by_mtime(client, tmp_path, monkeypatch):
    jpg, _ = _jpeg_with_thumbnail(tmp_path)
    calls = _spy_service(monkeypatch)
    q = {"path": str(jpg), "size": 200}
    etag1 = client.get("/api/thumbnail", query_string=q).headers["ETag"]
    st = os.stat(jpg)
    os.utime(jpg, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    r = client.get("/api/thumbnail", query_string=q, headers={"If-None-Match": etag1})
    assert r.status_code == 200
    assert r.headers["ETag"] != etag1
    assert len(calls) == 2


@needs_tools("convert", "exiftool")
def test_thumb_cache_lives_under_cache_dir(client, tmp_path):
    jpg, _ = _jpeg_with_thumbnail(tmp_path)
    client.get("/api/thumbnail", query_string={"path": str(jpg), "size": 200})
    root = os.path.join(os.environ["PHOTOSHELL_CACHE_DIR"], "thumbs")
    stored = [f for _, _, files in os.walk(root) for f in files]
    assert len(stored) == 1


@needs_tools("convert", "exiftool")
def test_small_jpeg_served_directly_with_etag(client, tmp_path):
    jpg = make_jpeg(tmp_path / "plain.jpg", size="640x480")   # no embedded thumbnail
    r = client.get("/api/thumbnail", query_string={"path": str(jpg), "size": 200})
    assert r.status_code == 200 and r.data == jpg.read_bytes()
    etag = r.headers["ETag"]
    again = client.get("/api/thumbnail", query_string={"path": str(jpg), "size": 200},
                       headers={"If-None-Match": etag})
    assert again.status_code == 304


def _entries(cache, sizes):
    keys = []
    for i, size in enumerate(sizes):
        key = "%040x" % i
        path = cache.put(key, b"x" * size)
        os.utime(path, (1000 + i, 1000 + i))
        keys.append(key)
    return keys


def test_thumb_cache_prune_to_cap(tmp_path):
    cache = ThumbCache(str(tmp_path / "thumbs"), cap_bytes=1000)
    keys = _entries(cache, [400, 400, 400, 400])
    freed = cache.prune()
    assert freed == 800
    assert [cache.get(k) is not None for k in keys] == [False, False, True, True]


def test_thumb_cache_get_refreshes_recency(tmp_path):
    cache = ThumbCache(str(tmp_path / "thumbs"), cap_bytes=1000)
    keys = _entries(cache, [400, 400, 400])
    assert cache.get(keys[0])          # oldest, but just used
    cache.prune()
    assert cache.get(keys[0]) is not None and cache.get(keys[1]) is None


def test_thumb_cache_ignores_empty_entry(tmp_path):
    cache = ThumbCache(str(tmp_path / "thumbs"), cap_bytes=1000)
    path = cache.put("%040x" % 7, b"data")
    open(path, "wb").close()
    assert cache.get("%040x" % 7) is None


def test_thumb_cache_key_changes_with_file_state(tmp_path):
    cache = ThumbCache(str(tmp_path / "thumbs"), cap_bytes=1000)
    f = tmp_path / "a.jpg"
    f.write_bytes(b"1")
    k1 = cache.key(str(f), os.stat(f), 200)
    assert cache.key(str(f), os.stat(f), 400) != k1
    f.write_bytes(b"12")
    assert cache.key(str(f), os.stat(f), 200) != k1
