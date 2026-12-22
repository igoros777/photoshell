"""Disk cache for generated thumbnails.

Thumbnails are stored under ``<cache root>/thumbs/<2 hex>/<sha1>.img``, keyed
by the photo's real path, modification time, size and the requested pixel
size, so an edited photo gets a new key (and a new ETag) automatically. The
cache is capped; the least recently used entries go first (a hit refreshes
the entry's mtime).
"""

import hashlib
import os
import tempfile
import threading

PRUNE_EVERY_PUTS = 200


def cache_root():
    base = os.environ.get("PHOTOSHELL_CACHE_DIR") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"),
        "photoshell")
    return os.path.join(base, "thumbs")


def cap_bytes():
    try:
        mb = int(os.environ.get("PHOTOSHELL_THUMB_CACHE_MB", "2048"))
    except ValueError:
        mb = 2048
    return max(1, mb) * 1024 * 1024


class ThumbCache:
    def __init__(self, root, cap_bytes):
        self.root = root
        self.cap_bytes = cap_bytes
        self._puts = 0
        self._lock = threading.Lock()

    @staticmethod
    def key(path, st, px):
        raw = "%s\0%d\0%d\0%s" % (os.path.realpath(path), st.st_mtime_ns, st.st_size, px)
        return hashlib.sha1(raw.encode("utf-8", "surrogateescape")).hexdigest()

    def _path(self, key):
        return os.path.join(self.root, key[:2], key + ".img")

    def get(self, key):
        path = self._path(key)
        try:
            if os.path.getsize(path) == 0:
                return None
            os.utime(path, None)            # most recently used
            return path
        except OSError:
            return None

    def put(self, key, data):
        path = self._path(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        with self._lock:
            self._puts += 1
            due = self._puts % PRUNE_EVERY_PUTS == 0
        if due:
            threading.Thread(target=self.prune, daemon=True).start()
        return path

    def prune(self):
        """Delete least recently used entries until the cache fits its cap; return bytes freed."""
        entries = []
        total = 0
        for dirpath, _, files in os.walk(self.root):
            for name in files:
                full = os.path.join(dirpath, name)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                entries.append((st.st_mtime, st.st_size, full))
                total += st.st_size
        freed = 0
        entries.sort()
        for _, size, full in entries:
            if total - freed <= self.cap_bytes:
                break
            try:
                os.unlink(full)
                freed += size
            except OSError:
                pass
        return freed


_caches = {}
_caches_lock = threading.Lock()


def default_cache():
    """The cache for the current settings; the first use prunes it in the background."""
    root, cap = cache_root(), cap_bytes()
    with _caches_lock:
        cache = _caches.get((root, cap))
        if cache is None:
            cache = _caches[(root, cap)] = ThumbCache(root, cap)
            threading.Thread(target=cache.prune, daemon=True).start()
        return cache
