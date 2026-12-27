"""The portfolio review: the pattern within shoots (portfolio.pattern), on synthetic bursts."""

import portfolio


def _shoot(name, n, kept, with_value, kept_with_value, trait="horizon", value="lower_third", other="none",
           seen=True, start=0):
    """``n`` bursts: the first ``kept`` kept; ``with_value`` of them have the value, ``kept_with_value`` of those kept."""
    bursts, traits = [], {}
    kept_ids = set(range(kept))
    has = set(range(kept_with_value)) | set(range(kept, kept + with_value - kept_with_value))
    for i in range(n):
        rep = "/%s/f%03d.JPG" % (name, i)
        bursts.append({"shoot": "/" + name, "folder": "/" + name, "frames": [rep], "rep": rep, "kept": i in kept_ids,
                       "rejects": False, "sharpness": 0.5, "time": float(start + i * 60), "hash": "%016x" % i})
        seen_traits = {t: vals[0] for t, vals in portfolio.SEEN.items()}
        seen_traits[trait] = value if i in has else other
        traits[rep] = {"local": {"saturation": "high" if i in has else "low", "tonal_range": "wide",
                                 "shadows": "open", "sharpness_where": "even"},
                       "seen": seen_traits if seen else None}
    return bursts, traits


def _merge(*parts):
    bursts, traits = [], {}
    for b, t in parts:
        bursts += b
        traits.update(t)
    return bursts, traits


def _row(out, trait, value):
    return next(r for r in out["rows"] if r["trait"] == trait and r["value"] == value)


def test_shares_come_with_their_counts():
    out = portfolio.pattern(*_merge(_shoot("a", 50, 10, 15, 6), _shoot("b", 50, 10, 15, 6)))
    row = _row(out, "horizon", "lower_third")
    assert row["shot"] == [30, 100] and row["kept"] == [12, 20]
    assert out["bursts"] == {"shot": 100, "kept": 20, "measured": 100, "local": 100}


def test_disproportionately_kept_needs_ratio_and_numbers():
    out = portfolio.pattern(*_merge(_shoot("a", 50, 10, 10, 8), _shoot("b", 50, 10, 10, 6)))
    row = _row(out, "horizon", "lower_third")
    assert row["expected"] == 4.0 and row["ratio"] == 3.5 and row["flag"] == "kept"
    few = portfolio.pattern(*_merge(_shoot("a", 50, 10, 10, 5), _shoot("b", 50, 10, 10, 4)))
    assert _row(few, "horizon", "lower_third")["flag"] is None                 # (9 kept: too few to say)


def test_frequently_shot_not_especially_kept():
    out = portfolio.pattern(*_merge(_shoot("a", 50, 10, 20, 4), _shoot("b", 50, 10, 20, 4)))
    row = _row(out, "horizon", "lower_third")
    assert row["ratio"] == 1.0 and row["flag"] == "frequent"


def test_a_shoot_with_nothing_exported_is_not_compared():
    base = _merge(_shoot("a", 50, 10, 10, 8), _shoot("b", 50, 10, 10, 6))
    out = portfolio.pattern(*_merge(base, _shoot("party", 80, 0, 80, 0)))
    row = _row(out, "horizon", "lower_third")
    assert row["shot"] == [20, 100] and row["ratio"] == 3.5
    assert out["not_compared"] == ["/party"] and out["compared"] == ["/a", "/b"]


def test_missing_seen_traits_are_in_no_column():
    out = portfolio.pattern(*_merge(_shoot("a", 50, 10, 10, 8), _shoot("b", 5, 1, 0, 0, seen=False, start=9000)))
    assert _row(out, "horizon", "lower_third")["shot"][1] == 50
    assert _row(out, "saturation", "high")["shot"][1] == 55


def test_the_pairs_are_from_the_same_shoot():
    out = portfolio.pattern(*_merge(_shoot("a", 50, 10, 10, 8), _shoot("b", 50, 10, 10, 6, start=100000)))
    pairs = _row(out, "horizon", "lower_third")["pairs"]
    assert 1 <= len(pairs) <= 3
    for p in pairs:
        assert p["kept"].split("/")[1] == p["other"].split("/")[1]


def test_the_portfolio_column():
    best = [{"seen": dict({t: v[0] for t, v in portfolio.SEEN.items()}, horizon="lower_third")},
            {"seen": dict({t: v[0] for t, v in portfolio.SEEN.items()}, horizon="none")}, {"seen": None}]
    out = portfolio.pattern(*_merge(_shoot("a", 50, 10, 10, 8)), portfolio=best)
    assert _row(out, "horizon", "lower_third")["portfolio"] == [1, 2]
    assert _row(out, "saturation", "high")["portfolio"] is None


def test_no_flag_without_ten_kept_bursts():
    out = portfolio.pattern(*_merge(_shoot("a", 30, 3, 20, 2), _shoot("b", 30, 3, 20, 2)))
    assert all(r["flag"] is None for r in out["rows"])                  # (6 kept: too few to call anything)
