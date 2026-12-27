"""The portfolio review's files (shoot_store: atomic, locked, re-read before every write): each shoot's (or the
portfolio folder's) measurements in ``.photoshell/traits.json``, one per picture (by the rendition hash: the same
picture, the same answer); the reviews of an opened folder in ``.photoshell/portfolio_reviews.json``."""

import os
import uuid
from datetime import datetime, timezone

import shoot_store

StoreError = shoot_store.StoreError


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _traits_path(folder):
    return os.path.join(folder, ".photoshell", "traits.json")


def _empty_traits():
    return {"version": 1, "traits": []}


def load_traits(folder):
    """{picture hash: its measurement} for ``folder`` (read once, for a whole review)."""
    data, _ = shoot_store.read(_traits_path(folder), _empty_traits, "traits")
    return {t.get("hash"): t for t in data["traits"] if isinstance(t, dict) and t.get("hash")}


def traits_cached(folder, picture_hash):
    return load_traits(folder).get(picture_hash)


def keep_traits(folder, records):
    """Keep measurements ({picture hash: record}) in one write; a newer one replaces an older one."""
    if not records:
        return

    def add(data):
        kept = [t for t in data["traits"] if isinstance(t, dict) and t.get("hash") not in records]
        data["traits"] = kept + [dict(r, hash=h) for h, r in records.items()]
    shoot_store.change(_traits_path(folder), _empty_traits, "traits", add)


def contrast_key(a_jpeg, b_jpeg, model, use_hash):
    import hashlib
    h = hashlib.sha256()
    for part in (hashlib.sha256(a_jpeg).hexdigest(), hashlib.sha256(b_jpeg).hexdigest(), model, use_hash):
        h.update(part.encode("utf-8") + b"\n")
    return h.hexdigest()


def contrast_cached(folder, ident):
    data, _ = shoot_store.read(_traits_path(folder), _empty_traits, "traits")
    return next((c for c in data.get("contrasts") or [] if isinstance(c, dict) and c.get("id") == ident), None)


def keep_contrast(folder, ident, record):
    def add(data):
        kept = [c for c in data.get("contrasts") or [] if isinstance(c, dict) and c.get("id") != ident]
        data["contrasts"] = kept + [dict(record, id=ident, at=_now())]
    shoot_store.change(_traits_path(folder), _empty_traits, "traits", add)


def _reviews_path(folder):
    return os.path.join(folder, ".photoshell", "portfolio_reviews.json")


def _empty_reviews():
    return {"version": 1, "reviews": []}


def add_review(folder, review):
    review = dict(review)
    review.setdefault("id", uuid.uuid4().hex)
    review.setdefault("created_at", _now())

    def add(data):
        data["reviews"].append(review)
        return review
    return shoot_store.change(_reviews_path(folder), _empty_reviews, "reviews", add)


def reviews(folder):
    """The opened folder's reviews, newest first."""
    data, _ = shoot_store.read(_reviews_path(folder), _empty_reviews, "reviews")
    found = list(enumerate(data["reviews"]))
    found.sort(key=lambda i_r: (i_r[1].get("created_at") or "", i_r[0]), reverse=True)
    return [r for _, r in found]


def review(folder, review_id):
    return next((r for r in reviews(folder) if r.get("id") == review_id), None)
