"""The portfolio review: the usual use from the exports, and a field exercise from the clearest habit."""

import pytest

import portfolio
from nearly_helpers import frame


def _shoot(root, name, exports, copies):
    """``exports`` full exports; ``copies`` {destination folder under processed/: [the exports copied there]}."""
    shoot = root / name
    (shoot / "originals").mkdir(parents=True)
    full = shoot / "processed" / "photos" / "exports" / "full"
    for n in exports:
        frame(full / ("DSC_%04d.jpg" % n), n)
    for where, ns in copies.items():
        for n in ns:
            frame(shoot / "processed" / where / ("DSC_%04d.jpg" % n), n)
    return str(shoot)


def test_the_usual_use_follows_the_exports(tmp_path):
    social = _shoot(tmp_path, "a", [1, 2, 3, 4], {"social/instagram/posted": [1, 2, 3]})
    got = portfolio.usual_use([social])
    assert got == {"use": "social", "why": "3 of 4 exports have a copy under processed/social"}
    stock = _shoot(tmp_path, "b", [1, 2, 3], {"stock/adobe/submitted": [1, 2], "social/instagram": [3]})
    assert portfolio.usual_use([stock])["use"] == "stock"
    prints = _shoot(tmp_path, "c", [1, 2], {"prints/lab": [1, 2]})
    assert portfolio.usual_use([prints])["use"] == "large_print"
    none = _shoot(tmp_path, "d", [1], {})
    assert portfolio.usual_use([none])["use"] == "fine_art"
    assert portfolio.usual_use([social, stock])["use"] == "social"                 # (4 social copies, 2 stock)


def _row(trait, value, ratio, flag="kept"):
    return {"trait": trait, "value": value, "ratio": ratio, "flag": flag, "kept": [12, 20], "shot": [20, 100]}


def _bursts(trait, value, counts):
    bursts, traits = [], {}
    for shoot, n in counts.items():
        for i in range(n):
            rep = "/lib/%s/f%d.JPG" % (shoot, i)
            bursts.append({"shoot": "/lib/" + shoot, "rep": rep, "kept": True})
            layer = "local" if trait in portfolio.LOCAL_TRAITS else "seen"
            traits[rep] = {"local": {}, "seen": {}}
            traits[rep][layer][trait] = value
    return bursts, traits


def test_the_exercise_comes_from_the_strongest_habit():
    bursts, traits = _bursts("horizon", "lower_third", {"2026-10-09 Longwood Gardens": 3, "2026-09-25 Adirondacks Trip": 7})
    rows = [_row("saturation", "high", 1.6), _row("horizon", "lower_third", 2.4), _row("people", "none", 3.0, "frequent")]
    got = portfolio.exercise(rows, bursts, traits)
    assert got["trait"] == "horizon" and got["value"] == "lower_third" and got["ratio"] == 2.4
    assert got["shoot"] == "/lib/2026-09-25 Adirondacks Trip"
    assert got["text"] == ("Wide views with the horizon in the lower third are kept 2.4× as often as they're shot. "
                           "Revisit 2026-09-25 Adirondacks Trip and make a second composition of the same subject "
                           "without the horizon. Keep the first version for comparison.")


def test_no_habit_no_exercise():
    assert portfolio.exercise([_row("horizon", "lower_third", 1.0, "frequent")], [], {}) is None
    assert portfolio.exercise([], [], {}) is None


@pytest.mark.parametrize("trait,value,action", [
    ("horizon", "upper_third", "without the horizon"),
    ("subject_scale", "small", "fill the frame with one element of the scene"),
    ("saturation", "high", "make a version that keeps its colour quiet"),
    ("weather", "clear", "when it's overcast or misty"),
    ("people", "none", "include a person for scale or story"),
    ("negative_space", "little", "leave half the frame empty"),
    ("symmetry", "symmetric", "put the subject off-centre"),
    ("sharpness_where", "even", "let one plane be sharp and the rest fall away"),
])
def test_each_template(trait, value, action):
    bursts, traits = _bursts(trait, value, {"s": 10})
    got = portfolio.exercise([_row(trait, value, 1.8)], bursts, traits)
    assert action in got["text"] and got["text"].endswith(" Keep the first version for comparison.")
    assert "1.8×" in got["text"] and " s " in got["text"].replace("Revisit s and", " s ").replace("to s when", " s ")


def test_every_value_has_words():
    for trait, values in dict(portfolio.LOCAL_VALUES, **portfolio.SEEN).items():
        for value in values:
            bursts, traits = _bursts(trait, value, {"s": 10})
            got = portfolio.exercise([_row(trait, value, 2.0)], bursts, traits)
            assert got and got["text"].endswith("Keep the first version for comparison."), (trait, value)
